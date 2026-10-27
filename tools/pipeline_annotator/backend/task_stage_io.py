# -*- coding: utf-8 -*-
"""Atomic stage data file persistence and deserialization."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Optional
import uuid

try:
    from tools.pipeline_annotator.backend.schemas import StageStatus
except ImportError:
    from schemas import StageStatus

log = logging.getLogger(__name__)


def save_stage_data_file(
    repo: Any,
    task_id: str,
    stage_name: str,
    data: dict,
    is_confirmed: bool = False,
) -> Path:
    """Save stage data dictionary to JSON atomically with disk sync and update database record."""
    task = repo.get_task(task_id)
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
    with repo.db._lock, repo.db.get_conn() as conn:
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


def load_stage_data_file(
    repo: Any,
    task_id: str,
    stage_name: str,
    prefer_confirmed: bool = True,
) -> Optional[dict]:
    """Load persisted stage intermediate JSON data, preferring confirmed copy when available."""
    rec = repo.get_stage_record(task_id, stage_name)
    if not rec:
        return None

    target_path_str = None
    is_conf_status = rec.get("status") == StageStatus.CONFIRMED.value
    if prefer_confirmed and is_conf_status and rec.get("confirmed_data_path"):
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
            try:
                from tools.pipeline_annotator.backend.adapters_impl.common import normalize_atom_dict
            except ImportError:
                from adapters_impl.common import normalize_atom_dict
            for mol_obj in data["molecules"]:
                if isinstance(mol_obj, dict) and isinstance(mol_obj.get("atoms"), list):
                    for a_dict in mol_obj["atoms"]:
                        if isinstance(a_dict, dict):
                            normalize_atom_dict(a_dict)
        return data
    except Exception as e:
        log.error(f"TaskRepository: Failed to load stage data from {p}: {e}")
        return None


__all__ = [
    "save_stage_data_file",
    "load_stage_data_file",
]
