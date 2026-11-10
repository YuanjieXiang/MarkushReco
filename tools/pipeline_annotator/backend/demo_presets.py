# -*- coding: utf-8 -*-
"""Preset loader and static asset resolution for demo space."""

from __future__ import annotations

import json
import logging
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from fastapi.responses import FileResponse

log = logging.getLogger(__name__)

# Resolve project root robustly
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEMO_PRESETS_DIR = PROJECT_ROOT / "data" / "demo_presets"


def get_manifest_path() -> Path:
    return DEMO_PRESETS_DIR / "manifest.json"


def load_presets_manifest() -> List[Dict[str, Any]]:
    """Return manifest of curated demo preset cards."""
    manifest_path = get_manifest_path()
    if not manifest_path.exists():
        log.warning("Demo manifest not found at %s", manifest_path)
        return []
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        log.error("Failed to read demo manifest: %s", e)
        return []


def get_preset_ids() -> set[str]:
    """Return allowed preset IDs according to manifest."""
    manifest = load_presets_manifest()
    return {item["id"] for item in manifest if "id" in item}


def load_preset_detail(preset_id: str) -> Dict[str, Any]:
    """Load cached precomputed result for an allowlisted preset."""
    clean_id = Path(preset_id).name
    allowed_ids = get_preset_ids()
    if clean_id not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Preset '{clean_id}' not found in manifest",
        )

    json_path = DEMO_PRESETS_DIR / f"{clean_id}.json"
    if not json_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Preset data for '{clean_id}' not found",
        )

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.error("Failed to read preset %s: %s", clean_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to load preset data: {e}",
        )


def serve_preset_image_file(preset_id: str) -> FileResponse:
    """Serve preset image file with exact matching and proper cache headers."""
    clean_id = Path(preset_id).name
    allowed_ids = get_preset_ids()
    if clean_id not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Preset '{clean_id}' not found",
        )

    # 1. Exact match priority: preset_01.png / preset_01.jpg
    target_img: Optional[Path] = None
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        candidate = DEMO_PRESETS_DIR / f"{clean_id}{ext}"
        if candidate.exists() and candidate.is_file():
            target_img = candidate
            break

    # 2. Fallback prefix match: preset_01_*.png
    if not target_img:
        for p in DEMO_PRESETS_DIR.iterdir():
            if not p.is_file():
                continue
            if p.stem.startswith(f"{clean_id}_") and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                target_img = p
                break

    if not target_img or not target_img.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image for preset '{clean_id}' not found",
        )

    media_type, _ = mimetypes.guess_type(str(target_img))
    if not media_type:
        media_type = "image/png"

    mtime = int(target_img.stat().st_mtime)
    etag = f'"{clean_id}-{mtime}"'
    return FileResponse(
        target_img,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=3600, must-revalidate",
            "ETag": etag,
        },
    )
