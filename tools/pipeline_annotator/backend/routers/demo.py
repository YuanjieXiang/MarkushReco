# -*- coding: utf-8 -*-
"""Guest / Demo Space Router (HuggingFace Space Style API)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from tools.pipeline_annotator.backend.demo_presets import (
    load_preset_detail,
    load_presets_manifest,
    serve_preset_image_file,
)
from tools.pipeline_annotator.backend.demo_schemas import DemoPresetSummary, DemoResult
from tools.pipeline_annotator.backend.demo_service import get_demo_system_info, run_demo_inference

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/demo", tags=["demo"])

ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


@router.get("/info")
def get_info() -> Dict[str, Any]:
    """Return runtime server info, device capabilities, and load status."""
    return get_demo_system_info()


@router.get("/presets", response_model=List[DemoPresetSummary])
def get_demo_presets() -> List[Dict[str, Any]]:
    """Return manifest of curated demo preset cards."""
    return load_presets_manifest()


@router.get("/presets/{preset_id}", response_model=DemoResult)
def get_preset_detail(preset_id: str) -> Dict[str, Any]:
    """Return precomputed cached results for a specific demo preset."""
    return load_preset_detail(preset_id)


@router.get("/image/{preset_id}")
def get_preset_image(preset_id: str) -> FileResponse:
    """Serve preset image directly."""
    return serve_preset_image_file(preset_id)


@router.post("/upload", response_model=DemoResult)
async def upload_demo_image(file: UploadFile = File(...)) -> DemoResult:
    """Execute isolated single-image inference for demo space."""
    if not file or not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No image file provided",
        )

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    # Read binary stream
    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    # Run heavy GPU pipeline in threadpool to keep asyncio event loop responsive
    result = await run_in_threadpool(run_demo_inference, content, file.filename)
    return result
