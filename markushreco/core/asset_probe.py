# -*- coding: utf-8 -*-
"""Low-level asset path resolution, probe validation, and dependency inspection."""

from __future__ import annotations

import importlib
import importlib.metadata as importlib_metadata
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def resolve_asset_path(raw_path: str) -> Path:
    """Resolve asset target path relative to project root or home directory."""
    if raw_path.startswith("~"):
        return Path(os.path.expanduser(raw_path)).resolve()
    p = Path(raw_path)
    return p.resolve() if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def to_display_path(path: Optional[Path]) -> str:
    """Format path relative to PROJECT_ROOT when inside repository, else full path."""
    if not path:
        return ""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


def dir_size_mb(directory: Path) -> float:
    """Compute cumulative regular-file size in MB across a directory tree."""
    total_bytes = 0
    stack = [directory]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    if entry.is_file(follow_symlinks=False):
                        total_bytes += entry.stat(follow_symlinks=False).st_size
                    elif entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
        except OSError:
            continue
    return round(total_bytes / (1024 * 1024), 2)


def check_file_candidate(path: Path, min_size_mb: float) -> Tuple[bool, float, bool]:
    """Return (is_valid, rounded_size_mb, is_corrupt) for a checkpoint file path."""
    if not (path.is_file() and path.exists()):
        return False, 0.0, False
    raw_mb = path.stat().st_size / (1024 * 1024)
    size_mb = round(raw_mb, 2)
    if min_size_mb and raw_mb < min_size_mb:
        return False, size_mb, True
    return True, size_mb, False


def resolve_configured_model_path(
    asset_id: str,
    info: Dict[str, Any],
    preferred_path: Optional[Path] = None,
) -> Tuple[Optional[Path], str]:
    """Resolve authoritative loading path from live env var, caller config, or settings (models.yaml)."""
    env_var = info.get("env_var")
    if env_var:
        env_val = os.getenv(env_var, "").strip()
        if env_val:
            p = resolve_asset_path(env_val)
            return p, to_display_path(p)

    if preferred_path is not None:
        raw_s = str(preferred_path).strip()
        if raw_s and raw_s != ".":
            p = resolve_asset_path(raw_s)
            if p != PROJECT_ROOT:
                return p, to_display_path(p)

    try:
        from markushreco.settings import settings

        for cfg_key in [asset_id, *(info.get("required_by") or [])]:
            try:
                mcfg = settings.get_model_config(cfg_key)
            except KeyError:
                continue
            raw_mp = getattr(mcfg, "model_path", None)
            if raw_mp and str(raw_mp).strip():
                p = resolve_asset_path(str(raw_mp).strip())
                if p != PROJECT_ROOT:
                    return p, to_display_path(p)
    except Exception:
        pass

    return None, ""


def _dir_file_nonempty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _dir_candidate_ready(cand: Path, check_files: List[str]) -> bool:
    """Validate whether directory-based asset contains all expected non-empty probe files."""
    if not (cand.is_dir() and cand.exists()):
        return False
    if check_files:
        return all(_dir_file_nonempty(cand / rel) or _dir_file_nonempty(cand / Path(rel).name) for rel in check_files)
    return any(cand.iterdir())


