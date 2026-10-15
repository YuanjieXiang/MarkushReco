# -*- coding: utf-8 -*-
"""System Resource and Thread Quota Limits Governor.

Prevents operating system thread starvation, uncontrolled CPU thread thrashing,
and memory deadlocks by enforcing safe resource and worker quotas.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional

log = logging.getLogger(__name__)


def get_safe_thread_quota() -> int:
    """Calculate safe CPU thread quota for background compute tasks."""
    cpu_count = os.cpu_count() or 4
    return max(1, min(4, cpu_count // 2))


def apply_system_resource_limits(num_threads: Optional[int] = None) -> int:
    """Apply safe concurrency and thread limits across runtime and frameworks.

    Sets OMP, MKL, OpenBLAS, OpenCV, PyTorch and ONNX Runtime thread parameters
    to prevent thread explosion and system starvation on multi-core host machines.

    Args:
        num_threads: Specific thread count to enforce. If None, computes safe quota.

    Returns:
        int: The active thread quota applied.
    """
    safe_threads = num_threads or get_safe_thread_quota()
    threads_str = str(safe_threads)

    # 1. Environment variables for standard numerical and BLAS libraries
    for env_key in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "MINERU_INTRA_OP_NUM_THREADS",
    ):
        os.environ[env_key] = threads_str

    os.environ["MINERU_INTER_OP_NUM_THREADS"] = "1"

    # 2. Limit OpenCV execution threads
    try:
        import cv2
        cv2.setNumThreads(safe_threads)
    except Exception as e:
        log.debug("cv2.setNumThreads failed: %s", e)

    # 3. Limit PyTorch CPU operator threads
    try:
        import torch
        torch.set_num_threads(safe_threads)
        if hasattr(torch, "set_num_interop_threads"):
            try:
                torch.set_num_interop_threads(1)
            except Exception:
                pass
    except Exception as e:
        log.debug("torch.set_num_threads failed: %s", e)

    log.info("System resource limits applied: safe_threads=%d", safe_threads)
    return safe_threads
