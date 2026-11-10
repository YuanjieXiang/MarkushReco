# -*- coding: utf-8 -*-
"""Session-level pacing: how fast to walk pages through the pipeline.

This module owns the *policy* questions about a whole session ("how many pages may
be in flight?", "which page gets the next slot?", "is the cheap first pass done?")
while `stage_graph` owns the *per-task* question ("what may run next on this page?").
`orchestrator` keeps the API surface and delegates here, so the two concerns no
longer live in the same class.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, List, Optional

from tools.pipeline_annotator.backend.batch_policy import detection_batch_pages
from tools.pipeline_annotator.backend.scheduler_core import (
    channels_enabled as scheduler_channels_enabled,
)
from tools.pipeline_annotator.backend import scheduler_core
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.stage_graph import (
    CONFIRMED_STATUSES,
    READY_STATUSES,
    advance_detection,
    advance_task,
)

log = logging.getLogger(__name__)

#: Default number of pages the review-dependent stages may run ahead of the human.
SPECULATIVE_WINDOW_SIZE = 3

#: Separator is the cheap first pass; keep this many pages queued/running.
MAX_SEPARATOR_IN_FLIGHT = 10

SyncRelations = Optional[Callable[[str, List[str]], Any]]


def _status_value(status: Any) -> Any:
    return status.value if hasattr(status, "value") else status


def is_separator_sweep_complete(engine: Any, session_id: str, tasks: Optional[List[Any]] = None) -> bool:
    """True when every non-archived, non-paused page has finished the separator pass."""
    if not session_id:
        return True
    session = engine.storage.get_session(session_id)
    if not session:
        return True
    active_stages = session.active_stages or []
    if StageName.SEPARATOR.value not in active_stages:
        return True
    if tasks is None:
        tasks = engine.storage.list_tasks(session_id)
    paused_set = getattr(engine, "_paused_tasks", set())
    for t in tasks:
        if getattr(t, "is_archived", False) or getattr(t, "status", None) == TaskStatus.PAUSED or t.id in paused_set:
            continue
        sep_val = _status_value(t.stage_statuses.get(StageName.SEPARATOR.value))
        if sep_val in (StageStatus.PENDING.value, StageStatus.RUNNING.value, StageStatus.INVALIDATED.value, None):
            return False
    return True


def get_speculative_window_task_ids(
    engine: Any, session_id: str, window_size: Optional[int] = None, tasks: Optional[List[Any]] = None
) -> List[str]:
    """Pages that the review-dependent stages may work on (<=0 means no limit)."""
    if window_size is None:
        window_size = getattr(engine, "max_prefetch_pages", SPECULATIVE_WINDOW_SIZE)
    session = engine.storage.get_session(session_id)
    if not session:
        return []
    active_stages = session.active_stages or []
    if tasks is None:
        tasks = engine.storage.list_tasks(session_id)
    unconfirmed_active: List[str] = []
    for t in tasks:
        if t.is_archived or t.status == TaskStatus.PAUSED:
            continue
        if getattr(t, "review_status", "pending_review") in ("approved", "rejected"):
            continue
        if all(_status_value(st) in CONFIRMED_STATUSES for st in (t.stage_statuses.get(s) for s in active_stages)):
            continue
        if StageName.SEPARATOR.value in active_stages:
            sep_val = _status_value(t.stage_statuses.get(StageName.SEPARATOR.value))
            if sep_val not in READY_STATUSES:
                continue
        unconfirmed_active.append(t.id)

    focus_tid = getattr(engine, "_focus_tasks", {}).get(session_id)
    if focus_tid and focus_tid in unconfirmed_active:
        idx = unconfirmed_active.index(focus_tid)
        unconfirmed_active = unconfirmed_active[idx:] + unconfirmed_active[:idx]
    if window_size is not None and window_size <= 0:
        return unconfirmed_active
    return unconfirmed_active[:window_size]


def sweep_separators(engine: Any, tasks: List[Any], active_stages: List[str]) -> int:
    """Keep the separator sweep saturated: it is the cheap first pass over every page."""
    if StageName.SEPARATOR.value not in active_stages:
        return 0
    active_sep_in_flight = sum(
        1
        for t in tasks
        if not t.is_archived
        and t.status != TaskStatus.PAUSED
        and engine.priority_queue.is_active(t.id, StageName.SEPARATOR.value)
    )
    scheduled = 0
    for t in tasks:
        if active_sep_in_flight >= MAX_SEPARATOR_IN_FLIGHT:
            break
        if t.is_archived or t.status == TaskStatus.PAUSED:
            continue
        sep_val = _status_value(t.stage_statuses.get(StageName.SEPARATOR.value))
        if sep_val in (StageStatus.PENDING.value, StageStatus.INVALIDATED.value, None):
            if not engine.priority_queue.is_active(t.id, StageName.SEPARATOR.value):
                engine.schedule_stage(t.id, StageName.SEPARATOR.value)
                active_sep_in_flight += 1
                scheduled += 1
    return scheduled


def refill_speculative_window(
    engine: Any,
    session_id: str,
    window_size: Optional[int] = None,
    sync_relations: SyncRelations = None,
):
    """Advance the session: detection runs ahead, recognition stays inside the window."""
    if window_size is None:
        window_size = getattr(engine, "max_prefetch_pages", SPECULATIVE_WINDOW_SIZE)
    session = engine.storage.get_session(session_id)
    if not session or not getattr(session, "auto_advance", True) or session.status == "paused":
        return
    if (hasattr(engine, "can_schedule_session") and not engine.can_schedule_session(session_id)) or not (session.active_stages or []):
        return
    active_stages = session.active_stages or []
    tasks = engine.storage.list_tasks(session_id)

    # 1. Keep the cheap first pass flowing for every remaining page.
    sweep_separators(engine, tasks, active_stages)

    if scheduler_channels_enabled():
        # Channel scheduling: each page walks its executable set instead of being
        # pinned behind the human's unconfirmed head pages.
        scheduler_core.run_cycle(
            engine,
            session_id,
            tasks=tasks,
            before_compound=lambda tid: sync_relations(tid, active_stages) if sync_relations else None,
        )
        return

    window_ids = set(get_speculative_window_task_ids(engine, session_id, window_size=window_size, tasks=tasks))
    if window_size is not None and window_size > 0 and hasattr(engine.priority_queue, "prune_to_window"):
        for tid in {tid for tid, _ in engine.priority_queue.prune_to_window(session_id, window_ids, keep_stage=StageName.SEPARATOR.value)}:
            q_st = engine.priority_queue.get_queue_status(tid)
            if not q_st.get("is_running") and not q_st.get("is_queued"):
                engine.storage.update_task_status(tid, TaskStatus.AWAITING_REVIEW, current_stage=StageName.SEPARATOR.value)
                engine.broadcast_event("task_status", {"task_id": tid, "status": TaskStatus.AWAITING_REVIEW.value})
    # 2. Detection frontier: split pages fill a whole detection batch first, while
    #    recognition still only advances the window. Without this the queue never
    #    held a full batch, so the pipeline alternated "detect one page -> recognize one page".
    detection_deep = detection_batch_pages(engine)
    if StageName.MOL.value in active_stages and detection_deep > window_size:
        frontier_ids = set(get_speculative_window_task_ids(engine, session_id, window_size=detection_deep, tasks=tasks))
        for t in tasks:
            if t.id in frontier_ids and t.id not in window_ids:
                advance_detection(engine, t.id, active_stages)

    for t in tasks:
        if t.id in window_ids:
            tid = t.id
            advance_task(
                engine, tid, active_stages,
                before_compound=((lambda: sync_relations(tid, active_stages)) if sync_relations else None),
            )
