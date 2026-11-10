# -*- coding: utf-8 -*-
"""Decide whether a page raster exists *before* a stage is allowed to run on it.

Why this module exists
----------------------
Every stage used to call ``pdf_utils.ensure_page_image_ready(..., timeout=5.0)``
and ignore the boolean it returned.  A page whose PNG had not finished
rasterizing yet was therefore handed to the separator as a missing file; the
separator produced zero boxes, and zero boxes were interpreted as "this page
contains no molecules", which archived the page permanently.  Three different
situations -- *still rendering*, *no molecules*, *computation failed* -- shared
one code path, so the database could not distinguish them afterwards.

This module makes the first situation explicit: it resolves (and if necessary
renders) the raster, and either returns a ready page or raises
:class:`PageImageUnavailable` with a human-readable reason.  Callers must treat
that exception as a *source* problem, never as "empty page".
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from tools.pipeline_annotator.backend.pdf_utils import render_single_pdf_page

log = logging.getLogger(__name__)

PAGE_READY = "ready"
PAGE_MISSING = "missing"

# How long to wait for a page another thread is still rasterizing when we have
# no source PDF to render it ourselves.  Rendering a known PDF is synchronous,
# so the long wait is never needed in that case.
DEFAULT_RESOLVE_TIMEOUT = 2.0
_POLL_INTERVAL = 0.05


class PageImageUnavailable(RuntimeError):
    """The page raster cannot be produced; retrying the stage will not help."""


@dataclass(frozen=True)
class PageImage:
    """Outcome of resolving one page raster."""

    path: str
    state: str
    detail: str
    rendered: bool = False


def _is_present(path: Path) -> bool:
    try:
        return path.exists() and path.stat().st_size > 0
    except OSError:
        return False


def _render_now(pdf_path: Union[str, Path], page_num: int, image_path: Path) -> Optional[str]:
    """Render one page synchronously; return an error string on failure."""
    try:
        image_path.parent.mkdir(parents=True, exist_ok=True)
        render_single_pdf_page(str(pdf_path), image_path.parent, int(page_num))
    except Exception as exc:  # rendering drivers raise many unrelated types
        return str(exc)
    return None


def resolve_page_image(
    image_path: Union[str, Path],
    *,
    pdf_path: Optional[Union[str, Path]] = None,
    page_num: Optional[int] = None,
    timeout: float = DEFAULT_RESOLVE_TIMEOUT,
) -> PageImage:
    """Return the page raster, rendering it on demand when possible.

    Never raises: a missing raster is reported through ``state=PAGE_MISSING``
    so batch callers can fail one page without aborting the whole batch.
    """
    import time

    path = Path(image_path)
    if _is_present(path):
        return PageImage(str(path), PAGE_READY, "raster already on disk")

    has_pdf = bool(pdf_path) and Path(str(pdf_path)).is_file()
    if has_pdf and page_num:
        err = _render_now(str(pdf_path), int(page_num), path)
        if _is_present(path):
            return PageImage(str(path), PAGE_READY, "rendered on demand", rendered=True)
        log.warning(
            "[PageReadiness] on-demand render failed for %s p%s: %s",
            pdf_path, page_num, err or "no file produced",
        )
        return PageImage(
            str(path), PAGE_MISSING,
            f"page raster {path.name} could not be rendered from {Path(str(pdf_path)).name} "
            f"page {page_num}: {err or 'renderer produced no file'}",
            rendered=False,
        )

    deadline = time.time() + max(0.0, float(timeout))
    while time.time() < deadline:
        if _is_present(path):
            return PageImage(str(path), PAGE_READY, "raster appeared while waiting")
        time.sleep(_POLL_INTERVAL)

    return PageImage(
        str(path), PAGE_MISSING,
        f"page raster {path.name} is missing and no source PDF/page number was provided "
        f"to render it (waited {min(timeout, DEFAULT_RESOLVE_TIMEOUT):.0f}s for a concurrent render)",
    )


def require_page_image(
    image_path: Union[str, Path],
    *,
    pdf_path: Optional[Union[str, Path]] = None,
    page_num: Optional[int] = None,
    timeout: float = DEFAULT_RESOLVE_TIMEOUT,
) -> PageImage:
    """Like :func:`resolve_page_image`, but raise when the page cannot be read."""
    info = resolve_page_image(
        image_path, pdf_path=pdf_path, page_num=page_num, timeout=timeout
    )
    if info.state != PAGE_READY:
        raise PageImageUnavailable(info.detail)
    if info.rendered:
        log.info("[PageReadiness] rendered %s on demand", info.path)
    return info


def page_source_coordinates(task: dict) -> tuple:
    """Extract (pdf_path, page_num) from a task dict, tolerating missing keys."""
    pdf_path = task.get("source_doc_path") or None
    if pdf_path and not Path(str(pdf_path)).is_file():
        pdf_path = None
    try:
        page_num = int(task.get("page_index") or 1)
    except (TypeError, ValueError):
        page_num = 1
    return pdf_path, page_num
