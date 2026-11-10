# -*- coding: utf-8 -*-
"""
Dynamic Memory and Model Lifecycle Management API.

Implements warm model caching in GPU/CPU memory across inference calls,
only evicting heavy models when available VRAM falls below critical thresholds.
"""

from __future__ import annotations

import contextlib
import gc
import logging
import os
from typing import Any, Dict, Generator, List, Optional, Tuple

import cv2
import numpy as np

from markushreco.vision.models import ModelType, model_loader

log = logging.getLogger(__name__)


def cleanup_memory() -> Dict[str, Any]:
    """
    Collects Python garbage and clears PyTorch / Paddle CUDA cache fragmentation.

    Does NOT evict loaded model weights from memory, preserving the warm cache state
    so subsequent inferences avoid costly disk re-loads.
    """
    if "PYTEST_CURRENT_TEST" in os.environ:
        gc.collect()
        return {"status": {}, "freed_torch": False, "freed_paddle": False}

    gc.collect()

    freed_torch = False
    try:
        import torch
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
            freed_torch = True
    except Exception as e:
        log.debug("torch cuda empty_cache failed: %s", e)

    freed_paddle = False
    try:
        import paddle
        if hasattr(paddle, "device") and hasattr(paddle.device, "cuda") and hasattr(paddle.device.cuda, "empty_cache"):
            paddle.device.cuda.empty_cache()
            freed_paddle = True
    except Exception as e:
        log.debug("paddle cuda empty_cache failed: %s", e)

    # NOTE: Windows EmptyWorkingSet (ctypes.windll.psapi.EmptyWorkingSet) is strictly
    # prohibited here. Forcing the process working set out to the Windows pagefile creates
    # an illusion of free RAM while triggering massive hard page fault storms and severe
    # disk I/O thrashing during subsequent model inference. Process memory is managed
    # exclusively via standard GC and CUDA/framework allocator APIs.

    status = get_vram_status()
    return {
        "status": status,
        "freed_torch": freed_torch,
        "freed_paddle": freed_paddle,
    }


def clean_gpu_memory() -> None:
    """Clean GPU memory and run garbage collection (unified alias used by annotator and pipelines)."""
    cleanup_memory()


def get_free_vram_bytes() -> Tuple[int, int]:
    """Return (free_bytes, total_bytes) of the primary CUDA device, or (0, 0) if unavailable."""
    try:
        if "PYTEST_CURRENT_TEST" in os.environ:
            return 0, 0
        import torch
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            return torch.cuda.mem_get_info()
    except Exception as e:
        log.debug("Failed to read CUDA memory info: %s", e)
    return 0, 0


def _evict_models_under_pressure(min_free_gb: float) -> None:
    """Idle-only eviction path: auxiliary models first, everything under critical pressure."""
    free_bytes, total_bytes = get_free_vram_bytes()
    if total_bytes <= 0 or (free_bytes / (1024 ** 3)) >= min_free_gb:
        return
    check_and_manage_vram(threshold_gb=min_free_gb)


def smart_clean_gpu_memory(is_idle: bool = False, min_free_gb: float = 3.0) -> None:
    """
    Idle/watermark GPU maintenance that never invalidates a model another stage may use.

    Eviction is allowed only while the queue is idle. Unloading ``DOC_PARSING`` / ``TEXT_DET``
    (or everything, under critical pressure) mid-flight hands the running stage a released
    handle whose ``predict`` raises ``RuntimeError`` -- which upstream code swallows as an
    empty result, i.e. a silently blank document page. Under load this function therefore
    only compacts allocator caches and reports the remaining headroom; batch sizes already
    adapt to free VRAM via :func:`get_dynamic_batch_size`.
    """
    if is_idle:
        clean_gpu_memory()
        _evict_models_under_pressure(min_free_gb)
        return

    free_bytes, total_bytes = get_free_vram_bytes()
    if total_bytes <= 0:
        return
    free_gb = free_bytes / (1024 ** 3)
    if free_gb >= min_free_gb:
        return

    cleanup_memory()
    after_gb = get_free_vram_bytes()[0] / (1024 ** 3)
    if after_gb >= min_free_gb:
        log.info(f"[Lifecycle] Soft cache compaction recovered VRAM to {after_gb:.2f} GB while running.")
        return
    log.warning(
        f"[Lifecycle] Free VRAM {after_gb:.2f} GB < {min_free_gb:.2f} GB while stages are running; "
        "deferring model eviction until the queue is idle."
    )


