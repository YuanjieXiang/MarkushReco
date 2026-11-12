import io
import json
import logging
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

try:
    from tools.pipeline_annotator.backend.deps import get_engine, get_storage
    from tools.pipeline_annotator.backend.path_utils import resolve_system_path, validate_path_target
    from tools.pipeline_annotator.backend.schemas import (
        BatchConfirmRequest,
        SessionCreateRequest,
        SessionInfo,
        SessionTreeResponse,
        SessionUpdateRequest,
        StageName,
        TaskAddRequest,
    )
    from tools.pipeline_annotator.backend.session_tree import build_session_tree
except ImportError:
    from deps import get_engine, get_storage
    from path_utils import resolve_system_path, validate_path_target
    from schemas import (
        BatchConfirmRequest,
        SessionCreateRequest,
        SessionInfo,
        SessionTreeResponse,
        SessionUpdateRequest,
        StageName,
        TaskAddRequest,
    )
    from session_tree import build_session_tree

router = APIRouter()
log = logging.getLogger(__name__)


class ExportRequest(BaseModel):
    export_path: Optional[str] = None
    include_sdf: bool = True


@router.get("/api/sessions", response_model=List[SessionInfo])
def list_sessions():
    storage = get_storage()
    return storage.list_sessions()


@router.get("/api/sessions/check-name")
def check_session_name(name: str = Query(...), exclude_id: Optional[str] = Query(None)):
    """Validate session name uniqueness to prevent data overwrite conflicts"""
    storage = get_storage()
    exists = storage.is_session_name_taken(name, exclude_id)
    return {"name": name, "exists": exists}


