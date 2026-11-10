# -*- coding: utf-8 -*-
"""Unified External Dependency and Dynamic Path Resolver.

Provides production-grade, cross-platform, multi-tier dependency discovery mechanisms.
Resolves dynamic injection and actionable diagnostics for external libraries like MolScribe.
"""

import importlib.util
import logging
import os
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Repository root directory
def _find_repo_root() -> Path:
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        if (parent / "markushreco").is_dir():
            return parent
    return cur.parents[3]

_REPO_ROOT = _find_repo_root()

# Legacy development fallback path (for backward compatibility)
_LEGACY_EXTERNAL_FALLBACK = Path(r"E:\Desktop\WorkPlace\external_projects")


class DependencyResolutionError(ImportError):
    """Structured actionable exception raised when a required external dependency is not found."""
    pass


def _is_importable(module_name: str) -> bool:
    """Check if module is importable in current Python search path or sys.modules."""
    if module_name in sys.modules:
        return True
    try:
        spec = importlib.util.find_spec(module_name)
        return spec is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _try_add_candidate_path(candidate: Path, target_pkg: str = "molscribe") -> bool:
    """If candidate path exists and enables target_pkg import, append to sys.path and return True."""
    if not candidate.exists():
        return False

    candidate_resolved = candidate.resolve()
    candidate_str = str(candidate_resolved)

    # Case A: candidate is target_pkg directory directly
    # Add parent directory to sys.path so target_pkg is importable
    if candidate.is_dir() and candidate.name == target_pkg and (candidate / "__init__.py").exists():
        parent_str = str(candidate_resolved.parent)
        if parent_str not in sys.path:
            sys.path.insert(0, parent_str)
        if _is_importable(target_pkg):
            return True

    # Case B: candidate is parent directory containing target_pkg
    if candidate.is_dir() and (candidate / target_pkg / "__init__.py").exists():
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)
        if _is_importable(target_pkg):
            return True

    # Case C: try adding candidate directory itself to sys.path
    if candidate.is_dir():
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)
        if _is_importable(target_pkg):
            return True

    return False


def resolve_molscribe_path(required: bool = True) -> Optional[Path]:
    """Resolve MolScribe path with multi-tier priority and inject into sys.path.

    Resolution priority:
    1. Tier 1: Current Python environment or already on sys.path / sys.modules;
    2. Tier 2: Environment variables MOLSCRIBE_PATH or EXTERNAL_PROJECTS_DIR;
    3. Tier 3: Built-in external/molscribe or external/ in repository root;
    4. Tier 4: Fallback to legacy development path;
    5. If not found and required=True, raises DependencyResolutionError with guidance.

    Returns:
        Resolved Path, or None if already in environment; None if optional and not found.
    """
    # 1. Tier 1: Directly importable in current environment
    if _is_importable("molscribe"):
        logger.debug("Dependency 'molscribe' is already available in Python environment.")
        return None

    # 2. Tier 2: Config file setting external_tools.molscribe_path
    try:
        from markushreco.core.config import settings
        if hasattr(settings, "external_tools") and settings.external_tools.molscribe_path:
            cfg_path = settings.resolve_path(settings.external_tools.molscribe_path)
            if cfg_path and cfg_path.exists() and _try_add_candidate_path(cfg_path, "molscribe"):
                logger.info("Loaded 'molscribe' via config external_tools: %s", cfg_path)
                return cfg_path
    except Exception as e:
        logger.debug("Failed checking external_tools molscribe_path: %s", e)

    # 3. Tier 3: Environment variables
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

    # 3. Tier 3: Probe repository built-in external/ directory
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

    # 4. Tier 4: Fallback to legacy development path
    if _LEGACY_EXTERNAL_FALLBACK.exists() and _try_add_candidate_path(_LEGACY_EXTERNAL_FALLBACK, "molscribe"):
        logger.warning(
            "Loaded 'molscribe' from legacy fallback path: %s. "
            "Please configure MOLSCRIBE_PATH or use external/molscribe for production deployments.",
            _LEGACY_EXTERNAL_FALLBACK,
        )
        return _LEGACY_EXTERNAL_FALLBACK

    # 5. If all paths exhausted
    if _is_importable("molscribe"):
        return None

    if required:
        error_msg = (
            "\n" + "=" * 75 + "\n"
            "[MarkushReco Dependency Error]: Required topology module 'molscribe' not found!\n"
            "=" * 75 + "\n"
            "The system attempted the following locations without finding molscribe:\n"
            "  1. Current Python environment and sys.path\n"
            f"  2. Environment variables (MOLSCRIBE_PATH, EXTERNAL_PROJECTS_DIR): current values [{os.environ.get('MOLSCRIBE_PATH')}], [{os.environ.get('EXTERNAL_PROJECTS_DIR')}]\n"
            f"  3. Repository internal directory: {_REPO_ROOT / 'external' / 'molscribe'}\n"
            f"  4. Legacy fallback path: {_LEGACY_EXTERNAL_FALLBACK}\n\n"
            "[Recommended Resolutions]:\n"
            "  Option A (Recommended): Set environment variable pointing to molscribe directory:\n"
            "      Windows PowerShell:  $env:MOLSCRIBE_PATH = 'D:/projects/molscribe'\n"
            "      Linux / macOS:       export MOLSCRIBE_PATH=/path/to/molscribe\n"
            "  Option B: Place molscribe source under project root external/:\n"
            f"      {_REPO_ROOT / 'external' / 'molscribe'}\n"
            "  Option C: Install molscribe into current Python environment:\n"
            "      pip install -e /path/to/molscribe\n"
            "=" * 75
        )
        raise DependencyResolutionError(error_msg)

    return None


def _ensure_legacy_torchtext_shim() -> bool:
    """Inject torchtext compatibility shim required by OpenNMT-py 2.2.0 on demand.

    Background: ``OpenNMT-py==2.2.0`` imports ``onmt.inputters`` in ``onmt/__init__.py``,
    which depends on ``torchtext.data`` / ``torchtext.vocab`` APIs deprecated and removed;
    and the last version with those APIs cannot run on Python 3.10 + PyTorch 2.x.

    Strategy (cross-platform safe):
    1. If current environment already has importable ``torchtext``, do nothing;
    2. Otherwise inject internal shim ``external/onmt_torchtext_shim`` into ``sys.path``.

    The shim only provides placeholder symbols for unused import chains, preserving inference behavior.

    Returns:
        True if shim was injected; False if torchtext already available or shim missing.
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
    """Simple wrapper: ensure molscribe dependencies are available."""
    _ensure_legacy_torchtext_shim()
    try:
        resolve_molscribe_path(required=required)
        return _is_importable("molscribe")
    except DependencyResolutionError:
        if required:
            raise
        return False


def ensure_opsin_available(required: bool = False) -> bool:
    """Simple wrapper: ensure OPSIN JAR dependency is available locally."""
    try:
        from markushreco.chemistry.substituents.opsin_adapter import ensure_opsin_jar
        jar = ensure_opsin_jar()
        return jar is not None and jar.is_file()
    except Exception as e:
        logger.warning("Could not ensure OPSIN availability: %s", e)
        if required:
            raise DependencyResolutionError(f"OPSIN JAR dependency missing: {e}") from e
        return False
