import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from tools.pipeline_annotator.backend.db import DatabaseManager
    from tools.pipeline_annotator.backend.schemas import SessionInfo, StageStatus, TaskStatus, TaskSummary
    from tools.pipeline_annotator.backend.session_repo import SessionRepository
    from tools.pipeline_annotator.backend.task_repo import TaskRepository
except ImportError:
    from db import DatabaseManager
    from schemas import SessionInfo, StageStatus, TaskStatus, TaskSummary
    from session_repo import SessionRepository
    from task_repo import TaskRepository

log = logging.getLogger(__name__)


class StorageManager:
    """
    统一存储管理器外观类 (Facade Pattern)：
    - 组合 DatabaseManager, SessionRepository, TaskRepository
    - 保证外部调用方无缝兼容，单文件严格控制在 200 行内
    """

    def __init__(self, cache_root: Optional[Path] = None):
        if cache_root is None:
            env_cache = os.environ.get("PIPELINE_CACHE_DIR")
            if env_cache:
                self.cache_root = Path(env_cache).resolve()
            else:
                self.cache_root = Path(__file__).resolve().parent.parent / "cache"
        else:
            self.cache_root = Path(cache_root).resolve()


        self.cache_root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.cache_root / "pipeline.db"

        self.db = DatabaseManager(self.db_path)
        self._lock = self.db._lock

        self._task_repo = TaskRepository(self.db, self.cache_root)
        self._session_repo = SessionRepository(self.db, self.cache_root, lambda: self._task_repo, lambda: self)
        self._parsing_docs: Dict[str, Any] = {}

        try:
            from .cache_lifecycle import cleanup_orphan_sessions
            active_ids = {s.id for s in self._session_repo.list_sessions()}
            cleanup_orphan_sessions(self.cache_root, active_ids)
            self._task_repo.reconcile_unsettled_tasks()
        except Exception as e:
            log.debug(f"StorageManager: Startup orphan cleanup skipped: {e}")

    def _get_conn(self):
        return self.db.get_conn()

    def mark_doc_parsing(self, session_id: str, doc_name: str, is_parsing: bool = True):
        with self._lock:
            docs = self._parsing_docs.setdefault(session_id, set())
            if is_parsing:
                docs.add(doc_name)
            else:
                docs.discard(doc_name)

    def clear_all_doc_parsing(self, session_id: str):
        with self._lock:
            self._parsing_docs.pop(session_id, None)

    def get_parsing_docs(self, session_id: str) -> List[str]:
        with self._lock:
            return list(self._parsing_docs.get(session_id, set()))

    def load_system_settings(self) -> Dict[str, Any]:
        import json
        settings_path = self.cache_root / "system_settings.json"
        with self._lock:
            if not settings_path.exists():
                return {}
            try:
                return json.loads(settings_path.read_text(encoding="utf-8")) or {}
            except Exception as e:
                log.warning(f"Failed to load system_settings.json: {e}")
                return {}

    def save_system_settings(self, settings: Dict[str, Any]) -> None:
        import json
        settings_path = self.cache_root / "system_settings.json"
        with self._lock:
            try:
                current = {}
                if settings_path.exists():
                    try:
                        current = json.loads(settings_path.read_text(encoding="utf-8")) or {}
                    except Exception:
                        current = {}
                current.update({k: v for k, v in settings.items() if v is not None})
                settings_path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as e:
                log.warning(f"Failed to save system_settings.json: {e}")

    # ------------------ Session Repository Delegation ------------------

    def create_session(
        self,
        input_path: Optional[str] = None,
        input_paths: Optional[List[str]] = None,
        export_path: Optional[str] = None,
        name: str = "Annotation Session",
        mode: str = "full",
        active_stages: Optional[List[str]] = None,
        auto_advance: bool = True,
        async_tasks: bool = False,
        on_tasks_created: Optional[Any] = None,
    ) -> str:
        return self._session_repo.create_session(
            input_path=input_path,
            input_paths=input_paths,
            export_path=export_path,
            name=name,
            mode=mode,
            active_stages=active_stages,
            auto_advance=auto_advance,
            async_tasks=async_tasks,
            on_tasks_created=on_tasks_created,
        )

    def is_session_name_taken(self, name: str, exclude_id: Optional[str] = None) -> bool:
        return self._session_repo.is_session_name_taken(name, exclude_id)

    def update_session(
        self,
        session_id: str,
        name: Optional[str] = None,
        export_path: Optional[str] = None,
        active_stages: Optional[List[str]] = None,
        auto_advance: Optional[bool] = None,
    ) -> Optional[SessionInfo]:
        return self._session_repo.update_session(
            session_id=session_id,
            name=name,
            export_path=export_path,
            active_stages=active_stages,
            auto_advance=auto_advance,
        )

    def get_session(self, session_id: str) -> Optional[SessionInfo]:
        return self._session_repo.get_session(session_id)

    def list_sessions(self) -> List[SessionInfo]:
        return self._session_repo.list_sessions()

    def delete_session(self, session_id: str) -> bool:
        return self._session_repo.delete_session(session_id)

    def update_session_status(self, session_id: str, status: str):
        self._session_repo.update_session_status(session_id, status)

    def pause_session(self, session_id: str):
        self.update_session_status(session_id, "paused")

    def resume_session(self, session_id: str):
        self.update_session_status(session_id, "active")

    def generate_session_sdf(self, session_id: str) -> str:
        return self._session_repo.generate_session_sdf(session_id)

    # ------------------ Task Repository Delegation ------------------

    def add_tasks(
        self,
        session_id: str,
        input_path: Optional[str] = None,
        input_paths: Optional[List[str]] = None,
    ) -> List[str]:
        return self._task_repo.add_tasks(session_id, input_path=input_path, input_paths=input_paths)

    def list_tasks(self, session_id: Optional[str] = None) -> List[TaskSummary]:
        return self._task_repo.list_tasks(session_id)

    def get_task(self, task_id: str) -> Optional[dict]:
        return self._task_repo.get_task(task_id)

    def delete_task(self, task_id: str) -> bool:
        return self._task_repo.delete_task(task_id)

    def update_task_status(
        self,
        task_id: str,
        status: TaskStatus,
        current_stage: Optional[str] = None,
    ):
        self._task_repo.update_task_status(task_id, status, current_stage=current_stage)

    def set_task_archived(self, task_id: str, is_archived: bool) -> bool:
        return self._task_repo.set_task_archived(task_id, is_archived)

    def set_task_review_status(self, task_id: str, review_status: str) -> bool:
        return self._task_repo.set_task_review_status(task_id, review_status)

    def set_tasks_archived(self, task_ids: List[str], is_archived: bool) -> int:
        return self._task_repo.set_tasks_archived(task_ids, is_archived)

    def pause_task(self, task_id: str):
        self.update_task_status(task_id, TaskStatus.PAUSED)

    def resume_task(self, task_id: str):
        self.update_task_status(task_id, TaskStatus.PENDING)

    def get_stage_record(self, task_id: str, stage_name: str) -> Optional[dict]:
        return self._task_repo.get_stage_record(task_id, stage_name)

    def update_stage_status(
        self,
        task_id: str,
        stage_name: str,
        status: StageStatus,
        is_modified: bool = False,
        error: Optional[str] = None,
    ):
        self._task_repo.update_stage_status(
            task_id, stage_name, status, is_modified=is_modified, error=error
        )

    def bump_stage_run_version(self, task_id: str, stage_name: str) -> int:
        return self._task_repo.bump_stage_run_version(task_id, stage_name)

    def get_stage_run_version(self, task_id: str, stage_name: str) -> int:
        return self._task_repo.get_stage_run_version(task_id, stage_name)

    def invalidate_stage(
        self,
        task_id: str,
        stage_name: str,
        clear_confirmed: bool = True,
        clear_raw: bool = False,
    ):
        self._task_repo.invalidate_stage(
            task_id, stage_name, clear_confirmed=clear_confirmed, clear_raw=clear_raw
        )

    def save_stage_data(
        self,
        task_id: str,
        stage_name: str,
        data: dict,
        is_confirmed: bool = False,
    ) -> Path:
        return self._task_repo.save_stage_data(task_id, stage_name, data, is_confirmed=is_confirmed)

    def load_stage_data(
        self,
        task_id: str,
        stage_name: str,
        prefer_confirmed: bool = True,
    ) -> Optional[dict]:
        return self._task_repo.load_stage_data(task_id, stage_name, prefer_confirmed=prefer_confirmed)

    def reconcile_unsettled_tasks(self) -> int:
        return self._task_repo.reconcile_unsettled_tasks()

    def reopen_unproduced_doc_confirmations(self) -> int:
        from .task_reconcile import reopen_unproduced_doc_confirmations

        return reopen_unproduced_doc_confirmations(self.db)

    def strip_legacy_table_links(self) -> int:
        from .doc_payload_heal import strip_legacy_table_links

        return strip_legacy_table_links(self.db)

    def strip_retired_text_links(self) -> int:
        from .doc_payload_heal import strip_retired_text_links

        return strip_retired_text_links(self.db)

    def relink_stored_doc_tables(self) -> int:
        from .doc_payload_heal import relink_stored_doc_tables

        return relink_stored_doc_tables(self.db)

    def rebind_stored_doc_labels(self) -> int:
        from .doc_payload_heal import rebind_stored_doc_labels

        return rebind_stored_doc_labels(self.db)

    def cleanup_task_cache(self, task_id: str) -> dict:
        """Post-review garbage collection for a confirmed task."""
        task = self.get_task(task_id)
        if not task:
            return {"freed_bytes": 0}
        from .cache_lifecycle import cleanup_task_intermediate_cache
        return cleanup_task_intermediate_cache(Path(task["task_dir"]))

    def purge_cache(self) -> dict:
        """Purge all sessions and reset storage cache."""
        from .cache_lifecycle import purge_all_cache
        res = purge_all_cache(self.cache_root)
        self.db = DatabaseManager(self.db_path)
        self._task_repo = TaskRepository(self.db, self.cache_root)
        self._session_repo = SessionRepository(self.db, self.cache_root, lambda: self._task_repo, lambda: self)
        return res
