# -*- coding: utf-8 -*-
"""
Cache Lifecycle Manager for Pipeline Annotator.

Implements automated ephemeral cache cleanup, run-scoped lifecycle isolation,
and post-review garbage collection of intermediate prediction artifacts.
"""

from __future__ import annotations
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Dict, Optional, Set

log = logging.getLogger(__name__)

# Pattern matching 8-character hex session IDs (e.g. 'bf77c001', '167b0d71')
SESSION_DIR_REGEX = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)


def cleanup_orphan_sessions(cache_root: Path, active_session_ids: Set[str]) -> Dict[str, Any]:
    """Scan cache_root and remove any orphan session directories not registered in DB."""
    if not cache_root.exists():
        return {"removed_dirs": 0, "freed_bytes": 0}

    removed_count = 0
    freed_bytes = 0

    for item in cache_root.iterdir():
        if item.is_dir() and SESSION_DIR_REGEX.match(item.name):
            if item.name not in active_session_ids:
                try:
                    dir_size = sum(
                        f.stat().st_size
                        for f in item.glob("**/*")
                        if f.is_file()
                    )
                    shutil.rmtree(item, ignore_errors=True)
                    removed_count += 1
                    freed_bytes += dir_size
                    log.info(f"CacheLifecycle: Removed orphan session directory {item.name} ({dir_size / 1024 / 1024:.2f} MB)")
                except Exception as e:
                    log.warning(f"CacheLifecycle: Failed to remove orphan dir {item.name}: {e}")

    # Also clean lingering temporary uploads older than 1 hour
    uploads_dir = cache_root / "uploads"
    if uploads_dir.exists():
        import time
        now = time.time()
        for up_item in uploads_dir.iterdir():
            if up_item.is_dir():
                try:
                    mtime = up_item.stat().st_mtime
                    if now - mtime > 3600:
                        shutil.rmtree(up_item, ignore_errors=True)
                except Exception:
                    pass

    return {"removed_dirs": removed_count, "freed_bytes": freed_bytes}


def cleanup_task_intermediate_cache(task_dir: Path) -> Dict[str, Any]:
    """
    Post-review garbage collection on task directory:
    When a task's review is finished (all stages confirmed / compound confirmed),
    delete intermediate masks and raw unconfirmed JSON files, keeping only
    confirmed annotations and base page images.
    """
    if not task_dir.exists():
        return {"freed_bytes": 0, "removed_files": 0}

    freed = 0
    removed_files = 0

    # 1. Intermediate segmentation masks are strictly ephemeral
    masks_dir = task_dir / "masks"
    if masks_dir.exists() and masks_dir.is_dir():
        try:
            for f in masks_dir.glob("*"):
                if f.is_file():
                    freed += f.stat().st_size
                    removed_files += 1
            shutil.rmtree(masks_dir, ignore_errors=True)
        except Exception as e:
            log.warning(f"CacheLifecycle: Failed to clean masks in {task_dir.name}: {e}")

    # 2. Clean temporary files (*.tmp, *.temp)
    for tmp_file in task_dir.glob("*.tmp*"):
        try:
            if tmp_file.is_file():
                freed += tmp_file.stat().st_size
                removed_files += 1
                tmp_file.unlink(missing_ok=True)
        except Exception:
            pass

    return {"freed_bytes": freed, "removed_files": removed_files}


def purge_all_cache(cache_root: Path) -> Dict[str, Any]:
    """Clean slate: safely wipe all session directories, temporary uploads, and reset database."""
    if not cache_root.exists():
        return {"status": "ok", "message": "Cache directory did not exist"}

    total_freed = 0
    removed_sessions = 0

    for item in cache_root.iterdir():
        if item.name.startswith("pipeline.db"):
            try:
                total_freed += item.stat().st_size
                item.unlink(missing_ok=True)
            except Exception:
                pass
        elif item.is_dir():
            try:
                dir_size = sum(f.stat().st_size for f in item.glob("**/*") if f.is_file())
                shutil.rmtree(item, ignore_errors=True)
                total_freed += dir_size
                removed_sessions += 1
            except Exception:
                pass

    return {
        "status": "ok",
        "freed_mb": round(total_freed / 1024 / 1024, 2),
        "removed_dirs": removed_sessions,
    }
