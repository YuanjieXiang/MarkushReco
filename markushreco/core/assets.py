# -*- coding: utf-8 -*-
"""
MarkushReco Unified Asset Management & Diagnostic Engine.

Enforces explicit asset contract:
- Proprietary Fine-tuned Models: Strict presence check with actionable manual placement guides.
- Public Open-source Models: Verifiable automatic download with atomic replacement.
- Python Dependencies: Runtime environment inspection.
"""

from __future__ import annotations

import importlib
import logging
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class AssetError(Exception):
    """Base exception for MarkushReco asset and dependency errors."""

    def __init__(self, message: str, payload: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.payload = payload or {}


class MissingCustomModelError(AssetError):
    """Raised when a proprietary fine-tuned model checkpoint is missing or corrupt."""
    pass


class MissingOpenAssetError(AssetError):
    """Raised when an open-source model checkpoint is missing."""
    pass


class MissingDependencyError(AssetError):
    """Raised when an essential Python library is not installed in the environment."""
    pass


def get_assets_manifest_path() -> Path:
    """Return path to configs/assets.yaml."""
    return PROJECT_ROOT / "configs" / "assets.yaml"


def load_assets_manifest() -> Dict[str, Any]:
    """Load asset registry declarative manifest."""
    p = get_assets_manifest_path()
    if not p.exists():
        logger.warning(f"Assets manifest not found at {p}")
        return {"assets": {}, "python_dependencies": []}
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {"assets": {}, "python_dependencies": []}


def resolve_asset_path(raw_path: str) -> Path:
    """Resolve asset target path relative to project root or home directory."""
    if raw_path.startswith("~"):
        return Path(os.path.expanduser(raw_path)).resolve()
    p = Path(raw_path)
    return p.resolve() if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def _check_file_candidate(path: Path, min_size_mb: float) -> Tuple[bool, float, bool]:
    """Return (is_valid, size_mb, is_corrupt) for a single checkpoint file path."""
    if not (path.is_file() and path.exists()):
        return False, 0.0, False
    size_mb = round(path.stat().st_size / (1024 * 1024), 2)
    if min_size_mb and size_mb < min_size_mb:
        return False, size_mb, True
    return True, size_mb, False


def check_single_asset(asset_id: str, info: Dict[str, Any]) -> Dict[str, Any]:
    """Check physical status, size, and readiness of a registered model asset."""
    category = info.get("category", "public_model")
    name_zh = info.get("name_zh") or info.get("name", asset_id)
    name_en = info.get("name_en") or info.get("name", asset_id)
    guide_zh = info.get("guide_zh") or info.get("guide", "")
    guide_en = info.get("guide_en") or info.get("guide", "")

    target_rel = info.get("target") or info.get("target_dir", "")
    target_path = resolve_asset_path(target_rel) if target_rel else None
    min_size = float(info.get("min_size_mb", 0.0))

    ready = False
    actual_path: Optional[Path] = None
    actual_size_mb: float = 0.0
    status = "missing"
    missing_reason = ""

    # Directory-based asset check (e.g. MinerU ONNX pack)
    if target_path and info.get("target_dir"):
        check_file_rel = info.get("check_file")
        if check_file_rel:
            probe_f = target_path / check_file_rel
            ready = probe_f.exists()
            if ready:
                actual_path = target_path
                actual_size_mb = round(probe_f.stat().st_size / (1024 * 1024), 2)
        elif target_path.is_dir() and target_path.exists() and any(target_path.iterdir()):
            ready = True
            actual_path = target_path
    else:
        candidates: List[Path] = []
        env_var = info.get("env_var")
        if env_var and os.getenv(env_var, "").strip():
            candidates.append(resolve_asset_path(os.getenv(env_var, "").strip()))
        if target_path:
            candidates.append(target_path)
        for fb in info.get("fallback_targets", []):
            candidates.append(resolve_asset_path(fb))

        for cand in candidates:
            ok, sz, corrupt = _check_file_candidate(cand, min_size)
            if ok:
                ready = True
                actual_path = cand
                actual_size_mb = sz
                break
            if corrupt and status != "corrupt":
                status = "corrupt"
                actual_size_mb = sz
                missing_reason = f"模型权重大小异常 ({sz} MB < 期望最小 {min_size} MB)"

    if ready:
        status = "ready"
    elif status != "corrupt":
        status = "missing"
        missing_reason = "模型权重未就绪"

    return {
        "id": asset_id,
        "name": name_zh,
        "name_zh": name_zh,
        "name_en": name_en,
        "category": category,
        "ready": ready,
        "status": status,
        "target_path": str(target_path) if target_path else "",
        "target_display": target_rel,
        "actual_path": str(actual_path) if actual_path else "",
        "actual_size_mb": actual_size_mb,
        "expected_size_mb": info.get("expected_size_mb"),
        "guide": guide_zh,
        "guide_zh": guide_zh,
        "guide_en": guide_en,
        "missing_reason": missing_reason,
        "can_auto_download": category == "public_model",
    }


def inspect_python_dependencies() -> List[Dict[str, Any]]:
    """Inspect status of critical Python runtime dependencies."""
    manifest = load_assets_manifest()
    results = []
    for item in manifest.get("python_dependencies", []):
        pkg = item.get("package", "")
        imp_name = item.get("import_name", pkg)
        min_ver = item.get("min_version")
        installed = False
        ver_str = None
        error_msg = ""
        try:
            mod = importlib.import_module(imp_name)
            installed = True
            ver_str = getattr(mod, "__version__", "unknown")
        except Exception as e:
            error_msg = str(e)

        results.append({
            "package": pkg,
            "import_name": imp_name,
            "installed": installed,
            "version": ver_str,
            "min_version": min_ver,
            "required": item.get("required", True),
            "install_hint": item.get("install_hint", f"pip install {pkg}"),
            "error": error_msg,
        })
    return results


def inspect_all_assets() -> Dict[str, Any]:
    """Run full asset and dependency health check."""
    manifest = load_assets_manifest()
    raw_assets = manifest.get("assets", {})

    inspected_assets = {}
    missing_proprietary = []
    missing_public = []

    for aid, ainfo in raw_assets.items():
        res = check_single_asset(aid, ainfo)
        inspected_assets[aid] = res
        if not res["ready"]:
            if res["category"] == "proprietary":
                missing_proprietary.append(res)
            else:
                missing_public.append(res)

    packages = inspect_python_dependencies()
    missing_packages = [p for p in packages if not p["installed"] and p["required"]]

    all_ready = (len(missing_proprietary) == 0 and len(missing_public) == 0 and len(missing_packages) == 0)

    return {
        "all_ready": all_ready,
        "proprietary_ready": len(missing_proprietary) == 0,
        "public_ready": len(missing_public) == 0,
        "packages_ready": len(missing_packages) == 0,
        "assets": inspected_assets,
        "packages": packages,
        "summary": {
            "total_assets": len(inspected_assets),
            "ready_assets": len(inspected_assets) - len(missing_proprietary) - len(missing_public),
            "missing_proprietary": missing_proprietary,
            "missing_public": missing_public,
            "missing_packages": missing_packages,
        },
    }


def ensure_asset_for_model(model_key: str, preferred_path: Optional[Path] = None) -> Path:
    """Pre-flight check before model loading.

    Raises MissingCustomModelError for proprietary models with actionable diagnostic payload.
    """
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})

    canonical_key = {
        "bracket_text_obb": "unified_obb_det",
        "unified_obb": "unified_obb_det",
        "molscribe_markush": "mol_rec",
        "molscribe": "mol_rec",
        "oxr_dfine": "oxr_layout",
        "oxr_layout_model": "oxr_layout",
        "moldet": "mol_extract",
        "moldetv2": "mol_extract",
    }.get(model_key, model_key)

    ainfo = assets.get(canonical_key)
    if not ainfo:
        if preferred_path and preferred_path.exists():
            return preferred_path
        return preferred_path or PROJECT_ROOT

    stat = check_single_asset(canonical_key, ainfo)
    if stat["ready"]:
        return Path(stat["actual_path"])

    name_zh = stat.get("name_zh") or stat.get("name", canonical_key)
    name_en = stat.get("name_en") or stat.get("name", canonical_key)

    if stat["category"] == "proprietary":
        raise MissingCustomModelError(
            f"核心微调模型权重未就绪: {name_zh}",
            payload={
                "code": "CUSTOM_MODEL_MISSING",
                "asset_id": canonical_key,
                "name": name_zh,
                "name_zh": name_zh,
                "name_en": name_en,
                "target_path": stat["target_display"],
                "absolute_target": stat["target_path"],
                "expected_size_mb": stat["expected_size_mb"],
                "guide": stat.get("guide_zh", ""),
                "guide_zh": stat.get("guide_zh", ""),
                "guide_en": stat.get("guide_en", ""),
                "can_auto_download": False,
            },
        )

    raise MissingOpenAssetError(
        f"开源模型权重未就绪: {name_zh}",
        payload={
            "code": "OPEN_ASSET_MISSING",
            "asset_id": canonical_key,
            "name": name_zh,
            "name_zh": name_zh,
            "name_en": name_en,
            "target_path": stat["target_display"],
            "can_auto_download": True,
            "guide": stat.get("guide_zh", ""),
            "guide_zh": stat.get("guide_zh", ""),
            "guide_en": stat.get("guide_en", ""),
        },
    )


