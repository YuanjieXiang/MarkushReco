"""
Chemical Local Atom Patch Re-OCR Module
Provides localized region-of-interest (ROI) text recognition for individual atom labels.
"""

import base64
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import cv2
from fastapi import APIRouter
import numpy as np
from pydantic import BaseModel

from markushreco.vision.models import model_loader

from tools.pipeline_annotator.backend.adapters_impl.common import normalize_atom_dict
from tools.pipeline_annotator.backend.deps import get_storage
from tools.pipeline_annotator.backend.path_utils import safe_imread

router = APIRouter()
log = logging.getLogger(__name__)


class ReocrAtomPatchRequest(BaseModel):
    task_id: Optional[str] = None
    image_path: Optional[str] = None
    crop_box: List[float]
    image_base64: Optional[str] = None


@router.post("/api/chem/reocr-atom-patch")
def reocr_atom_patch_api(req: ReocrAtomPatchRequest) -> Dict[str, Any]:
    """Local atom ROI re-recognition API: crops target ROI, executes OCR, and normalizes into standard atom structure"""
    img = None
    if req.image_base64:
        try:
            b64_str = req.image_base64
            if "," in b64_str:
                b64_str = b64_str.split(",", 1)[1]
            img_bytes = base64.b64decode(b64_str)
            img_arr = np.frombuffer(img_bytes, dtype=np.uint8)
            img = cv2.imdecode(img_arr, cv2.IMREAD_COLOR)
        except Exception as e:
            log.warning(f"Failed to decode image_base64: {e}")

    if img is None and req.image_path:
        p = Path(req.image_path)
        if p.exists():
            img = safe_imread(p)

    if img is None and req.task_id:
        try:
            storage = get_storage()
            task = storage.get_task(req.task_id)
            if task and task.get("image_path"):
                tp = Path(task["image_path"])
                if tp.exists():
                    img = safe_imread(tp)
        except Exception as e:
            log.warning(f"Failed to load image from task_id {req.task_id}: {e}")

    if img is None or getattr(img, "size", 0) == 0:
        return {"success": False, "error": "Image not found or could not be loaded", "recognized_text": "", "atom": {}}

    h, w = img.shape[:2]
    if not req.crop_box or len(req.crop_box) < 4:
        return {"success": False, "error": "Invalid crop_box: must contain 4 coordinates", "recognized_text": "", "atom": {}}

    c0, c1, c2, c3 = [float(v) for v in req.crop_box[:4]]
    if 0.0 <= c0 <= 1.0 and 0.0 <= c1 <= 1.0 and 0.0 <= c2 <= 1.0 and 0.0 <= c3 <= 1.0 and max(c2, c3) <= 1.0:
        c0, c2 = c0 * w, c2 * w
        c1, c3 = c1 * h, c3 * h

    if c2 <= c0 and c2 > 0:
        c2 = c0 + c2
    if c3 <= c1 and c3 > 0:
        c3 = c1 + c3

    x1 = max(0, min(w - 1, int(round(min(c0, c2)))))
    x2 = max(0, min(w, int(round(max(c0, c2)))))
    y1 = max(0, min(h - 1, int(round(min(c1, c3)))))
    y2 = max(0, min(h, int(round(max(c1, c3)))))

    if x2 <= x1 or y2 <= y1:
        return {"success": False, "error": "Invalid crop box geometry", "recognized_text": "", "atom": {}}

    crop = img[y1:y2, x1:x2]
    if crop is None or crop.size == 0:
        return {"success": False, "error": "Empty crop ROI", "recognized_text": "", "atom": {}}

    try:
        pad_crop = cv2.copyMakeBorder(crop, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=[255, 255, 255])
    except Exception:
        pad_crop = crop

    recognized_text = ""
    try:
        text_rec = model_loader.get_text_rec()
        if text_rec is not None:
            out = text_rec.predict([pad_crop])
            if out and isinstance(out, list) and len(out) > 0:
                p_list = out[0].get("parsing_res_list", [])
                if p_list:
                    recognized_text = str(p_list[0].get("content", "")).strip()

            if not recognized_text and hasattr(text_rec, "model") and hasattr(text_rec.model, "predict"):
                try:
                    out2 = text_rec.model.predict(input=pad_crop)
                    if out2 and len(out2) > 0:
                        first = out2[0]
                        if isinstance(first, dict):
                            recognized_text = str(first.get("rec_text", "")).strip()
                        elif hasattr(first, "rec_text"):
                            recognized_text = str(first.rec_text).strip()
                except Exception:
                    pass
    except Exception as e:
        log.exception(f"reocr-atom-patch text_rec error: {e}")

    atom_dict = {"symbol": recognized_text or "C", "label": None, "charge": 0}
    atom_dict = normalize_atom_dict(atom_dict)

    return {
        "success": True,
        "recognized_text": recognized_text,
        "atom": {
            "symbol": atom_dict.get("symbol", "C"),
            "label": atom_dict.get("label", None),
            "charge": int(atom_dict.get("charge", 0)),
        },
    }
