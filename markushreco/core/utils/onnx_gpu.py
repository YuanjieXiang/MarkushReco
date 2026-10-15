# -*- coding: utf-8 -*-
"""ONNX Runtime GPU 加速引导 (CUDAExecutionProvider).

背景 (为什么需要这个模块)
------------------------
1. MinerU 4.0 的 ONNX 运行时不看 ``device`` 参数, 其
   ``mineru.model.runtime.onnx.ort_providers`` 恒定只返回
   ``CPUExecutionProvider``, 表格工厂则通过 ``MINERU_TABLE_DEVICE`` 选择设备。
2. ``onnxruntime-gpu`` 的 CUDA EP 需要 ``dlopen`` 到 ``libcudnn.so.9`` /
   ``libcublas.so.12`` 等动态库。本环境的这些库来自 PyTorch 的 ``nvidia-*``
   pip 包 (``site-packages/nvidia/*/lib``), 既不在系统 ld 搜索路径, 也不在
   ORT wheel 的 RPATH 内, 因此默认情况下 CUDA EP 无法初始化。

本模块做两件事:
* :func:`preload_cuda_runtime_libraries` — 以 ``RTLD_GLOBAL`` 预加载 nvidia pip
  库; 之后 ORT 的 ``dlopen("libcudnn.so.9")`` 会命中已加载对象表, 无需配置
  ``LD_LIBRARY_PATH`` (对绝对路径启动解释器、Jupyter、后台服务同样生效)。
* :func:`enable_mineru_onnx_cuda` — 在 CUDA 可用时把 MinerU 的
  ``ort_providers`` 注入为 "CUDA 优先 + CPU 兜底", 并设置
  ``MINERU_TABLE_DEVICE=cuda``。

两个函数都是幂等的, 可安全地在每个 ONNX 引擎的 ``load_model`` 入口调用。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

# ORT CUDA EP 需要的动态库 (按名字子串过滤, 避免加载 nccl/cupti 等无关大库)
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

# CUDA provider 配置 (与原 DocParsing 内联配置保持一致)
_CUDA_PROVIDER = (
    "CUDAExecutionProvider",
    {
        "device_id": 0,
        "cudnn_conv_algo_search": "HEURISTIC",
        "do_copy_in_default_stream": True,
        "arena_extend_strategy": "kSameAsRequested",
    },
)
_CPU_PROVIDER = ("CPUExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"})

# 允许显式回退 CPU (调试/对照/无显卡机器): MARKUSHRECO_ONNX_DEVICE=cpu
_DEVICE_ENV = "MARKUSHRECO_ONNX_DEVICE"

_preload_done = False


def _nvidia_lib_dirs() -> List[Path]:
    """返回所有 pip 版 nvidia 运行库目录 (site-packages/nvidia/*/lib)。"""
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
    """读取当前进程已加载的动态库清单 (Linux 下用于跳过重复加载)。"""
    try:
        return Path("/proc/self/maps").read_text(errors="ignore")
    except OSError:
        return ""


def preload_cuda_runtime_libraries() -> int:
    """以 ``RTLD_GLOBAL`` 预加载 pip 版 nvidia CUDA/cuDNN 动态库。

    Returns:
        本次新加载的库数量 (0 表示全部已由 PyTorch 等提前加载)。
    """
    global _preload_done
    if _preload_done:
        return 0

    maps = _loaded_library_names()
    pending: List[Path] = []
    for lib_dir in _nvidia_lib_dirs():
        for so_path in sorted(lib_dir.glob("*.so*")):
            # 只加载真实文件, 跳过 .so -> .so.12 之类的开发符号链接
            if so_path.is_symlink() or not so_path.is_file():
                continue
            if not so_path.name.startswith(_CUDA_LIB_HINTS):
                continue
            if maps and so_path.name in maps:
                continue
            pending.append(so_path)

    loaded = 0
    # 依赖顺序未知时多轮重试: 某一轮加载失败的库往往在其依赖加载成功后即可加载
    for _ in range(4):
        if not pending:
            break
        remaining: List[Path] = []
        for so_path in pending:
            try:
                ctypes.CDLL(str(so_path), mode=ctypes.RTLD_GLOBAL)
                loaded += 1
            except OSError as exc:
                logger.debug("ONNX GPU 引导: 暂无法加载 %s (%s)", so_path.name, exc)
                remaining.append(so_path)
        if len(remaining) == len(pending):
            logger.warning(
                "ONNX GPU 引导: %d 个 CUDA 库预加载失败 (例如 %s)。",
                len(remaining),
                remaining[0].name,
            )
            break
        pending = remaining

    _preload_done = True
    if loaded:
        logger.info("ONNX GPU 引导: 已预加载 %d 个 CUDA/cuDNN 运行库。", loaded)
    return loaded


def enable_mineru_onnx_cuda() -> bool:
    """在可用时启用 MinerU ONNX 的 CUDAExecutionProvider (CUDA 优先, CPU 兜底)。

    Returns:
        True 表示 CUDA EP 已就绪并完成 provider 注入; False 表示保持 CPU 推理。
    """
    forced = os.environ.get(_DEVICE_ENV, "cuda").strip().lower()
    if forced in {"cpu", "off", "false", "0"}:
        os.environ["MINERU_TABLE_DEVICE"] = "cpu"
        logger.info("ONNX GPU 引导: 已由 %s=%s 强制使用 CPU。", _DEVICE_ENV, forced)
        return False

    try:
        import torch

        if not torch.cuda.is_available():
            logger.info("ONNX GPU 引导: PyTorch 未检测到可用 CUDA 设备, 保持 CPU 推理。")
            return False
    except Exception as exc:  # pragma: no cover - 环境缺 torch 时优雅降级
        logger.warning("ONNX GPU 引导: PyTorch CUDA 不可用 (%s), 保持 CPU 推理。", exc)
        return False

    # 必须在 import onnxruntime / 创建会话之前完成预加载
    preload_cuda_runtime_libraries()

    try:
        import onnxruntime as ort
    except Exception as exc:  # pragma: no cover
        logger.warning("ONNX GPU 引导: onnxruntime 导入失败 (%s), 保持 CPU 推理。", exc)
        return False

    available = ort.get_available_providers()
    if "CUDAExecutionProvider" not in available:
        logger.warning(
            "ONNX GPU 引导: 当前 onnxruntime 未提供 CUDAExecutionProvider (可用: %s), 保持 CPU 推理。",
            available,
        )
        return False

    os.environ["MINERU_TABLE_DEVICE"] = "cuda"
    try:
        import mineru.model.runtime.onnx as rto

        rto.ort_providers = lambda device=None: [_CUDA_PROVIDER, _CPU_PROVIDER]
    except Exception as exc:
        logger.warning("ONNX GPU 引导: MinerU provider 注入失败 (%s), 保持 CPU 推理。", exc)
        return False

    logger.info(
        "ONNX GPU 引导: CUDAExecutionProvider 已启用 (onnxruntime %s, providers=%s)。",
        ort.__version__,
        available,
    )
    return True


__all__ = ["preload_cuda_runtime_libraries", "enable_mineru_onnx_cuda"]