def get_dynamic_batch_size(stage: str = "separator", min_batch: int = 1, max_batch: int = 6) -> int:
    """
    Dynamically calculate safe batch size from real-time physical free VRAM,
    strictly preventing spillover into Windows Shared GPU Memory.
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
    Proportionally clamp maximum image dimension to prevent single-image VRAM spikes on ultra-high-res scans.
    Returns (clamped_img, scale_factor).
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



def get_vram_status() -> Dict[str, Any]:
    """
    Returns the current VRAM status and list of loaded models from model_loader.
    """
    return model_loader.get_vram_status()


def check_and_manage_vram(threshold_gb: float = 2.0) -> bool:
    """
    Dynamic VRAM watchdog.

    Checks available GPU memory via model_loader.get_vram_status(). If available VRAM
    is below threshold_gb (default: 2.0 GB), it first attempts soft CUDA cache compaction
    without unloading models. If VRAM remains critically low, it dynamically evicts
    non-core model handles (e.g. DocParsing, TextDet), preserving core molecular models.

    Args:
        threshold_gb: Critical available VRAM threshold in gigabytes.

    Returns:
        bool: True if memory is sufficient or managed successfully without model eviction,
              False if eviction was triggered due to critical low memory.
    """
    reserve_mb = int(round(threshold_gb * 1024))
    status = model_loader.get_vram_status()

    if not status.get("cuda_available", False):
        # CPU-only or CUDA unavailable; no GPU VRAM management needed
        return True

    free_mb = status.get("free_mb", 0.0)
    if free_mb >= reserve_mb:
        # VRAM is healthy; retain models in warm cache
        return True

    log.warning(
        f"[Lifecycle] VRAM below threshold: free {free_mb:.1f} MB < {reserve_mb:.1f} MB. "
        "Attempting soft cache cleanup..."
    )
    cleanup_memory()

    # Re-check status after soft cleanup
    status_after = model_loader.get_vram_status()
    free_mb_after = status_after.get("free_mb", 0.0)
    if free_mb_after >= reserve_mb:
        log.info(f"[Lifecycle] Soft cache compaction recovered VRAM to {free_mb_after:.1f} MB.")
        return True

    # Evict non-core / auxiliary models to protect molecular recognition
    log.warning(
        f"[Lifecycle] VRAM critically constrained ({free_mb_after:.1f} MB). "
        "Evicting non-core model handles to preserve GPU stability..."
    )
    evicted: List[str] = []
    for optional_model in [ModelType.DOC_PARSING, ModelType.TEXT_DET]:
        if optional_model.value in model_loader._loaded_models:
            model_loader.unload_model(optional_model)
            evicted.append(optional_model.value)

    cleanup_memory()

    # If still critically low (< 1 GB), release all to prevent CUDA OOM crash
    status_final = model_loader.get_vram_status()
    if status_final.get("free_mb", 0.0) < 1024:
        log.error("[Lifecycle] Critical memory pressure! Releasing all models.")
        model_loader.unload_all()
        cleanup_memory()

    return False


def release_all_models() -> None:
    """
    Explicitly unloads all model handles and flushes GPU VRAM cache completely.
    """
    log.info("[Lifecycle] Explicitly releasing all model handles...")
    model_loader.unload_all()
    cleanup_memory()


@contextlib.contextmanager
def managed_resources(release_on_exit: bool = False) -> Generator[None, None, None]:
    """
    Context manager for model memory lifecycle management.

    By default (`release_on_exit=False`), models are kept in memory across calls for
    high-speed warm execution, running only lightweight fragmentation cleanup on exit.
    Set `release_on_exit=True` when executing one-off tasks or prior to heavy VLM execution.

    Example:
        with managed_resources():
            boxes = detect_molecules(img)
            res = recognize_molecule(img)
    """
    check_and_manage_vram()
    try:
        yield
    finally:
        if release_on_exit:
            release_all_models()
        else:
            cleanup_memory()


__all__ = [
    "cleanup_memory",
    "clean_gpu_memory",
    "smart_clean_gpu_memory",
    "get_free_vram_bytes",
    "get_dynamic_batch_size",
    "clamp_image_resolution",
    "get_vram_status",
    "check_and_manage_vram",
    "release_all_models",
    "managed_resources",
]
