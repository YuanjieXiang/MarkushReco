# -*- coding: utf-8 -*-
"""Media discovery, batch task creation, and database ingestion for session tasks."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import time
from typing import Any, List, Optional

try:
    from tools.pipeline_annotator.backend.path_utils import find_media_in_path, resolve_system_path
    from tools.pipeline_annotator.backend.pdf_utils import (
        is_pdf_file,
        iter_pdf_page_batches,
        plan_pdf_page_items,
        prepare_pdf_page_items,
    )
    from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
except ImportError:
    from path_utils import find_media_in_path, resolve_system_path
    from pdf_utils import (
        is_pdf_file,
        iter_pdf_page_batches,
        plan_pdf_page_items,
        prepare_pdf_page_items,
    )
    from schemas import StageName, StageStatus, TaskStatus

log = logging.getLogger(__name__)

STREAM_INGEST_ENV = "MARKUSHRECO_STREAM_INGEST"
_OFF_VALUES = {"0", "false", "no", "off", "eager"}


def stream_ingest_enabled() -> bool:
    """Whether PDF pages are registered without being rasterized up front.

    Eager ingestion made ``create_session`` block for the whole render pass
    (measured: 47.9 s for 418 pages) with the engine idle, because the active
    session is only set after the request returns.  Streaming ingestion creates
    the rows immediately; ``page_readiness.resolve_page_image`` renders each page
    when its stage actually starts.
    """
    raw = os.getenv(STREAM_INGEST_ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() not in _OFF_VALUES


def insert_items_batch(
    db: Any,
    session_id: str,
    session_dir: Path,
    items: List[dict],
    active_stages: Optional[List[str]] = None,
) -> List[str]:
    """Insert a list of media items as tasks in SQLite database in a single transaction."""
    if not items:
        return []
    import json
    now = time.time()
    batch_tids: List[str] = []
    active_set: Optional[set] = None
    if active_stages is not None:
        active_set = {s.value if hasattr(s, "value") else str(s) for s in active_stages}

    with db._lock, db.get_conn() as conn:
        if active_set is None:
            cur = conn.execute("SELECT active_stages FROM sessions WHERE id = ?", (session_id,))
            row = cur.fetchone()
            if row and row[0]:
                try:
                    parsed = json.loads(row[0])
                    if isinstance(parsed, list) and parsed:
                        active_set = {str(s) for s in parsed}
                except Exception:
                    pass

        existing_ids = {
            r[0] for r in conn.execute("SELECT id FROM tasks WHERE session_id = ?", (session_id,)).fetchall()
        }
        conn.execute("BEGIN IMMEDIATE")
        for item in items:
            img = item["path"]
            base_id = f"{session_id}_{img.stem}"
            task_id, suffix = base_id, 1
            while task_id in existing_ids:
                task_id = f"{base_id}_{suffix}"
                suffix += 1
            existing_ids.add(task_id)
            task_dir = session_dir / "tasks" / task_id
            task_dir.mkdir(parents=True, exist_ok=True)
            initial_stage = StageName.SEPARATOR.value
            if active_set and StageName.SEPARATOR.value not in active_set:
                initial_stage = StageName.MOL.value if StageName.MOL.value in active_set else next(iter(active_set), StageName.SEPARATOR.value)
            conn.execute(
                "INSERT OR IGNORE INTO tasks (id, session_id, image_name, image_path, task_dir, "
                "current_stage, status, is_archived, source_doc, page_index, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id, session_id, img.name, str(img), str(task_dir),
                    initial_stage, TaskStatus.PENDING.value, 0,
                    item.get("source_doc") or img.name, item.get("page_index", 1), now, now,
                ),
            )
            for stage in StageName:
                st_val = StageStatus.PENDING.value if (active_set is None or stage.value in active_set) else StageStatus.SKIPPED.value
                conn.execute(
                    "INSERT OR IGNORE INTO stage_records (task_id, stage_name, status, is_modified, "
                    "run_version, data_path, confirmed_data_path, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (task_id, stage.value, st_val, 0, 0, None, None, now),
                )
            batch_tids.append(task_id)
        conn.execute("COMMIT")
    return batch_tids


def _plan_media(media: Path, rendered_dir: Path, streaming: bool) -> List[dict]:
    """Describe the tasks a media file yields, rendering nothing when streaming."""
    if not is_pdf_file(media):
        return [{"path": media, "source_doc": media.name, "page_index": 1, "is_pdf": False}]
    if streaming:
        return plan_pdf_page_items(media, rendered_dir)
    return prepare_pdf_page_items(media, rendered_dir)


def add_tasks_to_session(
    repo: Any,
    session_id: str,
    input_path: Optional[str] = None,
    input_paths: Optional[List[str]] = None,
    mode: str = "full",
    on_batch_created: Optional[Any] = None,
) -> List[str]:
    """Scan candidate paths and persist one task per media page.

    With streaming ingestion (default) PDF pages are only *registered* here; the
    raster is produced on demand by ``page_readiness.resolve_page_image`` when a
    stage actually runs. Eager rendering stays available through
    ``MARKUSHRECO_STREAM_INGEST=0`` for compatibility.
    """
    allow_pdf = mode != "mol_only"
    raw_candidates: List[Path] = []
    for target in ([input_path] if input_path else []) + (input_paths or []):
        p = resolve_system_path(target) or Path(target).resolve()
        if p.exists():
            raw_candidates.extend(find_media_in_path(p, allow_pdf=allow_pdf))

    session_dir = repo.cache_root / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    rendered_dir = session_dir / "rendered_pages"
    streaming = stream_ingest_enabled()
    seen = set()
    created_task_ids: List[str] = []

    for media in raw_candidates:
        planned: List[dict] = []
        for item in _plan_media(media, rendered_dir, streaming):
            key = str(item["path"])
            if key in seen:
                continue
            seen.add(key)
            planned.append(item)
        if not planned:
            continue
        tids = repo._insert_items_batch(session_id, session_dir, planned)
        created_task_ids.extend(tids)
        if on_batch_created is not None:
            on_batch_created(session_id, tids, media.name, True)

    if not created_task_ids:
        log.warning(f"TaskRepository: No valid images found for session {session_id}")
    return created_task_ids


__all__ = [
    "insert_items_batch",
    "add_tasks_to_session",
]
