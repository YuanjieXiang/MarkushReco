# -*- coding: utf-8 -*-
"""Task repository managing persistence, stage statuses, and cache invalidation."""

from __future__ import annotations

from collections import defaultdict
import logging
from pathlib import Path
import shutil
import time
from typing import Any, Dict, List, Optional

try:
    from tools.pipeline_annotator.backend.schemas import (
        StageName,
        StageStatus,
        TaskStatus,
        TaskSummary,
    )
except ImportError:
    from schemas import StageName, StageStatus, TaskStatus, TaskSummary

from .task_ingest import add_tasks_to_session, insert_items_batch
from .task_reconcile import reconcile_unsettled_tasks as _reconcile_db
from .task_stage_io import load_stage_data_file, save_stage_data_file

log = logging.getLogger(__name__)

# Moving into one of these statuses means the stage is healthy again, so any
# previously recorded failure reason must be dropped (otherwise the UI would
# keep showing an error long after the retry succeeded).
_ERROR_CLEARING_STATUSES = ("pending", "running", "awaiting_review", "confirmed", "skipped")


def _parse_active_stages(raw: Any) -> Optional[set]:
    if not raw:
        return None
    try:
        import json
        p = json.loads(raw) if isinstance(raw, str) else raw
        return set(p) if isinstance(p, list) else None
    except Exception:
        return None


