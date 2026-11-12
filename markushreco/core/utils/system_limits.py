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
    """Apply safe concurrency and thread limits across runtime and frameworks."""
    safe_threads = num_threads or get_safe_thread_quota()
    threads_str = str(safe_threads)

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

    try:
        import cv2
        cv2.setNumThreads(safe_threads)
    except Exception as e:
        log.debug("cv2.setNumThreads failed: %s", e)

    try:
        import torch
        torch.set_num_threads(safe_threads)
        if hasattr(torch, "set_num_interop_threads"):
            try:
                torch.set_num_interop_threads(1)
            except Exception as e:
                log.debug("torch.set_num_interop_threads skipped or failed: %s", e)
    except Exception as e:
        log.debug("torch.set_num_threads failed: %s", e)

    log.info("System resource limits applied: safe_threads=%d", safe_threads)
    return safe_threads


def get_process_rss_mb() -> float:
    """Return current process Resident Set Size (RSS) in MiB using OS APIs."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.GetCurrentProcess.argtypes = []
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            h_proc = kernel32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(h_proc, ctypes.byref(pmc), pmc.cb):
                return float(pmc.WorkingSetSize) / (1024.0 * 1024.0)
        except Exception:
            pass
    else:
        try:
            import resource

            usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            if sys.platform == "darwin":
                return float(usage) / (1024.0 * 1024.0)
            return float(usage) / 1024.0
        except Exception:
            pass
    return 0.0


_ACTIVE_JOB_HANDLE = None


def enforce_process_memory_limit(max_mb: int = 2048) -> bool:
    """Enforce a hard OS-level per-process virtual memory cap (Windows Job Object / POSIX RLIMIT_AS)."""
    global _ACTIVE_JOB_HANDLE
    if max_mb <= 0:
        return True

    # Do not clamp test runners running multiple heavy model suites in a single process
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return True

    # If CUDA is available, cuDNN and PyTorch allocate pinned host memory arenas;
    # ensure a safe minimum of 6144 MB (6 GB) to prevent cuDNN HOST_ALLOCATION_FAILED.
    try:
        import torch
        if torch.cuda.is_available():
            max_mb = max(max_mb, 6144)
    except Exception:
        pass

    limit_bytes = int(max_mb) * 1024 * 1024
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            if _ACTIVE_JOB_HANDLE is not None:
                return True

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_ulonglong),
                    ("WriteOperationCount", ctypes.c_ulonglong),
                    ("OtherOperationCount", ctypes.c_ulonglong),
                    ("ReadTransferCount", ctypes.c_ulonglong),
                    ("WriteTransferCount", ctypes.c_ulonglong),
                    ("OtherTransferCount", ctypes.c_ulonglong),
                ]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
            JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
            JobObjectExtendedLimitInformation = 9

            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.CreateJobObjectW.argtypes = [ ctypes.c_void_p, wintypes.LPCWSTR ]
            kernel32.SetInformationJobObject.restype = wintypes.BOOL
            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.GetCurrentProcess.argtypes = []
            kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
            kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

            h_job = kernel32.CreateJobObjectW(None, None)
            if not h_job:
                return False

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            info.ProcessMemoryLimit = limit_bytes
            info.JobMemoryLimit = int(limit_bytes * 1.5)

            res = kernel32.SetInformationJobObject(
                h_job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not res:
                kernel32.CloseHandle(h_job)
                return False

            h_proc = kernel32.GetCurrentProcess()
            if not kernel32.AssignProcessToJobObject(h_job, h_proc):
                kernel32.CloseHandle(h_job)
                return False

            _ACTIVE_JOB_HANDLE = h_job
            return True
        except Exception as e:
            log.debug("Failed to set Windows Job Object memory limit: %s", e)
            return False
    else:
        try:
            import resource

            _, hard = resource.getrlimit(resource.RLIMIT_AS)
            new_soft = limit_bytes if hard == resource.RLIM_INFINITY else min(limit_bytes, hard)
            resource.setrlimit(resource.RLIMIT_AS, (new_soft, hard))
            return True
        except Exception as e:
            log.debug("Failed to set POSIX RLIMIT_AS: %s", e)
            return False
