# -*- coding: utf-8 -*-
"""统一的外部依赖与动态路径解析器 (Dependency & Path Resolver).

提供生产级、跨平台、多级优先级的依赖发现引导机制。
特别解决 MolScribe 等外部算法库的动态注入与友好错误诊断。
"""

import importlib.util
import logging
import os
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# 项目根目录 (自动向上解析到仓库根目录)
def _find_repo_root() -> Path:
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        if (parent / "markushreco").is_dir():
            return parent
    return cur.parents[3]

_REPO_ROOT = _find_repo_root()

# 开发机历史默认路径 (作为最后降级回退，保证旧环境 100% 向后兼容)
_LEGACY_EXTERNAL_FALLBACK = Path(r"E:\Desktop\WorkPlace\external_projects")


class DependencyResolutionError(ImportError):
    """当必需的外部依赖未在任何候选路径中找到时抛出的结构化友好异常。"""
    pass


def _is_importable(module_name: str) -> bool:
    """检查模块是否已在当前 Python 搜索路径或 sys.modules 中可导入。"""
    if module_name in sys.modules:
        return True
    try:
        spec = importlib.util.find_spec(module_name)
        return spec is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _try_add_candidate_path(candidate: Path, target_pkg: str = "molscribe") -> bool:
    """如果 candidate 路径存在且能使 target_pkg 可导入，将其加入 sys.path 并返回 True。"""
    if not candidate.exists():
        return False

    candidate_resolved = candidate.resolve()
    candidate_str = str(candidate_resolved)

    # 情况 A: candidate 直接就是 target_pkg 目录 (例如 /path/to/molscribe)
    # 此时需要将其父目录加入 sys.path 以便 import molscribe
    if candidate.is_dir() and candidate.name == target_pkg and (candidate / "__init__.py").exists():
        parent_str = str(candidate_resolved.parent)
        if parent_str not in sys.path:
            sys.path.insert(0, parent_str)
        if _is_importable(target_pkg):
            return True

    # 情况 B: candidate 是包含 target_pkg 的父目录 (例如 external 或 external_projects)
    if candidate.is_dir() and (candidate / target_pkg / "__init__.py").exists():
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)
        if _is_importable(target_pkg):
            return True

    # 情况 C: candidate 目录本身尝试加入 sys.path
    if candidate.is_dir():
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)
        if _is_importable(target_pkg):
            return True

    return False


