# -*- coding: utf-8 -*-
"""OXR D-FINE Layout Analysis Model Wrapper.

Provides deep-learning layout detection (Chemical Structure, Table, Picture, Text, Caption, etc.)
using PyTorch D-FINE Stage-2 B2 from OXR.
"""

from __future__ import annotations

import logging
import threading
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import cv2
import numpy as np
import torch
from PIL import Image

from .common import BaseDetectionModel, ModelConfig
from .registry import register_detection_model

logger = logging.getLogger(__name__)
_OXR_LOCK = threading.RLock()


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
REPO_OXR_PATH = PROJECT_ROOT / "external" / "OXR" / "services" / "layout_analyze"
REPO_OXR_CKPT = PROJECT_ROOT / "experiments" / "ckpts" / "last.pth"
LEGACY_OXR_REPO_PATH = Path(r"E:\Desktop\WorkPlace\external_projects\OXR\services\layout_analyze")
LEGACY_OXR_CKPT_PATH = Path(r"E:\Desktop\WorkPlace\external_projects\OXR\models\OXR-1.0\layout_analysis\last.pth")

OXR_ID2LABEL: Dict[int, str] = {
    0: "Caption",
    1: "Footnote",
    2: "Formula",
    3: "Text",
    4: "Page-footer",
    5: "Page-header",
    6: "Picture",
    7: "Title",
    8: "Table",
    9: "Code Block",
    10: "Stamp",
    11: "Chemical Structure",
}


def _ensure_oxr_available(extra_repo_path: Optional[str] = None) -> None:
    """Ensure OXR dfine_la package is on sys.path."""
    candidates = []
    if extra_repo_path:
        p = Path(extra_repo_path)
        candidates.append(p if p.is_absolute() else (PROJECT_ROOT / p))
    env_path = os.getenv("OXR_REPO_PATH")
    if env_path:
        p = Path(env_path)
        candidates.append(p if p.is_absolute() else (PROJECT_ROOT / p))
    candidates.append(REPO_OXR_PATH)
    candidates.append(PROJECT_ROOT / "external" / "OXR")
    candidates.append(LEGACY_OXR_REPO_PATH)

    for p in candidates:
        if p.exists() and (p / "dfine_la").exists():
            p_str = str(p.resolve())
            if p_str not in sys.path:
                sys.path.insert(0, p_str)
            return

    raise ImportError(
        f"Cannot find OXR layout_analyze package. Looked in: {[str(c) for c in candidates]}. "
        "Please ensure OXR layout_analyze is installed or clone https://github.com/SoMarkAI/OXR into external/OXR."
    )


def _to_rgb_array(img: Union[str, Path, Image.Image, np.ndarray]) -> np.ndarray:
    """Normalize input into an RGB HWC uint8 numpy array."""
    if isinstance(img, (str, Path)):
        p = Path(img)
        if not p.exists():
            raise FileNotFoundError(f"Image file not found: {p}")
        bgr = cv2.imread(str(p.resolve()), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"Failed to read image via cv2: {p}")
        return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    if isinstance(img, Image.Image):
        return np.array(img.convert("RGB"), dtype=np.uint8)
    if isinstance(img, np.ndarray):
        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
        if img.ndim == 3:
            if img.shape[2] == 4:
                return cv2.cvtColor(img, cv2.COLOR_RGBA2RGB)
            if img.shape[2] == 3:
                # Default assume BGR if coming from OpenCV pipeline
                return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    raise TypeError(f"Unsupported image type: {type(img)}")


