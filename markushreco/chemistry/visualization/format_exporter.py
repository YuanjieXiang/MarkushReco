# -*- coding: utf-8 -*-
"""Unified Visualization Output Format Exporter.

Decouples internal core renderers (SVG string for 2D vector structures, BGR ndarray for
image coordinate overlays) from external delivery formats:
- SVG string (``.svg`` / Web UI)
- PIL.Image (``pil`` / ``png`` / Matplotlib)
- OpenCV BGR ndarray (``bgr`` / diagnostic grids)
- Base64 PNG string (``b64`` / ``png_b64``)
"""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image

try:
    import cairosvg
except (ImportError, OSError):
    cairosvg = None

log = logging.getLogger(__name__)


def svg_to_png_bytes(bytestring: bytes, output_width: int, output_height: int) -> bytes:
    """Rasterize UTF-8 SVG bytes into PNG bytes via cairosvg."""
    if cairosvg is None:
        raise ImportError(
            "cairosvg is required for SVG to PNG conversion but is not installed or Cairo library is missing. "
            "Please install it via 'pip install cairosvg' and ensure libcairo is available."
        )
    return cairosvg.svg2png(
        bytestring=bytestring,
        output_width=int(output_width),
        output_height=int(output_height),
    )


def export_svg_as(
    svg: str,
    output_format: str = "svg",
    size: Tuple[int, int] = (600, 600),
    save_path: Optional[Union[str, Path]] = None,
) -> Union[str, Image.Image, np.ndarray]:
    """Export an SVG string to ``svg``, ``pil``/``png``, or ``bgr`` ndarray, optionally saving to disk."""
    width, height = int(size[0]), int(size[1])

    if save_path is not None:
        p = Path(save_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix.lower() == ".svg":
            p.write_text(svg, encoding="utf-8")
        else:
            png_bytes = svg_to_png_bytes(svg.encode("utf-8"), width, height)
            p.write_bytes(png_bytes)

    fmt = str(output_format or "svg").strip().lower()
    if fmt == "svg":
        return svg

    png_bytes = svg_to_png_bytes(svg.encode("utf-8"), width, height)
    pil_img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    if fmt == "bgr":
        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    if fmt in ("pil", "png"):
        return pil_img
    raise ValueError(f"Unsupported SVG export format: {output_format!r} (expected 'svg', 'pil', 'png', or 'bgr')")


def export_bgr_as(
    bgr: np.ndarray,
    output_format: str = "bgr",
    save_path: Optional[Union[str, Path]] = None,
) -> Union[np.ndarray, Image.Image, str]:
    """Export an OpenCV BGR image to ``bgr``, ``pil``, or ``b64``/``png_b64``, optionally saving to disk."""
    if save_path is not None:
        p = Path(save_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(p), bgr)

    fmt = str(output_format or "bgr").strip().lower()
    if fmt == "bgr":
        return bgr
    if fmt == "pil":
        return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    if fmt in ("b64", "png_b64"):
        ok, buf = cv2.imencode(".png", bgr)
        if not ok:
            raise RuntimeError("Failed to encode BGR image as PNG")
        return base64.b64encode(buf.tobytes()).decode("ascii")
    raise ValueError(f"Unsupported BGR export format: {output_format!r} (expected 'bgr', 'pil', or 'b64')")


__all__ = [
    "svg_to_png_bytes",
    "export_svg_as",
    "export_bgr_as",
]
