# -*- coding: utf-8 -*-
"""Startup state reconciliation for orphan running tasks and stage records."""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Any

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
