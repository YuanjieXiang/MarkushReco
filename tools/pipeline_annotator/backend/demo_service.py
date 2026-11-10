# -*- coding: utf-8 -*-
"""Execution service for guest demo single-image recognition powered by MolAdapter."""

from __future__ import annotations

import logging
from pathlib import Path
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import cv2
from fastapi import HTTPException, status
import numpy as np
import torch

from markushreco.api import detection, recognize_text_crops_batch
from markushreco.chemistry.visualization.depict_engine import render_markush_structure
from markushreco.core.utils.geometry import expand_bbox_for_crop
from tools.pipeline_annotator.backend.demo_schemas import DemoBox, DemoResult, DemoStats

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_DIMENSION = 4096
_gpu_semaphore = threading.BoundedSemaphore(1)
_mol_adapter: Optional[Any] = None
_is_warmed: bool = False


def get_mol_adapter() -> Any:
    """Lazy-load and cache MolAdapter singleton for demo service."""
    global _mol_adapter
    if _mol_adapter is None:
        from tools.pipeline_annotator.backend.adapters import MolAdapter
        _mol_adapter = MolAdapter()
    return _mol_adapter


def warmup_models_async() -> None:
    """Asynchronously pre-warm deep learning and OCR models into GPU memory at startup."""
    def _warm() -> None:
        global _is_warmed
        try:
            log.info("Demo GPU model pre-warming started in background thread...")
            t0 = time.time()
            get_mol_adapter()
            dummy = np.full((128, 128, 3), 255, dtype=np.uint8)
            detection.detect_obbs(dummy)
            recognize_text_crops_batch([dummy])
            _is_warmed = True
            log.info("Demo GPU models successfully pre-warmed in %.2fs", time.time() - t0)
        except Exception as e:
            log.warning("Demo model background warmup warning: %s", e)

    th = threading.Thread(target=_warm, daemon=True, name="demo_model_warmup")
    th.start()


def get_demo_system_info() -> Dict[str, Any]:
    """Return runtime hardware device, occupancy, and pre-warm status."""
    has_cuda = torch.cuda.is_available()
    device_name = torch.cuda.get_device_name(0) if has_cuda else "CPU"
    is_busy = _gpu_semaphore._value == 0
    return {
        "device": "cuda:0" if has_cuda else "cpu",
        "device_name": device_name,
        "busy": is_busy,
        "warmed": _is_warmed,
        "version": "1.0.0",
        "models": {
            "recognition": "MolScribe-Markush (swin_base)",
            "detector": "BracketText-OBB (yolo_obb_v2)",
            "ocr": "PaddleOCRv6 ONNX",
        },
    }


