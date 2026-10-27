import logging
from typing import Any, Dict, List

from tools.pipeline_annotator.backend.orchestrator import (
    SPECULATIVE_WINDOW_SIZE,
    TaskOrchestrator,
    _READY_STATUSES,
)
from tools.pipeline_annotator.backend.scheduler import PRIORITY_FOCUS
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus

log = logging.getLogger(__name__)

DAG_DOWNSTREAM_ALL: Dict[str, List[str]] = {
    StageName.SEPARATOR.value: [
        StageName.MOL.value,
        StageName.DOC.value,
        StageName.DOC_LAYOUT.value,
        StageName.DOC_OCR.value,
        StageName.COMPOUND.value,
    ],
    StageName.MOL.value: [
        StageName.DOC.value,
        StageName.DOC_LAYOUT.value,
        StageName.DOC_OCR.value,
        StageName.COMPOUND.value,
    ],
    StageName.DOC.value: [StageName.COMPOUND.value],
    StageName.DOC_LAYOUT.value: [StageName.DOC_OCR.value, StageName.COMPOUND.value],
    StageName.DOC_OCR.value: [StageName.COMPOUND.value],
    StageName.COMPOUND.value: [],
}

DAG_DIRECT_DOWNSTREAM: Dict[str, List[str]] = {
    StageName.SEPARATOR.value: [
        StageName.MOL.value,
        StageName.DOC.value,
        StageName.DOC_LAYOUT.value,
    ],
    StageName.MOL.value: [
        StageName.DOC.value,
        StageName.DOC_LAYOUT.value,
        StageName.COMPOUND.value,
    ],
    StageName.DOC.value: [StageName.COMPOUND.value],
    StageName.DOC_LAYOUT.value: [StageName.DOC_OCR.value],
    StageName.DOC_OCR.value: [StageName.COMPOUND.value],
    StageName.COMPOUND.value: [],
}


