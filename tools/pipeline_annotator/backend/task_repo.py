from collections import defaultdict
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


try:
    from tools.pipeline_annotator.backend.path_utils import find_media_in_path, resolve_system_path
    from tools.pipeline_annotator.backend.pdf_utils import (
         is_pdf_file, iter_pdf_page_batches, prepare_pdf_page_items, render_pdf_page_items
    )
    from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus, TaskSummary
except ImportError:
    from path_utils import find_media_in_path, resolve_system_path
    from pdf_utils import is_pdf_file, iter_pdf_page_batches, prepare_pdf_page_items, render_pdf_page_items
    from schemas import StageName, StageStatus, TaskStatus, TaskSummary

log = logging.getLogger(__name__)


class TaskRepository:
    """单一职责：任务与阶段结果持久化、缓存代数与拓扑失效重算"""

    def __init__(self, db: Any, cache_root: Path):
        self.db = db
        self.cache_root = cache_root

    def _insert_items_batch(self, session_id: str, session_dir: Path, items: List[dict]) -> List[str]:
        if not items:
            return []
        now = time.time()
        batch_tids: List[str] = []
        with self.db._lock, self.db.get_conn() as conn:
            existing_ids = {r[0] for r in conn.execute("SELECT id FROM tasks WHERE session_id = ?", (session_id,)).fetchall()}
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
                conn.execute(
                    "INSERT OR IGNORE INTO tasks (id, session_id, image_name, image_path, task_dir, current_stage, status, is_archived, source_doc, page_index, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (task_id, session_id, img.name, str(img), str(task_dir), StageName.SEPARATOR.value, TaskStatus.PENDING.value, 0, item.get("source_doc") or img.name, item.get("page_index", 1), now, now),
                )
                for stage in StageName:
                    conn.execute(
                        "INSERT OR IGNORE INTO stage_records (task_id, stage_name, status, is_modified, run_version, data_path, confirmed_data_path, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (task_id, stage.value, StageStatus.PENDING.value, 0, 0, None, None, now),
                    )
                batch_tids.append(task_id)
            conn.execute("COMMIT")
        return batch_tids

    def add_tasks(
        self,
        session_id: str,
        input_path: Optional[str] = None,
        input_paths: Optional[List[str]] = None,
        mode: str = "full",
        on_batch_created: Optional[Any] = None,
    ) -> List[str]:
        allow_pdf = mode != "mol_only"
        raw_candidates = []
        for target in ([input_path] if input_path else []) + (input_paths or []):
            p = resolve_system_path(target) or Path(target).resolve()
            if p.exists():
                raw_candidates.extend(find_media_in_path(p, allow_pdf=allow_pdf))

        session_dir = self.cache_root / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        rendered_dir = session_dir / "rendered_pages"
        seen = set()
        created_task_ids: List[str] = []

        if on_batch_created is not None:
            for media in raw_candidates:
                if is_pdf_file(media):
                    for batch_items, is_last in iter_pdf_page_batches(media, rendered_dir, batch_size=4):
                        unseen = [it for it in batch_items if str(it["path"]) not in seen]
                        for it in unseen:
                            seen.add(str(it["path"]))
                        tids = self._insert_items_batch(session_id, session_dir, unseen)
                        created_task_ids.extend(tids)
                        if tids or is_last:
                            on_batch_created(session_id, tids, media.name, is_last)
                else:
                    p_str = str(media)
                    if p_str not in seen:
                        seen.add(p_str)
                        item = {"path": media, "source_doc": media.name, "page_index": 1, "is_pdf": False}
                        tids = self._insert_items_batch(session_id, session_dir, [item])
                        created_task_ids.extend(tids)
                        on_batch_created(session_id, tids, media.name, True)
            if not created_task_ids:
                log.warning(f"TaskRepository: No valid images found for session {session_id}")
            return created_task_ids

        found_items = []
        for media in raw_candidates:
            if is_pdf_file(media):
                for item in prepare_pdf_page_items(media, rendered_dir):
                    p_str = str(item["path"])
                    if p_str not in seen:
                        seen.add(p_str)
                        found_items.append(item)
            else:
                p_str = str(media)
                if p_str not in seen:
                    seen.add(p_str)
                    found_items.append({"path": media, "source_doc": media.name, "page_index": 1, "is_pdf": False})

        if not found_items:
            log.warning(f"TaskRepository: No valid images found for session {session_id}")
            return []
        return self._insert_items_batch(session_id, session_dir, found_items)

    def list_tasks(self, session_id: Optional[str] = None) -> List[TaskSummary]:
        with self.db._lock, self.db.get_conn() as conn:
            if session_id is not None:
                cursor = conn.execute("SELECT * FROM tasks WHERE session_id = ? ORDER BY created_at ASC", (session_id,))
            else:
                cursor = conn.execute("SELECT * FROM tasks ORDER BY created_at ASC")
            task_rows = cursor.fetchall()
            if not task_rows:
                return []

            task_ids = [tr["id"] for tr in task_rows]
            placeholders = ",".join("?" for _ in task_ids)
            st_cursor = conn.execute(
                f"SELECT task_id, stage_name, status, run_version FROM stage_records WHERE task_id IN ({placeholders})",
                task_ids,
            )
            st_records = defaultdict(dict)
            st_versions = defaultdict(dict)
            for r in st_cursor.fetchall():
                st_records[r["task_id"]][r["stage_name"]] = StageStatus(r["status"])
                st_versions[r["task_id"]][r["stage_name"]] = r["run_version"]

            summaries = []
            for tr in task_rows:
                tid = tr["id"]
                summaries.append(
                    TaskSummary(
                        id=tid,
                        session_id=tr["session_id"],
                        image_name=tr["image_name"],
                        image_path=tr["image_path"],
                        status=TaskStatus(tr["status"]),
                        current_stage=tr["current_stage"],
                        stage_statuses=st_records.get(tid, {}),
                        stage_versions=st_versions.get(tid, {}),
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
            st_cursor = conn.execute(
                "SELECT stage_name, status, run_version FROM stage_records WHERE task_id = ?",
                (task_id,),
            )
            st_rows = st_cursor.fetchall()
            d["stage_statuses"] = {r["stage_name"]: r["status"] for r in st_rows}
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
    ):
        now = time.time()
        val = status.value if hasattr(status, "value") else str(status)
        with self.db._lock, self.db.get_conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE stage_records
                    SET status = ?, is_modified = ?, updated_at = ?
                    WHERE task_id = ? AND stage_name = ?
                    """,
                    (val, 1 if is_modified else 0, now, task_id, stage_name),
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
                        Path(rec[key]).unlink(missing_ok=True)
                    except Exception:
                        pass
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
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        task_dir = Path(task["task_dir"])
        filename = f"{stage_name}_confirmed.json" if is_confirmed else f"{stage_name}.json"
        target_path = task_dir / filename

        # 原子性写入保护：先写入临时文件并强刷入盘，再原子重命名覆盖，杜绝半截写入/0字节损坏
        temp_path = task_dir / f".tmp_{filename}_{uuid.uuid4().hex[:6]}"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            os.replace(temp_path, target_path)
        except Exception:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            raise

        now = time.time()
        col = "confirmed_data_path" if is_confirmed else "data_path"
        with self.db._lock, self.db.get_conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    f"""
                    UPDATE stage_records
                    SET {col} = ?, updated_at = ?
                    WHERE task_id = ? AND stage_name = ?
                    """,
                    (str(target_path), now, task_id, stage_name),
                )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
        return target_path

    def load_stage_data(
        self,
        task_id: str,
        stage_name: str,
        prefer_confirmed: bool = True,
    ) -> Optional[dict]:
        rec = self.get_stage_record(task_id, stage_name)
        if not rec:
            return None

        target_path_str = None
        if prefer_confirmed and rec.get("confirmed_data_path"):
            target_path_str = rec["confirmed_data_path"]
        elif rec.get("data_path"):
            target_path_str = rec["data_path"]
        elif rec.get("confirmed_data_path"):
            target_path_str = rec["confirmed_data_path"]

        if not target_path_str:
            return None

        p = Path(target_path_str)
        if not p.exists():
            return None

        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if stage_name == "mol" and isinstance(data, dict) and isinstance(data.get("molecules"), list):
                from .adapters_impl.common import normalize_atom_dict
                for mol_obj in data["molecules"]:
                    if isinstance(mol_obj, dict) and isinstance(mol_obj.get("atoms"), list):
                        for a_dict in mol_obj["atoms"]:
                            if isinstance(a_dict, dict):
                                normalize_atom_dict(a_dict)
            return data
        except Exception as e:
            log.error(f"TaskRepository: Failed to load stage data from {p}: {e}")
            return None