class TaskRepository:
    """单一职责：任务与阶段结果持久化、缓存代数与拓扑失效重算"""

    def __init__(self, db: Any, cache_root: Path):
        self.db = db
        self.cache_root = cache_root

    def _insert_items_batch(self, session_id: str, session_dir: Path, items: List[dict], active_stages: Optional[List[str]] = None) -> List[str]:
        return insert_items_batch(self.db, session_id, session_dir, items, active_stages)

    def add_tasks(self, session_id: str, input_path: Optional[str] = None, input_paths: Optional[List[str]] = None, mode: str = "full", on_batch_created: Optional[Any] = None) -> List[str]:
        return add_tasks_to_session(self, session_id=session_id, input_path=input_path, input_paths=input_paths, mode=mode, on_batch_created=on_batch_created)

    def list_tasks(self, session_id: Optional[str] = None) -> List[TaskSummary]:
        with self.db._lock, self.db.get_conn() as conn:
            query = "SELECT * FROM tasks WHERE session_id = ? ORDER BY created_at ASC" if session_id else "SELECT * FROM tasks ORDER BY created_at ASC"
            task_rows = conn.execute(query, (session_id,) if session_id else ()).fetchall()
            if not task_rows:
                return []

            sess_ids = {tr["session_id"] for tr in task_rows}
            sess_active_map = {}
            if sess_ids:
                s_ph = ",".join("?" for _ in sess_ids)
                for sr in conn.execute(f"SELECT id, active_stages FROM sessions WHERE id IN ({s_ph})", list(sess_ids)).fetchall():
                    active_s = _parse_active_stages(sr["active_stages"])
                    if active_s:
                        sess_active_map[sr["id"]] = active_s

            task_ids = [tr["id"] for tr in task_rows]
            placeholders = ",".join("?" for _ in task_ids)
            st_cursor = conn.execute(
                f"SELECT task_id, stage_name, status, run_version FROM stage_records WHERE task_id IN ({placeholders})",
                task_ids,
            )
            st_records, st_versions = defaultdict(dict), defaultdict(dict)
            for r in st_cursor.fetchall():
                st_records[r["task_id"]][r["stage_name"]] = StageStatus(r["status"])
                st_versions[r["task_id"]][r["stage_name"]] = r["run_version"]

            summaries = []
            for tr in task_rows:
                tid, sid = tr["id"], tr["session_id"]
                active_set = sess_active_map.get(sid)
                task_st = dict(st_records.get(tid, {}))
                if active_set is not None:
                    for s_name, s_val in list(task_st.items()):
                        if s_name not in active_set and s_val == StageStatus.PENDING:
                            task_st[s_name] = StageStatus.SKIPPED
                summaries.append(
                    TaskSummary(
                        id=tid, session_id=sid, image_name=tr["image_name"], image_path=tr["image_path"],
                        status=TaskStatus(tr["status"]), current_stage=tr["current_stage"],
                        stage_statuses=task_st, stage_versions=st_versions.get(tid, {}),
                        is_archived=bool(tr["is_archived"]) if "is_archived" in tr.keys() else False,
                        source_doc=tr["source_doc"] if "source_doc" in tr.keys() and tr["source_doc"] else tr["image_name"],
                        page_index=int(tr["page_index"]) if "page_index" in tr.keys() and tr["page_index"] else 1,
                        review_status=(tr["review_status"] if "review_status" in tr.keys() and tr["review_status"] else "pending_review"),
                    )
                )
            return summaries

    def get_task(self, task_id: str) -> Optional[dict]:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            row = cursor.fetchone()
            if not row:
                return None
            d = dict(row)
            sess_cur = conn.execute("SELECT active_stages FROM sessions WHERE id = ?", (row["session_id"],))
            sess_row = sess_cur.fetchone()
            active_set = _parse_active_stages(sess_row[0]) if (sess_row and sess_row[0]) else None
            st_rows = conn.execute("SELECT stage_name, status, run_version FROM stage_records WHERE task_id = ?", (task_id,)).fetchall()
            stage_statuses = {}
            for r in st_rows:
                s_name, st = r["stage_name"], r["status"]
                if active_set is not None and s_name not in active_set and st == "pending":
                    st = "skipped"
                stage_statuses[s_name] = st
            d["stage_statuses"] = stage_statuses
            d["stage_versions"] = {r["stage_name"]: r["run_version"] for r in st_rows}
            d["source_doc"] = row["source_doc"] if "source_doc" in row.keys() and row["source_doc"] else row["image_name"]
            d["page_index"] = int(row["page_index"]) if "page_index" in row.keys() and row["page_index"] else 1
            d["review_status"] = row["review_status"] if "review_status" in row.keys() and row["review_status"] else "pending_review"
            return d

    def delete_task(self, task_id: str) -> bool:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute("SELECT task_dir FROM tasks WHERE id = ?", (task_id,))
            row = cursor.fetchone()
            if not row:
                return False
            task_dir = Path(row["task_dir"])

            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM stage_records WHERE task_id = ?", (task_id,))
                conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

        if task_dir.exists():
            shutil.rmtree(task_dir, ignore_errors=True)
        return True

    def update_task_status(
        self,
        task_id: str,
        status: TaskStatus,
        current_stage: Optional[str] = None,
    ):
        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                if current_stage:
                    conn.execute(
                        "UPDATE tasks SET status = ?, current_stage = ?, updated_at = ? WHERE id = ?",
                        (status.value, current_stage, now, task_id),
                    )
                else:
                    conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (status.value, now, task_id))
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def set_task_review_status(self, task_id: str, review_status: str) -> bool:
        now = time.time()
        val = str(review_status or "pending_review").strip()
        with self.db._lock, self.db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "UPDATE tasks SET review_status = ?, updated_at = ? WHERE id = ?",
                (val, now, task_id),
            )
            conn.execute("COMMIT")
            return cursor.rowcount > 0

    def set_task_archived(self, task_id: str, is_archived: bool) -> bool:
        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "UPDATE tasks SET is_archived = ?, updated_at = ? WHERE id = ?",
                (1 if is_archived else 0, now, task_id),
            )
            conn.execute("COMMIT")
            return cursor.rowcount > 0

    def set_tasks_archived(self, task_ids: List[str], is_archived: bool) -> int:
        if not task_ids:
            return 0
        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            placeholders = ",".join(["?"] * len(task_ids))
            cursor = conn.execute(
                f"UPDATE tasks SET is_archived = ?, updated_at = ? WHERE id IN ({placeholders})",
                [1 if is_archived else 0, now] + task_ids,
            )
            conn.execute("COMMIT")
            return cursor.rowcount

    def get_stage_record(self, task_id: str, stage_name: str) -> Optional[dict]:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute(
                "SELECT * FROM stage_records WHERE task_id = ? AND stage_name = ?",
                (task_id, stage_name),
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_stage_status(
        self,
        task_id: str,
        stage_name: str,
        status: Any,
        is_modified: bool = False,
        error: Optional[str] = None,
    ):
        """Persist a stage status plus its failure reason (cleared on healthy states)."""
        now = time.time()
        val = status.value if hasattr(status, "value") else str(status)
        if error is not None:
            err_sql, err_params = ", error = ?", (str(error)[:2000],)
        elif val in _ERROR_CLEARING_STATUSES:
            err_sql, err_params = ", error = NULL", ()
        else:
            err_sql, err_params = "", ()
        with self.db._lock, self.db.get_conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "UPDATE stage_records SET status = ?, is_modified = ?, updated_at = ?"
                    + err_sql
                    + " WHERE task_id = ? AND stage_name = ?",
                    (val, 1 if is_modified else 0, now, *err_params, task_id, stage_name),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def bump_stage_run_version(self, task_id: str, stage_name: str) -> int:
        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE stage_records
                    SET run_version = run_version + 1, updated_at = ?
                    WHERE task_id = ? AND stage_name = ?
                    """,
                    (now, task_id, stage_name),
                )
                cursor = conn.execute(
                    "SELECT run_version FROM stage_records WHERE task_id = ? AND stage_name = ?",
                    (task_id, stage_name),
                )
                row = cursor.fetchone()
                conn.execute("COMMIT")
                return row["run_version"] if row else 1
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def get_stage_run_version(self, task_id: str, stage_name: str) -> int:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute(
                "SELECT run_version FROM stage_records WHERE task_id = ? AND stage_name = ?",
                (task_id, stage_name),
            )
            row = cursor.fetchone()
            return row["run_version"] if row else 0

    def invalidate_stage(
        self,
        task_id: str,
        stage_name: str,
        clear_confirmed: bool = True,
        clear_raw: bool = False,
    ):
        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            rec = self.get_stage_record(task_id, stage_name)
            if not rec:
                return

            for key, should_clear in [("confirmed_data_path", clear_confirmed), ("data_path", clear_raw)]:
                if should_clear and rec.get(key):
                    try:
                        src_p = Path(rec[key])
                        if src_p.exists():
                            bak_p = src_p.with_suffix(".json.bak")
                            src_p.replace(bak_p)
                    except Exception as e_bak:
                        log.debug(f"TaskRepository: Backup failed on invalidate: {e_bak}")
                    rec[key] = None

            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE stage_records
                    SET status = ?, is_modified = 0, confirmed_data_path = ?, data_path = ?, updated_at = ?
                    WHERE task_id = ? AND stage_name = ?
                    """,
                    (
                        StageStatus.INVALIDATED.value,
                        rec["confirmed_data_path"],
                        rec["data_path"],
                        now,
                        task_id,
                        stage_name,
                    ),
                )
                conn.execute(
                    "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                    (TaskStatus.PROCESSING.value, now, task_id),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def save_stage_data(
        self,
        task_id: str,
        stage_name: str,
        data: dict,
        is_confirmed: bool = False,
    ) -> Path:
        return save_stage_data_file(self, task_id, stage_name, data, is_confirmed=is_confirmed)

    def load_stage_data(
        self,
        task_id: str,
        stage_name: str,
        prefer_confirmed: bool = True,
    ) -> Optional[dict]:
        return load_stage_data_file(self, task_id, stage_name, prefer_confirmed=prefer_confirmed)

    def reconcile_unsettled_tasks(self) -> int:
        return _reconcile_db(self.db)


__all__ = [
    "TaskRepository",
    "insert_items_batch",
    "add_tasks_to_session",
    "save_stage_data_file",
    "load_stage_data_file",
]
