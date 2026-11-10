"""BracketText-OBB -- Unified oriented bounding box detector for molecular structures, text, and brackets.

Unified detection across 3 tasks: bracket_det (brackets/subscripts), attach_det (attachment points), text_det (text/substituents).
Shared single-weight instance saves ~2/3 VRAM, avoiding redundant forward passes via image hash cache.
"""

import threading
from pathlib import Path
from typing import Any, List, Tuple, Union

import cv2
import numpy as np
import torch
from PIL import Image
from ultralytics import YOLO

from markushreco.core.utils.geometry import (  # noqa: F401
    _ensure_cw, _left_of, _line_intersect, _obb_iou, _polygon_area, _signed_area, _sutherland_hodgman,
    ensure_cw, line_intersect, left_of, polygon_area, polygon_containment, polygon_iou, signed_area, sutherland_hodgman,
)
from markushreco.core.utils.visualize import (
    visualize_attach as _draw_attach, visualize_brackets as _draw_brackets, visualize_text as _draw_text,
)
from .common import BaseDetectionModel, ModelConfig, SimpleOBBData, SimpleResults
from .obb_utils import (  # noqa: F401
    _CROSS_CLASS_PRIORITY, _deduplicate_cross_class, _deduplicate_same_class, _get_class_priority,
    deduplicate_cross_class, deduplicate_same_class, get_class_priority,
)
from .registry import register_detection_model

_OBB_LOCK = threading.RLock()

BRACKET_CLASSES = ["left_bracket", "right_bracket", "bracket_subscript"]
ATTACH_CLASSES = ["attach", "cut", "star"]
TEXT_CLASSES = ["text"]

BRACKET_CLS_IDS = [1, 2, 3]
ATTACH_CLS_IDS_MIN = 4
TEXT_CLS_IDS = [0]


from markushreco.core.utils.image_loader import ensure_bgr_image


def _normalize_image_bgr(img: Any) -> np.ndarray:
    """Ensure input image is converted to 3-channel contiguous BGR numpy array."""
    return ensure_bgr_image(img, contiguous=True)


