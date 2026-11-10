# -*- coding: utf-8 -*-
"""PDF rendering and media discovery utilities for Pipeline Annotator."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

log = logging.getLogger(__name__)

IMAGE_EXTENSIONS: Set[str] = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
PDF_EXTENSIONS: Set[str] = {".pdf"}


def is_pdf_file(path: Union[str, Path]) -> bool:
    """Check if file has a PDF extension."""
    return Path(path).suffix.lower() in PDF_EXTENSIONS


def get_pdf_info(pdf_path: Union[str, Path]) -> Dict[str, Any]:
    """Inspect PDF file metadata and page count using PyMuPDF."""
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        return {"valid": False, "page_count": 0, "error": f"File does not exist: {p}"}

    try:
        import fitz

        doc = fitz.open(str(p))
        page_count = len(doc)
        doc.close()
        return {"valid": True, "page_count": page_count, "error": None}
    except Exception as e:
        log.warning(f"Failed to inspect PDF {p}: {e}")
        return {"valid": False, "page_count": 0, "error": str(e)}


_PDF_RENDER_EXECUTOR = None
_PDF_RENDER_WORKERS = 4


def _get_render_executor():
    global _PDF_RENDER_EXECUTOR
    if _PDF_RENDER_EXECUTOR is None:
        import concurrent.futures
        _PDF_RENDER_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, _PDF_RENDER_WORKERS), thread_name_prefix="pdf_rasterizer"
        )
    return _PDF_RENDER_EXECUTOR


def set_pdf_render_workers(workers: int):
    global _PDF_RENDER_WORKERS
    _PDF_RENDER_WORKERS = max(1, int(workers))


def shutdown_pdf_render_executor():
    """Safely shut down background PDF rendering pool without blocking."""
    global _PDF_RENDER_EXECUTOR
    if _PDF_RENDER_EXECUTOR is not None:
        try:
            _PDF_RENDER_EXECUTOR.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        _PDF_RENDER_EXECUTOR = None


def render_single_pdf_page(pdf_path: Union[str, Path], output_dir: Union[str, Path], page_num: int, dpi: int = 150) -> Path:
    """Render a single 1-based page of a PDF file to PNG."""
    p = Path(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_name = f"{p.stem}_p{page_num:02d}.png"
    target_path = out_dir / out_name
    if target_path.exists() and target_path.stat().st_size > 0:
        return target_path.resolve()

    import fitz

    doc = fitz.open(str(p))
    try:
        page = doc[page_num - 1]
        pix = page.get_pixmap(dpi=dpi)
        pix.save(str(target_path))
    finally:
        doc.close()
    return target_path.resolve()


def ensure_page_image_ready(
    image_path: Union[str, Path],
    timeout: float = 20.0,
    pdf_path: Optional[Union[str, Path]] = None,
    page_num: Optional[int] = None,
) -> bool:
    """Ensure a rasterized page image file exists and is completely written."""
    import time
    p = Path(image_path)
    if p.exists() and p.stat().st_size > 0:
        return True

    start_t = time.time()
    sleep_interval = 0.005
    while time.time() - start_t < timeout:
        if p.exists() and p.stat().st_size > 0:
            return True
        time.sleep(sleep_interval)
        sleep_interval = min(0.02, sleep_interval * 1.5)

    if pdf_path and page_num and Path(pdf_path).exists():
        try:
            render_single_pdf_page(pdf_path, p.parent, page_num)
            return p.exists() and p.stat().st_size > 0
        except Exception as e_rend:
            log.warning(f"On-demand render fallback failed for {pdf_path} p{page_num}: {e_rend}")
    return p.exists() and p.stat().st_size > 0



def resolve_source_pdf(storage: Any, task: Dict[str, Any]) -> Optional[str]:
    """Return the source PDF that produced this page task, if it can be found."""
    src_doc = str(task.get("source_doc") or "")
    if not src_doc.lower().endswith(".pdf"):
        return None
    direct_path = task.get("source_doc_path")
    if direct_path and Path(direct_path).exists():
        return str(Path(direct_path).resolve())
    session_id = task.get("session_id")
    if not session_id or storage is None:
        return None
    session = storage.get_session(session_id)
    if not session:
        return None
    input_path = getattr(session, "input_path", None)
    if input_path:
        cand = Path(input_path)
        if cand.is_file() and (cand.name == src_doc or cand.suffix.lower() == ".pdf") and cand.exists():
            return str(cand.resolve())
        if cand.is_dir() and (cand / src_doc).exists():
            return str((cand / src_doc).resolve())
    for p in (getattr(session, "input_paths", None) or []):
        cand = Path(p)
        if cand.name == src_doc and cand.exists():
            return str(cand.resolve())
    return None


def _render_page_chunk(p: Path, out_dir: Path, pages: List[int], dpi: int = 150, on_page_rendered: Optional[Any] = None):
    """Render a subset of 1-based PDF pages in a single PyMuPDF handle."""
    if not pages:
        return
    try:
        import fitz
        stem = p.stem
        doc = fitz.open(str(p))
        try:
            for pg in pages:
                out_file = out_dir / f"{stem}_p{pg:02d}.png"
                if not out_file.exists() or out_file.stat().st_size == 0:
                    pix = doc[pg - 1].get_pixmap(dpi=dpi)
                    pix.save(str(out_file))
                if on_page_rendered:
                    try:
                        on_page_rendered(pg, out_file.resolve())
                    except Exception:
                        pass
        finally:
            doc.close()
    except Exception as e_bg:
        log.error(f"PDF chunk rendering error for {p} pages {pages}: {e_bg}")


def prepare_pdf_page_items(
    pdf_path: Union[str, Path],
    output_dir: Union[str, Path],
    dpi: int = 150,
    async_remaining: bool = True,
    on_page_rendered: Optional[Any] = None,
) -> List[dict]:
    """Fast discovery and multi-threaded rasterization for PDF documents."""
    p = Path(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    info = get_pdf_info(p)
    page_count = info.get("page_count", 0)
    if page_count <= 0:
        return []

    items = []
    stem = p.stem
    for page_num in range(1, page_count + 1):
        target_path = (out_dir / f"{stem}_p{page_num:02d}.png").resolve()
        items.append({
            "path": target_path,
            "source_doc": p.name,
            "source_doc_path": str(p.resolve()),
            "page_index": page_num,
            "is_pdf": True,
        })

    try:
        p1_path = render_single_pdf_page(p, out_dir, 1, dpi=dpi)
        if on_page_rendered:
            on_page_rendered(1, p1_path)
    except Exception as e_p1:
        log.warning(f"Failed synchronous render for page 1 of {p}: {e_p1}")

    if page_count > 1:
        remaining = list(range(2, page_count + 1))
        chunk_sz = max(1, (len(remaining) + 3) // 4)
        chunks = [remaining[i : i + chunk_sz] for i in range(0, len(remaining), chunk_sz)]
        pool = _get_render_executor()
        futures = [pool.submit(_render_page_chunk, p, out_dir, ch, dpi, on_page_rendered) for ch in chunks]
        if not async_remaining:
            for f in futures:
                f.result()

    return items


def plan_pdf_page_items(
    pdf_path: Union[str, Path],
    output_dir: Union[str, Path],
) -> List[dict]:
    """Describe every page of a PDF *without rasterizing it*.

    The page images are produced later, on demand, by
    :func:`render_single_pdf_page` (see ``page_readiness.resolve_page_image``).
    Creating a session therefore costs one page-count query instead of a full
    render pass: on 24 PDFs / 418 pages that is ~1 s instead of ~48 s of dead
    time before the first molecule is detected.
    """
    p = Path(pdf_path)
    out_dir = Path(output_dir)
    page_count = get_pdf_info(p).get("page_count", 0)
    if page_count <= 0:
        return []
    stem = p.stem
    return [
        {
            "path": (out_dir / f"{stem}_p{page_num:02d}.png").resolve(),
            "source_doc": p.name,
            "source_doc_path": str(p.resolve()),
            "page_index": page_num,
            "is_pdf": True,
        }
        for page_num in range(1, page_count + 1)
    ]


def iter_pdf_page_batches(
    pdf_path: Union[str, Path],
    output_dir: Union[str, Path],
    dpi: int = 150,
    batch_size: int = 4,
):
    """Yield (batch_items, is_last_batch) progressively as PDF pages are rendered in parallel."""
    p = Path(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    page_count = get_pdf_info(p).get("page_count", 0)
    if page_count <= 0:
        return
    stem = p.stem
    all_items = [
        {
            "path": (out_dir / f"{stem}_p{pg:02d}.png").resolve(),
            "source_doc": p.name,
            "source_doc_path": str(p.resolve()),
            "page_index": pg,
            "is_pdf": True,
        }
        for pg in range(1, page_count + 1)
    ]
    # Wave 1: page 1 rendered immediately so workbench can display it right away
    try:
        render_single_pdf_page(p, out_dir, 1, dpi=dpi)
    except Exception as e_p1:
        log.warning(f"Failed render page 1 of {p}: {e_p1}")
    yield [all_items[0]], (page_count == 1)

    if page_count > 1:
        rest = all_items[1:]
        pool = _get_render_executor()
        for i in range(0, len(rest), batch_size):
            batch = rest[i : i + batch_size]
            is_last = (i + batch_size) >= len(rest)
            futs = [pool.submit(render_single_pdf_page, p, out_dir, it["page_index"], dpi) for it in batch]
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass
            yield batch, is_last



def render_pdf_page_items(
    pdf_path: Union[str, Path],
    output_dir: Union[str, Path],
    dpi: int = 150,
) -> List[dict]:
    """Synchronous full PDF rendering for backwards compatibility and tests."""
    return prepare_pdf_page_items(pdf_path, output_dir, dpi=dpi, async_remaining=False)


def find_supported_media(path: Path, allow_pdf: bool = True, limit: int = 1000) -> List[Path]:
    """Scan directory or single file for supported images and (optionally) PDFs."""
    if not path.exists():
        return []

    valid_exts = IMAGE_EXTENSIONS | (PDF_EXTENSIONS if allow_pdf else set())

    if path.is_file():
        if path.suffix.lower() in valid_exts:
            return [path.resolve()]
        return []

    if path.is_dir():
        # First scan top-level directory
        try:
            top_level = [
                f.resolve()
                for f in sorted(path.iterdir())
                if f.is_file() and f.suffix.lower() in valid_exts
            ]
            if top_level:
                return top_level[:limit]
        except Exception:
            pass

        # Sub-level fallback
        try:
            sub_level: List[Path] = []
            for f in sorted(path.rglob("*")):
                if f.is_file() and f.suffix.lower() in valid_exts:
                    sub_level.append(f.resolve())
                    if len(sub_level) >= limit:
                        break
            return sub_level
        except Exception:
            pass

    return []
