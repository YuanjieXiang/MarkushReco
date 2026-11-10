import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

try:
    from tools.pipeline_annotator.backend.adapters_impl.doc_pipeline import DocPipelineUnavailable, DocStageError
    from tools.pipeline_annotator.backend.deps import get_doc_adapter, get_engine, get_storage
    from tools.pipeline_annotator.backend.stage_graph import explain_task
    from tools.pipeline_annotator.backend.schemas import (
        BatchArchiveRequest, CompoundConfirmRequest, DocConfirmRequest, MolConfirmRequest,
        RegionReOCRRequest, SeparatorConfirmRequest, StageName, TaskArchiveRequest,
        TaskReviewStatusRequest, TaskSummary,
    )
except ImportError:
    from adapters_impl.doc_pipeline import DocPipelineUnavailable, DocStageError
    from deps import get_doc_adapter, get_engine, get_storage
    from stage_graph import explain_task
    from schemas import (
        BatchArchiveRequest, CompoundConfirmRequest, DocConfirmRequest, MolConfirmRequest,
        RegionReOCRRequest, SeparatorConfirmRequest, StageName, TaskArchiveRequest,
        TaskReviewStatusRequest, TaskSummary,
    )


router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/api/sessions/{session_id}/tasks", response_model=List[TaskSummary])
def list_tasks(session_id: str):
    return get_storage().list_tasks(session_id)


@router.get("/api/tasks/{task_id}")
def get_task(task_id: str):
    t = get_storage().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    return t


@router.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    storage, engine = get_storage(), get_engine()
    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    session_id = task["session_id"]
    if not storage.delete_task(task_id):
        raise HTTPException(status_code=400, detail="Failed to delete task")
    if engine:
        engine.broadcast_event("task_deleted", {"task_id": task_id, "session_id": session_id})
    return {"status": "ok", "deleted_task_id": task_id}


@router.post("/api/tasks/{task_id}/pause")
def pause_task(task_id: str):
    get_engine().pause_task(task_id)
    return {"status": "paused", "task_id": task_id}


@router.post("/api/tasks/{task_id}/resume")
def resume_task(task_id: str):
    get_engine().resume_task(task_id)
    return {"status": "resumed", "task_id": task_id}


@router.post("/api/tasks/{task_id}/archive")
def archive_task(task_id: str, req: Optional[TaskArchiveRequest] = None):
    storage, engine = get_storage(), get_engine()
    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    is_archived = req.is_archived if req is not None else True
    if not storage.set_task_archived(task_id, is_archived):
        raise HTTPException(status_code=400, detail="Failed to update task archive status")

    session_id = task["session_id"]
    if engine:
        engine.broadcast_event("task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": is_archived})
    return {"status": "ok", "task_id": task_id, "is_archived": is_archived}


@router.post("/api/tasks/{task_id}/review-status")
def update_task_review_status(task_id: str, req: TaskReviewStatusRequest):
    """Sync page review status (approved / rejected / pending_review) and trigger background inference if below buffer threshold"""
    storage, engine = get_storage(), get_engine()
    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    review_status = (req.review_status or "pending_review").strip()
    storage.set_task_review_status(task_id, review_status)
    session_id = task["session_id"]
    if engine:
        engine.broadcast_event("task_review_status", {"task_id": task_id, "session_id": session_id, "review_status": review_status})
        if review_status in ("approved", "rejected"):
            from tools.pipeline_annotator.backend.orchestrator import TaskOrchestrator
            TaskOrchestrator.refill_speculative_window(engine, session_id)
    return {"status": "ok", "task_id": task_id, "review_status": review_status}


@router.post("/api/sessions/{session_id}/tasks/batch-archive")
def batch_archive_tasks(session_id: str, req: BatchArchiveRequest):
    storage, engine = get_storage(), get_engine()
    is_archived = req.is_archived
    updated_count = storage.set_tasks_archived(req.task_ids, is_archived)
    if engine:
        for tid in req.task_ids:
            engine.broadcast_event("task_archived", {"task_id": tid, "session_id": session_id, "is_archived": is_archived})
    return {"status": "ok", "session_id": session_id, "updated_count": updated_count, "is_archived": is_archived}


