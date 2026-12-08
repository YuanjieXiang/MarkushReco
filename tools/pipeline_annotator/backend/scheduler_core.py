"""Channel-based session scheduler: the single place that picks work for a whole session.

Why this module exists
----------------------
The previous policy bounded the pipeline with a *speculative window*: the first N
pages that the human had not confirmed yet.  On a 418-page batch that ties the
queue to the reviewer's clicks.  Measured on session ``6ba09747``: molecule
detection finished 15 pages at 13:25, the reviewer confirmed page 1 at 13:32, and
no other page was ever detected -- 403 pages sat in ``pending`` forever while the
GPU was idle.

Channels replace the window with per-channel throughput budgets:

===========  =========================  ========  =====
channel      stages                     in flight  batch
===========  =========================  ========  =====
detect       separator, mol                  10      10
recognize    doc, doc_layout, doc_ocr        2       1
assemble     compound                        8       1
===========  =========================  ========  =====

A page waiting for review occupies no channel budget, so the pages after it keep
moving.  Ordering stays page order, so output remains human-predictable.

:func:`plan_session` is pure (it reads state through the small engine/storage
surface and returns :class:`PlanItem` values); :func:`run_cycle` is the only
executor.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from tools.pipeline_annotator.backend.batch_policy import DEFAULT_DETECTION_BATCH_PAGES
from tools.pipeline_annotator.backend.schemas import StageName, TaskStatus
from tools.pipeline_annotator.backend.stage_graph import next_stages
from tools.pipeline_annotator.backend.task_archive import archive_empty_task, archive_ready_empty_tasks

log = logging.getLogger(__name__)

SEP = StageName.SEPARATOR.value
MOL = StageName.MOL.value
DOC = StageName.DOC.value
LAYOUT = StageName.DOC_LAYOUT.value
OCR = StageName.DOC_OCR.value
CMPD = StageName.COMPOUND.value


@dataclass(frozen=True)
class Channel:
    """A throughput lane: the stages it owns and how many pages may run at once."""

    name: str
    stages: Tuple[str, ...]
    in_flight: int
    batch: int = 1


CHANNELS: Tuple[Channel, ...] = (
    Channel(
        "detect",
        (SEP, MOL),
        in_flight=DEFAULT_DETECTION_BATCH_PAGES,
        batch=DEFAULT_DETECTION_BATCH_PAGES,
    ),
    Channel("recognize", (DOC, LAYOUT, OCR), in_flight=2),
    Channel("assemble", (CMPD,), in_flight=8),
)

_CHANNEL_BY_STAGE: Dict[str, Channel] = {
    stage: channel for channel in CHANNELS for stage in channel.stages
}

SCHED_CHANNELS_ENV = "MARKUSHRECO_SCHED_CHANNELS"
_OFF_VALUES = {"0", "false", "no", "off", "window"}


def channels_enabled() -> bool:
    """Whether the channel scheduler drives the session (default: yes).

    ``MARKUSHRECO_SCHED_CHANNELS=0`` falls back to the historical speculative
    window, which stays available as an escape hatch and as a test double.
    """
    raw = os.getenv(SCHED_CHANNELS_ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() not in _OFF_VALUES


def channel_for(stage: str) -> Optional[Channel]:
    """Return the channel that owns ``stage`` (``None`` for unknown stages)."""
    return _CHANNEL_BY_STAGE.get(stage)


@dataclass(frozen=True)
class PlanItem:
    """One unit of work: run ``stage`` for ``task_id`` because ``reason``."""

    task_id: str
    stage: str
    reason: str
    channel: str


# ---------------------------------------------------------------------------
# Small attribute/dict adapters: storage hands back Task objects, tests use dicts
# ---------------------------------------------------------------------------
def _field(task: Any, name: str, default: Any = None) -> Any:
    if isinstance(task, dict):
        return task.get(name, default)
    return getattr(task, name, default)


def _task_id(task: Any) -> str:
    return str(_field(task, "id") or "")


def _page_key(task: Any) -> Tuple[int, str]:
    try:
        page = int(_field(task, "page_index") or 0)
    except (TypeError, ValueError):
        page = 0
    return page, _task_id(task)


def _is_archived(task: Any) -> bool:
    return bool(_field(task, "is_archived", False))


def _is_paused(task: Any) -> bool:
    status = _field(task, "status")
    value = getattr(status, "value", status)
    return value == TaskStatus.PAUSED.value


def _active_stages(engine: Any, session_id: str) -> List[str]:
    session = engine.storage.get_session(session_id)
    stages = _field(session, "active_stages") or []
    return list(stages) if stages else [SEP, MOL, DOC, CMPD]


def _channel_load(engine: Any, tasks: Sequence[Any], channel: Channel) -> int:
    """Pages currently occupying ``channel`` (queued or running).

    Only the in-memory priority queue is consulted: it tracks an item from
    enqueue to completion, so a finished stage never inflates the count, and the
    check stays cheap on a 418-page session.
    """
    load = 0
    for task in tasks:
        task_id = _task_id(task)
        if not task_id:
            continue
        if any(engine.priority_queue.is_active(task_id, stage) for stage in channel.stages):
            load += 1
    return load


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------
def plan_session(
    engine: Any,
    session_id: str,
    tasks: Optional[Iterable[Any]] = None,
    channels: Sequence[Channel] = CHANNELS,
) -> List[PlanItem]:
    """Decide which (page, stage) pairs should start next. Pure; schedules nothing."""
    page_list = sorted(
        list(tasks if tasks is not None else (engine.storage.list_tasks(session_id) or [])),
        key=_page_key,
    )
    active_stages = _active_stages(engine, session_id)
    used = {channel.name: _channel_load(engine, page_list, channel) for channel in channels}

    plan: List[PlanItem] = []
    for task in page_list:
        task_id = _task_id(task)
        if not task_id or _is_archived(task) or _is_paused(task):
            continue
        for step in next_stages(engine, task_id, active_stages):
            channel = channel_for(step.stage)
            if channel is None:
                continue
            if engine.priority_queue.is_active(task_id, step.stage):
                continue  # already queued/running: re-queueing would bump its version
            if used[channel.name] >= channel.in_flight:
                continue
            used[channel.name] += 1
            plan.append(PlanItem(task_id, step.stage, step.reason, channel.name))
    return plan


def run_cycle(
    engine: Any,
    session_id: str,
    tasks: Optional[Iterable[Any]] = None,
    priority: Any = None,
    before_compound: Optional[Callable[[str], None]] = None,
) -> List[str]:
    """Plan one cycle and schedule it. Returns ``"<task_id>:<stage>"`` entries."""
    # Settle empty-separator pages outside pure plan_session() so unarchived
    # empty pages never leave downstream stages dangling as pending/invalidated.
    archived_any = archive_ready_empty_tasks(
        engine, session_id, tasks, active_stages=_active_stages(engine, session_id)
    )
    plan_tasks = None if archived_any else tasks
    scheduled: List[str] = []
    for item in plan_session(engine, session_id, plan_tasks):
        try:
            if item.stage == CMPD and before_compound is not None:
                before_compound(item.task_id)
                still_ready = any(
                    step.stage == CMPD
                    for step in next_stages(
                        engine, item.task_id, _active_stages(engine, session_id)
                    )
                )
                if not still_ready:
                    continue
            kwargs: Dict[str, Any] = {"force": False}
            if priority is not None:
                kwargs["priority"] = priority
            engine.schedule_stage(item.task_id, item.stage, **kwargs)
            scheduled.append(f"{item.task_id}:{item.stage}")
        except Exception as exc:  # scheduling must never kill the caller
            log.warning("[Scheduler] %s for %s failed: %s", item.stage, item.task_id, exc)
    return scheduled
