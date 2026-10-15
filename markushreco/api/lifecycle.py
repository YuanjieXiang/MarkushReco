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
from typing import Any, Dict, Generator, List, Optional

from markushreco.vision.models import ModelType, model_loader

log = logging.getLogger(__name__)


def cleanup_memory() -> Dict[str, Any]:
    """
    Collects Python garbage and clears PyTorch / Paddle CUDA cache fragmentation.

    Does NOT evict loaded model weights from memory, preserving the warm cache state
    so subsequent inferences avoid costly disk re-loads.
    """
    gc.collect()

    freed_torch = False
    try:
        import torch
        if torch.cuda.is_available():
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

    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.psapi.EmptyWorkingSet(ctypes.windll.kernel32.GetCurrentProcess())
        except Exception:
            pass

    status = get_vram_status()
    return {
        "status": status,
        "freed_torch": freed_torch,
        "freed_paddle": freed_paddle,
    }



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
    "get_vram_status",
    "check_and_manage_vram",
    "release_all_models",
    "managed_resources",
]
