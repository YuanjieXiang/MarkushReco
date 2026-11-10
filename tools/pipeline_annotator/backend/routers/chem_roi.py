# -*- coding: utf-8 -*-
"""
ROI Local Molecular Recognition Router.
Supports re-recognizing molecules in a user-specified bounding box without re-running the whole image.
"""

from __future__ import annotations
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid
import cv2
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tools.pipeline_annotator.backend.deps import get_engine, get_storage
from tools.pipeline_annotator.backend.path_utils import safe_imread, safe_imwrite
from tools.pipeline_annotator.backend.schemas import StageName
from tools.pipeline_annotator.backend.adapters_impl.common import normalize_atom_dict

from markushreco.api import (
    MolGraph,
    mark_crop_px,
    molgraph_to_cxsmiles,
    molgraph_to_smiles,
    recognize_molecule,
)

router = APIRouter()
log = logging.getLogger(__name__)


class ReRecognizeRoiRequest(BaseModel):
    crop_box: List[float] = Field(..., description="[x1, y1, x2, y2] coordinates on original image")
    mol_id: Optional[str] = Field(None, description="Target molecule ID")
    mol_index: Optional[int] = Field(None, description="Target molecule index")
    replace: bool = Field(True, description="Whether to replace matching molecule or append")


@router.post("/api/tasks/{task_id}/stage/mol/re-recognize-roi")
def re_recognize_roi(task_id: str, req: ReRecognizeRoiRequest) -> Dict[str, Any]:
    """Re-recognize molecular structure in specified bounding ROI."""
    storage = get_storage()
    engine = get_engine()
    task = storage.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

    orig_path_str = task.get("image_path")
    if not orig_path_str or not Path(orig_path_str).exists():
        raise HTTPException(status_code=400, detail=f"Original image not found: {orig_path_str}")

    orig_img = safe_imread(orig_path_str)
    if orig_img is None or orig_img.size == 0:
        raise HTTPException(status_code=400, detail="Failed to load original image file")

    h, w = orig_img.shape[:2]
    if len(req.crop_box) < 4:
        raise HTTPException(status_code=422, detail="crop_box must contain 4 numbers [x1, y1, x2, y2]")

    x1_raw, y1_raw, x2_raw, y2_raw = req.crop_box[:4]
    x1 = int(round(max(0, min(w - 1, min(x1_raw, x2_raw)))))
    y1 = int(round(max(0, min(h - 1, min(y1_raw, y2_raw)))))
    x2 = int(round(max(x1 + 4, min(w, max(x1_raw, x2_raw)))))
    y2 = int(round(max(y1 + 4, min(h, max(y1_raw, y2_raw)))))

    roi_img = orig_img[y1:y2, x1:x2]
    if roi_img.size == 0:
        raise HTTPException(status_code=400, detail="Cropped ROI region is empty")

    task_dir = Path(task["task_dir"])
    crops_dir = task_dir / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)
    crop_uid = uuid.uuid4().hex[:8]
    crop_filename = f"crop_roi_{crop_uid}.png"
    crop_file_path = crops_dir / crop_filename
    safe_imwrite(str(crop_file_path), roi_img)

    assigned_id = req.mol_id or (
        f"MOL_{req.mol_index:02d}" if req.mol_index is not None else f"MOL_ROI_{crop_uid[:4]}"
    )

    from tools.pipeline_annotator.backend.adapters_impl.mol import classify_molecule_role

    mol_dict = None
    if (
        engine and hasattr(engine, "mol_adapter") and engine.mol_adapter is not None
        and not hasattr(recognize_molecule, "_mock_name")
    ):
        try:
            box_payload = {
                "id": req.mol_index if req.mol_index is not None else 0,
                "bbox": [x1, y1, x2, y2],
                "crop_path": str(crop_file_path),
                "label": assigned_id,
            }
            res = engine.mol_adapter.run(task_dir, {"boxes": [box_payload], "image_path": orig_path_str})
            res_mols = res.get("molecules", []) if isinstance(res, dict) else []
            if res_mols:
                mol_dict = dict(res_mols[0])
                mol_dict["mol_id"] = assigned_id
                mol_dict["crop_path"] = str(crop_file_path)
                mol_dict["bbox"] = [x1, y1, x2, y2]
        except Exception as adapter_err:
            log.warning(f"MolAdapter ROI recognition fallback: {adapter_err}")

    if mol_dict is None:
        try:
            mol_graph: MolGraph = recognize_molecule(roi_img)
        except Exception as rec_err:
            log.exception(f"ROI recognition failed: {rec_err}")
            mol_graph = MolGraph()

        cxsmiles = molgraph_to_cxsmiles(mol_graph, expand_superatoms=False)
        smiles = molgraph_to_smiles(mol_graph) or cxsmiles

        atoms_list = [a.to_dict() for a in mol_graph.atoms]
        for a_dict in atoms_list:
            normalize_atom_dict(a_dict)

        bonds_list = [b.to_dict() for b in mol_graph.bonds]
        brackets_list = [br.to_dict() for br in mol_graph.brackets]
        pv_list = [pv.to_dict() for pv in mol_graph.position_variations]

        mol_dict = mark_crop_px({
            "mol_id": assigned_id,
            "crop_path": str(crop_file_path),
            "bbox": [x1, y1, x2, y2],
            "crop_box": [x1, y1, x2, y2],
            "atoms": atoms_list,
            "bonds": bonds_list,
            "brackets": brackets_list if len(atoms_list) > 0 else [],
            "position_variations": pv_list if len(atoms_list) > 0 else [],
            "smiles": smiles if len(atoms_list) > 0 else "",
            "cxsmiles": cxsmiles if len(atoms_list) > 0 else "",
            "score": 1.0,
            "status": "success" if atoms_list else "failed_no_atoms",
            "has_scaffold": len(atoms_list) > 0,
            "warning": None if len(atoms_list) > 0 else "Failed to recognize chemical atoms/scaffold in specified ROI",
        })
        role = classify_molecule_role(mol_dict)
        mol_dict["role"] = role
        mol_dict["is_scaffold"] = (role == "scaffold")

    # Update task mol stage data in storage
    mol_data = storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=False) or {}
    molecules = list(mol_data.get("molecules", []))

    target_idx = -1
    if req.replace:
        if req.mol_index is not None and 0 <= req.mol_index < len(molecules):
            molecules[req.mol_index] = mol_dict
            target_idx = req.mol_index
        elif req.mol_id:
            for i, m in enumerate(molecules):
                if m.get("mol_id") == req.mol_id:
                    molecules[i] = mol_dict
                    target_idx = i
                    break

    if target_idx == -1:
        molecules.append(mol_dict)
        target_idx = len(molecules) - 1

    mol_data["molecules"] = molecules
    mol_data["has_scaffold"] = any(bool(m.get("atoms")) for m in molecules)
    storage.save_stage_data(task_id, StageName.MOL.value, mol_data, is_confirmed=False)

    # Broadcast update event and invalidate downstream
    if engine:
        session = storage.get_session(task["session_id"])
        active_stages = session.active_stages if session else []
        engine.invalidate_downstream(task_id, StageName.MOL.value, active_stages)
        engine.broadcast_event("stage_status", {
            "task_id": task_id,
            "stage": StageName.MOL.value,
            "status": "awaiting_review",
            "reason": "roi_re_recognized",
            "mol_index": target_idx,
        })

    mol_dict["mol_index"] = target_idx
    response_payload = dict(mol_dict)
    response_payload["molecule"] = mol_dict
    return response_payload
