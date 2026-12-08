# -*- coding: utf-8 -*-
"""Idempotent settlement for empty-separator tasks (archive + mark downstream SKIPPED)."""
from __future__ import annotations

from typing import Any, Callable, Iterable, List, Optional

from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.stage_graph import (
    READY_STATUSES,
    separator_has_boxes,
    stage_status,
)

SEP = StageName.SEPARATOR.value
_DOWNSTREAM_AFTER_SEP = (
    StageName.MOL.value,
    StageName.DOC_LAYOUT.value,
    StageName.DOC.value,
    StageName.DOC_OCR.value,
    StageName.COMPOUND.value,
)


def archive_empty_task(
    engine: Any,
    task_id: str,
    active_stages: Optional[List[str]] = None,
    resolve_stages: Optional[Callable[[Any, str], List[str]]] = None,
) -> bool:
    """Idempotently archive an empty-separator task and mark downstream stages SKIPPED."""
    storage = getattr(engine, "storage", None)
    if storage is None or not hasattr(storage, "get_task"):
        return False
    task = storage.get_task(task_id)
    if not task:
        return False
    session_id = task.get("session_id", "")
    if active_stages is None:
        if resolve_stages is not None:
            active_stages = resolve_stages(engine, session_id)
        else:
            session = storage.get_session(session_id) if hasattr(storage, "get_session") else None
            active_stages = list(getattr(session, "active_stages", None) or [SEP, *_DOWNSTREAM_AFTER_SEP])

    changed = False
    if (
        getattr(engine, "auto_archive_empty", True)
        and not bool(task.get("is_archived"))
        and hasattr(storage, "set_task_archived")
    ):
        storage.set_task_archived(task_id, True)
        changed = True
        if hasattr(engine, "broadcast_event"):
            engine.broadcast_event(
                "task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": True}
            )

    if hasattr(storage, "update_stage_status") and hasattr(storage, "get_stage_record"):
        for stage in _DOWNSTREAM_AFTER_SEP:
            if stage not in active_stages:
                continue
            rec = storage.get_stage_record(task_id, stage) or {}
            if rec.get("status") != StageStatus.SKIPPED.value:
                storage.update_stage_status(task_id, stage, StageStatus.SKIPPED)
                changed = True
                if hasattr(engine, "broadcast_event"):
                    engine.broadcast_event(
                        "stage_status",
                        {"task_id": task_id, "session_id": session_id, "stage": stage, "status": StageStatus.SKIPPED.value},
                    )

    if changed and hasattr(storage, "update_task_status"):
        sep_rec = storage.get_stage_record(task_id, SEP) or {} if hasattr(storage, "get_stage_record") else {}
        target_status = (
            TaskStatus.COMPLETED
            if sep_rec.get("status") in (StageStatus.CONFIRMED.value, StageStatus.SKIPPED.value)
            else TaskStatus.AWAITING_REVIEW
        )
        storage.update_task_status(task_id, target_status, current_stage=SEP)
        if hasattr(engine, "broadcast_event"):
            engine.broadcast_event("task_status", {"task_id": task_id, "status": target_status.value})
    return changed


def archive_ready_empty_tasks(
    engine: Any,
    session_id: str,
    tasks: Optional[Iterable[Any]] = None,
    active_stages: Optional[List[str]] = None,
) -> bool:
    """Settle unarchived empty-separator pages before scheduling so no downstream stays dangling."""
    storage = getattr(engine, "storage", None)
    if storage is None or not hasattr(storage, "set_task_archived"):
        return False
    stages = list(active_stages or [])
    if not stages:
        session = storage.get_session(session_id) if hasattr(storage, "get_session") else None
        stages = list(getattr(session, "active_stages", None) or [SEP, *_DOWNSTREAM_AFTER_SEP])
    if SEP not in stages:
        return False

    page_list = list(tasks if tasks is not None else (storage.list_tasks(session_id) or []))
    archived_any = False
    for task in page_list:
        is_arch = task.get("is_archived", False) if isinstance(task, dict) else getattr(task, "is_archived", False)
        status = task.get("status") if isinstance(task, dict) else getattr(task, "status", None)
        status_val = getattr(status, "value", status)
        tid = str((task.get("id") if isinstance(task, dict) else getattr(task, "id", "")) or "")
        if not tid or is_arch or status_val == TaskStatus.PAUSED.value:
            continue
        sep_stat = stage_status(engine, tid, SEP)
        if sep_stat in READY_STATUSES and sep_stat != StageStatus.SKIPPED.value:
            if not separator_has_boxes(engine, tid):
                if archive_empty_task(engine, tid, stages):
                    archived_any = True
    return archived_any
