# -*- coding: utf-8 -*-
"""
Decoupled Granular Pipeline Operations Router.
Exposes atomic, single-responsibility batch endpoints:
  1. batch-moldet: Pure MolDet batch screening across all pages -> 0-mol pages triaged to storage box.
  2. batch-layout: Pure document layout analysis (detecting tables, figures, texts; strictly NO OCR-rec).
  3. extract-pdf-text: High-speed PyMuPDF digital text extraction (< 1ms/page).
  4. batch-ocsr: Batch molecular structure recognition on molecule crops via MolScribe.
  5. batch-compound: Compound matrix alignment and Markush core expansion.
  6. run-full-flow: Phased sequential orchestrator executing the decoupled steps.
"""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import cv2
import numpy as np
from fastapi import APIRouter, HTTPException

from markushreco.api import (
    assemble_compounds,
    detect_layout_boxes_batch,
    detect_molecules_batch,
    extract_pdf_digital_text,
    filter_text_blocks_by_mol_boxes,
    recognize_molecule_batch,
)
from tools.pipeline_annotator.backend.deps import get_engine, get_storage
from tools.pipeline_annotator.backend.path_utils import safe_imread, safe_imwrite
from tools.pipeline_annotator.backend.pdf_utils import ensure_page_image_ready, resolve_source_pdf
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus

router = APIRouter()
log = logging.getLogger(__name__)


def _resolve_task_source_pdf(task: Dict[str, Any], storage: Any) -> Optional[str]:
    """Resolve the original PDF absolute path for a task."""
    src_doc = task.get("source_doc") or ""
    if not src_doc.lower().endswith(".pdf"):
        return None
    session_id = task.get("session_id")
    if not session_id:
        return None
    session = storage.get_session(session_id)
    if not session:
        return None

    direct_path = task.get("source_doc_path")
    if direct_path and Path(direct_path).exists():
        return str(Path(direct_path).resolve())

    input_path = getattr(session, "input_path", None)
    if input_path:
        cand = Path(input_path)
        if cand.is_file() and (cand.name == src_doc or cand.suffix.lower() == ".pdf") and cand.exists():
            return str(cand.resolve())
        elif cand.is_dir():
            cand_f = cand / src_doc
            if cand_f.exists():
                return str(cand_f.resolve())

    input_paths = getattr(session, "input_paths", None)
    if input_paths:
        for p in input_paths:
            cand = Path(p)
            if cand.name == src_doc and cand.exists():
                return str(cand.resolve())
    return None


def _save_and_broadcast(
    storage: Any,
    engine: Any,
    task_id: str,
    session_id: str,
    stage_name: str,
    data: Dict[str, Any],
    extra: Optional[Dict[str, Any]] = None,
):
    """Persist confirmed stage data and emit SSE event."""
    storage.save_stage_data(task_id, stage_name, data, is_confirmed=True)
    storage.update_stage_status(task_id, stage_name, StageStatus.CONFIRMED)
    if engine:
        ev = {"task_id": task_id, "session_id": session_id, "stage": stage_name}
        if extra:
            ev.update(extra)
        engine.broadcast_event("stage_completed", ev)


def _emit_flow_progress(
    engine: Any,
    session_id: str,
    stage_name: str,
    current_page: int,
    total_pages: int,
    status: str = "running",
    extra: Optional[Dict[str, Any]] = None,
):
    """Broadcast fine-grained streaming stage progress to event broker."""
    if not engine:
        return
    ev = {
        "session_id": session_id,
        "stage": stage_name,
        "current_page": current_page,
        "total_pages": total_pages,
        "progress": round((current_page / max(1, total_pages)) * 100, 1),
        "status": status,
    }
    if extra:
        ev.update(extra)
    if hasattr(engine, "event_broker") and hasattr(engine.event_broker, "publish"):
        engine.event_broker.publish("pipeline_progress", ev)
    elif hasattr(engine, "broadcast_event"):
        engine.broadcast_event("pipeline_progress", ev)


@router.post("/api/sessions/{session_id}/pipeline/batch-moldet")