@router.get("/api/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str):
    storage = get_storage()
    s = storage.get_session(session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found")
    return s



@router.post("/api/sessions", response_model=SessionInfo)
def create_session(req: SessionCreateRequest):
    storage = get_storage()
    engine = get_engine()

    if not req.input_path and not req.input_paths:
        raise HTTPException(
            status_code=400,
            detail="Either input_path or input_paths must be provided",
        )

    active_stages = [s.value for s in req.active_stages] if req.active_stages else None
    mode = req.mode or "full"

    resolved_input_path = None
    if req.input_path:
        check = validate_path_target(req.input_path, mode=mode)
        if not check.get("valid"):
            raise HTTPException(
                status_code=400,
                detail=check.get("error") or f"Input path not valid for mode '{mode}'",
            )
        resolved_input_path = check.get("resolved_path") or str(resolve_system_path(req.input_path))

    resolved_input_paths = None
    if req.input_paths:
        resolved_list = []
        for p in req.input_paths:
            check_p = validate_path_target(p, mode=mode)
            if not check_p.get("valid"):
                raise HTTPException(
                    status_code=400,
                    detail=check_p.get("error") or f"Input path '{p}' not valid for mode '{mode}'",
                )
            resolved_list.append(check_p.get("resolved_path") or str(resolve_system_path(p)))
        resolved_input_paths = resolved_list
    def _on_tasks_created(sid: str, tids: list):
        if engine:
            if tids:
                engine.broadcast_event("tasks_discovered", {"session_id": sid, "count": len(tids), "task_ids": tids})
            engine.broadcast_event("tree_updated", {"session_id": sid})
            sess = storage.get_session(sid)
            if tids and sess and sess.auto_advance and sess.status == "active":
                engine.start_session(sid)

    try:
        session_id = storage.create_session(
            input_path=resolved_input_path,
            input_paths=resolved_input_paths,
            export_path=req.export_path,
            name=req.get_name(),
            mode=mode,
            active_stages=active_stages,
            auto_advance=req.auto_advance,
            async_tasks=req.async_tasks,
            on_tasks_created=_on_tasks_created,
        )
    except (ValueError, Exception) as e:
        raise HTTPException(status_code=400, detail=str(e))

    if engine:
        engine.set_active_session(session_id)
    return storage.get_session(session_id)


@router.post("/api/sessions/upload", response_model=SessionInfo)
async def upload_session(
    files: List[UploadFile] = File(...),
    name: Optional[str] = Form("Uploaded Batch"),
    mode: Optional[str] = Form("full"),
    pipeline_mode: Optional[str] = Form(None),
    export_path: Optional[str] = Form(None),
    active_stages: Optional[str] = Form(None),
    auto_advance: bool = Form(True),
    async_tasks: bool = Form(False),
):
    storage = get_storage()
    engine = get_engine()
    valid_files = [f for f in (files or []) if f and f.filename]
    if not valid_files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    if len(valid_files) > 1:
        raise HTTPException(
            status_code=400,
            detail="Remote upload only supports a single file (image or PDF). For multiple files, please select a server folder.",
        )

    f = valid_files[0]
    ext = Path(f.filename).suffix.lower()
    valid_exts = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".pdf"}
    if ext not in valid_exts:
        raise HTTPException(status_code=400, detail=f"Unsupported file format: {ext}")

    eff_mode = pipeline_mode or mode or "full"
    if eff_mode == "mol_only" and ext == ".pdf":
        raise HTTPException(status_code=400, detail="Mode 1 (Single Molecule OCSR) only supports image files, not PDF files.")

    upload_id = uuid.uuid4().hex[:8]
    upload_dir = storage.cache_root / "uploads" / upload_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest_path = upload_dir / Path(f.filename).name
    content = await f.read()
    with open(dest_path, "wb") as out_f:
        out_f.write(content)

    stages = None
    if active_stages:
        try:
            stages = json.loads(active_stages)
        except Exception:
            stages = [s.strip() for s in active_stages.split(",") if s.strip()]

    def _on_upload_tasks_created(sid: str, tids: list):
        if engine:
            if tids:
                engine.broadcast_event("tasks_discovered", {"session_id": sid, "count": len(tids), "task_ids": tids})
            engine.broadcast_event("tree_updated", {"session_id": sid})
            sess = storage.get_session(sid)
            if tids and sess and sess.auto_advance and sess.status == "active":
                engine.start_session(sid)

    try:
        session_id = storage.create_session(
            input_path=str(dest_path),
            name=name or "Uploaded File",
            export_path=export_path,
            mode=eff_mode,
            active_stages=stages,
            auto_advance=auto_advance,
            async_tasks=async_tasks,
            on_tasks_created=_on_upload_tasks_created,
        )
    except (ValueError, Exception) as e:
        raise HTTPException(status_code=400, detail=str(e))

    if engine:
        engine.set_active_session(session_id)
        if not async_tasks and auto_advance:
            engine.start_session(session_id)
    return storage.get_session(session_id)


@router.post("/api/sessions/{session_id}/activate")
def activate_session(session_id: str):
    """Set active foreground session; scheduler prioritizes active session inference"""
    storage = get_storage()
    engine = get_engine()
    session = storage.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if engine:
        engine.set_active_session(session_id)
    return {"success": True, "active_session_id": session_id}


@router.patch("/api/sessions/{session_id}", response_model=SessionInfo)
def update_session(session_id: str, req: SessionUpdateRequest):
    storage = get_storage()
    active_stages = [s.value for s in req.active_stages] if req.active_stages is not None else None
    try:
        updated = storage.update_session(
            session_id=session_id,
            name=req.name,
            export_path=req.export_path,
            active_stages=active_stages,
            auto_advance=req.auto_advance,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not updated:
        raise HTTPException(status_code=404, detail="Session not found")
    return updated


@router.post("/api/sessions/{session_id}/start")
def start_session_processing(session_id: str, mode: str = "batch"):
    engine = get_engine()
    engine.start_session(session_id, mode=mode)
    return {"message": "Session started", "session_id": session_id, "mode": mode}


@router.post("/api/sessions/{session_id}/pause")
def pause_session(session_id: str):
    engine = get_engine()
    engine.pause_session(session_id)
    return {"status": "paused", "session_id": session_id}


@router.post("/api/sessions/{session_id}/resume")
def resume_session(session_id: str):
    engine = get_engine()
    engine.resume_session(session_id)
    return {"status": "active", "session_id": session_id}


@router.post("/api/sessions/{session_id}/tasks")
def add_tasks_to_session(session_id: str, req: TaskAddRequest):
    storage = get_storage()
    try:
        added_task_ids = storage.add_tasks(session_id, input_path=req.input_path, input_paths=req.input_paths)
        return {"status": "ok", "session_id": session_id, "added_tasks": added_task_ids}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/sessions/{session_id}/batch-confirm")
def batch_confirm_stage(session_id: str, req: BatchConfirmRequest):
    engine = get_engine()
    confirmed_count = 0
    errors = []
    for tid in req.task_ids:
        try:
            engine.confirm_stage(tid, req.stage, modified_data=None)
            confirmed_count += 1
        except Exception as e:
            errors.append({"task_id": tid, "error": str(e)})

    return {
        "success": len(errors) == 0,
        "status": "ok" if not errors else "partial_success",
        "session_id": session_id,
        "stage": req.stage,
        "confirmed_count": confirmed_count,
        "errors": errors,
    }



@router.delete("/api/sessions/{session_id}")
def delete_session(session_id: str):
    storage = get_storage()
    engine = get_engine()
    if engine:
        engine.priority_queue.remove_session(session_id)
    success = storage.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="Session not found")
    if engine:
        engine.broadcast_event("session_deleted", {"session_id": session_id})
    return {"status": "ok", "deleted_session_id": session_id}


class BatchDeleteSessionsRequest(BaseModel):
    session_ids: List[str]


@router.post("/api/sessions/batch-delete")
def batch_delete_sessions(req: BatchDeleteSessionsRequest):
    storage = get_storage()
    engine = get_engine()
    deleted = []
    for sid in req.session_ids:
        if engine:
            engine.priority_queue.remove_session(sid)
        if storage.delete_session(sid):
            deleted.append(sid)
    return {"status": "ok", "deleted_count": len(deleted), "deleted_session_ids": deleted}


@router.post("/api/sessions/{session_id}/export")
def export_session_results(session_id: str, req: Optional[ExportRequest] = None):
    storage = get_storage()
    session = storage.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_dir = Path(req.export_path if req and req.export_path else (session.export_path or f"work/exports/{session_id}"))
    target_dir.mkdir(parents=True, exist_ok=True)

    tasks = storage.list_tasks(session_id)
    manifest_rows = []

    for t in tasks:
        task_id = t.id
        task_export_dir = target_dir / t.image_name.split(".")[0]
        task_export_dir.mkdir(parents=True, exist_ok=True)

        task_record = {"task_id": task_id, "image_name": t.image_name, "stages": {}}
        for stage_name in [s.value for s in StageName]:
            data = storage.load_stage_data(task_id, stage_name, prefer_confirmed=True)
            if data:
                task_record["stages"][stage_name] = data
                with open(task_export_dir / f"{stage_name}.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)

        manifest_rows.append(task_record)

    with open(target_dir / "annotations_manifest.jsonl", "w", encoding="utf-8") as f:
        for row in manifest_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    if req is None or req.include_sdf:
        sdf_text = storage.generate_session_sdf(session_id)
        if sdf_text:
            with open(target_dir / "compounds.sdf", "w", encoding="utf-8") as f:
                f.write(sdf_text)

    return {
        "status": "success",
        "exported_tasks": len(manifest_rows),
        "export_dir": str(target_dir.resolve()),
        "manifest_file": str((target_dir / "annotations_manifest.jsonl").resolve()),
    }


@router.get("/api/sessions/{session_id}/export-download")
def download_session_export(
    session_id: str,
    include_json: bool = Query(True),
    include_sdf: bool = Query(True),
    include_csv: bool = Query(True),
):
    storage = get_storage()
    session = storage.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    tasks = storage.list_tasks(session_id)
    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        manifest_rows = []
        csv_rows = [["task_id", "image_name", "stage", "mol_id", "smiles", "cxsmiles", "status"]]
        compounds_csv_rows = [["task_id", "image_name", "compound_id", "smiles", "inchikey", "formula", "mw", "r_groups", "properties"]]

        for t in tasks:
            task_id = t.id
            task_record = {"task_id": task_id, "image_name": t.image_name, "stages": {}}
            for stage_name in [s.value for s in StageName]:
                data = storage.load_stage_data(task_id, stage_name, prefer_confirmed=True)
                if data:
                    task_record["stages"][stage_name] = data
                    if include_json:
                        zip_file.writestr(
                            f"annotations/{t.image_name.split('.')[0]}_{stage_name}.json",
                            json.dumps(data, ensure_ascii=False, indent=2),
                        )
                    if stage_name == StageName.MOL.value and "molecules" in data:
                        for m in data.get("molecules", []):
                            csv_rows.append([
                                task_id,
                                t.image_name,
                                "mol",
                                str(m.get("id", "")),
                                m.get("smiles", ""),
                                m.get("cxsmiles", ""),
                                "confirmed" if m.get("is_confirmed") else "raw",
                            ])
                    if stage_name == StageName.COMPOUND.value and "compounds" in data:
                        for c in data.get("compounds", []):
                            r_str = "; ".join(f"{k}={v}" for k, v in c.get("r_groups", {}).items()) if isinstance(c.get("r_groups"), dict) else ""
                            prop_str = "; ".join(f"{k}={v}" for k, v in c.get("properties", {}).items()) if isinstance(c.get("properties"), dict) else ""
                            compounds_csv_rows.append([
                                task_id,
                                t.image_name,
                                str(c.get("id") or c.get("cmpd_id", "")),
                                c.get("expanded_smiles") or c.get("smiles", ""),
                                c.get("inchikey", ""),
                                str(c.get("formula", "")),
                                str(c.get("mw", "")),
                                r_str,
                                prop_str,
                            ])
            manifest_rows.append(task_record)

        if include_json:
            manifest_str = "\n".join(json.dumps(row, ensure_ascii=False) for row in manifest_rows)
            zip_file.writestr("annotations_manifest.jsonl", manifest_str)

        if include_csv:
            csv_str = "\n".join([",".join([f'"{cell}"' for cell in row]) for row in csv_rows])
            zip_file.writestr("molecules_summary.csv", csv_str)
            if len(compounds_csv_rows) > 1:
                comp_csv_str = "\n".join([",".join([f'"{cell}"' for cell in row]) for row in compounds_csv_rows])
                zip_file.writestr("compounds_expanded.csv", comp_csv_str)

        if include_sdf:
            sdf_text = storage.generate_session_sdf(session_id)
            zip_file.writestr("compounds.sdf", sdf_text or "")

    zip_buffer.seek(0)
    filename = f"session_export_{session_id}.zip"
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/api/sessions/{session_id}/tree", response_model=SessionTreeResponse)
def get_session_tree(session_id: str):
    """Return structured 3-level file tree (Document -> Page -> Entities)"""
    storage = get_storage()
    return build_session_tree(storage, session_id)
