# -*- coding: utf-8 -*-
"""
MarkushReco Unified Asset Management & Diagnostic Engine.

Enforces explicit asset contract using active model configs as single source of truth:
- Proprietary Fine-tuned Models: Strict presence check with actionable manual placement guides.
- Public Open-source Models: Verifiable automatic download with atomic replacement.
- Python Dependencies: Runtime environment inspection.
- Tiered Architecture:
    * 'core' tier (Default): MolScribe-Markush, BracketText-OBB, PP-OCRv6 Rec ONNX, MolDetv2.
    * 'doc' tier (Optional): OXR D-FINE Layout, MinerU 4.0 ONNX Suite.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import yaml

from markushreco.core.asset_downloader import (
    download_http_stream as _download_http_stream,
    download_mineru_builtin,
    download_public_from_sources,
    download_text_rec_onnx,
)
from markushreco.core.asset_probe import (
    PROJECT_ROOT,
    check_directory_asset,
    check_file_asset,
    check_file_candidate as _check_file_candidate,
    probe_python_dependencies,
    resolve_asset_path,
    resolve_configured_model_path,
    to_display_path,
)

logger = logging.getLogger(__name__)

_CANONICAL_ASSET_ALIASES: Dict[str, str] = {
    "bracket_text_obb": "unified_obb_det",
    "brackettext_obb": "unified_obb_det",
    "unified_obb": "unified_obb_det",
    "molscribe_markush": "mol_rec",
    "molscribe": "mol_rec",
    "oxr_dfine": "oxr_layout",
    "oxr_layout_model": "oxr_layout",
    "moldet": "mol_extract",
    "moldetv2": "mol_extract",
    "mol_seg": "mol_extract",
    "mol_extractor": "mol_extract",
    "mol_extraction": "mol_extract",
    "text_rec": "text_rec_onnx",
    "onnx_rec": "text_rec_onnx",
    "ch_pp_ocrv6_rec": "text_rec_onnx",
    "mineru_rec": "text_rec_onnx",
    "doc_parsing": "mineru_onnx",
    "doc_text_det": "mineru_onnx",
    "mineru": "mineru_onnx",
    "mineru_basic": "mineru_onnx",
    "mineru_doc_parsing": "mineru_onnx",
    "onnx_text_det": "mineru_onnx",
    "paddle_text_det": "mineru_onnx",
    "pp_ocr_det": "mineru_onnx",
}


class AssetError(Exception):
    """Base exception for MarkushReco asset and dependency errors."""

    def __init__(self, message: str, payload: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.payload = payload or {}


class MissingCustomModelError(AssetError):
    """Raised when a proprietary fine-tuned model checkpoint is missing or corrupt."""


class MissingOpenAssetError(AssetError):
    """Raised when an open-source model checkpoint is missing."""


class MissingDependencyError(AssetError):
    """Raised when an essential Python library is not installed in the environment."""


def resolve_canonical_asset_id(model_or_asset_key: str) -> str:
    """Resolve model alias or pipeline stage key to canonical assets.yaml ID."""
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})
    mapped = _CANONICAL_ASSET_ALIASES.get(model_or_asset_key, model_or_asset_key)
    if mapped == "text_rec_onnx" and "text_rec_onnx" not in assets and "mineru_onnx" in assets:
        return "mineru_onnx"
    return mapped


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


def check_single_asset(
    asset_id: str,
    info: Dict[str, Any],
    preferred_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Check physical status, size, and readiness of a registered model asset."""
    category = info.get("category", "public_model")
    tier = info.get("tier", "core")
    name_zh = info.get("name_zh") or info.get("name", asset_id)
    name_en = info.get("name_en") or info.get("name", asset_id)
    guide_zh = info.get("guide_zh") or info.get("guide", "")
    guide_en = info.get("guide_en") or info.get("guide", "")

    configured_path, configured_display = resolve_configured_model_path(
        asset_id, info, preferred_path=preferred_path
    )
    res = (
        check_directory_asset(info, configured_path, configured_display)
        if info.get("target_dir")
        else check_file_asset(info, configured_path, configured_display)
    )
    primary_path, actual_path = res["primary_path"], res["actual_path"]
    return {
        "id": asset_id,
        "name": name_zh,
        "name_zh": name_zh,
        "name_en": name_en,
        "category": category,
        "tier": tier,
        "optional": tier == "doc",
        "ready": res["ready"],
        "status": res["status"],
        "configured_path": str(primary_path) if primary_path else "",
        "target_path": str(primary_path) if primary_path else "",
        "target_display": res["primary_display"],
        "actual_path": str(actual_path) if actual_path else "",
        "actual_display": to_display_path(actual_path) if actual_path else "",
        "actual_size_mb": res["actual_size_mb"],
        "expected_size_mb": info.get("expected_size_mb"),
        "guide": guide_zh,
        "guide_zh": guide_zh,
        "guide_en": guide_en,
        "missing_reason": res["missing_reason"],
        "can_auto_download": category == "public_model",
    }


def inspect_python_dependencies() -> List[Dict[str, Any]]:
    """Inspect status of critical Python runtime dependencies."""
    manifest = load_assets_manifest()
    return probe_python_dependencies(manifest.get("python_dependencies", []))