def run_batch_moldet(session_id: str):
    """
    Step 1: Pure MolDet batch screening across all pages.
    Pages with 0 molecules detected are immediately triaged into the storage box.
    Downstream stages will NOT be scheduled for archived pages.
    """
    storage = get_storage()
    engine = get_engine()
    tasks = storage.list_tasks(session_id)
    if not tasks:
        raise HTTPException(status_code=404, detail="No tasks found for session")

    # Filter tasks that need separator screening
    pending_tasks = [t for t in tasks if not t.is_archived]
    if not pending_tasks:
        return {"status": "ok", "total": len(tasks), "processed": 0, "active": 0, "archived": 0}

    # Pages are rasterized on demand: with streaming ingestion the PNG does not
    # exist yet, so hand the renderer the source PDF instead of waiting 5 s for a
    # file that will never appear.
    valid_tasks = []
    valid_paths = []
    for t in pending_tasks:
        p = Path(t.image_path)
        task_dict = storage.get_task(t.id) or {}
        pdf_path = resolve_source_pdf(storage, task_dict)
        page_num = int(task_dict.get("page_index") or 1)
        if ensure_page_image_ready(p, timeout=5.0, pdf_path=pdf_path, page_num=page_num):
            valid_tasks.append(t)
            valid_paths.append(str(p.resolve()))
        else:
            log.warning(f"Batch MolDet skipping unready image: {t.image_path}")

    if not valid_tasks:
        return {"status": "ok", "total": len(tasks), "processed": 0, "active": 0, "archived": 0}

    # Pure YOLO MolDet batch inference (strict mode, no whole-page fallback, zero doc parsing OCR)
    try:
        det_results = detect_molecules_batch(
            valid_paths,
            allow_full_image_fallback=False,
            use_doc_parsing=False,
        )
    except Exception as e_det:
        log.error(f"MolDet batch inference error: {e_det}")
        raise HTTPException(status_code=500, detail=f"MolDet batch detection failed: {e_det}")

    active_count = 0
    archived_count = 0
    now = time.time()
    total_tasks_count = len(valid_tasks)

    for idx, (t, res) in enumerate(zip(valid_tasks, det_results), 1):
        task_id = t.id
        task_dict = storage.get_task(task_id) or {}
        crops_dir = Path(task_dict.get("task_dir", ".")) / "crops"
        crops_dir.mkdir(parents=True, exist_ok=True)
        img_mat = safe_imread(t.image_path)
        ih, iw = img_mat.shape[:2] if img_mat is not None else (1000, 1000)

        raw_boxes = res if isinstance(res, list) else (res.get("boxes", []) if isinstance(res, dict) else [])
        boxes = []
        for i, box in enumerate(raw_boxes):
            bx = [int(round(float(v))) for v in box.get("bbox", [0, 0, 0, 0])]
            x1, y1, x2, y2 = max(0, bx[0]), max(0, bx[1]), min(iw, bx[2]), min(ih, bx[3])
            if x2 <= x1 or y2 <= y1:
                continue
            crop_path = crops_dir / f"mol_{i:02d}.png"
            if img_mat is not None:
                safe_imwrite(str(crop_path), img_mat[y1:y2, x1:x2])
            boxes.append({"id": i, "bbox": [x1, y1, x2, y2], "crop_path": str(crop_path.resolve()), "label": f"MOL_{i:02d}", "score": float(box.get("score", 0.95)), "role": "general", "source": "moldet"})

        has_molecules = len(boxes) > 0
        sep_data = {"image_path": t.image_path, "image_size": [iw, ih], "doc_image_path": t.image_path, "boxes": boxes, "molecules_count": len(boxes), "is_confirmed": True, "updated_at": now}
        _save_and_broadcast(storage, engine, task_id, session_id, StageName.SEPARATOR.value, sep_data, {"molecules_count": len(boxes)})

        if not has_molecules:
            storage.set_task_archived(task_id, True)
            archived_count += 1
            if engine:
                engine.broadcast_event("task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": True})
        else:
            active_count += 1

        _emit_flow_progress(engine, session_id, "moldet", idx, total_tasks_count, status="running", extra={"task_id": task_id, "boxes_count": len(boxes)})

    _emit_flow_progress(engine, session_id, "moldet", total_tasks_count, total_tasks_count, status="completed")

    return {
        "status": "ok",
        "session_id": session_id,
        "total_screened": total_tasks_count,
        "active_with_molecules": active_count,
        "archived_to_storage_box": archived_count,
    }