def resolve_molscribe_path(required: bool = True) -> Optional[Path]:
    """多级优先级动态解析 MolScribe 路径并注入 sys.path。

    解析优先级：
    1. 优先级 1：当前 Python 环境已安装或已在 sys.path / sys.modules 中；
    2. 优先级 2：环境变量 MOLSCRIBE_PATH 或 EXTERNAL_PROJECTS_DIR；
    3. 优先级 3：探测项目根目录内置的 external/molscribe 或 external/；
    4. 优先级 4：降级回退到开发机历史目录 (向后兼容)；
    5. 若均未找到且 required=True，抛出附带修复指引的 DependencyResolutionError。

    Returns:
        成功解析到的路径 (Path)，或如果已在系统环境中则返回 None；未找到且 required=False 则返回 None。
    """
    # 1. 优先级 1：当前环境已直接可导入
    if _is_importable("molscribe"):
        logger.debug("Dependency 'molscribe' is already available in Python environment.")
        return None

    # 2. 优先级 2：优先读取配置文件 external_tools.molscribe_path
    try:
        from markushreco.core.config import settings
        if hasattr(settings, "external_tools") and settings.external_tools.molscribe_path:
            cfg_path = settings.resolve_path(settings.external_tools.molscribe_path)
            if cfg_path and cfg_path.exists() and _try_add_candidate_path(cfg_path, "molscribe"):
                logger.info("Loaded 'molscribe' via config external_tools: %s", cfg_path)
                return cfg_path
    except Exception:
        pass

    # 3. 优先级 3：读取环境变量
    env_keys = ["MOLSCRIBE_PATH", "EXTERNAL_PROJECTS_DIR"]
    for env_key in env_keys:
        env_val = os.environ.get(env_key)
        if env_val:
            candidate = Path(env_val).expanduser().resolve()
            if _try_add_candidate_path(candidate, "molscribe"):
                logger.info("Loaded 'molscribe' via %s=%s", env_key, env_val)
                return candidate
            if (candidate / "molscribe").exists():
                if _try_add_candidate_path(candidate / "molscribe", "molscribe"):
                    logger.info("Loaded 'molscribe' via %s=%s/molscribe", env_key, env_val)
                    return candidate / "molscribe"

    # 3. 优先级 3：探测项目内置 external/ 目录
    repo_candidates = [
        _REPO_ROOT / "external",
        _REPO_ROOT / "external" / "molscribe",
        _REPO_ROOT / "external_projects",
        _REPO_ROOT / "external_projects" / "molscribe",
        _REPO_ROOT.parent / "external_projects",
        _REPO_ROOT.parent / "external_projects" / "molscribe",
    ]
    for cand in repo_candidates:
        if cand.exists() and _try_add_candidate_path(cand, "molscribe"):
            logger.info("Loaded 'molscribe' from project candidate path: %s", cand)
            return cand

    # 4. 优先级 4：开发机历史目录降级回退
    if _LEGACY_EXTERNAL_FALLBACK.exists() and _try_add_candidate_path(_LEGACY_EXTERNAL_FALLBACK, "molscribe"):
        logger.warning(
            "Loaded 'molscribe' from legacy fallback path: %s. "
            "Please configure MOLSCRIBE_PATH or use external/molscribe for production deployments.",
            _LEGACY_EXTERNAL_FALLBACK,
        )
        return _LEGACY_EXTERNAL_FALLBACK

    # 5. 若均未找到
    if _is_importable("molscribe"):
        return None

    if required:
        error_msg = (
            "\n" + "=" * 75 + "\n"
            "[MarkushReco 依赖解析错误]: 未能找到必需的核心拓扑识别模块 'molscribe'！\n"
            "=" * 75 + "\n"
            "系统已尝试以下途径均未发现有效的 molscribe 安装:\n"
            "  1. 当前 Python 虚拟环境与标准包搜索路径 (sys.path)\n"
            f"  2. 环境变量 (MOLSCRIBE_PATH, EXTERNAL_PROJECTS_DIR): 当前值分别为 [{os.environ.get('MOLSCRIBE_PATH')}], [{os.environ.get('EXTERNAL_PROJECTS_DIR')}]\n"
            f"  3. 项目内置目录: {_REPO_ROOT / 'external' / 'molscribe'}\n"
            f"  4. 历史回退路径: {_LEGACY_EXTERNAL_FALLBACK}\n\n"
            "【解决方案建议】:\n"
            "  方案 A (推荐): 设置环境变量指向包含 molscribe 的目录，例如:\n"
            "      Windows PowerShell:  $env:MOLSCRIBE_PATH = 'D:/projects/molscribe'\n"
            "      Linux / macOS:       export MOLSCRIBE_PATH=/path/to/molscribe\n"
            "  方案 B: 将 molscribe 源码置于项目根目录的 external/ 目录下:\n"
            f"      {_REPO_ROOT / 'external' / 'molscribe'}\n"
            "  方案 C: 将 molscribe 安装到当前 Python 环境:\n"
            "      pip install -e /path/to/molscribe\n"
            "=" * 75
        )
        raise DependencyResolutionError(error_msg)

    return None


def _ensure_legacy_torchtext_shim() -> bool:
    """按需注入 OpenNMT-py 2.2.0 所需的 torchtext 兼容垫片。

    背景：``OpenNMT-py==2.2.0`` 的 ``onmt/__init__.py`` 会 import ``onmt.inputters``，
    后者依赖早已被 torchtext 移除的 ``torchtext.data`` / ``torchtext.vocab`` API；
    而该 API 的最后一个可用版本无法运行在 Python 3.10 + PyTorch 2.x 上。

    策略（跨平台安全）：
    1. 若当前环境已有可导入的 ``torchtext``（例如 Windows 开发机），**什么都不做**；
    2. 否则把仓库内置垫片 ``external/onmt_torchtext_shim`` 注入 ``sys.path``。

    垫片只提供占位符号以满足上述**未被 MolScribe 使用**的导入链，因此不会改变推理行为。

    Returns:
        True 表示本次注入了垫片；False 表示环境已有 torchtext 或垫片缺失。
    """
    if _is_importable("torchtext"):
        return False

    shim_root = _REPO_ROOT / "external" / "onmt_torchtext_shim"
    if not (shim_root / "torchtext" / "__init__.py").exists():
        return False

    shim_str = str(shim_root)
    if shim_str not in sys.path:
        sys.path.insert(0, shim_str)
    if _is_importable("torchtext"):
        logger.info("Loaded legacy torchtext shim from: %s", shim_root)
        return True
    return False


def ensure_molscribe_available(required: bool = True) -> bool:
    """简易包装函数：确保 molscribe 依赖可用。"""
    _ensure_legacy_torchtext_shim()
    try:
        resolve_molscribe_path(required=required)
        return _is_importable("molscribe")
    except DependencyResolutionError:
        if required:
            raise
        return False
