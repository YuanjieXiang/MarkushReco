"""What happened to a stage result nobody saw.

Two events used to be invisible:

* a computed result **discarded** because a newer run had already been queued
  (the page silently kept stale data), and
* a stage **failure** whose only trace was a line on a terminal nobody watched.

Both are recorded here so the database and the event stream agree on why a page
is or is not moving.
"""

import logging
import threading
from typing import Optional

from tools.pipeline_annotator.backend.schemas import StageStatus, TaskStatus

log = logging.getLogger(__name__)

_superseded = 0
_lock = threading.Lock()


def record_superseded_result(task_id: str, stage_name: str, expected_version: int) -> int:
    """Note that a finished result lost the race against a newer run version."""
    global _superseded
    with _lock:
        _superseded += 1
        count = _superseded
    log.warning(
        "[Engine] result for %s/%s was superseded before it could be saved "
        "(run version %s); total superseded results: %d",
        task_id,
        stage_name,
        expected_version,
        count,
    )
    return count


def superseded_count() -> int:
    with _lock:
        return _superseded


def reset_superseded_count() -> None:
    global _superseded
    with _lock:
        _superseded = 0


def persist_stage_failure(engine, task_id: str, stage_name: str, error: str,
                          error_code: Optional[str] = None,
                          details: Optional[dict] = None) -> None:
    """Mark the stage and its task FAILED, and publish the reason."""
    engine.storage.update_stage_status(task_id, stage_name, StageStatus.FAILED, error=error)
    engine.storage.update_task_status(task_id, TaskStatus.FAILED)
    payload = {
        "task_id": task_id,
        "stage": stage_name,
        "status": StageStatus.FAILED.value,
        "error": error,
    }
    if error_code:
        payload["error_code"] = error_code
    if details:
        payload["details"] = details
    engine.broadcast_event("stage_status", payload)