def extract_r_groups_from_mol(mol: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract substituent labels, attachment points, and floating ring variations."""
    r_groups: List[Dict[str, Any]] = []
    atoms = mol.get("atoms", [])
    for idx, a in enumerate(atoms):
        lbl = str(a.get("label", "") or "").strip()
        sym = str(a.get("symbol", "") or a.get("atom_symbol", "") or "").strip()
        clean_lbl = lbl.strip("[]")
        if clean_lbl and clean_lbl not in ("C", "N", "O", "S", "H", "_AP"):
            r_groups.append({
                "locant": f"Atom #{a.get('id', idx)}",
                "group": clean_lbl,
                "type": "Substituent",
            })
        elif sym in ("*", "[*]") or clean_lbl == "_AP":
            r_groups.append({
                "locant": f"Atom #{a.get('id', idx)}",
                "group": clean_lbl or "*",
                "type": "Attachment Point",
            })

    for pv in mol.get("position_variations", []):
        r_groups.append({
            "locant": f"Anchor #{pv.get('anchor_idx')}",
            "group": pv.get("label") or "Position Variation",
            "type": f"Floating Ring [{','.join(str(x) for x in pv.get('ring_atoms', []))}]",
        })

    for ru in mol.get("repeat_units", []):
        sub = ru.get("subscript_label") or "n"
        inside = ru.get("inside_atoms", [])
        inside_str = ",".join(str(x) for x in inside[:4])
        if len(inside) > 4:
            inside_str += "..."
        r_groups.append({
            "locant": f"Bracket [{inside_str}]",
            "group": f"[{sub}]",
            "type": "Repeat Unit",
        })
    return r_groups


def extract_obbs_with_ocr(cv_img: np.ndarray, raw_obbs: List[Dict[str, Any]]) -> List[DemoBox]:
    """Extract detected OBBs, running OCR on text crops to surface genuine recognized text."""
    h, w = cv_img.shape[:2]
    text_crops: List[np.ndarray] = []
    text_indices: List[int] = []

    # Prepare crops for batch OCR
    for idx, obb in enumerate(raw_obbs):
        cname = obb.get("class_name", "text")
        corners = obb.get("corners", [])
        if cname == "text" and corners:
            xs = [pt[0] for pt in corners]
            ys = [pt[1] for pt in corners]
            xmin, ymin = int(max(0, min(xs))), int(max(0, min(ys)))
            xmax, ymax = int(min(w, max(xs))), int(min(h, max(ys)))
            if xmax > xmin and ymax > ymin:
                c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop(
                    (xmin, ymin, xmax, ymax), (h, w), ratio=0.08, min_pad_px=3
                )
                crop = cv_img[c_ymin:c_ymax, c_xmin:c_xmax]
                if crop.size > 0:
                    text_crops.append(crop)
                    text_indices.append(idx)

    ocr_texts = recognize_text_crops_batch(text_crops) if text_crops else []
    text_map: Dict[int, str] = {idx: txt for idx, txt in zip(text_indices, ocr_texts)}

    boxes: List[DemoBox] = []
    for idx, obb in enumerate(raw_obbs):
        cname = obb.get("class_name", "text")
        corners = obb.get("corners", [])
        bbox = None
        if corners:
            xs = [pt[0] for pt in corners]
            ys = [pt[1] for pt in corners]
            bbox = [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]

        score = round(float(obb.get("conf", 0.9)), 3)
        if cname == "text":
            rec_text = text_map.get(idx, "").strip()
            display_label = rec_text if rec_text else "Text"
            color = "#06b6d4"
            b_type = "substituent"
        else:
            display_label = f"Bracket ({cname.capitalize()})"
            color = "#f59e0b"
            b_type = "bracket"

        boxes.append(
            DemoBox(
                id=f"obb_{idx+1}",
                type=b_type,
                label=display_label,
                score=score,
                bbox=bbox,
                points=[[round(pt[0], 1), round(pt[1], 1)] for pt in corners],
                color=color,
            )
        )
    return boxes


def run_demo_inference(image_bytes: bytes, filename: str) -> DemoResult:
    """Execute high-fidelity single-molecule Markush recognition without redundant detection."""
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Image file exceeds maximum limit of {MAX_UPLOAD_BYTES // (1024 * 1024)}MB",
        )

    acquired = _gpu_semaphore.acquire(blocking=True, timeout=0.1)
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="GPU inference server is currently busy. Please retry in a few seconds.",
            headers={"Retry-After": "5"},
        )

    t0 = time.time()
    temp_dir = tempfile.TemporaryDirectory(prefix="mr_demo_")
    try:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        cv_img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if cv_img is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to decode image bytes into a valid RGB picture",
            )

        h, w = cv_img.shape[:2]
        if max(h, w) > MAX_DIMENSION:
            scale = MAX_DIMENSION / float(max(h, w))
            cv_img = cv2.resize(cv_img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            h, w = cv_img.shape[:2]

        img_id = uuid.uuid4().hex[:10]
        temp_img_path = Path(temp_dir.name) / f"{img_id}.png"
        cv2.imwrite(str(temp_img_path), cv_img)

        # 1. Detect Oriented OBBs and run OCR on text substituents (No redundant molecule detection!)
        raw_obbs = detection.detect_obbs(str(temp_img_path))
        boxes = extract_obbs_with_ocr(cv_img, raw_obbs)

        # 2. Directly feed the single molecule crop to MolAdapter
        adapter = get_mol_adapter()
        target_boxes = [{
            "bbox": [0, 0, w, h],
            "polygon": [[0, 0], [w, 0], [w, h], [0, h]],
            "label": "MOL_00",
            "score": 1.0,
            "class_name": "molecule",
        }]

        task_dir = Path(temp_dir.name) / "task"
        task_dir.mkdir(parents=True, exist_ok=True)
        adapter_res = adapter.run(task_dir, {"boxes": target_boxes, "image_path": str(temp_img_path)})
        mols = adapter_res.get("molecules", [])
        if not mols or not mols[0].get("atoms"):
            from markushreco.pipeline.markush_pipeline import process_markush_images_to_cxsmiles
            cxsmiles_list = process_markush_images_to_cxsmiles([cv_img], [f"{img_id}_{filename}"])
            cxsmiles = cxsmiles_list[0] if cxsmiles_list else ""
            mol_item: Dict[str, Any] = {"atoms": [], "bonds": [], "brackets": [], "position_variations": [], "cxsmiles": cxsmiles}
        else:
            mol_item = mols[0]
            cxsmiles = mol_item.get("cxsmiles", "")

        # 3. Render TRUE Markush 2D SVG from full CXSMILES
        svg_2d = ""
        try:
            if cxsmiles:
                svg_2d = render_markush_structure(
                    cxsmiles,
                    mode="standard_2d",
                    size=(480, 360),
                    output_format="svg",
                )
        except Exception as e:
            log.warning("Markush 2D vector depiction warning: %s", e)

        # 4. Build Interactive Molecule Graph & R-Groups
        mol_graph = {
            "atoms": mol_item.get("atoms", []),
            "bonds": mol_item.get("bonds", []),
            "brackets": mol_item.get("brackets", []),
            "position_variations": mol_item.get("position_variations", []),
            "repeat_units": mol_item.get("repeat_units", []),
            "cxsmiles": cxsmiles,
        }
        r_groups = extract_r_groups_from_mol(mol_item)
        core_smiles = cxsmiles.split(" |")[0].strip() if cxsmiles else ""

        elapsed_ms = int((time.time() - t0) * 1000)

        return DemoResult(
            id=img_id,
            title=filename,
            title_en=filename,
            description="Live user-submitted image evaluated via MolScribe-Markush.",
            description_en="Live user-submitted image evaluated via MolScribe-Markush.",
            tags=["User Upload", "Live Inference"],
            cxsmiles=cxsmiles,
            core_smiles=core_smiles,
            core_svg=svg_2d,
            image_width=w,
            image_height=h,
            boxes=boxes,
            mol_graph=mol_graph,
            r_groups=r_groups,
            stats=DemoStats(
                core_count=1,
                variable_groups=len(r_groups),
                inference_time_ms=elapsed_ms,
                device="cuda:0" if torch.cuda.is_available() else "cpu",
            ),
            source="inference",
        )

    except HTTPException:
        raise
    except Exception as e:
        log.error("Demo inference failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Inference error: {str(e)}",
        )
    finally:
        temp_dir.cleanup()
        _gpu_semaphore.release()