@router.post("/api/sessions/{session_id}/pipeline/batch-layout")
def run_batch_layout(session_id: str):
    """Step 2: Pure document layout analysis (detecting tables, figures, texts; NO OCR-rec)."""
    storage, engine = get_storage(), get_engine()
    tasks = storage.list_tasks(session_id)
    active_tasks = [t for t in tasks if not t.is_archived]
    if not active_tasks:
        return {"status": "ok", "processed": 0, "total_tables": 0, "total_figures": 0}

    valid_tasks, valid_paths = [], []
    for t in active_tasks:
        p = Path(t.image_path)
        if p.exists() and p.stat().st_size > 0:
            valid_tasks.append(t)
            valid_paths.append(str(p.resolve()))

    try:
        layouts = detect_layout_boxes_batch(valid_paths)
    except Exception as e_lay:
        log.error(f"Batch layout detection error: {e_lay}")
        raise HTTPException(status_code=500, detail=f"Batch layout detection failed: {e_lay}")

    total_tables, total_figures = 0, 0
    tot = len(valid_tasks)
    for idx, (t, layout) in enumerate(zip(valid_tasks, layouts), 1):
        task_id = t.id
        regions, reg_id = [], 0
        for tbl in layout.tables:
            bx = tbl.get("bbox", [0, 0, layout.width, layout.height])
            regions.append({
                "id": reg_id, "category": "table", "bbox": bx,
                "polygon": [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]],
                "text": "", "table_html": tbl.get("html", ""), "table_md": tbl.get("markdown", ""),
                "score": float(tbl.get("score", 1.0)), "linked_mol_id": None,
            })
            reg_id += 1
            total_tables += 1

        for fig in layout.figures:
            bx = fig.get("bbox", [0, 0, layout.width, layout.height])
            regions.append({
                "id": reg_id, "category": "figure", "bbox": bx,
                "polygon": fig.get("polygon") or [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]],
                "score": float(fig.get("score", 0.95)), "linked_mol_id": None,
            })
            reg_id += 1
            total_figures += 1

        layout_data = {"image_path": t.image_path, "image_size": [layout.width, layout.height], "regions": regions, "is_confirmed": True}
        _save_and_broadcast(storage, engine, task_id, session_id, StageName.DOC_LAYOUT.value, layout_data)
        _emit_flow_progress(engine, session_id, "layout", idx, tot, status="running", extra={"task_id": task_id, "regions": len(regions)})

    _emit_flow_progress(engine, session_id, "layout", tot, tot, status="completed")
    return {"status": "ok", "processed_tasks": len(valid_tasks), "total_tables": total_tables, "total_figures": total_figures}


