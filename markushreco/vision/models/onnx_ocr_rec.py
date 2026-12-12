# -*- coding: utf-8 -*-
"""Zero-MinerU Native ONNX Text Recognition Engine (PP-OCRv6 Small Rec ONNX).

Provides standalone, high-throughput chemical/English text crop recognition
using pure ONNX Runtime + OpenCV + NumPy, completely decoupled from the heavy
``mineru`` document parsing package.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import AbstractSet, Any, Dict, FrozenSet, List, Optional, Tuple

import cv2
import numpy as np
import yaml

from markushreco.core.utils.onnx_gpu import (
    _CPU_PROVIDER,
    _CUDA_PROVIDER,
    enable_mineru_onnx_cuda,
)

logger = logging.getLogger(__name__)

SUBSCRIPT_ALLOWED_CHARS: FrozenSet[str] = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-+~,. "
)


def load_character_dict(dict_path: str | Path) -> List[str]:
    """Load character dictionary from inference.yml/yaml or plain text file."""
    dict_path_str = str(dict_path)
    if dict_path_str.endswith((".yml", ".yaml")):
        with open(dict_path_str, "r", encoding="utf-8") as f:
            yml = yaml.safe_load(f) or {}
        chars = yml.get("PostProcess", {}).get("character_dict", [])
        if not isinstance(chars, list):
            raise ValueError(f"character_dict in {dict_path_str} is not a list")
        return [str(c) for c in chars]
    return [
        line.decode("utf-8").strip("\n").strip("\r\n")
        for line in Path(dict_path_str).read_bytes().splitlines()
    ]


def resize_text_recognition_image(
    img: np.ndarray,
    max_wh_ratio: float,
    image_shape: Tuple[int, int, int] = (3, 48, 320),
    min_width: int = 16,
    max_width: int = 2560,
) -> np.ndarray:
    """Standard PP-OCRv6 recognition resize, dynamic width padding, and normalization."""
    channels, height, width = image_shape
    if img.ndim != 3 or img.shape[2] != channels or min(img.shape[:2]) <= 0:
        raise ValueError("OCR recognition expects a non-empty HWC image")
    ratio = max(max_wh_ratio, width / height)
    width = max(min(int(height * ratio), max_width), min_width)
    resized_width = min(
        width,
        max(int(np.ceil(height * img.shape[1] / img.shape[0])), min_width),
    )
    resized = cv2.resize(img, (resized_width, height)) / 127.5 - 1.0
    padded = np.zeros((channels, height, width), dtype=np.float32)
    padded[:, :, :resized_width] = resized.transpose(2, 0, 1)
    return padded


def create_ort_session(
    model_path: str,
    device: Optional[str] = "cuda",
    intra_op_num_threads: int = 4,
):
    """Create ONNX Runtime InferenceSession with CUDA priority and safe CPU fallback."""
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.intra_op_num_threads = max(1, int(intra_op_num_threads or 4))
    opts.inter_op_num_threads = 1

    dev_str = str(device or "cuda").strip().lower()
    want_cuda = dev_str.startswith(("cuda", "gpu"))
    gpu_ready = enable_mineru_onnx_cuda() if want_cuda else False

    available = ort.get_available_providers()
    if want_cuda and gpu_ready and "CUDAExecutionProvider" in available:
        providers = [_CUDA_PROVIDER, _CPU_PROVIDER]
        try:
            return ort.InferenceSession(model_path, sess_options=opts, providers=providers)
        except Exception as exc:
            logger.warning("CUDA ORT session failed for %s (%s); falling back to CPU.", model_path, exc)

    return ort.InferenceSession(model_path, sess_options=opts, providers=[_CPU_PROVIDER])


class NativeTextRecognizerONNX:
    """Standalone PP-OCRv6 ONNX text recognizer (drop-in replacement for MinerU's TextRecognizerONNX)."""

    def __init__(
        self,
        model_path: str,
        dict_path: str,
        device: Optional[str] = "cuda",
        rec_image_shape: Tuple[int, int, int] = (3, 48, 320),
        rec_batch_num: int = 6,
        drop_score: float = 0.5,
        intra_op_num_threads: int = 4,
    ) -> None:
        self.session = create_ort_session(model_path, device=device, intra_op_num_threads=intra_op_num_threads)
        self.input_name = self.session.get_inputs()[0].name
        self.img_c, self.img_h, self.img_w = rec_image_shape
        self.rec_batch_num = rec_batch_num
        self.drop_score = drop_score

        chars = load_character_dict(dict_path)
        self.character = ["blank"] + chars + [" "]
        self._allowed_mask_cache: Dict[FrozenSet[str], np.ndarray] = {}
        outputs = self.session.get_outputs()
        classes = outputs[0].shape[-1]
        if isinstance(classes, int) and classes != len(self.character):
            raise ValueError(
                f"OCR CTC output has {classes} classes but dictionary requires {len(self.character)}"
            )

    def _get_allowed_mask(self, allowed_chars: Optional[AbstractSet[str]]) -> Optional[np.ndarray]:
        if not allowed_chars:
            return None
        key = frozenset(allowed_chars)
        mask = self._allowed_mask_cache.get(key)
        if mask is None:
            mask = np.zeros(len(self.character), dtype=bool)
            mask[0] = True  # Preserve CTC blank token
            for idx, ch in enumerate(self.character):
                if idx > 0 and ch in key:
                    mask[idx] = True
            self._allowed_mask_cache[key] = mask
        return mask

    def _resize_norm_img(self, img: np.ndarray, max_wh_ratio: float) -> np.ndarray:
        return resize_text_recognition_image(
            img, max_wh_ratio, (self.img_c, self.img_h, self.img_w)
        )

    def _decode(
        self,
        pred: np.ndarray,
        allowed_mask: Optional[np.ndarray] = None,
    ) -> Tuple[str, float]:
        if pred.ndim != 2 or pred.shape[1] != len(self.character):
            raise ValueError(
                f"Unexpected OCR CTC output shape: {pred.shape}; expected (*, {len(self.character)})"
            )
        if allowed_mask is not None:
            pred = pred.copy()
            pred[:, ~allowed_mask] = -1e9
        idx = pred.argmax(axis=1)
        prob = pred.max(axis=1)
        selection = np.ones(len(idx), dtype=bool)
        selection[1:] = idx[1:] != idx[:-1]
        selection &= idx != 0
        chars = [self.character[i] for i in idx[selection]]
        text = "".join(chars)
        conf = float(prob[selection].mean()) if selection.any() else 0.0
        return text, conf

    def __call__(
        self,
        img_list: List[np.ndarray],
        tqdm_enable: bool = False,
        tqdm_desc: str = "OCR-rec Predict",
        tqdm_progress_bar: Optional[Any] = None,
        allowed_chars: Optional[AbstractSet[str]] = None,
    ) -> Tuple[List[Tuple[str, float]], float]:
        if not img_list:
            return [], 0.0

        t0 = time.perf_counter()
        img_num = len(img_list)
        width_list = [img.shape[1] / float(max(1, img.shape[0])) for img in img_list]
        indices = np.argsort(np.array(width_list))
        rec_res: List[Tuple[str, float]] = [("", 0.0)] * img_num
        allowed_mask = self._get_allowed_mask(allowed_chars)

        batch_num = max(1, self.rec_batch_num)
        for beg in range(0, img_num, batch_num):
            end = min(img_num, beg + batch_num)
            batch_indices = indices[beg:end]
            max_wh_ratio = width_list[batch_indices[-1]]

            norm_img_batch = [
                self._resize_norm_img(img_list[idx], max_wh_ratio)[np.newaxis, ...]
                for idx in batch_indices
            ]
            batch_tensor = np.concatenate(norm_img_batch, axis=0).astype(np.float32)
            preds = self.session.run(None, {self.input_name: batch_tensor})[0]

            for i, idx in enumerate(batch_indices):
                rec_res[idx] = self._decode(preds[i], allowed_mask=allowed_mask)

        return rec_res, time.perf_counter() - t0


__all__ = [
    "NativeTextRecognizerONNX",
    "SUBSCRIPT_ALLOWED_CHARS",
    "load_character_dict",
    "resize_text_recognition_image",
]
