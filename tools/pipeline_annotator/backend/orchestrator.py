"""
Unified Task Orchestrator (TaskOrchestrator)
Coordinates Prerequisite Gate, Layer 1 separator sweep, Layer 2 mode-aware progression
(Manual confirmation vs. 3-page Speculative Window), Diamond DAG (mol || doc), and <5ms relation join.
"""

import logging
from typing import Any, List, Optional

from tools.pipeline_annotator.backend.scheduler import PRIORITY_NORMAL
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus

log = logging.getLogger(__name__)

SPECULATIVE_WINDOW_SIZE = 3
_READY_STATUSES = (StageStatus.AWAITING_REVIEW.value, StageStatus.CONFIRMED.value, StageStatus.SKIPPED.value)
_CONFIRMED_STATUSES = (StageStatus.CONFIRMED.value, StageStatus.SKIPPED.value)


class TaskOrchestrator:
    """统一任务调度中心：管理前置条件门控、阶段 2/3 菱形并行、快速关系合流与 3 页受控预取窗口"""

    @staticmethod
    def resolve_executable_stage(
        engine: Any, task_id: str, requested_stage: str, active_stages: List[str]
    ) -> Optional[str]:
        """前置条件门控：若请求下游阶段但 separator 未完成则重定向至 separator；若无分子框则自动归档并拦截。"""
        if requested_stage != StageName.SEPARATOR.value and StageName.SEPARATOR.value in active_stages:
            sep_rec = engine.storage.get_stage_record(task_id, StageName.SEPARATOR.value)
            sep_status = sep_rec.get("status") if sep_rec else StageStatus.PENDING.value
            sep_data = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
            if sep_data is None and sep_status not in _READY_STATUSES:
                log.info(f"Orchestrator: Redirecting {task_id}:{requested_stage} -> separator")
                return StageName.SEPARATOR.value
            boxes = sep_data.get("boxes", []) if sep_data else []
            if not boxes and sep_status != StageStatus.SKIPPED.value:
                if getattr(engine, "auto_archive_empty", True):
                    engine.storage.set_task_archived(task_id, True)
                return None

        if requested_stage == StageName.DOC_OCR.value and StageName.DOC_LAYOUT.value in active_stages:
            lay_rec = engine.storage.get_stage_record(task_id, StageName.DOC_LAYOUT.value)
            lay_status = lay_rec.get("status") if lay_rec else StageStatus.PENDING.value
            if lay_status not in _READY_STATUSES:
                return StageName.DOC_LAYOUT.value
        return requested_stage

    @staticmethod
    def sync_mol_doc_relations(engine: Any, task_id: str, active_stages: List[str]) -> bool:
        """菱形 DAG 内存级合流 (< 5ms)：当 mol 与 doc 均已有结果时，同步分子选区、表格排他与骨架/标号绑定。"""
        from tools.pipeline_annotator.backend.adapters_impl.doc_table import apply_table_molecule_exclusion
        from tools.pipeline_annotator.backend.adapters_impl.doc_utils import bind_relations, extract_mol_regions

        mol_data = engine.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
        if not mol_data or not isinstance(mol_data.get("molecules"), list):
            return False
        mols = mol_data.get("molecules", [])
        updated = False
        for doc_stage_key in (StageName.DOC.value, StageName.DOC_OCR.value):
            if doc_stage_key not in active_stages:
                continue
            doc_data = engine.storage.load_stage_data(task_id, doc_stage_key, prefer_confirmed=True)
            if not doc_data or not isinstance(doc_data.get("regions"), list):
                continue
            w, h = doc_data.get("image_size", [1000, 1000])
            clean_regions = [r for r in doc_data["regions"] if r.get("category") not in ("molecule", "mol")]
            next_id = max((int(r.get("id", 0)) for r in clean_regions if isinstance(r.get("id"), (int, float))), default=-1) + 1
            mol_regions, _ = extract_mol_regions(mols, w, h, next_id)
            clean_regions.extend(mol_regions)
            for r in clean_regions:
                if r.get("category") == "table":
                    apply_table_molecule_exclusion(r, mols)
            if mols:
                bind_relations(clean_regions, mols, w, h)
            doc_data["regions"] = clean_regions
            doc_rec = engine.storage.get_stage_record(task_id, doc_stage_key)
            is_conf = bool(doc_rec and doc_rec.get("status") == StageStatus.CONFIRMED.value)
            engine.storage.save_stage_data(task_id, doc_stage_key, doc_data, is_confirmed=is_conf)
            updated = True

        if StageName.COMPOUND.value in active_stages:
            if TaskOrchestrator.is_compound_ready(engine, task_id, active_stages, require_confirmed=False):
                cmpd_rec = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
                should_set_status = bool(
                    getattr(engine, "_worker_running", True)
                    or (cmpd_rec and cmpd_rec.get("status") in _READY_STATUSES)
                )
                TaskOrchestrator.update_compound_silently(
                    engine, task_id, active_stages, update_status=should_set_status
                )
        return updated

    @staticmethod
    def update_compound_silently(
        engine: Any, task_id: str, active_stages: List[str], update_status: bool = True
    ) -> bool:
        """在后台静默重组 Stage 4 (compound) 数据，不入 GPU 队列，也不触发前端推理完成通知。"""
        if StageName.COMPOUND.value not in active_stages:
            return False
        mol_data = engine.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
        if not mol_data or not isinstance(mol_data.get("molecules"), list):
            return False
        doc_data = (
            engine.storage.load_stage_data(task_id, StageName.DOC_OCR.value, prefer_confirmed=True)
            or engine.storage.load_stage_data(task_id, StageName.DOC.value, prefer_confirmed=True)
            or {}
        )
        try:
            task = engine.storage.get_task(task_id)
            session = engine.storage.get_session(task["session_id"]) if task else None
            new_cmpd = engine.compound_adapter.run(mol_data, doc_data, mode=getattr(session, "mode", None) if session else None)
            cmpd_rec = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
            is_conf = bool(cmpd_rec and cmpd_rec.get("status") == StageStatus.CONFIRMED.value)
            engine.storage.save_stage_data(task_id, StageName.COMPOUND.value, new_cmpd, is_confirmed=is_conf)
            if update_status:
                engine.storage.update_stage_status(
                    task_id, StageName.COMPOUND.value, StageStatus.CONFIRMED if is_conf else StageStatus.AWAITING_REVIEW
                )
            return True
        except Exception as e_cmp:
            log.warning(f"Orchestrator: Fast compound re-assembly warning: {e_cmp}")
            return False

    @staticmethod
    def is_compound_ready(
        engine: Any, task_id: str, active_stages: List[str], require_confirmed: bool = False
    ) -> bool:
        """检查 Stage 4 (compound) 的所有上游分支 (mol 与 doc/doc_ocr) 是否均已就绪。"""
        valid_set = _CONFIRMED_STATUSES if require_confirmed else _READY_STATUSES
        upstreams = [
            s for s in (StageName.MOL.value, StageName.DOC.value, StageName.DOC_LAYOUT.value, StageName.DOC_OCR.value)
            if s in active_stages
        ]
        for stg in upstreams:
            rec = engine.storage.get_stage_record(task_id, stg)
            if (rec.get("status") if rec else StageStatus.PENDING.value) not in valid_set:
                return False
        return True

    @staticmethod
    def unlock_after_separator(
        engine: Any, task_id: str, active_stages: List[str],
        priority: int = PRIORITY_NORMAL, force: bool = False,
    ):
        """Stage 1 (separator) 完成后的菱形并行扇出：同时解锁并调度 Stage 2 (mol) 与 Stage 3 (doc_layout / doc)。"""
        scheduled_any = False
        if StageName.MOL.value in active_stages:
            rec = engine.storage.get_stage_record(task_id, StageName.MOL.value)
            if not rec or rec.get("status") not in _READY_STATUSES:
                engine.schedule_stage(task_id, StageName.MOL.value, priority=priority, force=force)
                scheduled_any = True

        doc_target = (
            StageName.DOC_LAYOUT.value if StageName.DOC_LAYOUT.value in active_stages
            else (StageName.DOC.value if StageName.DOC.value in active_stages else None)
        )
        if doc_target:
            rec = engine.storage.get_stage_record(task_id, doc_target)
            if not rec or rec.get("status") not in _READY_STATUSES:
                engine.schedule_stage(task_id, doc_target, priority=priority, force=force)
                scheduled_any = True

        if not scheduled_any and StageName.COMPOUND.value in active_stages:
            if TaskOrchestrator.is_compound_ready(engine, task_id, active_stages, require_confirmed=False):
                rec = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
                if not rec or rec.get("status") not in _READY_STATUSES:
                    engine.schedule_stage(task_id, StageName.COMPOUND.value, priority=priority, force=force)

    @staticmethod
    def is_separator_sweep_complete(
        engine: Any, session_id: str, tasks: Optional[List[Any]] = None
    ) -> bool:
        """检查当前会话中所有未归档、未暂停的页面是否均已完成 Stage 1 (separator) 扫描。"""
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
            sep_st = t.stage_statuses.get(StageName.SEPARATOR.value)
            sep_val = sep_st.value if hasattr(sep_st, "value") else sep_st
            if sep_val in (StageStatus.PENDING.value, StageStatus.RUNNING.value, StageStatus.INVALIDATED.value, None):
                return False
        return True

    @staticmethod
    def get_speculative_window_task_ids(
        engine: Any, session_id: str, window_size: Optional[int] = None, tasks: Optional[List[Any]] = None
    ) -> List[str]:
        """计算当前会话的受控预取窗口：取未全部确认且未归档的前 window_size 页有效分子页 (<=0 表示无上限)。"""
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
            if all(t.stage_statuses.get(s) in (StageStatus.CONFIRMED, StageStatus.SKIPPED) for s in active_stages):
                continue
            if StageName.SEPARATOR.value in active_stages:
                if t.stage_statuses.get(StageName.SEPARATOR.value) not in (
                    StageStatus.AWAITING_REVIEW, StageStatus.CONFIRMED, StageStatus.SKIPPED
                ):
                    continue
            unconfirmed_active.append(t.id)

        focus_tid = getattr(engine, "_focus_tasks", {}).get(session_id)
        if focus_tid and focus_tid in unconfirmed_active:
            idx = unconfirmed_active.index(focus_tid)
            unconfirmed_active = unconfirmed_active[idx:] + unconfirmed_active[:idx]
        if window_size is not None and window_size <= 0:
            return unconfirmed_active
        return unconfirmed_active[:window_size]

    @staticmethod
    def refill_speculative_window(
        engine: Any, session_id: str, window_size: Optional[int] = None
    ):
        """补充会话的受控预取窗口：Layer 1 必须先完成全量 separator 扫描与无分子页归档，之后才启动 Layer 2 (mol||doc)。"""
        if window_size is None:
            window_size = getattr(engine, "max_prefetch_pages", SPECULATIVE_WINDOW_SIZE)
        session = engine.storage.get_session(session_id)
        if not session or not getattr(session, "auto_advance", True) or session.status == "paused":
            return
        if (hasattr(engine, "can_schedule_session") and not engine.can_schedule_session(session_id)) or not (session.active_stages or []):
            return
        active_stages = session.active_stages or []
        tasks = engine.storage.list_tasks(session_id)
        if StageName.SEPARATOR.value in active_stages:
            for t in tasks:
                if not t.is_archived and t.status != TaskStatus.PAUSED and t.stage_statuses.get(StageName.SEPARATOR.value) in (StageStatus.PENDING, StageStatus.INVALIDATED):
                    if not engine.priority_queue.is_active(t.id, StageName.SEPARATOR.value):
                        engine.schedule_stage(t.id, StageName.SEPARATOR.value)
            if not TaskOrchestrator.is_separator_sweep_complete(engine, session_id, tasks=tasks):
                return
        window_ids = set(TaskOrchestrator.get_speculative_window_task_ids(engine, session_id, window_size=window_size, tasks=tasks))
        if window_size is not None and window_size > 0 and hasattr(engine.priority_queue, "prune_to_window"):
            for tid in {tid for tid, _ in engine.priority_queue.prune_to_window(session_id, window_ids, keep_stage=StageName.SEPARATOR.value)}:
                q_st = engine.priority_queue.get_queue_status(tid)
                if not q_st.get("is_running") and not q_st.get("is_queued"):
                    engine.storage.update_task_status(tid, TaskStatus.AWAITING_REVIEW, current_stage=StageName.SEPARATOR.value)
                    engine.broadcast_event("task_status", {"task_id": tid, "status": TaskStatus.AWAITING_REVIEW.value})
        for t in tasks:
            if t.id in window_ids:
                TaskOrchestrator._schedule_ready_branches_for_task(engine, t.id, active_stages, sweep_checked=True)

    @staticmethod
    def _schedule_ready_branches_for_task(engine: Any, task_id: str, active_stages: List[str], sweep_checked: bool = False):
        if StageName.SEPARATOR.value in active_stages:
            if not sweep_checked:
                task = engine.storage.get_task(task_id)
                session_id = task.get("session_id", "") if isinstance(task, dict) else getattr(task, "session_id", "")
                if session_id and not TaskOrchestrator.is_separator_sweep_complete(engine, session_id):
                    return
            sep_data = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
            if not sep_data or not sep_data.get("boxes"):
                return

        def _try_sched(stg: str):
            rec = engine.storage.get_stage_record(task_id, stg)
            st = rec.get("status") if rec else StageStatus.PENDING.value
            if st in (StageStatus.PENDING.value, StageStatus.INVALIDATED.value) and not engine.priority_queue.is_active(task_id, stg):
                engine.schedule_stage(task_id, stg)

        if StageName.MOL.value in active_stages:
            _try_sched(StageName.MOL.value)
        if StageName.DOC_LAYOUT.value in active_stages:
            lay_rec = engine.storage.get_stage_record(task_id, StageName.DOC_LAYOUT.value)
            lay_st = lay_rec.get("status") if lay_rec else StageStatus.PENDING.value
            if lay_st in (StageStatus.PENDING.value, StageStatus.INVALIDATED.value):
                _try_sched(StageName.DOC_LAYOUT.value)
            elif lay_st in _READY_STATUSES and StageName.DOC_OCR.value in active_stages:
                _try_sched(StageName.DOC_OCR.value)
        elif StageName.DOC.value in active_stages:
            _try_sched(StageName.DOC.value)

        if StageName.COMPOUND.value in active_stages and TaskOrchestrator.is_compound_ready(engine, task_id, active_stages, require_confirmed=False):
            cmpd_rec = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
            cmpd_st = cmpd_rec.get("status") if cmpd_rec else StageStatus.PENDING.value
            if cmpd_st in (StageStatus.PENDING.value, StageStatus.INVALIDATED.value) and not engine.priority_queue.is_active(task_id, StageName.COMPOUND.value):
                TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
                cmpd_after = engine.storage.get_stage_record(task_id, StageName.COMPOUND.value)
                if (cmpd_after.get("status") if cmpd_after else StageStatus.PENDING.value) in (StageStatus.PENDING.value, StageStatus.INVALIDATED.value):
                    engine.schedule_stage(task_id, StageName.COMPOUND.value)