def check_directory_asset(
    info: Dict[str, Any],
    configured_path: Optional[Path],
    configured_display: str,
) -> Dict[str, Any]:
    """Inspect a directory-backed asset pack such as MinerU ONNX."""
    target_rel = info.get("target_dir", "")
    target_path = resolve_asset_path(target_rel) if target_rel else None
    raw_checks = info.get("check_files") or ([] if not info.get("check_file") else [info["check_file"]])
    check_files = [str(x) for x in raw_checks if str(x).strip()]
    min_size = float(info.get("min_size_mb", 0.0))

    primary_path = configured_path or target_path
    primary_display = configured_display or target_rel
    ready, corrupt_seen = False, False
    actual_path, actual_size_mb, missing_reason = None, 0.0, ""

    if configured_path is not None:
        if configured_path.is_file() and configured_path.exists():
            actual_size_mb = round(configured_path.stat().st_size / (1024 * 1024), 2)
            if min_size and actual_size_mb < min_size:
                corrupt_seen = True
                missing_reason = f"模型权重大小异常 ({actual_size_mb} MB < 期望最小 {min_size} MB)"
            else:
                ready, actual_path = True, configured_path
        elif configured_path.is_dir() and _dir_candidate_ready(configured_path, check_files):
            actual_size_mb = dir_size_mb(configured_path)
            if min_size and actual_size_mb < min_size:
                corrupt_seen = True
                missing_reason = f"模型目录体积异常 ({actual_size_mb} MB < 期望最小 {min_size} MB)"
            else:
                ready, actual_path = True, configured_path
    else:
        mineru_dir = os.getenv("MINERU_MODEL_DIR", "").strip()
        cand_list = []
        if target_path is not None:
            cand_list.append(target_path)
        if mineru_dir:
            cand_list.insert(0, resolve_asset_path(mineru_dir))
        for alt_rel in info.get("alternate_dirs") or []:
            if str(alt_rel).strip():
                cand_list.append(resolve_asset_path(str(alt_rel).strip()))

        for cand in cand_list:
            if primary_path is None:
                primary_path, primary_display = cand, to_display_path(cand)
            matched_dir = None
            if _dir_candidate_ready(cand, check_files):
                matched_dir = cand
            elif (cand / "OCR" / "paddleocr").is_dir() and _dir_candidate_ready(cand / "OCR" / "paddleocr", check_files):
                matched_dir = cand / "OCR" / "paddleocr"

            if matched_dir is not None:
                cand_size = dir_size_mb(matched_dir)
                if min_size and cand_size < min_size:
                    corrupt_seen, actual_size_mb = True, cand_size
                    missing_reason = f"模型目录体积异常 ({cand_size} MB < 期望最小 {min_size} MB)"
                    continue
                ready, actual_path, actual_size_mb = True, matched_dir, cand_size
                break

    status = "ready" if ready else ("corrupt" if corrupt_seen else "missing")
    if not ready and not corrupt_seen:
        missing_reason = "模型权重未就绪"
    return {
        "ready": ready, "status": status,
        "primary_path": primary_path, "primary_display": primary_display,
        "actual_path": actual_path, "actual_size_mb": actual_size_mb, "missing_reason": missing_reason,
    }


def check_file_asset(
    info: Dict[str, Any],
    configured_path: Optional[Path],
    configured_display: str,
) -> Dict[str, Any]:
    """Inspect a single-file checkpoint strictly against its configured target path."""
    target_rel = info.get("target", "")
    target_path = resolve_asset_path(target_rel) if target_rel else None
    min_size = float(info.get("min_size_mb", 0.0))

    primary_path = configured_path or target_path
    primary_display = configured_display or target_rel
    ready, corrupt_seen = False, False
    actual_path, actual_size_mb, missing_reason = None, 0.0, ""

    if primary_path is not None:
        ok, sz, corrupt = check_file_candidate(primary_path, min_size)
        if ok:
            ready, actual_path, actual_size_mb = True, primary_path, sz
        elif corrupt:
            corrupt_seen, actual_size_mb = True, sz
            missing_reason = f"模型权重大小异常 ({sz} MB < 期望最小 {min_size} MB)"

    status = "ready" if ready else ("corrupt" if corrupt_seen else "missing")
    if not ready and not corrupt_seen:
        missing_reason = "模型权重未就绪"
    return {
        "ready": ready, "status": status,
        "primary_path": primary_path, "primary_display": primary_display,
        "actual_path": actual_path, "actual_size_mb": actual_size_mb, "missing_reason": missing_reason,
    }


