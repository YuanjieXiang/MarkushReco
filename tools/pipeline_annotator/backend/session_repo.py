import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, List, Optional

from tools.pipeline_annotator.backend.path_utils import resolve_system_path
from tools.pipeline_annotator.backend.schemas import SessionInfo, StageName

log = logging.getLogger(__name__)


class SessionRepository:
    """单一职责：会话 (Session) 生命周期管理与名称唯一性校验"""

    def __init__(self, db: Any, cache_root: Path, task_repo_getter: Any, storage_getter: Optional[Any] = None):
        self.db = db
        self.cache_root = cache_root
        self._get_task_repo = task_repo_getter
        self._get_storage = storage_getter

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
        session_id = str(uuid.uuid4())[:8]

        if active_stages is None:
            if mode in ("mol_only", "single_mol"):
                active_stages = [StageName.MOL.value]
            elif mode in ("mol_extract", "mol_detect_rec"):
                active_stages = [StageName.SEPARATOR.value, StageName.MOL.value, StageName.COMPOUND.value]
            else:
                active_stages = [
                    StageName.SEPARATOR.value,
                    StageName.MOL.value,
                    StageName.DOC.value,
                    StageName.COMPOUND.value,
                ]

        session_dir = self.cache_root / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        if input_path:
            resolved_primary = resolve_system_path(input_path)
            if resolved_primary:
                input_path = str(resolved_primary)

        if input_paths:
            resolved_list = []
            for ip in input_paths:
                r = resolve_system_path(ip)
                resolved_list.append(str(r) if r else ip)
            input_paths = resolved_list

        primary_input_path = input_path
        if not primary_input_path and input_paths and len(input_paths) > 0:
            first_p = Path(input_paths[0]).resolve()
            primary_input_path = str(first_p.parent if first_p.is_file() else first_p)

        name_clean = (name or "").strip()
        if not name_clean:
            name_clean = "Annotation Session"

        now = time.time()
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute(
                "SELECT id FROM sessions WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
                (name_clean,),
            )
            if cursor.fetchone():
                raise ValueError(f"Session name '{name_clean}' already exists. Please choose a unique name.")

            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO sessions (id, name, input_path, export_path, mode, active_stages, auto_advance, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, name_clean, primary_input_path or "", export_path, mode, json.dumps(active_stages), 1 if auto_advance else 0, "active", now),
            )
            conn.execute("COMMIT")

        task_repo = self._get_task_repo()
        if not async_tasks:
            task_repo.add_tasks(session_id, input_path=input_path, input_paths=input_paths, mode=mode)
            return session_id

        # 异步后台快速扫描与渐进式任务载入
        storage = self._get_storage() if self._get_storage else None
        candidate_docs = []
        for p_str in ([input_path] if input_path else []) + (input_paths or []):
            try:
                p = Path(p_str)
                if p.is_file():
                    candidate_docs.append(p.name)
                elif p.is_dir():
                    for entry in p.iterdir():
                        if entry.is_file() and entry.suffix.lower() in ('.pdf', '.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'):
                            candidate_docs.append(entry.name)
            except Exception:
                pass

        if storage and hasattr(storage, "mark_doc_parsing"):
            for dname in candidate_docs:
                storage.mark_doc_parsing(session_id, dname, True)
        if on_tasks_created and candidate_docs:
            try:
                on_tasks_created(session_id, [])
            except Exception:
                pass

        import threading

        def _bg_worker():
            tids = []
            batch_notified = [False]

            def _on_batch(sid: str, batch_tids: List[str], dname: str, is_doc_done: bool):
                batch_notified[0] = True
                if is_doc_done and storage and hasattr(storage, "mark_doc_parsing"):
                    storage.mark_doc_parsing(sid, dname, False)
                if on_tasks_created:
                    try:
                        on_tasks_created(sid, batch_tids)
                    except Exception as e_cb:
                        log.warning(f"Error in on_tasks_created batch callback for session {sid}: {e_cb}")

            try:
                tids = task_repo.add_tasks(
                    session_id, input_path=input_path, input_paths=input_paths, mode=mode, on_batch_created=_on_batch
                )
            except TypeError:
                tids = task_repo.add_tasks(session_id, input_path=input_path, input_paths=input_paths, mode=mode)
            except Exception as e_bg:
                log.exception(f"Background task creation failed for session {session_id}: {e_bg}")
            finally:
                if storage and hasattr(storage, "clear_all_doc_parsing"):
                    storage.clear_all_doc_parsing(session_id)
                elif storage and hasattr(storage, "mark_doc_parsing"):
                    for dname in candidate_docs:
                        storage.mark_doc_parsing(session_id, dname, False)
                if on_tasks_created and not batch_notified[0]:
                    try:
                        on_tasks_created(session_id, tids)
                    except Exception as e_cb:
                        log.warning(f"Error in on_tasks_created callback for session {session_id}: {e_cb}")

        t = threading.Thread(target=_bg_worker, daemon=True, name=f"bg_ingest_{session_id}")
        t.start()
        return session_id

    def is_session_name_taken(self, name: str, exclude_id: Optional[str] = None) -> bool:
        clean = (name or "").strip()
        if not clean:
            return False
        with self.db._lock, self.db.get_conn() as conn:
            if exclude_id:
                cursor = conn.execute(
                    "SELECT 1 FROM sessions WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND id != ?",
                    (clean, exclude_id),
                )
            else:
                cursor = conn.execute(
                    "SELECT 1 FROM sessions WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))",
                    (clean,),
                )
            return cursor.fetchone() is not None

    def update_session(
        self,
        session_id: str,
        name: Optional[str] = None,
        export_path: Optional[str] = None,
        active_stages: Optional[List[str]] = None,
        auto_advance: Optional[bool] = None,
    ) -> Optional[SessionInfo]:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
            if not cursor.fetchone():
                return None

            updates = []
            params = []
            if name is not None:
                name_clean = name.strip()
                if not name_clean:
                    raise ValueError("Session name cannot be empty.")
                dup_check = conn.execute(
                    "SELECT id FROM sessions WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND id != ?",
                    (name_clean, session_id),
                )
                if dup_check.fetchone():
                    raise ValueError(f"Session name '{name_clean}' already exists. Please choose a unique name.")
                updates.append("name = ?")
                params.append(name_clean)
            if export_path is not None:
                updates.append("export_path = ?")
                params.append(export_path)
            if active_stages is not None:
                updates.append("active_stages = ?")
                params.append(json.dumps(active_stages))
            if auto_advance is not None:
                updates.append("auto_advance = ?")
                params.append(1 if auto_advance else 0)

            if updates:
                params.append(session_id)
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(f"UPDATE sessions SET {', '.join(updates)} WHERE id = ?", params)
                conn.execute("COMMIT")

        return self.get_session(session_id)

    @staticmethod
    def _build_session_info(row: Any, total_tasks: int = 0, completed_tasks: int = 0, awaiting_tasks: int = 0) -> SessionInfo:
        created_at_raw = row["created_at"]
        if isinstance(created_at_raw, (int, float)):
            created_at_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(created_at_raw))
        else:
            created_at_str = str(created_at_raw or "")

        return SessionInfo(
            id=row["id"],
            name=row["name"],
            input_path=row["input_path"],
            export_path=row["export_path"],
            mode=row["mode"] if "mode" in row.keys() else "full",
            active_stages=json.loads(row["active_stages"]) if row["active_stages"] else [],
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            awaiting_tasks=awaiting_tasks,
            auto_advance=bool(row["auto_advance"]),
            status=row["status"],
            created_at=created_at_str,
        )

    def get_session(self, session_id: str) -> Optional[SessionInfo]:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
            row = cursor.fetchone()
            if not row:
                return None

            task_cursor = conn.execute(
                """
                SELECT 
                    COUNT(*) as total, 
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed,
                    SUM(CASE WHEN status = 'awaiting_review' THEN 1 ELSE 0 END) as awaiting
                FROM tasks WHERE session_id = ?
                """,
                (session_id,),
            )
            stats = task_cursor.fetchone()
            return self._build_session_info(
                row,
                total_tasks=stats["total"] if stats else 0,
                completed_tasks=stats["completed"] if stats and stats["completed"] is not None else 0,
                awaiting_tasks=stats["awaiting"] if stats and stats["awaiting"] is not None else 0,
            )

    def list_sessions(self) -> List[SessionInfo]:
        with self.db._lock, self.db.get_conn() as conn:
            cursor = conn.execute(
                """
                SELECT 
                    s.*,
                    COUNT(t.id) as total_tasks,
                    SUM(CASE WHEN t.status = 'completed' THEN 1 ELSE 0 END) as completed_tasks,
                    SUM(CASE WHEN t.status = 'awaiting_review' THEN 1 ELSE 0 END) as awaiting_tasks
                FROM sessions s
                LEFT JOIN tasks t ON s.id = t.session_id
                GROUP BY s.id
                ORDER BY s.created_at DESC
                """
            )
            return [
                self._build_session_info(
                    r,
                    total_tasks=r["total_tasks"] or 0,
                    completed_tasks=r["completed_tasks"] or 0,
                    awaiting_tasks=r["awaiting_tasks"] or 0,
                )
                for r in cursor.fetchall()
            ]


    def delete_session(self, session_id: str) -> bool:
        import shutil
        with self.db._lock, self.db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM stage_records WHERE task_id IN (SELECT id FROM tasks WHERE session_id = ?)", (session_id,))
            conn.execute("DELETE FROM tasks WHERE session_id = ?", (session_id,))
            cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.execute("COMMIT")
            success = cursor.rowcount > 0

        sess_dir = self.cache_root / session_id
        if sess_dir.exists():
            shutil.rmtree(sess_dir, ignore_errors=True)
        return success

    def update_session_status(self, session_id: str, status: str):
        with self.db._lock, self.db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))
            conn.execute("COMMIT")

    def generate_session_sdf(self, session_id: str) -> str:
        sdf_blocks = []
        task_repo = self._get_task_repo()
        tasks = task_repo.list_tasks(session_id)
        for t in tasks:
            task_id = t.id
            mol_data = task_repo.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True) or {}
            mols = mol_data.get("molecules", [])
            # Include Stage 2 molecules
            for m_idx, m in enumerate(mols):
                mol_block = m.get("mol_block")
                if not mol_block:
                    continue
                header = f">  <TASK_ID>\n{task_id}\n\n>  <MOL_INDEX>\n{m_idx}\n\n"
                clean_block = mol_block.strip()
                if not clean_block.endswith("$$$$"):
                    clean_block += f"\n{header}$$$$\n"
                else:
                    clean_block = clean_block[:-4] + header + "$$$$\n"
                sdf_blocks.append(clean_block)

            # Include Stage 4 assembled/expanded derivative compounds
            comp_data = task_repo.load_stage_data(task_id, StageName.COMPOUND.value, prefer_confirmed=True) or {}
            compounds = comp_data.get("compounds", [])
            for c_idx, c in enumerate(compounds):
                smi = c.get("expanded_smiles") or c.get("smiles")
                if not smi:
                    continue
                try:
                    from rdkit import Chem
                    from rdkit.Chem import rdDepictor
                    mol = Chem.MolFromSmiles(smi)
                    if mol:
                        rdDepictor.Compute2DCoords(mol)
                        cid = c.get("id") or c.get("cmpd_id") or f"CMPD_{c_idx+1}"
                        mol.SetProp("_Name", str(cid))
                        mol.SetProp("TASK_ID", str(task_id))
                        mol.SetProp("COMPOUND_ID", str(cid))
                        mol.SetProp("SMILES", str(smi))
                        if c.get("inchikey"):
                            mol.SetProp("INCHIKEY", str(c["inchikey"]))
                        if c.get("formula"):
                            mol.SetProp("FORMULA", str(c["formula"]))
                        if c.get("mw"):
                            mol.SetProp("MW", str(c["mw"]))
                        if isinstance(c.get("r_groups"), dict):
                            for r_k, r_v in c["r_groups"].items():
                                mol.SetProp(f"R_GROUP_{r_k}", str(r_v))
                        if isinstance(c.get("properties"), dict):
                            for p_k, p_v in c["properties"].items():
                                mol.SetProp(f"PROP_{p_k}", str(p_v))
                        mb = Chem.MolToMolBlock(mol)
                        if not mb.endswith("$$$$"):
                            mb += "$$$$\n"
                        sdf_blocks.append(mb)
                except Exception:
                    pass
        return "\n".join(sdf_blocks)
