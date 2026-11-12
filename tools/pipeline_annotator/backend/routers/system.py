import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

try:
    from tools.pipeline_annotator.backend.auth import auth_manager, extract_client_ip
    from tools.pipeline_annotator.backend.deps import get_engine
    from tools.pipeline_annotator.backend.native_picker import pick_directory_native, pick_files_native
    from tools.pipeline_annotator.backend.path_utils import get_project_root, resolve_system_path, validate_path_target
    from tools.pipeline_annotator.backend.pdf_utils import ensure_page_image_ready
    from tools.pipeline_annotator.backend.schemas import (
        DirectoryPickRequest, FilesPickRequest, PathValidationRequest, PathValidationResponse,
    )
except ImportError:
    from auth import auth_manager, extract_client_ip
    from deps import get_engine
    from native_picker import pick_directory_native, pick_files_native
    from path_utils import get_project_root, resolve_system_path, validate_path_target
    from pdf_utils import ensure_page_image_ready
    from schemas import (
        DirectoryPickRequest, FilesPickRequest, PathValidationRequest, PathValidationResponse,
    )

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/api/system/validate-path", response_model=PathValidationResponse)
def validate_path_get(path: Optional[str] = Query("", description="Directory or image/PDF file path"), mode: Optional[str] = Query("full", description="Pipeline mode")):
    return PathValidationResponse(**validate_path_target(path or "", mode=mode or "full"))

@router.post("/api/system/validate-path", response_model=PathValidationResponse)
def validate_path_post(req: Optional[PathValidationRequest] = None):
    return PathValidationResponse(**validate_path_target(req.path if req and req.path is not None else "", mode=(req.mode if req and req.mode is not None else "full") or "full"))

def _resolve_initialdir(raw: Optional[str]) -> str:
    if raw:
        p = resolve_system_path(raw)
        if p and p.exists(): return str(p if p.is_dir() else p.parent)
    return str(get_project_root() / "data")


@router.post("/api/system/pick-directory")
async def pick_directory(request: Request, req: Optional[DirectoryPickRequest] = None):
    if not auth_manager.is_localhost(extract_client_ip(request)) and "MARKUSH_PICKER_OVERRIDE_DIR" not in os.environ:
        return {"path": "", "cancelled": True, "remote_unsupported": True, "error": "Native OS folder picker is only available on localhost. Please enter the server folder path directly."}
    initialdir = _resolve_initialdir(req.initialdir if req else None)
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(pick_directory_native, initialdir, "Select Workspace Directory with Images"),
            timeout=50.0,
        )
    except (asyncio.TimeoutError, TimeoutError):
        return {"path": "", "cancelled": True, "error": "Folder picker dialog timed out"}


@router.post("/api/system/pick-files")
async def pick_files(request: Request, req: Optional[FilesPickRequest] = None):
    if not auth_manager.is_localhost(extract_client_ip(request)) and "MARKUSH_PICKER_OVERRIDE_FILES" not in os.environ:
        return {"paths": [], "files": [], "count": 0, "cancelled": True, "remote_unsupported": True, "error": "Native OS file picker is only available on localhost. Please upload a single file."}
    initialdir = _resolve_initialdir(req.initialdir if req else None)
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(pick_files_native, initialdir, "Select Document or Image Files (PDF & Multi-Image Supported)"),
            timeout=50.0,
        )
    except (asyncio.TimeoutError, TimeoutError):
        return {"paths": [], "files": [], "count": 0, "cancelled": True, "error": "File picker dialog timed out"}


@router.get("/api/events")
async def event_stream(request: Request, last_event_id: Optional[int] = Query(None, alias="last_event_id")):
    engine = get_engine()
    header_last_id = request.headers.get("Last-Event-ID")
    effective_last_id = None
    if isinstance(last_event_id, int):
        effective_last_id = last_event_id
    elif header_last_id is not None:
        try: effective_last_id = int(header_last_id)
        except (ValueError, TypeError): pass
    elif last_event_id is not None:
        try: effective_last_id = int(str(last_event_id))
        except (ValueError, TypeError): pass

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


