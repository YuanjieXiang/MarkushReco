"""Single source of truth for the stage graph and the "what may run next" decision.

Why this module exists
----------------------
Before it, the same question -- *which stage may run now for this page?* -- was
answered independently in three places:

    TaskOrchestrator.unlock_after_separator        (after separator completes)
    TaskOrchestrator._schedule_ready_branches_for_task  (prefetch-window refill)
    DAGResolver.unlock_downstream_stages           (after every stage completes)

Each had a slightly different rule set, and the readiness vocabulary itself was
defined twice (``orchestrator._READY_STATUSES`` and an inline tuple inside
``dag.check_background_task_completed``).  A page could therefore look "ready" to
one caller and "not ready" to another; the resulting stalls were invisible in the
database and in the UI, which is exactly the class of bug this module removes.

Contract
--------
* ``next_stages()`` is a **pure decision**: it only reads storage/queue state and
  returns *what* may be scheduled.  It mutates nothing.
* ``advance_task()`` is the **only** place that calls ``engine.schedule_stage()``
  for ordinary pipeline progression, and it is idempotent.
* ``explain_task()`` exposes the same decision to the HTTP layer so that "why is
  this page stuck?" is a query instead of an investigation.

Adding a stage means adding one ``StageSpec`` here -- no other scheduling code
has to learn about it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from tools.pipeline_annotator.backend.batch_policy import (
    DEFAULT_DETECTION_BATCH_PAGES,
    DETECTION_STAGES,
)
from tools.pipeline_annotator.backend.scheduler import PRIORITY_NORMAL
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status vocabulary (defined once, imported everywhere else)
# ---------------------------------------------------------------------------
READY_STATUSES: Tuple[str, ...] = (
    StageStatus.AWAITING_REVIEW.value,
    StageStatus.CONFIRMED.value,
    StageStatus.SKIPPED.value,
)
# Enum form, for callers that read Task.stage_statuses (which holds StageStatus members).
READY_STAGE_STATUSES: Tuple[StageStatus, ...] = (
    StageStatus.AWAITING_REVIEW,
    StageStatus.CONFIRMED,
    StageStatus.SKIPPED,
)
CONFIRMED_STATUSES: Tuple[str, ...] = (StageStatus.CONFIRMED.value, StageStatus.SKIPPED.value)
# Statuses for which the stage still needs (or needs again) to run.
RESUMABLE_STATUSES: Tuple[str, ...] = (
    StageStatus.PENDING.value,
    StageStatus.INVALIDATED.value,
)


@dataclass(frozen=True)
class StageSpec:
    """Declarative description of one stage.

    ``batch`` is the *target* number of pages submitted per model call.  It is
    metadata today (the executor still derives its own limit); it lives here so
    that the queue policy has one place to read from once batching is moved out
    of the model layer.
    """

    deps: Tuple[str, ...]
    batch: int
    budget_s: float
    label: str


SEP = StageName.SEPARATOR.value
MOL = StageName.MOL.value
DOC = StageName.DOC.value
LAYOUT = StageName.DOC_LAYOUT.value
OCR = StageName.DOC_OCR.value
CMPD = StageName.COMPOUND.value

STAGE_SPECS: Dict[str, StageSpec] = {
    SEP: StageSpec(deps=(), batch=DEFAULT_DETECTION_BATCH_PAGES, budget_s=120.0, label="separator"),
    MOL: StageSpec(deps=(SEP,), batch=DEFAULT_DETECTION_BATCH_PAGES, budget_s=300.0, label="molecule"),
    LAYOUT: StageSpec(deps=(MOL,), batch=1, budget_s=300.0, label="doc layout"),
    DOC: StageSpec(deps=(MOL,), batch=1, budget_s=600.0, label="document"),
    OCR: StageSpec(deps=(LAYOUT,), batch=1, budget_s=300.0, label="doc ocr"),
    CMPD: StageSpec(deps=(MOL, LAYOUT, DOC, OCR), batch=1, budget_s=120.0, label="compound"),
}


@dataclass(frozen=True)
class Step:
    """One schedulable action plus the human-readable reason it is allowed."""

    stage: str
    reason: str


# ---------------------------------------------------------------------------
# Small state readers
# ---------------------------------------------------------------------------
def stage_status(engine: Any, task_id: str, stage: str) -> str:
    rec = engine.storage.get_stage_record(task_id, stage)
    status = (rec or {}).get("status")
    return status or StageStatus.PENDING.value


def _status_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def is_ready(status: Any) -> bool:
    return _status_value(status) in READY_STATUSES


def is_resumable(status: Any) -> bool:
    return _status_value(status) in RESUMABLE_STATUSES


def separator_has_boxes(engine: Any, task_id: str) -> bool:
    data = engine.storage.load_stage_data(task_id, SEP, prefer_confirmed=True)
    return bool(data and data.get("boxes"))


def upstreams_ready(
    engine: Any, task_id: str, active_stages: List[str], require_confirmed: bool = False
) -> bool:
    """True when every upstream branch of ``compound`` has settled."""
    valid = CONFIRMED_STATUSES if require_confirmed else READY_STATUSES
    for stage in (MOL, LAYOUT, DOC, OCR):
        if stage in active_stages and _status_value(stage_status(engine, task_id, stage)) not in valid:
            return False
    return True


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------
def next_stages(
    engine: Any,
    task_id: str,
    active_stages: List[str],
    compound_require_confirmed: bool = False,
) -> List[Step]:
    """Return the stages that may be scheduled right now, in priority order.

    Mirrors the historical behaviour exactly:

    * separator must be settled before anything else;
    * an empty separator result means "no molecules on this page" -> nothing to do
      (archiving is handled by the caller that owns that policy);
    * molecules gate the document branch;
    * ``doc_layout`` gates ``doc_ocr``;
    * compound is scheduled only once every upstream branch has settled.

    The returned list is usually empty (nothing to do) or a single step; it is a
    list so that a future fan-out stage does not need a new API.
    """
    task = engine.storage.get_task(task_id)
    if not task or task.get("is_archived"):
        return []
    active = set(active_stages or [])
    if not active:
        return []

    if SEP in active:
        sep_status = stage_status(engine, task_id, SEP)
        if is_resumable(sep_status):
            return [Step(SEP, f"separator is {sep_status}")]
        if not is_ready(sep_status):
            return []  # running or failed: never auto-restart, wait for a human
        if not separator_has_boxes(engine, task_id):
            # Empty page: the archive policy owner decides; never schedule downstream.
            return []

    if MOL in active:
        mol_status = stage_status(engine, task_id, MOL)
        if is_resumable(mol_status):
            return [Step(MOL, f"molecule stage is {mol_status}")]
        if not is_ready(mol_status):
            return []

    doc_target: Optional[str] = LAYOUT if LAYOUT in active else (DOC if DOC in active else None)
    if doc_target:
        doc_status = stage_status(engine, task_id, doc_target)
        if is_resumable(doc_status):
            return [Step(doc_target, f"{STAGE_SPECS[doc_target].label} is {doc_status}")]
        if not is_ready(doc_status):
            return []

    if LAYOUT in active and OCR in active:
        ocr_status = stage_status(engine, task_id, OCR)
        if is_resumable(ocr_status):
            return [Step(OCR, f"doc ocr is {ocr_status}")]
        if not is_ready(ocr_status):
            return []

    if CMPD in active and upstreams_ready(engine, task_id, active_stages, compound_require_confirmed):
        cmpd_status = stage_status(engine, task_id, CMPD)
        if is_resumable(cmpd_status):
            return [Step(CMPD, "all upstream branches settled")]

    return []


# ---------------------------------------------------------------------------
# The only scheduling entry point
# ---------------------------------------------------------------------------
def advance_task(
    engine: Any,
    task_id: str,
    active_stages: List[str],
    priority: int = PRIORITY_NORMAL,
    force: bool = False,
    compound_require_confirmed: bool = False,
    before_compound: Optional[Callable[[], None]] = None,
) -> List[str]:
    """Schedule whatever ``next_stages`` allows, at most once per stage.

    Idempotent: stages already queued/running are skipped instead of being
    re-queued (re-queueing used to bump the run version and silently discard the
    in-flight result).
    """
    steps = next_stages(engine, task_id, active_stages, compound_require_confirmed)
    if not steps:
        return []
    if before_compound is not None and any(step.stage == CMPD for step in steps):
        before_compound()
        steps = next_stages(engine, task_id, active_stages, compound_require_confirmed)
    return _schedule(engine, task_id, steps, priority, force)


def next_detection_stages(
    engine: Any, task_id: str, active_stages: List[str]
) -> List[Step]:
    """The detection half of the graph: separator, then molecules."""
    return [
        step
        for step in next_stages(engine, task_id, active_stages)
        if step.stage in DETECTION_STAGES
    ]


def advance_detection(
    engine: Any,
    task_id: str,
    active_stages: List[str],
    priority: int = PRIORITY_NORMAL,
    force: bool = False,
) -> List[str]:
    """Schedule detection only, so detection can run ahead of recognition.

    Recognition (doc / compound) stays bounded by the speculative window; this
    entry point exists so a page can be *detected* early without dragging its
    document stage along.
    """
    steps = next_detection_stages(engine, task_id, active_stages)
    if not steps:
        return []
    return _schedule(engine, task_id, steps, priority, force)


def _schedule(
    engine: Any,
    task_id: str,
    steps: List[Step],
    priority: int = PRIORITY_NORMAL,
    force: bool = False,
) -> List[str]:
    """Schedule ``steps``, skipping anything already queued or running."""
    scheduled: List[str] = []
    for step in steps:
        try:
            if engine.priority_queue.is_active(task_id, step.stage):
                continue
            engine.schedule_stage(task_id, step.stage, priority=priority, force=force)
            scheduled.append(step.stage)
        except Exception as exc:  # scheduling must never kill the caller
            log.warning(
                "[StageGraph] scheduling %s for %s failed: %s", step.stage, task_id, exc
            )
    return scheduled


# ---------------------------------------------------------------------------
# Explanations for the HTTP layer
# ---------------------------------------------------------------------------
def explain_task(engine: Any, task_id: str) -> Dict[str, Any]:
    """Describe the current scheduling state of one page (read-only)."""
    task = engine.storage.get_task(task_id) or {}
    session_id = task.get("session_id", "")
    session = engine.storage.get_session(session_id) if session_id else None
    active_stages = list(getattr(session, "active_stages", None) or [])

    rows: List[Dict[str, Any]] = []
    for stage in active_stages:
        status = stage_status(engine, task_id, stage)
        record = engine.storage.get_stage_record(task_id, stage) or {}
        rows.append(
            {
                "stage": stage,
                "status": status,
                "ready": is_ready(status),
                "running": bool(engine.priority_queue.is_active(task_id, stage)),
                "has_data": bool(
                    engine.storage.load_stage_data(task_id, stage, prefer_confirmed=True)
                ),
                "error": record.get("error"),
            }
        )

    steps = next_stages(engine, task_id, active_stages)
    schedulable = {step.stage for step in steps}
    blocked = [
        {"stage": row["stage"], "status": row["status"]}
        for row in rows
        if not row["ready"] and row["stage"] not in schedulable
    ]

    return {
        "task_id": task_id,
        "session_id": session_id,
        "archived": bool(task.get("is_archived", False)),
        "active_stages": active_stages,
        "stages": rows,
        "next": [{"stage": step.stage, "reason": step.reason} for step in steps],
        "blocked_by": blocked,
    }
