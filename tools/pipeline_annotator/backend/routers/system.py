import asyncio
import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

try:
    from tools.pipeline_annotator.backend.deps import get_engine
    from tools.pipeline_annotator.backend.native_picker import pick_directory_native, pick_files_native
    from tools.pipeline_annotator.backend.path_utils import (
        get_project_root,
        resolve_system_path,
        validate_path_target,
    )
    from tools.pipeline_annotator.backend.pdf_utils import ensure_page_image_ready
    from tools.pipeline_annotator.backend.schemas import (
        DirectoryPickRequest,
        FilesPickRequest,
        PathValidationRequest,
        PathValidationResponse,
    )
except ImportError:
    from deps import get_engine
    from native_picker import pick_directory_native, pick_files_native
    from path_utils import get_project_root, resolve_system_path, validate_path_target
    from pdf_utils import ensure_page_image_ready
    from schemas import (
        DirectoryPickRequest,
        FilesPickRequest,
        PathValidationRequest,
        PathValidationResponse,
    )

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/api/system/validate-path", response_model=PathValidationResponse)
def validate_path_get(
    path: Optional[str] = Query("", description="Directory or image/PDF file path"),
    mode: Optional[str] = Query("full", description="Pipeline mode"),
):
    result = validate_path_target(path or "", mode=mode or "full")
    return PathValidationResponse(**result)


@router.post("/api/system/validate-path", response_model=PathValidationResponse)
def validate_path_post(req: Optional[PathValidationRequest] = None):
    raw_path = req.path if req and req.path is not None else ""
    mode = req.mode if req and req.mode is not None else "full"
    result = validate_path_target(raw_path, mode=mode or "full")
    return PathValidationResponse(**result)



@router.post("/api/system/pick-directory")
async def pick_directory(req: Optional[DirectoryPickRequest] = None):
    initialdir = req.initialdir if req else None
    if initialdir:
        resolved_init = resolve_system_path(initialdir)
        if resolved_init and resolved_init.exists():
            initialdir = str(resolved_init if resolved_init.is_dir() else resolved_init.parent)
        else:
            initialdir = str(get_project_root() / "data")
    else:
        initialdir = str(get_project_root() / "data")

    res = await asyncio.to_thread(pick_directory_native, initialdir, "Select Workspace Directory with Images")
    return res


@router.post("/api/system/pick-files")
async def pick_files(req: Optional[FilesPickRequest] = None):
    initialdir = req.initialdir if req else None
    if initialdir:
        resolved_init = resolve_system_path(initialdir)
        if resolved_init and resolved_init.exists():
            initialdir = str(resolved_init if resolved_init.is_dir() else resolved_init.parent)
        else:
            initialdir = str(get_project_root() / "data")
    else:
        initialdir = str(get_project_root() / "data")

    res = await asyncio.to_thread(pick_files_native, initialdir, "Select Document or Image Files (PDF & Multi-Image Supported)")
    return res


@router.get("/api/events")
async def event_stream(
    request: Request,
    last_event_id: Optional[int] = Query(None, alias="last_event_id"),
):
    engine = get_engine()
    header_last_id = request.headers.get("Last-Event-ID")
    effective_last_id: Optional[int] = None
    if isinstance(last_event_id, int):
        effective_last_id = last_event_id
    elif header_last_id is not None:
        try:
            effective_last_id = int(header_last_id)
        except (ValueError, TypeError):
            pass
    elif last_event_id is not None:
        try:
            effective_last_id = int(str(last_event_id))
        except (ValueError, TypeError):
            effective_last_id = None

    q = engine.subscribe(last_event_id=effective_last_id)

    async def sse_generator():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    msg_id = msg.get("id", "")
                    event_type = msg.get("event", "message")
                    data_str = json.dumps(msg.get("data", {}))
                    yield f"id: {msg_id}\nevent: {event_type}\ndata: {data_str}\n\n"
                except (asyncio.TimeoutError, TimeoutError):
                    yield ": ping\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            pass
        finally:
            engine.unsubscribe(q)

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/image")
def get_image(path: str = Query(..., description="Absolute or relative path to image")):
    p = Path(path).resolve()
    if not p.exists() or not p.is_file():
        ensure_page_image_ready(p, timeout=5.0)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Image file not found")
    return FileResponse(str(p))


class SystemSettingsUpdateRequest(BaseModel):
    idle_background_inference: Optional[bool] = None
    dynamic_batching: Optional[bool] = None
    max_image_dim: Optional[int] = None
    auto_archive_empty: Optional[bool] = None
    auto_save_props: Optional[bool] = None
    max_prefetch_pages: Optional[int] = None
    pre_infer_limit: Optional[int] = None
    cpu_cores: Optional[int] = None