def _parse_version(ver_str: Optional[str]):
    """Parse version string via packaging.version.Version with numeric tuple fallback."""
    if not ver_str or ver_str == "unknown":
        return None
    try:
        from packaging.version import Version
        return Version(str(ver_str))
    except Exception:
        nums = [int(x) for x in re.findall(r"\d+", str(ver_str))[:4]]
        return tuple(nums) if nums else None


def _resolve_dist_version(pkg: str, aliases: List[str], mod: Any) -> Optional[str]:
    """Resolve installed distribution version cleanly, falling back to module __version__."""
    for dist_name in [pkg] + list(aliases or []):
        try:
            v = importlib_metadata.version(dist_name)
            if v:
                return str(v)
        except importlib_metadata.PackageNotFoundError:
            continue
        except Exception:
            continue
    ver_attr = getattr(mod, "__version__", None)
    return str(ver_attr) if ver_attr else "unknown"


def _evaluate_version_bounds(ver_str: Optional[str], item: Dict[str, Any]) -> Tuple[bool, str, str]:
    """Check installed version against min_version / max_version_exclusive and recommended_version."""
    min_v_raw = item.get("min_version")
    max_excl_raw = item.get("max_version_exclusive")
    rec_raw = item.get("recommended_version")
    parsed = _parse_version(ver_str)
    if parsed is None:
        return True, "", ""

    issues: List[str] = []
    if min_v_raw:
        min_v = _parse_version(str(min_v_raw))
        if min_v is not None and _compare_versions(parsed, min_v) < 0:
            issues.append(f"installed {ver_str} < required >={min_v_raw}")
    if max_excl_raw:
        max_v = _parse_version(str(max_excl_raw))
        if max_v is not None and _compare_versions(parsed, max_v) >= 0:
            issues.append(f"installed {ver_str} >= unsupported {max_excl_raw}")

    warning = ""
    if rec_raw:
        rec_v = _parse_version(str(rec_raw))
        if rec_v is not None and _compare_versions(parsed, rec_v) != 0:
            warning = f"recommended {rec_raw} for exact golden parity (installed {ver_str})"

    return len(issues) == 0, "; ".join(issues), warning


def _compare_versions(lhs: Any, rhs: Any) -> int:
    """Compare either two packaging.Version instances or normalized integer tuples."""
    if type(lhs) is not type(rhs):
        lhs = tuple(int(x) for x in re.findall(r"\d+", str(lhs))[:4])
        rhs = tuple(int(x) for x in re.findall(r"\d+", str(rhs))[:4])
    return -1 if lhs < rhs else (1 if lhs > rhs else 0)


def probe_python_dependencies(dep_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Inspect runtime importability and version compatibility for declared Python packages."""
    results = []
    for item in dep_items:
        pkg = item.get("package", "")
        imp_name = item.get("import_name", pkg)
        aliases = item.get("dist_aliases") or []
        installed, compatible, ver_str, error_msg, ver_issue, ver_warn = (
            False,
            False,
            None,
            "",
            "",
            "",
        )
        try:
            mod = importlib.import_module(imp_name)
            installed = True
            ver_str = _resolve_dist_version(pkg, aliases, mod)
            compatible, ver_issue, ver_warn = _evaluate_version_bounds(ver_str, item)
        except Exception as e:
            error_msg = str(e)
        results.append({
            "package": pkg,
            "import_name": imp_name,
            "installed": installed,
            "compatible": compatible,
            "version": ver_str,
            "min_version": item.get("min_version"),
            "max_version_exclusive": item.get("max_version_exclusive"),
            "recommended_version": item.get("recommended_version"),
            "version_issue": ver_issue,
            "version_warning": ver_warn,
            "required": item.get("required", True),
            "tier": item.get("tier", "core"),
            "install_hint": item.get("install_hint", f"pip install {pkg}"),
            "error": error_msg,
        })
    return results