class DAGResolver:
    """Diamond DAG dependency resolution (separator -> [mol || doc] -> compound), relation merging, and sliding window progression"""

    @staticmethod
    def unlock_downstream_stages(engine: Any, task_id: str, completed_stage: str, active_stages: List[str]):
        task = engine.storage.get_task(task_id)
        if not task or task.get("is_archived"):
            return
        session_id = task.get("session_id", "")
        session = engine.storage.get_session(session_id)
        auto_advance = bool(session and getattr(session, "auto_advance", True))

        if completed_stage == StageName.SEPARATOR.value:
            sep_data = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
            boxes = sep_data.get("boxes", []) if sep_data else []
            if not boxes:
                engine.storage.set_task_archived(task_id, True)
                for s in (StageName.MOL.value, StageName.COMPOUND.value, StageName.DOC.value, StageName.DOC_LAYOUT.value, StageName.DOC_OCR.value):
                    if s in active_stages:
                        engine.storage.update_stage_status(task_id, s, StageStatus.SKIPPED)
                DAGResolver.check_task_completed(engine, task_id, active_stages)
                return
            TaskOrchestrator.unlock_after_separator(
                engine, task_id, active_stages, priority=PRIORITY_FOCUS, force=True
            )

        elif completed_stage == StageName.DOC_LAYOUT.value:
            if StageName.DOC_OCR.value in active_stages:
                engine.schedule_stage(task_id, StageName.DOC_OCR.value, priority=PRIORITY_FOCUS, force=True)
            elif StageName.COMPOUND.value in active_stages:
                if TaskOrchestrator.is_compound_ready(engine, task_id, active_stages, require_confirmed=not auto_advance):
                    engine.schedule_stage(task_id, StageName.COMPOUND.value, priority=PRIORITY_FOCUS, force=True)

        elif completed_stage in (StageName.MOL.value, StageName.DOC.value, StageName.DOC_OCR.value):
            if completed_stage == StageName.MOL.value:
                doc_target = (
                    StageName.DOC_LAYOUT.value if StageName.DOC_LAYOUT.value in active_stages
                    else (StageName.DOC.value if StageName.DOC.value in active_stages else None)
                )
                if doc_target:
                    rec_doc = engine.storage.get_stage_record(task_id, doc_target)
                    if not rec_doc or rec_doc.get("status") not in _READY_STATUSES:
                        engine.schedule_stage(task_id, doc_target, priority=PRIORITY_FOCUS, force=True)
                TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
            if StageName.COMPOUND.value in active_stages:
                if TaskOrchestrator.is_compound_ready(engine, task_id, active_stages, require_confirmed=not auto_advance):
                    cmpd_rec = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
                    if not cmpd_rec or cmpd_rec.get("status") not in (
                        StageStatus.CONFIRMED.value, StageStatus.AWAITING_REVIEW.value
                    ):
                        engine.schedule_stage(task_id, StageName.COMPOUND.value, priority=PRIORITY_FOCUS, force=True)

        DAGResolver.check_task_completed(engine, task_id, active_stages)
        if auto_advance and session_id:
            TaskOrchestrator.refill_speculative_window(engine, session_id)

    @staticmethod
    def check_task_completed(engine: Any, task_id: str, active_stages: List[str]):
        task = engine.storage.get_task(task_id)
        if not task:
            return
        session_id = task["session_id"]
        tasks = engine.storage.list_tasks(session_id)
        t = next((item for item in tasks if item.id == task_id), None)
        if not t:
            return

        all_ok = all(
            t.stage_statuses.get(s) in (StageStatus.CONFIRMED, StageStatus.SKIPPED)
            for s in active_stages
        )
        if all_ok:
            engine.storage.update_task_status(task_id, TaskStatus.COMPLETED)
            engine.broadcast_event("task_status", {"task_id": task_id, "status": TaskStatus.COMPLETED.value})
            session = engine.storage.get_session(session_id)
            if session and session.auto_advance and session.status == "active":
                TaskOrchestrator.refill_speculative_window(engine, session_id)

    @staticmethod
    def schedule_downstream_in_background_mode(engine: Any, task_id: str, completed_stage: str):
        task = engine.storage.get_task(task_id)
        if not task or task.get("is_archived"):
            return
        session_id = task.get("session_id", "")
        session = engine.storage.get_session(session_id)
        active_stages = session.active_stages if session else []

        # Always join mol & doc relations as soon as the second of the two branches finishes
        if completed_stage in (StageName.MOL.value, StageName.DOC.value, StageName.DOC_OCR.value):
            TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)

        if completed_stage == StageName.SEPARATOR.value:
            sep_data = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
            boxes = sep_data.get("boxes", []) if sep_data else []
            if not boxes:
                if getattr(engine, "auto_archive_empty", True):
                    engine.storage.set_task_archived(task_id, True)
                    for s in (StageName.MOL.value, StageName.COMPOUND.value, StageName.DOC.value, StageName.DOC_LAYOUT.value, StageName.DOC_OCR.value):
                        if s in active_stages:
                            engine.storage.update_stage_status(task_id, s, StageStatus.SKIPPED)
                    DAGResolver.check_background_task_completed(engine, task_id, active_stages)
                    engine.broadcast_event(
                        "task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": True}
                    )
                if session and getattr(session, "auto_advance", True) and session.status != "paused":
                    TaskOrchestrator.refill_speculative_window(engine, session_id)
                return

        if not session or not getattr(session, "auto_advance", True) or session.status == "paused":
            return
        if hasattr(engine, "can_schedule_session") and not engine.can_schedule_session(session_id):
            return

        window_ids = TaskOrchestrator.get_speculative_window_task_ids(engine, session_id)
        if task_id in window_ids:
            TaskOrchestrator._schedule_ready_branches_for_task(engine, task_id, active_stages)

        DAGResolver.check_background_task_completed(engine, task_id, active_stages)
        TaskOrchestrator.refill_speculative_window(engine, session_id)

    @staticmethod
    def check_background_task_completed(engine: Any, task_id: str, active_stages: List[str]):
        task = engine.storage.get_task(task_id)
        if not task:
            return
        session_id = task["session_id"]
        tasks = engine.storage.list_tasks(session_id)
        t = next((item for item in tasks if item.id == task_id), None)
        if not t:
            return

        all_ready = all(
            t.stage_statuses.get(s) in (StageStatus.AWAITING_REVIEW, StageStatus.CONFIRMED, StageStatus.SKIPPED)
            for s in active_stages
        )
        if all_ready:
            engine.storage.update_task_status(task_id, TaskStatus.AWAITING_REVIEW)
            engine.broadcast_event("task_status", {"task_id": task_id, "status": TaskStatus.AWAITING_REVIEW.value})

    @staticmethod
    def auto_advance_next_task(engine: Any, session_id: str, active_stages: List[str]):
        TaskOrchestrator.refill_speculative_window(engine, session_id)

    @staticmethod
    def feed_next_downstream_tasks(engine: Any, session_id: str, window_size: int = None):
        TaskOrchestrator.refill_speculative_window(engine, session_id, window_size=window_size)