def _build_settings_response(engine) -> dict:
    import os
    from markushreco.core.utils.system_limits import get_safe_thread_quota
    max_cores = max(1, os.cpu_count() or 4)
    default_cores = min(max_cores, get_safe_thread_quota())
    curr_cores = getattr(engine, "cpu_cores", default_cores) or default_cores
    return {
        "idle_background_inference": getattr(engine, "idle_background_inference", True),
        "dynamic_batching": getattr(engine, "dynamic_batching", True),
        "max_image_dim": getattr(engine, "max_image_dim", 2560),
        "auto_archive_empty": getattr(engine, "auto_archive_empty", True),
        "auto_save_props": getattr(engine, "auto_save_props", True),
        "max_prefetch_pages": getattr(engine, "max_prefetch_pages", 3),
        "pre_infer_limit": max(1, int(getattr(engine, "pre_infer_limit", 10))),
        "cpu_cores": max(1, min(max_cores, int(curr_cores))),
        "max_cpu_cores": max_cores,
    }


@router.get("/api/system/settings")
def get_system_settings():
    return _build_settings_response(get_engine())


@router.patch("/api/system/settings")
def update_system_settings(req: SystemSettingsUpdateRequest):
    import os
    from markushreco.core.utils.system_limits import apply_system_resource_limits
    from tools.pipeline_annotator.backend.gpu_memory import clean_gpu_memory
    from tools.pipeline_annotator.backend.orchestrator import TaskOrchestrator
    from tools.pipeline_annotator.backend.pdf_utils import set_pdf_render_workers

    engine = get_engine()
    old_idle = getattr(engine, "idle_background_inference", True)
    old_prefetch = getattr(engine, "max_prefetch_pages", 3)
    old_cores = getattr(engine, "cpu_cores", 4)

    if req.idle_background_inference is not None:
        engine.idle_background_inference = req.idle_background_inference
    if req.dynamic_batching is not None:
        engine.dynamic_batching = req.dynamic_batching
    if req.max_image_dim is not None:
        engine.max_image_dim = req.max_image_dim
    if req.auto_archive_empty is not None:
        engine.auto_archive_empty = req.auto_archive_empty
    if req.auto_save_props is not None:
        engine.auto_save_props = bool(req.auto_save_props)
    if req.max_prefetch_pages is not None:
        engine.max_prefetch_pages = max(0, int(req.max_prefetch_pages))
    if req.pre_infer_limit is not None:
        engine.pre_infer_limit = max(1, min(100, int(req.pre_infer_limit)))
    if req.cpu_cores is not None:
        max_cores = max(1, os.cpu_count() or 4)
        clamped = max(1, min(max_cores, int(req.cpu_cores)))
        engine.cpu_cores = clamped
        if clamped != old_cores:
            apply_system_resource_limits(clamped)
            set_pdf_render_workers(clamped)

    resp = _build_settings_response(engine)
    if hasattr(engine, "storage") and hasattr(engine.storage, "save_system_settings"):
        engine.storage.save_system_settings(resp)

    def _apply_bg_policy():
        if req.idle_background_inference is not None and not old_idle and req.idle_background_inference:
            for s in engine.storage.list_sessions():
                if s.status == "active" and s.auto_advance and not engine.gpu_scheduler.is_active_session(s.id):
                    engine.start_session(s.id)
        if req.max_prefetch_pages is not None and getattr(engine, "active_session_id", None):
            TaskOrchestrator.refill_speculative_window(engine, engine.active_session_id)
            if old_prefetch <= 0 and engine.max_prefetch_pages > 0:
                clean_gpu_memory()

    if hasattr(engine, "submit_cpu_bg") and not engine.priority_queue.is_idle():
        if req.max_prefetch_pages is not None and engine.max_prefetch_pages > 0 and getattr(engine, "active_session_id", None):
            win_ids = set(TaskOrchestrator.get_speculative_window_task_ids(engine, engine.active_session_id))
            engine.priority_queue.prune_to_window(engine.active_session_id, win_ids)
        engine.submit_cpu_bg(_apply_bg_policy)
    else:
        _apply_bg_policy()

    return resp


@router.post("/api/system/clean-memory")
def clean_system_memory(unload_models: bool = False):
    """主动清理 GPU 显存与操作系统物理 RAM 工作集。"""
    from markushreco.vision.models import model_loader
    from tools.pipeline_annotator.backend.gpu_memory import clean_gpu_memory

    if unload_models:
        model_loader.unload_all()
    clean_gpu_memory()

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.psapi.EmptyWorkingSet(ctypes.windll.kernel32.GetCurrentProcess())
        except Exception:
            pass

    return {
        "status": "ok",
        "message": "Memory cleaned and physical RAM trimmed successfully",
        "vram_status": model_loader.get_vram_status(),
    }