@register_detection_model("oxr_dfine", "oxr_layout", "dfine_layout")
class OXRLayoutModel(BaseDetectionModel):
    """Production layout analysis wrapper for OXR D-FINE Stage-2 B2."""

    def __init__(self, config: ModelConfig) -> None:
        super().__init__(config)
        self.model = None
        self.device = torch.device(
            config.device
            if config.device in ("cpu", "cuda") or str(config.device).startswith("cuda:")
            else ("cuda:0" if torch.cuda.is_available() else "cpu")
        )
        ep = config.extra_params or {}
        self.conf_threshold: float = float(ep.get("conf_threshold", 0.25))
        self.image_size: int = int(ep.get("image_size", 960))

    @classmethod
    def load_model(cls, config: ModelConfig) -> "OXRLayoutModel":
        instance = cls(config)
        ep = config.extra_params or {}
        _ensure_oxr_available(ep.get("oxr_repo_path"))

        from dfine_la.model import load_model as dfine_load_model

        ckpt_path = config.model_path
        resolved_ckpt = None
        if ckpt_path:
            p = Path(ckpt_path)
            cand = p if p.is_absolute() else (PROJECT_ROOT / p)
            if cand.exists():
                resolved_ckpt = str(cand.resolve())

        if not resolved_ckpt:
            env_ckpt = os.getenv("OXR_DFINE_PATH")
            if env_ckpt:
                p = Path(env_ckpt)
                cand = p if p.is_absolute() else (PROJECT_ROOT / p)
                if cand.exists():
                    resolved_ckpt = str(cand.resolve())

        if not resolved_ckpt and REPO_OXR_CKPT.exists():
            resolved_ckpt = str(REPO_OXR_CKPT.resolve())
        elif not resolved_ckpt and LEGACY_OXR_CKPT_PATH.exists():
            resolved_ckpt = str(LEGACY_OXR_CKPT_PATH.resolve())

        if not resolved_ckpt:
            raise FileNotFoundError(
                f"OXR D-FINE checkpoint not found (looked for: {ckpt_path}, {REPO_OXR_CKPT}). "
                "Please download last.pth into experiments/ckpts/ or install via "
                "'python -m markushreco.cli assets install oxr_layout'."
            )
        ckpt_path = resolved_ckpt

        logger.info("Loading OXR D-FINE model from %s on %s...", ckpt_path, instance.device)
        instance.model = dfine_load_model(
            ckpt_path,
            device=instance.device,
            num_classes=12,
            image_size=instance.image_size,
        )
        instance.is_ready = True
        logger.info("OXR D-FINE layout model loaded successfully.")
        return instance

    def predict(
        self,
        images: Union[str, Path, Image.Image, np.ndarray, List[Any]],
        conf_threshold: Optional[float] = None,
        **kwargs: Any,
    ) -> List[List[Dict[str, Any]]]:
        with _OXR_LOCK:
            if not self.is_ready or self.model is None:
                raise RuntimeError("OXRLayoutModel is not loaded. Call load_model() first.")
    
            if not isinstance(images, list):
                input_list = [images]
            else:
                input_list = list(images)
    
            if not input_list:
                return []
    
            conf_thresh = conf_threshold if conf_threshold is not None else self.conf_threshold
            rgb_images = [_to_rgb_array(img) for img in input_list]
    
            from dfine_la.preprocess import preprocess_images
    
            batch, orig_sizes = preprocess_images(rgb_images, image_size=self.image_size)
            batch = batch.to(self.device)
            orig_sizes = orig_sizes.to(self.device)
    
            with torch.no_grad():
                labels_batch, boxes_batch, scores_batch = self.model(batch, orig_sizes)
    
            labels_np = labels_batch.cpu().numpy()
            boxes_np = boxes_batch.cpu().numpy()
            scores_np = scores_batch.cpu().numpy()
    
            results: List[List[Dict[str, Any]]] = []
            for i, rgb_img in enumerate(rgb_images):
                h, w = rgb_img.shape[:2]
                img_labels = labels_np[i]
                img_boxes = boxes_np[i]
                img_scores = scores_np[i]
    
                keep = img_scores >= conf_thresh
                filtered_labels = img_labels[keep]
                filtered_boxes = img_boxes[keep]
                filtered_scores = img_scores[keep]
    
                detected_boxes: List[Dict[str, Any]] = []
                for lab_id, box, sco in zip(filtered_labels, filtered_boxes, filtered_scores):
                    cid = int(lab_id)
                    lname = OXR_ID2LABEL.get(cid, f"Class_{cid}")
                    x1 = int(round(float(max(0, min(w, box[0])))))
                    y1 = int(round(float(max(0, min(h, box[1])))))
                    x2 = int(round(float(max(0, min(w, box[2])))))
                    y2 = int(round(float(max(0, min(h, box[3])))))
                    if x2 <= x1 or y2 <= y1:
                        continue
                    detected_boxes.append({
                        "bbox": [x1, y1, x2, y2],
                        "label": lname,
                        "score": float(sco),
                        "class_id": cid,
                    })
                results.append(detected_boxes)
    
            return results
    
        @staticmethod
        def visualize(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs: Any) -> np.ndarray:
            from markushreco.core.utils.visualize import visualize_boxes
            return visualize_boxes(image, prediction, **kwargs)
    
        def release(self) -> None:
            """Release PyTorch model weights and free GPU memory."""
            if self.model is not None:
                del self.model
                self.model = None
            self.is_ready = False
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
            logger.info("OXRLayoutModel unloaded and GPU memory released.")