_ALLOWED_IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".svg"}


@router.get("/api/image")
def get_image(path: str = Query(..., description="Absolute or relative path to image")):
    p = Path(path).resolve()
    if p.suffix.lower() not in _ALLOWED_IMG_EXTS:
        raise HTTPException(status_code=403, detail="Access denied: invalid image file type")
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

    for f in ("idle_background_inference", "dynamic_batching", "max_image_dim", "auto_archive_empty"):
        if getattr(req, f) is not None: setattr(engine, f, getattr(req, f))
    if req.auto_save_props is not None: engine.auto_save_props = bool(req.auto_save_props)
    if req.max_prefetch_pages is not None: engine.max_prefetch_pages = max(0, int(req.max_prefetch_pages))
    if req.pre_infer_limit is not None: engine.pre_infer_limit = max(1, min(100, int(req.pre_infer_limit)))
    if req.cpu_cores is not None:
        clamped = max(1, min(max(1, os.cpu_count() or 4), int(req.cpu_cores)))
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
    """Explicitly clear GPU VRAM and process physical RAM working set."""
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


@router.get("/api/system/capabilities")
def get_system_capabilities():
    """Report hardware & model capabilities (GPU, MinerU VLM readiness, LLM setup)."""
    llm_keys = [k for k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"] if os.environ.get(k)]
    mineru_tier = os.environ.get("MINERU_TIER", "basic").lower()
    return {
        "llm_ready": len(llm_keys) > 0,
        "llm_keys": llm_keys,
        "vlm_ready": mineru_tier in ("standard", "vlm"),
        "mineru_tier": mineru_tier,
    }


@router.get("/api/system/metrics")
def get_system_metrics():
    """Return lightweight real-time CPU, RAM, VRAM, model loading and inference state."""
    cpu_pct, ram_used, ram_tot, ram_pct = 0.0, 0.0, 0.0, 0.0
    try:
        import psutil
        cpu_pct = round(psutil.cpu_percent(interval=None), 1)
        vm = psutil.virtual_memory()
        ram_used, ram_tot, ram_pct = round((vm.total - vm.available) / (1024 ** 2), 1), round(vm.total / (1024 ** 2), 1), round(vm.percent, 1)
    except Exception:
        pass

    try:
        from markushreco.vision.models import model_loader
        vram_status = model_loader.get_vram_status()
    except Exception:
        vram_status = {}

    engine, running_count, queued_count = get_engine(), 0, 0
    if engine:
        with getattr(engine, "_running_lock", threading.Lock()):
            running_count = len(getattr(engine, "_running_tasks", set()))
        if getattr(engine, "priority_queue", None):
            try: queued_count = engine.priority_queue.qsize()
            except Exception: pass

    loaded = set(vram_status.get("loaded_models", []))
    atom_mods = []
    if any(k in loaded for k in ("mol_rec", "unified_obb_det", "molscribe_markush", "bracket_text_obb")):
        atom_mods.append({"name": "Markush OCSR", "name_en": "Markush OCSR", "ready": any(k in loaded for k in ("mol_rec", "molscribe_markush")) and any(k in loaded for k in ("unified_obb_det", "bracket_text_obb"))})
    if any(k in loaded for k in ("doc_parsing", "table_rec")):
        atom_mods.append({"name": "Document Layout (MinerU)", "name_en": "Document Layout (MinerU)", "ready": True})
    if any(k in loaded for k in ("mol_extract", "mol_seg")):
        atom_mods.append({"name": "分子提取与分割 (YOLO)", "name_en": "Molecule Detection (YOLO)", "ready": True})
    if any(k in loaded for k in ("text_det", "text_rec")):
        atom_mods.append({"name": "文本识别 (OCR)", "name_en": "Text OCR", "ready": True})
    vram_status["atomic_modules"] = atom_mods
    if vram_status.get("gpu_utilization") is None and vram_status.get("cuda_available"):
        vram_status["gpu_utilization"] = 85 if running_count > 0 else 0

    return {
        "cpu_percent": cpu_pct, "ram_used_mb": ram_used, "ram_total_mb": ram_tot, "ram_percent": ram_pct,
        "vram": vram_status, "is_inferring": running_count > 0, "running_tasks": running_count, "queued_tasks": queued_count,
    }


@router.post("/api/system/clean-cache")
def clean_system_cache(mode: str = Query("orphans", description="Cleanup mode: 'orphans' or 'all'")):
    engine = get_engine()
    storage = engine.storage if engine else None
    if not storage:
        raise HTTPException(status_code=500, detail="Storage not available")
    if mode == "all":
        return storage.purge_cache()
    from tools.pipeline_annotator.backend.cache_lifecycle import cleanup_orphan_sessions
    active_ids = {s.id for s in storage._session_repo.list_sessions()}
    res = cleanup_orphan_sessions(storage.cache_root, active_ids)
    return {"status": "ok", "mode": mode, **res}


@router.post("/api/system/shutdown")
def shutdown_system():
    """Trigger graceful shutdown of the backend server via API."""
    log.info("Shutdown request received via API.")

    def _delayed_exit():
        import time, signal
        time.sleep(0.3)
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)
        else:
            os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=_delayed_exit, daemon=True, name="api_shutdown").start()
    return {"status": "shutting_down", "message": "Server is shutting down cleanly."}


