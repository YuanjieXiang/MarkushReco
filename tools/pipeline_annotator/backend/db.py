import contextlib
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Generator

log = logging.getLogger(__name__)


class DatabaseManager:
    """SQLite connection management, WAL concurrency configuration, and schema migration"""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._local = threading.local()
        self._lock = threading.RLock()
        self._init_db()

    @contextlib.contextmanager
    def get_conn(self) -> Generator[sqlite3.Connection, None, None]:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                check_same_thread=False,
                isolation_level=None,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=30000;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA cache_size=-64000;")
            self._local.conn = conn

        yield self._local.conn

    def _init_db(self):
        with self._lock, self.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                name TEXT,
                input_path TEXT,
                export_path TEXT,
                mode TEXT DEFAULT 'full',
                active_stages TEXT,
                auto_advance INTEGER,
                status TEXT DEFAULT 'active',
                created_at REAL
            )
            """)

            try:
                conn.execute("ALTER TABLE sessions ADD COLUMN mode TEXT DEFAULT 'full';")
            except Exception:
                pass

            conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                image_name TEXT,
                image_path TEXT,
                task_dir TEXT,
                current_stage TEXT,
                status TEXT,
                is_archived INTEGER DEFAULT 0,
                source_doc TEXT DEFAULT '',
                page_index INTEGER DEFAULT 1,
                review_status TEXT DEFAULT 'pending_review',
                created_at REAL,
                updated_at REAL,
                FOREIGN KEY (session_id) REFERENCES sessions (id)
            )
            """)

            try:
                conn.execute("ALTER TABLE tasks ADD COLUMN is_archived INTEGER DEFAULT 0;")
            except Exception:
                pass

            try:
                conn.execute("ALTER TABLE tasks ADD COLUMN source_doc TEXT DEFAULT '';")
            except Exception:
                pass

            try:
                conn.execute("ALTER TABLE tasks ADD COLUMN page_index INTEGER DEFAULT 1;")
            except Exception:
                pass

            try:
                conn.execute("ALTER TABLE tasks ADD COLUMN review_status TEXT DEFAULT 'pending_review';")
            except Exception:
                pass


            conn.execute("""
            CREATE TABLE IF NOT EXISTS stage_records (
                task_id TEXT,
                stage_name TEXT,
                status TEXT,
                is_modified INTEGER DEFAULT 0,
                run_version INTEGER DEFAULT 0,
                data_path TEXT,
                confirmed_data_path TEXT,
                updated_at REAL,
                error TEXT,
                PRIMARY KEY (task_id, stage_name),
                FOREIGN KEY (task_id) REFERENCES tasks (id)
            )
            """)

            try:
                conn.execute("ALTER TABLE stage_records ADD COLUMN error TEXT;")
            except Exception:
                pass

            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_session ON tasks (session_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_stage_records_task ON stage_records (task_id);")
            conn.execute("COMMIT")
