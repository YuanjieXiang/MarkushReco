"""Startup state reconciliation for orphan running tasks and stage records."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Any, Iterable

from tools.pipeline_annotator.backend.schemas import StageStatus, TaskStatus

log = logging.getLogger(__name__)


def reconcile_unsettled_tasks(db: Any) -> int:
    """Reset orphan RUNNING stage records and PROCESSING tasks to PENDING/AWAITING_REVIEW upon restart."""
    now = time.time()
    fixed = 0
    with db._lock, db.get_conn() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "SELECT task_id, stage_name, data_path, confirmed_data_path FROM stage_records WHERE status = ?",
                (StageStatus.RUNNING.value,),
            )
            rows = cursor.fetchall()
            for r in rows:
                has_data = False
                p_str = r["confirmed_data_path"] or r["data_path"]
                if p_str and Path(p_str).exists():
                    try:
                        has_data = Path(p_str).stat().st_size > 10
                    except Exception:
                        has_data = False
                new_status = StageStatus.AWAITING_REVIEW.value if has_data else StageStatus.PENDING.value
                conn.execute(
                    "UPDATE stage_records SET status = ?, updated_at = ? WHERE task_id = ? AND stage_name = ?",
                    (new_status, now, r["task_id"], r["stage_name"]),
                )
                fixed += 1

            conn.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE status = ?",
                (TaskStatus.PENDING.value, now, TaskStatus.PROCESSING.value),
            )
            conn.execute("COMMIT")
        except Exception as e:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            log.warning("TaskReconcile: Failed to reconcile unsettled tasks: %s", e)
    return fixed


DOC_PRODUCER_SIGNATURE = {"doc": "doc_pipeline", "doc_ocr": "image_path"}


def _has_producer_signature(paths: Iterable[Any], key: str) -> bool:
    """True when one of the stored payloads carries the stage's producer signature."""
    for raw in paths:
        if not raw:
            continue
        path = Path(str(raw))
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - unreadable payload proves nothing
            log.debug("TaskReconcile: cannot read %s: %s", path, exc)
            continue
        if isinstance(data, dict) and data.get(key):
            return True
    return False


def reopen_unproduced_doc_confirmations(db: Any) -> int:
    """Re-open document stages that were confirmed without ever producing data.

    The workbench used to persist a synthesised view of the document stage (the
    molecule boxes) as a *confirmed* doc record. Because ``CONFIRMED`` means
    "finished", those pages never ran document inference and show no text/table at
    all. ``run_version`` alone cannot identify them: ``engine.schedule_stage`` bumps
    it when the stage is *queued*, so a page saved while inference was still running
    ends up confirmed with ``run_version=1`` and no output. The producer signature
    (``doc_pipeline`` / ``image_path``) is the reliable evidence.
    """
    now = time.time()
    reopened = 0
    with db._lock, db.get_conn() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT sr.task_id, sr.stage_name, sr.run_version, "
                "sr.data_path, sr.confirmed_data_path FROM stage_records sr "
                "JOIN tasks t ON t.id = sr.task_id "
                "WHERE sr.stage_name IN ('doc', 'doc_ocr') AND sr.status = ? "
                "AND COALESCE(t.is_archived, 0) = 0",
                (StageStatus.CONFIRMED.value,),
            ).fetchall()
            for row in rows:
                stage = row["stage_name"]
                if not _stage_is_unproduced(row, stage):
                    continue
                conn.execute(
                    "UPDATE stage_records SET status = ?, is_modified = 0, updated_at = ? "
                    "WHERE task_id = ? AND stage_name = ?",
                    (StageStatus.PENDING.value, now, row["task_id"], stage),
                )
                reopened += 1
            conn.execute("COMMIT")
        except Exception as e:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            log.warning("TaskReconcile: Failed to reopen unproduced doc confirmations: %s", e)
    if reopened:
        log.info("TaskReconcile: re-opened %s document stage(s) confirmed without inference.", reopened)
    return reopened


def _stage_is_unproduced(row: Any, stage: str) -> bool:
    def _value(key: str) -> Any:
        try:
            return row[key]
        except (IndexError, KeyError):
            return None

    if int(_value("run_version") or 0) <= 0:
        return True
    key = DOC_PRODUCER_SIGNATURE.get(stage, "doc_pipeline")
    return not _has_producer_signature((_value("confirmed_data_path"), _value("data_path")), key)
