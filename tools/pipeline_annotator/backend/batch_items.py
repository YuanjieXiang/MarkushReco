# -*- coding: utf-8 -*-
"""Build runnable micro-batch items for the SEPARATOR / MOL stages.

Two responsibilities live here so that ``batch_executor`` stays focused on
execution:

1. **Page readiness** -- a page whose raster never materialised must fail on its
   own, not be handed to a detector that returns zero boxes (which the engine
   would then interpret as "this page has no molecules" and archive forever).
2. **Per-task failure isolation** -- one unreadable page must not tear down the
   three healthy pages batched with it.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

from tools.pipeline_annotator.backend.page_readiness import (
    PAGE_READY,
    PageImageUnavailable,
    page_source_coordinates,
    resolve_page_image,
)
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus

log = logging.getLogger(__name__)


def fail_task_in_batch(
    engine: Any,
    task_id: str,
    stage_name: str,
    detail: str,
    error_code: str = "page_image_unavailable",
) -> None:
    """Fail ONE task inside a batch without tearing down its siblings."""
    engine.storage.update_stage_status(task_id, stage_name, StageStatus.FAILED, error=detail)
    engine.storage.update_task_status(task_id, TaskStatus.FAILED)
    engine.broadcast_event("stage_status", {
        "task_id": task_id, "stage": stage_name, "status": StageStatus.FAILED.value,
        "error": detail, "error_code": error_code,
    })


def _identity(engine: Any, task: Any) -> Tuple[str, Dict[str, Any], Path, str]:
    tid = getattr(task, "id", None) or (
        task["id"] if hasattr(task, "__getitem__") else str(task)
    )
    tdict = engine.storage.get_task(tid) or {}
    task_dir = Path(tdict.get("task_dir") or getattr(task, "task_dir", "."))
    image_path = tdict.get("image_path") or getattr(task, "image_path", "")
    return tid, tdict, task_dir, image_path


def _source_pdf(engine: Any, tdict: Dict[str, Any]) -> Tuple[Any, Any]:
    """Resolve (pdf_path, page_num); the runner knows about session-level inputs."""
    pdf_path, page_num = page_source_coordinates(tdict)
    if not pdf_path:
        try:
            pdf_path = engine.runner._resolve_source_pdf(tdict)
        except Exception:  # pragma: no cover - defensive, lookup must never block a batch
            pdf_path = None
    return pdf_path, page_num


def build_separator_items(
    engine: Any, valid_tasks: List[Tuple[Any, int]]
) -> Tuple[List[Dict[str, Any]], List[Tuple[Any, int]]]:
    """Return (items, runnable_tasks) for the separator batch."""
    items: List[Dict[str, Any]] = []
    runnable: List[Tuple[Any, int]] = []
    for task, exp_ver in valid_tasks:
        tid, tdict, task_dir, image_path = _identity(engine, task)
        pdf_path, page_num = _source_pdf(engine, tdict)
        if image_path:
            info = resolve_page_image(str(image_path), pdf_path=pdf_path, page_num=page_num)
            if info.state != PAGE_READY:
                fail_task_in_batch(engine, tid, StageName.SEPARATOR.value, info.detail)
                continue
        runnable.append((task, exp_ver))
        items.append({
            "task_dir": task_dir,
            "image_path": image_path,
            "pdf_path": pdf_path,
            "page_num": page_num,
        })
    return items, runnable


def build_mol_items(
    engine: Any, valid_tasks: List[Tuple[Any, int]]
) -> Tuple[List[Dict[str, Any]], List[Tuple[Any, int]]]:
    """Return (items, runnable_tasks) for the molecule batch."""
    items: List[Dict[str, Any]] = []
    runnable: List[Tuple[Any, int]] = []
    for task, exp_ver in valid_tasks:
        tid, tdict, task_dir, image_path = _identity(engine, task)
        pdf_path, page_num = _source_pdf(engine, tdict)
        try:
            sep_data = engine.runner._ensure_separator_data_if_active(
                tid, tdict, image_path, task_dir, pdf_path, page_num
            )
        except PageImageUnavailable as exc:
            fail_task_in_batch(engine, tid, StageName.MOL.value, str(exc))
            continue
        if sep_data is None:
            sep_data = {"boxes": [{"id": 0, "bbox": [0, 0, 0, 0], "crop_path": image_path, "label": "MOL_00"}]}
        if not sep_data.get("image_path"):
            sep_data["image_path"] = image_path
        runnable.append((task, exp_ver))
        items.append({"task_dir": task_dir, "separator_data": sep_data, "image_path": image_path})
    return items, runnable
