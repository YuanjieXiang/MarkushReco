# -*- coding: utf-8 -*-
"""ONNX Runtime GPU bootstrap (CUDAExecutionProvider).

Background:
------------------------
1. MinerU 4.0 ONNX runtime ignores the ``device`` parameter, and its
   ``mineru.model.runtime.onnx.ort_providers`` constant only returns
   ``CPUExecutionProvider``. Table factory selects devices via ``MINERU_TABLE_DEVICE``.
2. ``onnxruntime-gpu`` CUDA EP requires dynamic libraries like ``libcudnn.so.9`` /
   ``libcublas.so.12``, etc. In pip-installed environments, these libraries reside in
   PyTorch nvidia packages (``site-packages/nvidia/*/lib``), outside system ld search paths
   and ORT wheel RPATH, causing CUDA EP initialization failure by default.

This module accomplishes two tasks:
* :func:`preload_cuda_runtime_libraries` -- Preload nvidia pip
  libraries with ``RTLD_GLOBAL``; subsequent ``dlopen`` hits the loaded object table, without configuring
  ``LD_LIBRARY_PATH`` (effective for interpreter, Jupyter, and background services).
* :func:`enable_mineru_onnx_cuda` -- Inject 'CUDA priority + CPU fallback' into MinerU
  ``ort_providers`` when CUDA is available, and configure
  ``MINERU_TABLE_DEVICE=cuda``。

Both functions are idempotent and can be safely called during model loading.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

# Dynamic libraries required by ORT CUDA EP (filtered by substring)
_CUDA_LIB_HINTS = (
    "libcudart",
    "libnvjitlink",
    "libnvrtc",
    "libcublas",
    "libcufft",
    "libcurand",
    "libcusolver",
    "libcusparse",
    "libcudnn",
)

# CUDA provider configuration (consistent with DocParsing inline config)
# Allow dynamic arena allocation without arbitrary small hard caps that trigger BFCArena OOM.
_CUDA_PROVIDER = (
    "CUDAExecutionProvider",
    {
        "device_id": 0,
        "cudnn_conv_algo_search": "HEURISTIC",
        "do_copy_in_default_stream": True,
        "arena_extend_strategy": "kNextPowerOfTwo",
    },
)
_CPU_PROVIDER = ("CPUExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"})

# Allow explicit CPU fallback (debug / comparison / headless): MARKUSHRECO_ONNX_DEVICE=cpu
_DEVICE_ENV = "MARKUSHRECO_ONNX_DEVICE"

_preload_done = False


def _nvidia_lib_dirs() -> List[Path]:
    """Return all pip nvidia runtime library directories (site-packages/nvidia/*/lib)."""
    dirs: List[Path] = []
    seen = set()
    for entry in sys.path:
        if not entry:
            continue
        nvidia_root = Path(entry) / "nvidia"
        if not nvidia_root.is_dir() or nvidia_root in seen:
            continue
        seen.add(nvidia_root)
        dirs.extend(sorted(p for p in nvidia_root.glob("*/lib") if p.is_dir()))
    return dirs


def _loaded_library_names() -> str:
    """Read list of dynamic libraries currently loaded in the process."""
    try:
        return Path("/proc/self/maps").read_text(errors="ignore")
    except OSError:
        return ""


def preload_cuda_runtime_libraries() -> int:
    """Preload pip nvidia CUDA/cuDNN dynamic libraries with ``RTLD_GLOBAL``.

    Returns:
        Number of newly loaded libraries (0 indicates already loaded by PyTorch, etc.).
    """
    global _preload_done
    if _preload_done:
        return 0

    maps = _loaded_library_names()
    pending: List[Path] = []
    for lib_dir in _nvidia_lib_dirs():
        for so_path in sorted(lib_dir.glob("*.so*")):
            # Only load real files, skipping symlinks like .so -> .so.12
            if so_path.is_symlink() or not so_path.is_file():
                continue
            if not so_path.name.startswith(_CUDA_LIB_HINTS):
                continue
            if maps and so_path.name in maps:
                continue
            pending.append(so_path)

    loaded = 0
    # Multi-round retry when dependency order is unknown: a failed library often loads after its dependencies succeed
    for _ in range(4):
        if not pending:
            break
        remaining: List[Path] = []
        for so_path in pending:
            try:
                ctypes.CDLL(str(so_path), mode=ctypes.RTLD_GLOBAL)
                loaded += 1
            except OSError as exc:
                logger.debug("ONNX GPU bootstrap: unable to load %s (%s)", so_path.name, exc)
                remaining.append(so_path)
        if len(remaining) == len(pending):
            logger.warning(
                "ONNX GPU bootstrap: %d CUDA libraries failed to preload (e.g., %s).",
                len(remaining),
                remaining[0].name,
            )
            break
        pending = remaining

    _preload_done = True
    if loaded:
        logger.info("ONNX GPU bootstrap: preloaded %d CUDA/cuDNN runtime libraries.", loaded)
    return loaded


def enable_mineru_onnx_cuda() -> bool:
    """Enable CUDAExecutionProvider for MinerU ONNX when available (CUDA priority, CPU fallback).

    Returns:
        True indicates CUDA EP ready; False indicates CPU fallback.
    """
    forced = os.environ.get(_DEVICE_ENV, "cuda").strip().lower()
    if forced in {"cpu", "off", "false", "0"}:
        os.environ["MINERU_TABLE_DEVICE"] = "cpu"
        logger.info("ONNX GPU bootstrap: forced CPU inference via %s=%s.", _DEVICE_ENV, forced)
        return False

    try:
        import torch

        if not torch.cuda.is_available():
            logger.info("ONNX GPU bootstrap: No CUDA device detected by PyTorch; using CPU inference.")
            return False
    except Exception as exc:  # pragma: no cover - graceful fallback if torch missing
        logger.warning("ONNX GPU bootstrap: PyTorch CUDA unavailable (%s); using CPU.", exc)
        return False

    # Must complete preloading prior to import onnxruntime / session creation
    preload_cuda_runtime_libraries()

    try:
        import onnxruntime as ort
    except Exception as exc:  # pragma: no cover
        logger.warning("ONNX GPU bootstrap: Failed to import onnxruntime (%s); using CPU.", exc)
        return False

    available = ort.get_available_providers()
    if "CUDAExecutionProvider" not in available:
        logger.warning(
            "ONNX GPU bootstrap: onnxruntime lacks CUDAExecutionProvider (available: %s); using CPU.",
            available,
        )
        return False

    os.environ["MINERU_TABLE_DEVICE"] = "cuda"
    try:
        import mineru.model.runtime.onnx as rto

        rto.ort_providers = lambda device=None: [_CUDA_PROVIDER, _CPU_PROVIDER]
    except ImportError:
        logger.debug("MinerU package not installed; standalone ONNX CUDAExecutionProvider ready.")
    except Exception as exc:
        logger.warning("ONNX GPU bootstrap: Failed to inject MinerU provider (%s).", exc)

    logger.info(
        "ONNX GPU bootstrap: CUDAExecutionProvider enabled (onnxruntime %s, providers=%s).",
        ort.__version__,
        available,
    )
    return True


__all__ = ["preload_cuda_runtime_libraries", "enable_mineru_onnx_cuda"]