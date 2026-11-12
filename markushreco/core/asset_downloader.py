# -*- coding: utf-8 -*-
"""Public model asset download utilities (HTTP stream, ModelScope, and MinerU repo)."""

from __future__ import annotations

import logging
import os
import shutil
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


def download_http_stream(url: str, target_path: Path, emit: Callable[..., None]) -> None:
    """Download URL to a .part temp file in 64KB chunks, verify byte length, and atomically rename."""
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
                        emit(pct, f"Downloading {mb:.1f} / {tot_mb:.1f} MB ({pct}%)")
        if downloaded <= 0:
            raise IOError(f"Empty download (0 bytes) from {url}")
        if total_size > 0 and downloaded != total_size:
            raise IOError(f"Incomplete download: received {downloaded} of {total_size} bytes from {url}")
        part_file.replace(target_path)
    except Exception:
        part_file.unlink(missing_ok=True)
        raise


def _is_downloaded_file_valid(path: Path, min_bytes: int = 1) -> bool:
    """Verify file exists, meets minimum byte threshold, and parses cleanly if YAML."""
    if not path.is_file():
        return False
    if path.stat().st_size < max(1, int(min_bytes)):
        return False
    if path.suffix.lower() in (".yml", ".yaml"):
        try:
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            return isinstance(data, dict) and bool(data)
        except Exception:
            return False
    return True


def download_text_rec_onnx(
    ainfo: Dict[str, Any],
    target_dir: Path,
    emit: Callable[..., None],
    modelscope_fn: Callable[[str, str], Optional[str]],
    http_fn: Callable[[str, Path, Callable[..., None]], None] = download_http_stream,
) -> bool:
    """Download standalone PP-OCRv6 Small Rec ONNX model and inference.yml (~15MB)."""
    target_dir.mkdir(parents=True, exist_ok=True)
    sources = ainfo.get("sources") or []

    for idx, item in enumerate(sources):
        fname = item.get("file")
        if not fname:
            continue
        dst_file = target_dir / fname
        default_min = 5_000_000 if fname.endswith(".onnx") else 100
        min_bytes = int(item.get("min_bytes", default_min))
        if _is_downloaded_file_valid(dst_file, min_bytes=min_bytes):
            continue

        part_file = dst_file.with_suffix(dst_file.suffix + ".part")
        ms_repo = item.get("modelscope_repo")
        repo_path = item.get("repo_path", fname)
        downloaded_ok = False

        if ms_repo:
            emit(15 + idx * 40, f"Downloading {fname} from ModelScope ({ms_repo})...")
            try:
                cached = modelscope_fn(ms_repo, repo_path)
                if cached and Path(cached).exists():
                    shutil.copy2(cached, part_file)
                    if not _is_downloaded_file_valid(part_file, min_bytes=min_bytes):
                        raise IOError(f"Downloaded file {fname} failed size/format validation")
                    part_file.replace(dst_file)
                    downloaded_ok = True
            except Exception as e:
                part_file.unlink(missing_ok=True)
                logger.warning(f"ModelScope download failed for {fname}: {e}")

        if not downloaded_ok:
            for url in item.get("urls") or []:
                emit(25 + idx * 40, f"Downloading {fname} from HTTP mirror...")
                try:
                    http_fn(url, dst_file, emit)
                    if not _is_downloaded_file_valid(dst_file, min_bytes=min_bytes):
                        dst_file.unlink(missing_ok=True)
                        raise IOError(f"HTTP downloaded file {fname} failed size/format validation")
                    downloaded_ok = True
                    break
                except Exception as e:
                    dst_file.unlink(missing_ok=True)
                    logger.warning(f"HTTP download failed from {url}: {e}")

        if not downloaded_ok:
            raise RuntimeError(f"Failed to download valid OCR file: {fname}")

    emit(100, "PP-OCRv6 lightweight ONNX text recognition model ready")
    return True


def download_mineru_builtin(emit: Callable[..., None], ainfo: Optional[Dict[str, Any]] = None) -> bool:
    """Download MinerU 4.0 ONNX model pack and verify post-download directory completeness."""
    emit(20, "Invoking MinerU official downloader for ONNX model repository...")
    try:
        from mineru.model.download import download_model_repo
        from mineru.model.registry import MINERU_4_MODELS_ONNX

        source = (os.getenv("MINERU_MODEL_SOURCE") or "").strip() or None
        download_model_repo(
            MINERU_4_MODELS_ONNX,
            source=source,
            local_as_auto=True,
            reuse_ready=True,
        )
        if ainfo:
            from markushreco.core.asset_probe import check_directory_asset
            stat = check_directory_asset(ainfo, None, "")
            if not stat.get("ready"):
                raise RuntimeError(
                    f"MinerU download finished but pack verification failed: {stat.get('missing_reason', 'incomplete')}"
                )
        emit(100, "MinerU ONNX model repository installed")
        return True
    except Exception as e:
        logger.exception(f"MinerU download failed: {e}")
        emit(-1, f"MinerU download failed: {e}", error=str(e))
        raise


def download_public_from_sources(
    canonical_id: str,
    ainfo: Dict[str, Any],
    target_path: Path,
    emit: Callable[..., None],
    modelscope_fn: Callable[[str, str], Optional[str]],
    http_fn: Callable[[str, Path, Callable[..., None]], None] = download_http_stream,
) -> bool:
    """Attempt ModelScope then HTTP sources in order, staging atomically via .part."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    part_file = target_path.with_suffix(target_path.suffix + ".part")

    for src in ainfo.get("sources", []):
        kind = src.get("kind")
        if kind == "modelscope" and src.get("repo"):
            repo, file_name = src["repo"], src.get("file", target_path.name)
            emit(20, f"Downloading checkpoint from ModelScope ({repo})...")
            try:
                cached_file = modelscope_fn(repo, file_name)
                if cached_file and Path(cached_file).exists():
                    emit(85, "Checkpoint downloaded, installing atomically...")
                    shutil.copy2(cached_file, part_file)
                    part_file.replace(target_path)
                    emit(100, "Model weights ready")
                    return True
            except Exception as e:
                part_file.unlink(missing_ok=True)
                logger.warning(f"ModelScope download failed from {repo}/{file_name}: {e}")
        elif kind == "http" and src.get("url"):
            emit(15, "Downloading checkpoint from public HTTP mirror...")
            try:
                http_fn(src["url"], target_path, emit)
                emit(100, "Model weights ready")
                return True
            except Exception as e:
                logger.warning(f"HTTP download failed from {src['url']}: {e}")

    raise RuntimeError(f"Failed to download asset from any configured source: {canonical_id}")