@router.get("/api/tasks/{task_id}/stage/{stage_name}")
def get_stage_data(task_id: str, stage_name: str, prefer_confirmed: bool = True, refresh: bool = False):
    storage = get_storage()
    engine = get_engine()
    if stage_name == StageName.COMPOUND.value:
        rec = storage.get_stage_record(task_id, StageName.COMPOUND.value)
        comp_st = rec.get("status") if rec else None
        data = None if refresh else storage.load_stage_data(task_id, stage_name, prefer_confirmed=prefer_confirmed)
        if refresh or data is None or comp_st in ("invalidated", "pending"):
            mol_data = storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True) or {}
            doc_data = (
                storage.load_stage_data(task_id, StageName.DOC.value, prefer_confirmed=True)
                or storage.load_stage_data(task_id, StageName.DOC_OCR.value, prefer_confirmed=True)
                or {}
            )
            if mol_data or doc_data:
                comp_adapter = getattr(engine, "compound_adapter", None) if engine else None
                if comp_adapter is None:
                    from tools.pipeline_annotator.backend.adapters import CompoundAdapter
                    comp_adapter = CompoundAdapter()
                t_obj = storage.get_task(task_id)
                s_obj = storage.get_session(t_obj["session_id"]) if t_obj else None
                s_mode = getattr(s_obj, "mode", None) if s_obj else None
                data = comp_adapter.run(mol_data, doc_data, mode=s_mode)
                storage.save_stage_data(task_id, StageName.COMPOUND.value, data, is_confirmed=False)
                if comp_st != "confirmed":
                    from tools.pipeline_annotator.backend.schemas import StageStatus
                    storage.update_stage_status(task_id, StageName.COMPOUND.value, StageStatus.AWAITING_REVIEW)
        if data is None:
            raise HTTPException(status_code=404, detail=f"No data for task {task_id} stage {stage_name}")
        return data

    data = storage.load_stage_data(task_id, stage_name, prefer_confirmed=prefer_confirmed)
    if data is None:
        raise HTTPException(status_code=404, detail=f"No data for task {task_id} stage {stage_name}")
    return data


@router.post("/api/tasks/{task_id}/stage/separator/confirm")
def confirm_separator_stage(task_id: str, req: SeparatorConfirmRequest):
    engine = get_engine()
    req_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    engine.confirm_stage(task_id, StageName.SEPARATOR.value, req_dict)
    return {"status": "ok", "stage": "separator", "task_id": task_id}


@router.post("/api/tasks/{task_id}/stage/mol/confirm")
def confirm_mol_stage(task_id: str, req: MolConfirmRequest):
    engine = get_engine()
    req_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    engine.confirm_stage(task_id, StageName.MOL.value, req_dict)
    return {"status": "ok", "stage": "mol", "task_id": task_id}


@router.post("/api/tasks/{task_id}/stage/doc/confirm")
def confirm_doc_stage(task_id: str, req: DocConfirmRequest):
    engine = get_engine()
    req_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    engine.confirm_stage(task_id, StageName.DOC.value, req_dict)
    return {"status": "ok", "stage": "doc", "task_id": task_id}


@router.post("/api/tasks/{task_id}/stage/compound/confirm")
def confirm_compound_stage(task_id: str, req: CompoundConfirmRequest):
    engine = get_engine()
    req_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    engine.confirm_stage(task_id, StageName.COMPOUND.value, req_dict)
    return {"status": "ok", "stage": "compound", "task_id": task_id}