@register_detection_model("bracket_text_obb", "unified_obb_det", "unified_obb")
class UnifiedOBBDetection(BaseDetectionModel):
    """Unified YOLO OBB detector for brackets, attachment points, and text."""

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.model = None

        ep = config.extra_params or {}
        self.imgsz = ep.get("imgsz", 640)
        self.agnostic_nms = ep.get("agnostic_nms", True)
        self.augment = ep.get("augment", False)
        self.verbose = ep.get("verbose", False)
        self.bracket_conf = ep.get("bracket_conf", 0.2)
        self.bracket_iou = ep.get("bracket_iou", 0.4)
        self.attach_conf = ep.get("attach_conf", 0.3)
        self.attach_iou = ep.get("attach_iou", 0.45)
        self.text_conf = ep.get("text_conf", 0.25)
        self.text_iou = ep.get("text_iou", 0.45)
        self.cross_class_iou = ep.get("cross_class_iou", 0.3)
        self.same_class_iou = ep.get("same_class_iou", 0.3)
        self.same_class_containment = ep.get("same_class_containment", 0.6)

    @staticmethod
    def _resolve_path(raw: str) -> str:
        p = Path(raw)
        if p.is_absolute():
            return str(p)
        from markushreco.settings import settings
        return str((settings.base_dir / p).resolve())

    @classmethod
    def load_model(cls, config: ModelConfig) -> "UnifiedOBBDetection":
        instance = cls(config)
        instance.model = YOLO(cls._resolve_path(config.model_path))
        instance.is_ready = True
        return instance

    def release(self):
        if hasattr(self, 'model') and self.model is not None:
            self.model = None
        self.is_ready = False
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        print("[UnifiedOBBDetection] Model unloaded and CUDA cache cleared.")

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
        raise NotImplementedError("Use visualize_brackets / visualize_attach / visualize_text")

    def predict(self, images: Union[str, np.ndarray, Image.Image, List[Any]], **kwargs):
        """Default predict -> text detection."""
        return self.predict_text(images, **kwargs)

    def _predict_all(self, images):
        """Execute single unified forward pass and cache predictions by image identity."""
        with _OBB_LOCK:
            img_list = images if isinstance(images, list) else [images]
            img_ids = [id(img) for img in img_list]
            if hasattr(self, '_cached_obb_data') and hasattr(self, '_cached_img_ids') and self._cached_img_ids == img_ids:
                return self._cached_obb_data
    
            norm_imgs = [_normalize_image_bgr(img) for img in img_list]
    
            super().predict(norm_imgs)
            use_half = bool(getattr(self.config, "use_fp16", False) and torch.cuda.is_available() and "cuda" in str(self.config.device).lower())
            raw = self.model.predict(
                source=norm_imgs,
                conf=min(self.bracket_conf, self.attach_conf, self.text_conf),
                iou=min(self.bracket_iou, self.attach_iou, self.text_iou),
                imgsz=self.imgsz,
                agnostic_nms=self.agnostic_nms,
                augment=self.augment,
                verbose=self.verbose,
                device=self.config.device,
                half=use_half,
            )
    
            obb_data: List[dict] = []
            for r in raw:
                if r.obb is not None and len(r.obb) > 0:
                    obb_data.append({
                        'corners': r.obb.xyxyxyxy.cpu().numpy().copy(),
                        'cls': r.obb.cls.cpu().numpy().astype(int).copy(),
                        'conf': r.obb.conf.cpu().numpy().copy(),
                    })
                else:
                    obb_data.append({
                        'corners': np.empty((0, 4, 2), dtype=np.float32),
                        'cls': np.empty((0,), dtype=int),
                        'conf': np.empty((0,), dtype=np.float32),
                    })
    
            _deduplicate_same_class(obb_data, iou_threshold=self.same_class_iou, containment_threshold=self.same_class_containment)
            _deduplicate_cross_class(obb_data, iou_threshold=self.cross_class_iou)
    
            self._cached_obb_data = obb_data
            self._cached_img_ids = img_ids
            return obb_data
    
    def predict_all_unified(self, images) -> Tuple[List[SimpleResults], List[List[dict]], List[SimpleResults]]:
        """Predict brackets, attachment points, and text in a single unified pass."""
        obb_data_list = self._predict_all(images if isinstance(images, list) else [images])
        bracket_names = {1: "left_bracket", 2: "right_bracket", 3: "bracket_subscript"}
        text_names = {0: "text"}
        bracket_results, attach_results, text_results = [], [], []

        for j, data in enumerate(obb_data_list):
            cls_arr, conf_arr, corners = data['cls'], data['conf'], data['corners']

            # 1. Brackets
            b_keep = np.isin(cls_arr, BRACKET_CLS_IDS) & (conf_arr >= self.bracket_conf)
            b_idx = np.where(b_keep)[0]
            if len(b_idx) == 0:
                bracket_results.append(SimpleResults(SimpleOBBData(torch.empty((0, 4, 2)), torch.empty((0,), dtype=torch.int64), torch.empty((0,))), bracket_names))
            else:
                bracket_results.append(SimpleResults(SimpleOBBData(
                    torch.from_numpy(corners[b_idx]), torch.from_numpy(cls_arr[b_idx].copy()).long(), torch.from_numpy(conf_arr[b_idx]).float()
                ), bracket_names))

            # 2. Attachment points
            if self.verbose:
                from collections import Counter
                counts = Counter(cls_arr.tolist())
                summary = ", ".join(f"c{c}:{cnt} (conf {conf_arr[cls_arr==c].min():.2f}-{conf_arr[cls_arr==c].max():.2f})" for c, cnt in sorted(counts.items()))
                print(f"  [UnifiedOBB] img[{j}] raw: {summary}")
            attach_results.append([
                {"polygon": corners[i].tolist(), "confidence": float(conf_arr[i]), "class_id": 1}
                for i in range(len(cls_arr)) if cls_arr[i] >= ATTACH_CLS_IDS_MIN and float(conf_arr[i]) >= self.attach_conf
            ])

            # 3. Text
            t_keep = np.isin(cls_arr, TEXT_CLS_IDS) & (conf_arr >= self.text_conf)
            t_idx = np.where(t_keep)[0]
            if len(t_idx) == 0:
                text_results.append(SimpleResults(SimpleOBBData(torch.empty((0, 4, 2)), torch.empty((0,), dtype=torch.int64), torch.empty((0,))), text_names))
            else:
                text_results.append(SimpleResults(SimpleOBBData(
                    torch.from_numpy(corners[t_idx]), torch.zeros(len(t_idx), dtype=torch.int64), torch.from_numpy(conf_arr[t_idx]).float()
                ), text_names))

        return bracket_results, attach_results, text_results

    def predict_brackets(self, images) -> List[SimpleResults]:
        """Predict brackets (left / right / subscript)."""
        obb_data_list = self._predict_all(images if isinstance(images, list) else [images])
        names = {1: "left_bracket", 2: "right_bracket", 3: "bracket_subscript"}
        results: List[SimpleResults] = []
        for data in obb_data_list:
            cls_arr, conf_arr = data['cls'], data['conf']
            keep = np.isin(cls_arr, BRACKET_CLS_IDS) & (conf_arr >= self.bracket_conf)
            keep_idx = np.where(keep)[0]
            if len(keep_idx) == 0:
                results.append(SimpleResults(SimpleOBBData(torch.empty((0, 4, 2)), torch.empty((0,), dtype=torch.int64), torch.empty((0,))), names))
                continue
            obb = SimpleOBBData(
                torch.from_numpy(data['corners'][keep_idx]),
                torch.from_numpy(cls_arr[keep_idx].copy()).long(),
                torch.from_numpy(conf_arr[keep_idx]).float(),
            )
            results.append(SimpleResults(obb, names))
        return results

    def predict_attach(self, images) -> Tuple[List[List[dict]], List[List[dict]]]:
        """Predict attachment points (attach / cut / star)."""
        obb_data_list = self._predict_all(images if isinstance(images, list) else [images])
        responses: List[List[dict]] = []
        discarded: List[List[dict]] = []
        for j, data in enumerate(obb_data_list):
            items: List[dict] = []
            cls_arr, conf_arr, corners = data['cls'], data['conf'], data['corners']
            if self.verbose:
                from collections import Counter
                counts = Counter(cls_arr.tolist())
                summary = ", ".join(f"c{c}:{cnt} (conf {conf_arr[cls_arr==c].min():.2f}-{conf_arr[cls_arr==c].max():.2f})" for c, cnt in sorted(counts.items()))
                print(f"  [UnifiedOBB] img[{j}] raw: {summary}")
            for i in range(len(cls_arr)):
                if cls_arr[i] >= ATTACH_CLS_IDS_MIN and float(conf_arr[i]) >= self.attach_conf:
                    items.append({"polygon": corners[i].tolist(), "confidence": float(conf_arr[i]), "class_id": 1})
            responses.append(items)
            discarded.append([])
        return responses, discarded

    def predict_text(self, images) -> List[SimpleResults]:
        """Predict text regions."""
        obb_data_list = self._predict_all(images if isinstance(images, list) else [images])
        names = {0: "text"}
        results: List[SimpleResults] = []
        for data in obb_data_list:
            cls_arr, conf_arr = data['cls'], data['conf']
            keep = np.isin(cls_arr, TEXT_CLS_IDS) & (conf_arr >= self.text_conf)
            keep_idx = np.where(keep)[0]
            if len(keep_idx) == 0:
                results.append(SimpleResults(SimpleOBBData(torch.empty((0, 4, 2)), torch.empty((0,), dtype=torch.int64), torch.empty((0,))), names))
                continue
            obb = SimpleOBBData(
                torch.from_numpy(data['corners'][keep_idx]),
                torch.zeros(len(keep_idx), dtype=torch.int64),
                torch.from_numpy(conf_arr[keep_idx]).float(),
            )
            results.append(SimpleResults(obb, names))
        return results

    visualize_brackets = staticmethod(_draw_brackets)
    visualize_attach = staticmethod(_draw_attach)
    visualize_text = staticmethod(_draw_text)


# Standardized alias exports
BracketTextOBBDetection = UnifiedOBBDetection
