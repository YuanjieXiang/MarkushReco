"""Unified Task Orchestrator (TaskOrchestrator): Prerequisite Gate, Speculative Window, Diamond DAG, Relation Join."""
import logging
from typing import Any, List, Optional
from tools.pipeline_annotator.backend import scheduler_core, session_pacing as pacing
from tools.pipeline_annotator.backend.scheduler import PRIORITY_NORMAL
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.stage_graph import (
    CONFIRMED_STATUSES as _CONFIRMED_STATUSES,
    READY_STATUSES as _READY_STATUSES,
    advance_task,
    upstreams_ready,
)

log = logging.getLogger(__name__)

# Re-exported for callers that still import the window size from here.
SPECULATIVE_WINDOW_SIZE = pacing.SPECULATIVE_WINDOW_SIZE


class TaskOrchestrator:
    """Unified orchestrator: manages precondition gating, stages 2/3 diamond parallelism, fast relation merge, and 3-page prefetch window"""

    @staticmethod
    def archive_empty_task(
        engine: Any, task_id: str, active_stages: Optional[List[str]] = None
    ) -> bool:
        """Archive an empty-separator task and mark its downstream stages SKIPPED."""
        return scheduler_core.archive_empty_task(engine, task_id, active_stages=active_stages)

    @staticmethod
    def resolve_executable_stage(engine: Any, task_id: str, requested_stage: str, active_stages: List[str]) -> Optional[str]:
        """Precondition gating: redirects to separator if incomplete; auto-archives if no molecule boxes detected."""
        if requested_stage != StageName.SEPARATOR.value and StageName.SEPARATOR.value in active_stages:
            sep_rec = engine.storage.get_stage_record(task_id, StageName.SEPARATOR.value)
            sep_status = sep_rec.get("status") if sep_rec else StageStatus.PENDING.value
            if sep_status not in _READY_STATUSES:
                log.info(f"Orchestrator: Redirecting {task_id}:{requested_stage} -> separator (sep_status={sep_status})")
                return StageName.SEPARATOR.value
            sep_data = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
            boxes = sep_data.get("boxes", []) if sep_data else []
            if not boxes and sep_status != StageStatus.SKIPPED.value:
                TaskOrchestrator.archive_empty_task(engine, task_id, active_stages)
                return None

        if requested_stage in (StageName.DOC.value, StageName.DOC_LAYOUT.value, StageName.DOC_OCR.value) and StageName.MOL.value in active_stages:
            mol_rec = engine.storage.get_stage_record(task_id, StageName.MOL.value)
            mol_status = mol_rec.get("status") if mol_rec else StageStatus.PENDING.value
            if mol_status not in _READY_STATUSES:
                log.info(f"Orchestrator: Gating {task_id}:{requested_stage} -> wait for mol first")
                return StageName.MOL.value

        if requested_stage == StageName.DOC_OCR.value and StageName.DOC_LAYOUT.value in active_stages:
            lay_rec = engine.storage.get_stage_record(task_id, StageName.DOC_LAYOUT.value)
            lay_status = lay_rec.get("status") if lay_rec else StageStatus.PENDING.value
            if lay_status not in _READY_STATUSES:
                return StageName.DOC_LAYOUT.value
        return requested_stage

    @staticmethod
    def sync_mol_doc_relations(engine: Any, task_id: str, active_stages: List[str]) -> bool:
        """Diamond DAG in-memory merge (< 5ms): synchronizes molecule selections, table exclusions, and scaffold bindings."""
        from tools.pipeline_annotator.backend.adapters_impl.doc_scope_binding import apply_doc_bindings
        from tools.pipeline_annotator.backend.adapters_impl.doc_table import apply_table_molecule_exclusion
        from tools.pipeline_annotator.backend.adapters_impl.doc_utils import extract_mol_regions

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
            # Ownership guard (B2): only the doc stage may create or own document data.
            # A regions-only payload (UI confirm of a fabricated merge, or a stage that
            # never ran) has run_version 0 and no `doc_pipeline` marker; rewriting it here
            # used to invent "10 molecules, 0 text" pages that looked recognized but were not.
            doc_rec = engine.storage.get_stage_record(task_id, doc_stage_key) or {}
            run_version = int(doc_rec.get("run_version") or 0)
            if run_version <= 0 or not doc_data.get("doc_pipeline"):
                log.info(
                    "[Orchestrator] skip doc relation sync for %s/%s: document data was not produced by the doc stage (run_version=%s, doc_pipeline=%s)",
                    task_id, doc_stage_key, run_version, doc_data.get("doc_pipeline"),
                )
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
                # Same single entry point as the doc adapter: the legacy classifier types
                # the text, the scope graph owns every geometric link. Calling the legacy
                # binder alone here used to resurrect table->scaffold links across layout
                # regions after the doc stage had already dropped them.
                apply_doc_bindings(clean_regions, mols, w, h)
            doc_data["regions"] = clean_regions
            is_conf = bool(doc_rec.get("status") == StageStatus.CONFIRMED.value)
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
        if not upstreams_ready(engine, task_id, active_stages, require_confirmed):
            return False
        # Ownership guard (B2): a document that was never produced by the doc stage
        # (run_version 0 and no `doc_pipeline` marker) must not release compound —
        # otherwise a fabricated molecule-only page gets assembled as if recognized.
        for doc_stage_key in (StageName.DOC.value, StageName.DOC_OCR.value):
            if doc_stage_key not in active_stages:
                continue
            rec = engine.storage.get_stage_record(task_id, doc_stage_key) or {}
            if int(rec.get("run_version") or 0) > 0:
                continue
            data = engine.storage.load_stage_data(task_id, doc_stage_key, prefer_confirmed=True)
            if data and isinstance(data.get("regions"), list) and data.get("regions"):
                log.info(
                    "[Orchestrator] compound withheld for %s: %s holds data the doc stage never produced",
                    task_id, doc_stage_key,
                )
                return False
        return True

    @staticmethod
    def unlock_after_separator(
        engine: Any, task_id: str, active_stages: List[str],
        priority: int = PRIORITY_NORMAL, force: bool = False,
    ):
        """Stage 1 (separator) 完成后的调度：决策交给 stage_graph.advance_task。"""
        advance_task(
            engine, task_id, active_stages,
            priority=priority, force=force,
            before_compound=lambda: TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages),
        )

    @staticmethod
    def is_separator_sweep_complete(
        engine: Any, session_id: str, tasks: Optional[List[Any]] = None
    ) -> bool:
        """Session pacing lives in `session_pacing`; kept here for existing callers."""
        return pacing.is_separator_sweep_complete(engine, session_id, tasks=tasks)

    @staticmethod
    def get_speculative_window_task_ids(
        engine: Any, session_id: str, window_size: Optional[int] = None, tasks: Optional[List[Any]] = None
    ) -> List[str]:
        """Pages the review-dependent stages may work on (see `session_pacing`)."""
        return pacing.get_speculative_window_task_ids(
            engine, session_id, window_size=window_size, tasks=tasks
        )

    @staticmethod
    def refill_speculative_window(
        engine: Any, session_id: str, window_size: Optional[int] = None
    ):
        """Advance the session (see `session_pacing.refill_speculative_window`)."""
        pacing.refill_speculative_window(
            engine,
            session_id,
            window_size=window_size,
            sync_relations=lambda tid, stages: TaskOrchestrator.sync_mol_doc_relations(
                engine, tid, stages
            ),
        )

    @staticmethod
    def _schedule_ready_branches_for_task(engine: Any, task_id: str, active_stages: List[str], sweep_checked: bool = False):
        """预取窗口内页面的推进：决策交给 stage_graph.advance_task（幂等、可解释）。"""
        advance_task(
            engine, task_id, active_stages,
            before_compound=lambda: TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages),
        )