class AssetInstallRequest(BaseModel):
    asset_ids: Optional[List[str]] = None
    tier: Optional[str] = "core"


@router.get("/api/system/doctor")
def get_system_doctor():
    """Return comprehensive asset readiness and dependency health inspection."""
    from markushreco.core.assets import inspect_all_assets
    return inspect_all_assets()


@router.post("/api/system/assets/install")
def install_system_assets(req: Optional[AssetInstallRequest] = None):
    """Trigger background download/installation of open-source assets with SSE updates."""
    from markushreco.core.assets import (
        download_public_asset,
        inspect_all_assets,
        load_assets_manifest,
        resolve_canonical_asset_id,
    )
    engine = get_engine()
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})
    raw_req = req.asset_ids if (req and req.asset_ids) else None
    requested = list(dict.fromkeys(resolve_canonical_asset_id(x) for x in raw_req)) if raw_req else None

    if not requested:
        info = inspect_all_assets()
        tier = (req.tier if (req and req.tier) else "core").lower()
        if tier == "doc":
            requested = [a["id"] for a in info["summary"].get("missing_doc_public", [])]
        elif tier == "all":
            requested = [a["id"] for a in info["summary"].get("missing_public", [])]
        else:
            requested = [a["id"] for a in info["summary"].get("missing_core_public", [])]

    if not requested:
        return {"status": "ok", "message": "All open-source assets are already installed.", "installed": []}

    def _bg_install():
        for aid in requested:
            if aid not in assets or assets[aid].get("category") == "proprietary":
                continue
            try:
                def _cb(pdata):
                    if engine:
                        engine.broadcast_event("asset_progress", pdata)
                download_public_asset(aid, progress_callback=_cb)
                if engine:
                    engine.broadcast_event("asset_installed", {"asset_id": aid, "status": "ok"})
            except Exception as ex:
                log.exception(f"Background install failed for {aid}: {ex}")
                if engine:
                    engine.broadcast_event("asset_installed", {"asset_id": aid, "status": "error", "error": str(ex)})

    if engine and hasattr(engine, "submit_cpu_bg"):
        engine.submit_cpu_bg(_bg_install)
    else:
        threading.Thread(target=_bg_install, daemon=True).start()

    return {"status": "started", "asset_ids": requested}