@router.post("/api/sessions/{session_id}/pipeline/extract-pdf-text")
def run_pdf_text_extraction(session_id: str):
    """Step 3: Native PDF Digital Text Extraction using PyMuPDF (< 1ms/page)."""
    storage, engine = get_storage(), get_engine()
    tasks = storage.list_tasks(session_id)
    active_tasks = [t for t in tasks if not t.is_archived]
    if not active_tasks:
        return {"status": "ok", "processed": 0, "extracted": 0}

    extracted_count = 0
    tot = len(active_tasks)
    for idx, t in enumerate(active_tasks, 1):
        task_id = t.id
        task_dict = storage.get_task(task_id) or {}
        pdf_path = _resolve_task_source_pdf(task_dict, storage)
        if not pdf_path or not Path(pdf_path).exists():
            _emit_flow_progress(engine, session_id, "pdf_text", idx, tot, status="running")
            continue

        page_index = int(task_dict.get("page_index", 1))
        sep_data = storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True) or {}
        mol_bboxes = [b.get("bbox", []) for b in sep_data.get("boxes", [])]
        img_mat = safe_imread(t.image_path)
        ih, iw = img_mat.shape[:2] if img_mat is not None else (1000, 1000)

        try:
            pdf_res = extract_pdf_digital_text(pdf_path, page_index, image_size=(iw, ih))
            if pdf_res.get("has_digital_text"):
                clean_blocks = filter_text_blocks_by_mol_boxes(pdf_res.get("text_blocks", []), mol_bboxes)
                layout_data = storage.load_stage_data(task_id, StageName.DOC_LAYOUT.value, prefer_confirmed=True) or {}
                regions = list(layout_data.get("regions", []))
                start_id = len(regions)
                for b in clean_blocks:
                    bx = b.get("bbox", [0, 0, iw, ih])
                    regions.append({
                        "id": start_id, "category": "text", "bbox": bx,
                        "polygon": [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]],
                        "text": b.get("text", ""), "score": 1.0, "linked_mol_id": None,
                    })
                    start_id += 1

                full_text = "\n\n".join(r["text"] for r in regions if r.get("text"))
                doc_data = {"image_path": t.image_path, "image_size": [iw, ih], "regions": regions, "full_text": full_text, "is_confirmed": True}
                _save_and_broadcast(storage, engine, task_id, session_id, StageName.DOC.value, doc_data)
                extracted_count += 1
        except Exception as e_pdf:
            log.error(f"Failed digital text extraction for {task_id}: {e_pdf}")
            raise HTTPException(status_code=500, detail=f"PDF digital text extraction failed for {task_id}: {e_pdf}")
        _emit_flow_progress(engine, session_id, "pdf_text", idx, tot, status="running", extra={"task_id": task_id})

    _emit_flow_progress(engine, session_id, "pdf_text", tot, tot, status="completed")
    return {"status": "ok", "processed_tasks": len(active_tasks), "digital_text_extracted": extracted_count}


@router.post("/api/sessions/{session_id}/pipeline/batch-ocsr")
def run_batch_ocsr(session_id: str):
    """Step 4: Batch Molecular Structure Recognition via MolScribe on detected molecule crops."""
    storage, engine = get_storage(), get_engine()
    tasks = storage.list_tasks(session_id)
    active_tasks = [t for t in tasks if not t.is_archived]
    if not active_tasks:
        return {"status": "ok", "processed": 0, "molecules": 0}

    crop_entries = []
    for t in active_tasks:
        sep_data = storage.load_stage_data(t.id, StageName.SEPARATOR.value, prefer_confirmed=True) or {}
        for b in sep_data.get("boxes", []):
            cp = b.get("crop_path")
            if cp and Path(cp).exists():
                crop_entries.append({"task_id": t.id, "box": b, "crop_path": cp})

    if not crop_entries:
        _emit_flow_progress(engine, session_id, "ocsr", 0, len(active_tasks), status="completed")
        return {"status": "ok", "processed": len(active_tasks), "molecules": 0}

    crops_to_run = [e["crop_path"] for e in crop_entries]
    try:
        rec_mols = recognize_molecule_batch(crops_to_run)
    except Exception as e_rec:
        log.error(f"Batch MolScribe recognition error: {e_rec}")
        raise HTTPException(status_code=500, detail=f"MolScribe recognition failed: {e_rec}")

    task_molecules: Dict[str, List[Dict[str, Any]]] = {}
    for entry, mol_pred in zip(crop_entries, rec_mols):
        tid = entry["task_id"]
        if tid not in task_molecules:
            task_molecules[tid] = []
        b = entry["box"]
        smi = mol_pred.get("smiles", "") if hasattr(mol_pred, "get") else getattr(mol_pred, "smiles", "")
        cx_smi = mol_pred.get("cxsmiles", smi) if hasattr(mol_pred, "get") else getattr(mol_pred, "cxsmiles", smi)
        score_val = mol_pred.get("confidence") if hasattr(mol_pred, "get") else 0.90
        try:
            score_f = float(score_val or 0.90)
        except Exception:
            score_f = 0.90

        mol_dict = {
            "mol_id": b.get("label", f"MOL_{len(task_molecules[tid]):02d}"),
            "bbox": b.get("bbox", [0, 0, 0, 0]),
            "role": b.get("role", "general"),
            "crop_path": entry["crop_path"],
            "smiles": smi or "",
            "cxsmiles": cx_smi or smi or "",
            "score": score_f,
        }
        task_molecules[tid].append(mol_dict)

    total_mols = 0
    tot_tasks = len(task_molecules)
    for idx, (tid, mols) in enumerate(task_molecules.items(), 1):
        mol_data = {"molecules": mols, "is_confirmed": True}
        _save_and_broadcast(storage, engine, tid, session_id, StageName.MOL.value, mol_data, {"count": len(mols)})
        total_mols += len(mols)
        _emit_flow_progress(engine, session_id, "ocsr", idx, tot_tasks, status="running", extra={"task_id": tid, "count": len(mols)})

    _emit_flow_progress(engine, session_id, "ocsr", tot_tasks, tot_tasks, status="completed", extra={"molecules": total_mols})
    return {"status": "ok", "processed_tasks": tot_tasks, "recognized_molecules": total_mols}


