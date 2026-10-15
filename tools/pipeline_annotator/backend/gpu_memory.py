import gc
import logging
import os
from typing import Tuple
import cv2
import numpy as np

from markushreco.api import cleanup_memory

log = logging.getLogger(__name__)


def clean_gpu_memory():
    """Clean GPU memory and run garbage collection."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        gc.collect()
        return
    try:
        import torch
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            cleanup_memory()
            torch.cuda.empty_cache()
    except Exception as e:
        log.debug(f"clean_gpu_memory warning: {e}")
    gc.collect()


def smart_clean_gpu_memory(is_idle: bool = False, min_free_gb: float = 3.0):
    """
    智能空闲与水位触发清理策略：
    仅当队列过渡到空闲状态 (is_idle=True) 或可用物理显存低于安全水位线 (< min_free_gb) 时，
    才执行重量级的 clean_gpu_memory() (gc.collect + EmptyWorkingSet + empty_cache)，
    避免在连续批处理期间每张图清空 CUDA 分配器缓存导致显存颠簸。
    """
    if is_idle:
        clean_gpu_memory()
        return
    free_bytes, total_bytes = get_free_vram_bytes()
    if total_bytes > 0 and (free_bytes / (1024 ** 3)) < min_free_gb:
        clean_gpu_memory()


def get_free_vram_bytes() -> Tuple[int, int]:
    """返回当前主 CUDA 设备的 (free_bytes, total_bytes)。若无 GPU 则返回 (0, 0)。"""
    try:
        import os
        if "PYTEST_CURRENT_TEST" in os.environ:
            return 0, 0
        import torch
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            return torch.cuda.mem_get_info()
    except Exception as e:
        log.debug(f"Failed to read CUDA memory info: {e}")
    return 0, 0



def get_dynamic_batch_size(stage: str = "separator", min_batch: int = 1, max_batch: int = 6) -> int:
    """
    根据实时物理空闲显存动态计算安全批处理大小，坚决杜绝溢出至 Windows 共享内存 (Shared GPU Memory)。
    """
    free_bytes, _ = get_free_vram_bytes()
    if free_bytes <= 0:
        return min_batch

    free_gb = free_bytes / (1024 ** 3)
    if free_gb < 2.5:
        chosen = 1
    elif free_gb < 4.5:
        chosen = 2
    elif free_gb < 7.0:
        chosen = 4
    elif free_gb < 10.0:
        chosen = min(6, max_batch)
    else:
        chosen = max_batch

    return max(min_batch, min(chosen, max_batch))


def clamp_image_resolution(img: np.ndarray, max_dim: int = 2048) -> Tuple[np.ndarray, float]:
    """
    按比例约束图像最大尺寸，防止超高分辨率原图 (如 4000x6000) 导致单图显存暴涨。
    返回 (clamped_img, scale_factor)，scale_factor = target_dim / orig_dim。
    """
    if img is None or img.size == 0:
        return img, 1.0

    h, w = img.shape[:2]
    long_side = max(h, w)
    if long_side <= max_dim:
        return img, 1.0

    scale = max_dim / float(long_side)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
    return resized, scale