def inspect_all_assets() -> Dict[str, Any]:
    """Run full asset and dependency health check across core and doc tiers."""
    manifest = load_assets_manifest()
    raw_assets = manifest.get("assets", {})

    inspected_assets: Dict[str, Dict[str, Any]] = {}
    missing_proprietary, missing_public = [], []
    missing_core_public, missing_doc_public = [], []

    for aid, ainfo in raw_assets.items():
        res = check_single_asset(aid, ainfo)
        inspected_assets[aid] = res
        if not res["ready"]:
            if res["category"] == "proprietary":
                missing_proprietary.append(res)
            else:
                missing_public.append(res)
                if res.get("tier") == "doc":
                    missing_doc_public.append(res)
                else:
                    missing_core_public.append(res)

    packages = inspect_python_dependencies()
    missing_packages = [p for p in packages if not p["installed"] and p["required"]]
    incompatible_packages = [
        p for p in packages if p["installed"] and p["required"] and not p.get("compatible", True)
    ]
    missing_doc_packages = [
        p for p in packages
        if p.get("tier") == "doc" and (not p["installed"] or not p.get("compatible", True))
    ]

    from markushreco.core.dependency_check import inspect_runtime_components
    runtime_components = inspect_runtime_components()
    missing_core_components = [
        c for c in runtime_components if c.get("tier", "core") != "doc" and c.get("required", False) and not c["ready"]
    ]
    missing_doc_components = [
        c for c in runtime_components if c.get("tier") == "doc" and not c["ready"]
    ]

    core_ready = (
        len(missing_proprietary) == 0
        and len(missing_core_public) == 0
        and len(missing_packages) == 0
        and len(incompatible_packages) == 0
        and len(missing_core_components) == 0
    )
    doc_ready = (
        len(missing_doc_public) == 0
        and len(missing_doc_packages) == 0
        and len(missing_doc_components) == 0
    )
    all_ready = core_ready and doc_ready

    return {
        "all_ready": all_ready,
        "core_ready": core_ready,
        "doc_ready": doc_ready,
        "proprietary_ready": len(missing_proprietary) == 0,
        "public_ready": len(missing_public) == 0,
        "packages_ready": (
            len(missing_packages) == 0
            and len(incompatible_packages) == 0
            and len(missing_core_components) == 0
        ),
        "assets": inspected_assets,
        "packages": packages,
        "runtime_components": runtime_components,
        "summary": {
            "total_assets": len(inspected_assets),
            "ready_assets": len(inspected_assets) - len(missing_proprietary) - len(missing_public),
            "core_ready": core_ready,
            "doc_ready": doc_ready,
            "missing_proprietary": missing_proprietary,
            "missing_public": missing_public,
            "missing_core_public": missing_core_public,
            "missing_doc_public": missing_doc_public,
            "missing_packages": missing_packages,
            "incompatible_packages": incompatible_packages,
            "missing_doc_packages": missing_doc_packages,
            "missing_core_components": missing_core_components,
            "missing_doc_components": missing_doc_components,
        },
    }


def ensure_asset_for_model(model_key: str, preferred_path: Optional[Path] = None) -> Path:
    """Pre-flight check before model loading, verifying caller's configured path first."""
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})
    canonical_key = resolve_canonical_asset_id(model_key)

    ainfo = assets.get(canonical_key)
    if not ainfo:
        if preferred_path and preferred_path.exists():
            return preferred_path
        return preferred_path or PROJECT_ROOT

    stat = (
        check_single_asset(canonical_key, ainfo, preferred_path=preferred_path)
        if preferred_path is not None
        else check_single_asset(canonical_key, ainfo)
    )
    if stat["ready"]:
        return Path(stat["actual_path"])

    name_zh = stat.get("name_zh") or stat.get("name", canonical_key)
    name_en = stat.get("name_en") or stat.get("name", canonical_key)
    common_payload = {
        "asset_id": canonical_key, "name": name_zh, "name_zh": name_zh, "name_en": name_en,
        "tier": stat.get("tier", "core"),
        "target_path": stat["target_display"],
        "guide": stat.get("guide_zh", ""), "guide_zh": stat.get("guide_zh", ""), "guide_en": stat.get("guide_en", ""),
    }
    if stat["category"] == "proprietary":
        raise MissingCustomModelError(
            f"核心微调模型权重未就绪: {name_zh}",
            payload={
                "code": "CUSTOM_MODEL_MISSING", "absolute_target": stat["target_path"],
                "expected_size_mb": stat["expected_size_mb"], "can_auto_download": False, **common_payload,
            },
        )
    raise MissingOpenAssetError(
        f"开源模型权重未就绪: {name_zh}",
        payload={"code": "OPEN_ASSET_MISSING", "can_auto_download": True, **common_payload},
    )


def _download_from_modelscope(repo: str, file_name: str) -> Optional[str]:
    """Helper to download checkpoint from ModelScope hub."""
    try:
        from modelscope.hub.file_download import model_file_download
        return model_file_download(model_id=repo, file_path=file_name)
    except Exception as e:
        logger.warning(f"ModelScope hub download error: {e}")
        return None


def download_public_asset(
    asset_id: str,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> bool:
    """Download an open-source model asset to temporary file and atomically install it."""
    manifest = load_assets_manifest()
    canonical_id = resolve_canonical_asset_id(asset_id)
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
    downloader = ainfo.get("downloader")
    if downloader == "mineru_builtin":
        return download_mineru_builtin(emit, ainfo=ainfo)
    if downloader == "text_rec_onnx":
        target_dir = resolve_asset_path(ainfo.get("target_dir", "experiments/ckpts/ocr"))
        return download_text_rec_onnx(ainfo, target_dir, emit, _download_from_modelscope, _download_http_stream)

    target_path = resolve_asset_path(ainfo.get("target", f"experiments/ckpts/{canonical_id}"))
    return download_public_from_sources(
        canonical_id, ainfo, target_path, emit, _download_from_modelscope, _download_http_stream
    )