@router.post("/api/tasks/{task_id}/stage/compound/precalc")
def precalc_compound_stage(task_id: str):
    """Silently precompute Stage 4 (compound) in background thread without blocking UI interactions."""
    storage = get_storage()
    engine = get_engine()
    task = storage.get_task(task_id)
    if not task or not engine:
        return {"status": "skipped", "task_id": task_id}
    session = storage.get_session(task["session_id"])
    active_stages = session.active_stages if session else [StageName.COMPOUND.value]

    def _bg_precalc():
        from tools.pipeline_annotator.backend.orchestrator import TaskOrchestrator
        TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
        TaskOrchestrator.update_compound_silently(engine, task_id, active_stages)

    if hasattr(engine, "submit_cpu_bg"):
        engine.submit_cpu_bg(_bg_precalc)
    else:
        _bg_precalc()
    return {"status": "scheduled", "task_id": task_id}


@router.post("/api/tasks/{task_id}/stage/{stage_name}/retry")
def retry_stage(task_id: str, stage_name: str):
    engine = get_engine()
    engine.retry_stage(task_id, stage_name)
    return {"status": "retrying", "task_id": task_id, "stage": stage_name}


@router.post("/api/tasks/{task_id}/stage/{stage_name}/skip")
def skip_stage(task_id: str, stage_name: str):
    engine = get_engine()
    engine.skip_stage(task_id, stage_name)
    return {"status": "skipped", "task_id": task_id, "stage": stage_name}


@router.post("/api/tasks/{task_id}/re-ocr")
def re_ocr_region(task_id: str, req: RegionReOCRRequest):
    storage = get_storage()
    engine = get_engine()
    doc_adapter = get_doc_adapter()
    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    sep_data = storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True)
    doc_img_path = sep_data.get("doc_image_path") if sep_data else None
    if not doc_img_path or not os.path.exists(doc_img_path):
        doc_img_path = task["image_path"]

    mol_data = storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
    from tools.pipeline_annotator.backend.adapters_impl.doc_utils import resolve_input_mols
    mols = req.mols if (isinstance(getattr(req, "mols", None), list) and req.mols) else resolve_input_mols(mol_data, sep_data)
    pdf_path = engine.runner._resolve_source_pdf(task) if (engine and hasattr(engine, "runner")) else None
    page_index = int(task.get("page_index", 1))

    try:
        return doc_adapter.re_ocr_region(
            doc_img_path, req.bbox, req.category,
            pdf_path=pdf_path, page_index=page_index, mols=mols,
            use_vlm=bool(getattr(req, "use_vlm", False)),
        )
    except TypeError:
        return doc_adapter.re_ocr_region(doc_img_path, req.bbox, req.category)
    except (DocStageError, DocPipelineUnavailable) as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/tasks/{task_id}/queue-status")
def get_task_queue_status(task_id: str, stage: Optional[str] = None):
    engine = get_engine()
    if not engine:
        raise HTTPException(status_code=500, detail="Engine not initialized")
    return engine.get_queue_status(task_id, stage)


@router.get("/api/tasks/{task_id}/why-not-ready")
def why_task_not_ready(task_id: str):
    """Explain in database terms why this page has not advanced to its next stage.

    Before this endpoint existed, "stuck page" was only diagnosable by attaching a
    debugger or by reading three scheduling implementations and guessing which one
    had run. It answers: which stages are active, their status, whether a stage is
    queued, and what (if anything) may run next.
    """
    engine = get_engine()
    if not engine:
        raise HTTPException(status_code=500, detail="Engine not initialized")
    if not get_storage().get_task(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return explain_task(engine, task_id)


@router.post("/api/tasks/{task_id}/prioritize")
def prioritize_task(task_id: str, stage: Optional[str] = None):
    engine = get_engine()
    if not engine:
        raise HTTPException(status_code=500, detail="Engine not initialized")
    try:
        return engine.prioritize_task(task_id, stage)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/api/tasks/{task_id}/stage/separator/re-recognize")
def re_recognize_separator(task_id: str, req: SeparatorConfirmRequest):
    engine = get_engine()
    if not engine:
        raise HTTPException(status_code=500, detail="Engine not initialized")
    req_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    boxes = req_dict.get("boxes", [])
    try:
        return engine.re_recognize_separator(task_id, boxes)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

