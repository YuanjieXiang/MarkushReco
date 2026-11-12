"""PP-OCR document text detection (PP-OCRv5_server_det) — estimates page font height."""

import logging
import os
from pathlib import Path
from typing import Dict, Any, List, Union, Optional

import cv2
import numpy as np
from PIL import Image

from markushreco.vision.models.common import BaseDetectionModel, ModelConfig
from markushreco.vision.models.registry import register_detection_model
from markushreco.core.utils.onnx_gpu import enable_mineru_onnx_cuda

log = logging.getLogger(__name__)


def _resolve_text_det_model_dir(model_path: Optional[str] = None) -> Optional[str]:
    """Cross-platform auto-discovery and resolution of PP-OCR detection model directory."""
    candidates = []
    if model_path:
        candidates.append(Path(model_path))
    env_det = os.environ.get("PPOCR_DET_PATH")
    if env_det:
        candidates.append(Path(env_det))

    for p in candidates:
        if p.is_file() and p.exists():
            return str(p)
        if p.is_dir() and (p / "ch_PP-OCRv6_tiny_det_infer.onnx").exists():
            return str(p / "ch_PP-OCRv6_tiny_det_infer.onnx")

    mineru_base = os.environ.get("MINERU_MODEL_DIR")
    if mineru_base:
        p = Path(mineru_base) / "OCR" / "paddleocr" / "ch_PP-OCRv6_tiny_det_infer.onnx"
        if p.exists():
            return str(p)

    default_onnx = Path.home() / ".mineru" / "models" / "MinerU-4_models_onnx" / "OCR" / "paddleocr" / "ch_PP-OCRv6_tiny_det_infer.onnx"
    if default_onnx.exists():
        return str(default_onnx)
    return None


@register_detection_model("paddle_text_det", "doc_text_det", "pp_ocr_det", "onnx_text_det")
class TextDetectionModel(BaseDetectionModel):
    """Pure ONNX document text detector based on PP-OCRv6 Tiny Det ONNX.

    High-speed page text detection without Paddle dependency, providing bounding boxes and baseline font heights.
    """

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.model = None

    @classmethod
    def load_model(cls, config: ModelConfig) -> "TextDetectionModel":
        instance = cls(config)
        # ONNX GPU bootstrap: CUDA libraries must be preloaded before ORT session creation
        enable_mineru_onnx_cuda()
        try:
            from mineru.model.ocr.pp_ocr_v6_onnx import TextDetectorONNX
        except ImportError as exc:
            from markushreco.core.assets import MissingDependencyError
            raise MissingDependencyError(
                "未安装整页文档解析依赖 'mineru' (MinerU Doc Tier dependency is not installed).",
                payload={
                    "code": "DOC_DEPENDENCY_MISSING",
                    "package": "mineru",
                    "tier": "doc",
                    "guide_zh": "整页文献解析需要安装文档扩展依赖：pip install mineru>=4.0.10",
                    "guide_en": "Full document parsing requires the doc extension: pip install mineru>=4.0.10",
                },
            ) from exc

        resolved_file = _resolve_text_det_model_dir(config.model_path)
        if not resolved_file:
            raise FileNotFoundError("PP-OCR detection ONNX model file not found.")

        device = config.device or "cuda"
        det_device = "cuda" if device.startswith("cuda") or device.startswith("gpu") else "cpu"

        instance.model = TextDetectorONNX(model_path=resolved_file, device=det_device)
        instance.is_ready = True
        log.info("TextDetectionModel loaded (model_file=%s, device=%s)", resolved_file, det_device)
        return instance

    def predict(
        self,
        images: List[Union[Image.Image, np.ndarray]],
        return_polygons: bool = False,
        **kwargs
    ) -> List[List[Dict[str, Any]]]:
        super().predict(images)
        np_imgs = []
        for img in images:
            if isinstance(img, Image.Image):
                mat = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
            elif isinstance(img, np.ndarray):
                mat = img
            else:
                mat = np.array(img)
            np_imgs.append(mat)

        batch_out = self.model.batch_predict(np_imgs)
        results = []
        for (boxes_array, elapsed) in batch_out:
            boxes = []
            if boxes_array is not None and len(boxes_array) > 0:
                polys = np.asarray(boxes_array)
                for p in polys:
                    if p.shape[0] >= 4:
                        xs, ys = p[:, 0], p[:, 1]
                        xmin, ymin = float(xs.min()), float(ys.min())
                        xmax, ymax = float(xs.max()), float(ys.max())
                        if xmax <= xmin or ymax <= ymin:
                            continue
                        item = {"bbox": [xmin, ymin, xmax, ymax]}
                        if return_polygons:
                            item["polygon"] = p.tolist()
                        boxes.append(item)
            results.append(boxes)
        return results

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
        if isinstance(image, Image.Image):
            img = np.array(image.convert("RGB"))
        else:
            img = image.copy()

        # Supports list or dict format input
        items = prediction if isinstance(prediction, list) else prediction.get("boxes", [])
        for item in items:
            polygon = item.get("polygon")
            bbox = item.get("bbox")
            if polygon and len(polygon) >= 3:
                pts = np.asarray(polygon, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(img, [pts], isClosed=True, color=(255, 0, 0), thickness=1)
            elif bbox:
                xmin, ymin, xmax, ymax = (int(v) for v in bbox)
                cv2.rectangle(img, (xmin, ymin), (xmax, ymax), (255, 0, 0), 1)
        return img