def _download_from_modelscope(repo: str, file_name: str) -> Optional[str]:
    """Helper to download checkpoint from ModelScope hub."""
    try:
        from modelscope.hub.file_download import model_file_download
        return model_file_download(model_id=repo, file_path=file_name)
    except Exception as e:
        logger.warning(f"ModelScope hub download error: {e}")
        return None


def _download_http_stream(url: str, target_path: Path, emit: Callable[..., None]) -> None:
    """Download URL to a .part temp file in 64KB chunks and atomically rename."""
    part_file = target_path.with_suffix(target_path.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp, open(part_file, "wb") as out:
            total_size = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            last_pct = -5
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if total_size > 0:
                    pct = min(95, int((downloaded / total_size) * 100))
                    if pct - last_pct >= 2:
                        last_pct = pct
                        mb, tot_mb = downloaded / (1024 * 1024), total_size / (1024 * 1024)
                        emit(pct, f"正在下载 {mb:.1f} / {tot_mb:.1f} MB ({pct}%)")
        part_file.replace(target_path)
    except Exception:
        part_file.unlink(missing_ok=True)
        raise


def download_public_asset(
    asset_id: str,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """Download an open-source model asset to temporary file and atomically install it."""
    manifest = load_assets_manifest()
    canonical_id = {
        "oxr_layout_model": "oxr_layout",
        "moldet": "mol_extract",
    }.get(asset_id, asset_id)

    ainfo = manifest.get("assets", {}).get(canonical_id)
    if not ainfo:
        raise ValueError(f"Unknown asset id: {canonical_id}")

    if ainfo.get("category") == "proprietary":
        raise ValueError(f"Asset '{canonical_id}' is proprietary and must be manually provided.")

    def emit(pct: int, msg: str, **kwargs):
        if progress_callback:
            try:
                progress_callback({"asset_id": canonical_id, "percent": pct, "message": msg, **kwargs})
            except Exception:
                pass

    name_label = ainfo.get("name_zh") or ainfo.get("name", canonical_id)
    emit(5, f"准备下载模型: {name_label}...")

    # Case 1: MinerU built-in downloader
    if ainfo.get("downloader") == "mineru_builtin":
        emit(20, "调用 MinerU 官方引擎下载 ONNX 模型包...")
        try:
            from mineru.model.download import download_model_repo
            download_model_repo("MinerU-4_models_onnx", source=os.getenv("MINERU_MODEL_SOURCE"))
            emit(100, "MinerU ONNX 模型库下载完成")
            return True
        except Exception as e:
            logger.exception(f"MinerU download failed: {e}")
            emit(-1, f"MinerU 下载失败: {e}", error=str(e))
            raise

    # Case 2: Public model weights (ModelScope / HTTP)
    target_path = resolve_asset_path(ainfo.get("target", f"experiments/ckpts/{canonical_id}"))
    target_path.parent.mkdir(parents=True, exist_ok=True)
    part_file = target_path.with_suffix(target_path.suffix + ".part")

    for src in ainfo.get("sources", []):
        kind = src.get("kind")
        if kind == "modelscope" and src.get("repo"):
            repo, file_name = src["repo"], src.get("file", target_path.name)
            emit(20, f"从 ModelScope 下载模型权重 ({repo})...")
            try:
                cached_file = _download_from_modelscope(repo, file_name)
                if cached_file and Path(cached_file).exists():
                    emit(85, "权重下载完成，正在部署...")
                    shutil.copy2(cached_file, part_file)
                    part_file.replace(target_path)
                    emit(100, "模型权重安装就绪")
                    return True
            except Exception as e:
                part_file.unlink(missing_ok=True)
                logger.warning(f"ModelScope download failed from {repo}/{file_name}: {e}")
        elif kind == "http" and src.get("url"):
            emit(15, "从公共镜像下载模型权重...")
            try:
                _download_http_stream(src["url"], target_path, emit)
                emit(100, "模型权重下载完成")
                return True
            except Exception as e:
                logger.warning(f"HTTP download failed from {src['url']}: {e}")

    raise RuntimeError(f"未能从任何配置源成功下载资产: {canonical_id}")