@router.post("/api/sessions/{session_id}/pipeline/batch-compound")
def run_batch_compound(session_id: str):
    """Step 5: Compound matrix expansion on active tasks."""
    from tools.pipeline_annotator.backend.adapters_impl.compound import CompoundAdapter
    storage, engine = get_storage(), get_engine()
    tasks = storage.list_tasks(session_id)
    active_tasks = [t for t in tasks if not t.is_archived]
    if not active_tasks:
        return {"status": "ok", "processed": 0}

    adapter = CompoundAdapter()
    processed_count = 0
    tot = len(active_tasks)
    for idx, t in enumerate(active_tasks, 1):
        mol_data = storage.load_stage_data(t.id, StageName.MOL.value, prefer_confirmed=True) or {}
        doc_data = storage.load_stage_data(t.id, StageName.DOC.value, prefer_confirmed=True) or {}
        mols = mol_data.get("molecules", [])
        if mols:
            try:
                cmp_res = adapter.run(mol_data, doc_data)
                _save_and_broadcast(storage, engine, t.id, session_id, StageName.COMPOUND.value, cmp_res)
                processed_count += 1
            except Exception as e_cmp:
                log.error(f"Compound expansion error for {t.id}: {e_cmp}")
                raise HTTPException(status_code=500, detail=f"Compound expansion failed for {t.id}: {e_cmp}")
        _emit_flow_progress(engine, session_id, "compound", idx, tot, status="running", extra={"task_id": t.id})

    _emit_flow_progress(engine, session_id, "compound", tot, tot, status="completed")
    return {"status": "ok", "processed_tasks": processed_count}


@router.post("/api/sessions/{session_id}/pipeline/run-full-flow")
def run_full_flow(session_id: str):
    """Sequential Full Pipeline Execution with streaming progress."""
    engine = get_engine()
    steps = [
        ("moldet", run_batch_moldet),
        ("layout", run_batch_layout),
        ("pdf_text", run_pdf_text_extraction),
        ("ocsr", run_batch_ocsr),
        ("compound", run_batch_compound),
    ]
    summary = {}
    total_steps = len(steps)
    for idx, (name, fn) in enumerate(steps, 1):
        _emit_flow_progress(engine, session_id, "full_flow", idx - 1, total_steps, status="running", extra={"current_step": name})
        summary[name] = fn(session_id)
        _emit_flow_progress(engine, session_id, "full_flow", idx, total_steps, status="running", extra={"completed_step": name})

    _emit_flow_progress(engine, session_id, "full_flow", total_steps, total_steps, status="completed")
    return {
        "status": "ok",
        "session_id": session_id,
        "summary": {
            "step1_moldet": summary.get("moldet"),
            "step2_layout": summary.get("layout"),
            "step3_pdf_text": summary.get("pdf_text"),
            "step4_ocsr": summary.get("ocsr"),
            "step5_compound": summary.get("compound"),
        },
    }
