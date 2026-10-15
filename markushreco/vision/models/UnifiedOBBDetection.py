"""BracketText-OBB — 统筹分子结构、文本与括号的旋转框检测。

统一检测三大任务：bracket_det (括号与下标), attach_det (连接点), text_det (文本与取代基)。
三任务共享单一权重实例，显存节约约 2/3，并通过内置图像哈希缓存避免重复前向计算。
"""

from pathlib import Path
from typing import Any, List, Tuple, Union

import cv2
import numpy as np
import torch
from PIL import Image
from ultralytics import YOLO

from markushreco.core.utils.geometry import (  # noqa: F401
    _ensure_cw,
    _left_of,
    _line_intersect,
    _obb_iou,
    _polygon_area,
    _signed_area,
    _sutherland_hodgman,
    ensure_cw,
    line_intersect,
    left_of,
    polygon_area,
    polygon_containment,
    polygon_iou,
    signed_area,
    sutherland_hodgman,
)
from markushreco.core.utils.visualize import (
    visualize_attach as _draw_attach,
    visualize_brackets as _draw_brackets,
    visualize_text as _draw_text,
)
from .common import BaseDetectionModel, ModelConfig, SimpleOBBData, SimpleResults
from .obb_utils import (  # noqa: F401
    _CROSS_CLASS_PRIORITY,
    _deduplicate_cross_class,
    _deduplicate_same_class,
    _get_class_priority,
    deduplicate_cross_class,
    deduplicate_same_class,
    get_class_priority,
)
from .registry import register_detection_model

BRACKET_CLASSES = ["left_bracket", "right_bracket", "bracket_subscript"]
ATTACH_CLASSES = ["attach", "cut", "star"]
TEXT_CLASSES = ["text"]

BRACKET_CLS_IDS = [1, 2, 3]
ATTACH_CLS_IDS_MIN = 4
TEXT_CLS_IDS = [0]


def _normalize_image_bgr(img: Any) -> np.ndarray:
    """确保输入图像转为 3 通道 BGR 格式的 numpy 数组。"""
    if isinstance(img, (str, Path)):
        p = str(Path(img).resolve())
        mat = cv2.imread(p)
        if mat is None:
            raise ValueError(f"Failed to read image from path: {p}")
        return mat
    if isinstance(img, Image.Image):
        return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    if isinstance(img, np.ndarray):
        if img.ndim == 2:
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        if img.ndim == 3:
            if img.shape[2] == 1:
                return cv2.cvtColor(img[:, :, 0], cv2.COLOR_GRAY2BGR)
            if img.shape[2] == 4:
                return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
            if img.shape[2] == 3:
                return np.ascontiguousarray(img)
        return np.ascontiguousarray(img)
    raise TypeError(f"Unsupported image type: {type(img)}")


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
        """统一前向推理一次，并按图像 identity 缓存结果。"""
        img_list = images if isinstance(images, list) else [images]
        norm_imgs = [_normalize_image_bgr(img) for img in img_list]
        img_ids = [id(img) for img in img_list]
        if hasattr(self, '_cached_obb_data') and hasattr(self, '_cached_img_ids') and self._cached_img_ids == img_ids:
            return self._cached_obb_data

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


# 规范化别名导出
BracketTextOBBDetection = UnifiedOBBDetection
