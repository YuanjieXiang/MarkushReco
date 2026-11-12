import asyncio
import concurrent.futures
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tools.pipeline_annotator.backend.adapters import CompoundAdapter, DocAdapter, MolAdapter, SeparatorAdapter
from tools.pipeline_annotator.backend.batch_executor import BatchExecutor
from tools.pipeline_annotator.backend.batch_policy import collection_limit
from tools.pipeline_annotator.backend.dag import DAGResolver
from tools.pipeline_annotator.backend.event_broker import EventBroker
from tools.pipeline_annotator.backend.gpu_memory import clean_gpu_memory, smart_clean_gpu_memory
from tools.pipeline_annotator.backend.orchestrator import TaskOrchestrator
from tools.pipeline_annotator.backend.page_readiness import PageImageUnavailable
from tools.pipeline_annotator.backend.scheduler import (
    GPUPriorityScheduler, PipelinePriorityQueue, PRIORITY_FOCUS, PRIORITY_NORMAL, PRIORITY_PREEMPT
)
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.stage_outcomes import persist_stage_failure, record_superseded_result
from tools.pipeline_annotator.backend.stage_runner import StageRunner
from tools.pipeline_annotator.backend.storage import StorageManager
from markushreco.core.assets import AssetError

log = logging.getLogger(__name__)


class PipelineEngine:
    """Industrial asynchronous diamond DAG scheduling engine: task orchestration, parallel slots (mol||doc), controlled prefetch, and VRAM watchdog"""

    def __init__(
        self, storage: StorageManager, max_workers: int = 2,
        separator_adapter: Optional[Any] = None, mol_adapter: Optional[Any] = None,
        doc_adapter: Optional[Any] = None, compound_adapter: Optional[Any] = None,
    ):
        self.storage = storage
        self._max_workers = max(1, max_workers)
        self.executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self._max_workers, thread_name_prefix="pipeline_worker"
        )
        self.separator_adapter = separator_adapter or SeparatorAdapter()
        self.mol_adapter = mol_adapter or MolAdapter()
        self.doc_adapter = doc_adapter or DocAdapter()
        self.compound_adapter = compound_adapter or CompoundAdapter()
        self.runner = StageRunner(
            separator_adapter=self.separator_adapter, mol_adapter=self.mol_adapter,
            doc_adapter=self.doc_adapter, compound_adapter=self.compound_adapter, storage=self.storage,
        )
        self._running_tasks: Set[str] = set()
        self._pending_rerun_tasks: Set[str] = set()
        self._running_lock = threading.Lock()
        self._paused_sessions: Set[str] = set()
        self._paused_tasks: Set[str] = set()
        self._focus_tasks: Dict[str, str] = {}
        self._state_lock = threading.Lock()
        self.cpu_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="cpu_bg")
        saved = self.storage.load_system_settings() if hasattr(self.storage, "load_system_settings") else {}
        self.idle_background_inference: bool = bool(saved.get("idle_background_inference", True))
        self.dynamic_batching: bool = bool(saved.get("dynamic_batching", True))
        self.max_image_dim: int = int(saved.get("max_image_dim", 2560))
        self.auto_archive_empty: bool = bool(saved.get("auto_archive_empty", True))
        self.auto_save_props: bool = bool(saved.get("auto_save_props", True))
        self.max_prefetch_pages: int = max(0, int(saved.get("max_prefetch_pages", 3)))
        self.pre_infer_limit: int = max(
            1, int(saved.get("detection_batch_pages", saved.get("pre_infer_limit", 10)))
        )
        self.cpu_cores: int = max(1, int(saved.get("cpu_cores", 4)))
        self.event_broker = EventBroker()
        self.gpu_scheduler = GPUPriorityScheduler()
        self.priority_queue = PipelinePriorityQueue()
        self._worker_running = False
        self._worker_threads: List[threading.Thread] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.ensure_running()

    def submit_cpu_bg(self, fn: Any, *args, **kwargs):
        try:
            self.cpu_executor.submit(fn, *args, **kwargs)
        except Exception:
            threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True).start()

    def ensure_running(self):
        with self._state_lock:
            self.priority_queue._stopped = False
            self._worker_running = True
            alive = [t for t in self._worker_threads if t.is_alive()]
            self._worker_threads = alive
            while len(self._worker_threads) < self._max_workers:
                idx = len(self._worker_threads)
                t = threading.Thread(target=self._queue_worker_loop, daemon=True, name=f"prio_worker_{idx}")
                t.start()
                self._worker_threads.append(t)

    def can_schedule_session(self, session_id: str) -> bool:
        session = self.storage.get_session(session_id)
        if not session or session.status == "paused" or session_id in self._paused_sessions:
            return False
        if not getattr(session, "auto_advance", True):
            return False
        return True if self.gpu_scheduler.is_active_session(session_id) else bool(self.idle_background_inference)

    @property
    def detection_batch_pages(self) -> int:
        """Pages one detection micro-batch may hold (see ``batch_policy``)."""
        return self.pre_infer_limit

    def _get_stage_batch_limit(self, stage_name: str) -> int:
        """Pages per micro-batch: throughput decides, VRAM only bounds forwards."""
        return collection_limit(self, stage_name, dynamic=self.dynamic_batching)

    def _queue_worker_loop(self):
        while self._worker_running:
            try:
                stage_name, batch_items = self.priority_queue.pop_ready_item_or_batch(
                    self._get_stage_batch_limit, timeout=0.5, should_stop=lambda: not self._worker_running
                )
                if not self._worker_running or not batch_items or not stage_name:
                    continue
                if stage_name in (StageName.SEPARATOR.value, StageName.MOL.value):
                    try:
                        self._run_batch_from_queue(batch_items, stage_name)
                    finally:
                        for it in batch_items:
                            self.priority_queue.mark_completed(it.task_id, it.stage_name)
                    DAGResolver.feed_next_downstream_tasks(self, batch_items[0].session_id)
                else:
                    for item in batch_items:
                        try:
                            self._run_stage_sync(item.task_id, item.stage_name, item.expected_version)
                        finally:
                            self.priority_queue.mark_completed(item.task_id, item.stage_name)
            except Exception as e:
                log.exception(f"Engine: Error in priority queue worker: {e}")

    def _run_batch_from_queue(self, batch_items: List[Any], stage_name: str):
        valid_tasks = []
        for item in batch_items:
            if self.is_paused(item.task_id):
                continue
            task = self.storage.get_task(item.task_id)
            if not task:
                continue
            with self._running_lock:
                self._running_tasks.add(f"{item.task_id}:{item.stage_name}")
            valid_tasks.append((task, item.expected_version))
        if valid_tasks:
            if stage_name == StageName.SEPARATOR.value:
                self._run_separator_batch_sync(valid_tasks)
            else:
                self._run_mol_batch_sync(valid_tasks)

    def _run_separator_batch_from_queue(self, batch_items: List[Any]):
        self._run_batch_from_queue(batch_items, StageName.SEPARATOR.value)

    def _run_mol_batch_from_queue(self, batch_items: List[Any]):
        self._run_batch_from_queue(batch_items, StageName.MOL.value)

    @property
    def active_session_id(self) -> Optional[str]:
        return self.gpu_scheduler.active_session_id

    @active_session_id.setter
    def active_session_id(self, session_id: Optional[str]):
        self.gpu_scheduler.set_active_session(session_id)
        self.priority_queue.set_active_session(session_id)

    def set_active_session(self, session_id: Optional[str]):
        self.gpu_scheduler.set_active_session(session_id)
        self.priority_queue.set_active_session(session_id)
        if session_id:
            session = self.storage.get_session(session_id)
            if session and session.auto_advance and session.status == "active":
                self.start_session(session_id)

    def set_loop(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop
        self.event_broker.set_loop(loop)
        self.ensure_running()

    def subscribe(self, last_event_id: Optional[int] = None) -> asyncio.Queue:
        return self.event_broker.subscribe(last_event_id=last_event_id, sync_state=self.get_latest_snapshot())

    def unsubscribe(self, q: asyncio.Queue):
        self.event_broker.unsubscribe(q)

    def shutdown(self):
        try:
            self._worker_running = False
            self.priority_queue.stop()
            clean_gpu_memory()
        except Exception as e:
            log.warning(f"Engine: Error during shutdown: {e}")

    def get_latest_snapshot(self) -> dict:
        try:
            sessions = self.storage.list_sessions()
            all_tasks = self.storage.list_tasks(None)
            dump = lambda obj: obj.model_dump() if hasattr(obj, "model_dump") else (obj.dict() if hasattr(obj, "dict") else obj)
            return {
                "sessions": [dump(s) for s in sessions],
                "tasks": [dump(t) for t in all_tasks],
                "active_sessions": [s.id for s in sessions if s.status == "active"],
                "active_session_id": self.active_session_id,
                "paused_sessions": list(self._paused_sessions),
                "paused_tasks": list(self._paused_tasks),
                "tasks_count": len(all_tasks),
            }
        except Exception:
            return {}

    def broadcast_event(self, event_type: str, data: dict) -> dict:
        return self.event_broker.broadcast_event(event_type, data)

    def pause_session(self, session_id: str):
        with self._state_lock:
            self._paused_sessions.add(session_id)
        self.priority_queue.remove_session(session_id)
        self.storage.update_session_status(session_id, "paused")
        self.broadcast_event("session_paused", {"session_id": session_id})

    def resume_session(self, session_id: str):
        with self._state_lock:
            self._paused_sessions.discard(session_id)
        self.storage.update_session_status(session_id, "active")
        self.broadcast_event("session_resumed", {"session_id": session_id})
        self.start_session(session_id)

    def pause_task(self, task_id: str):
        with self._state_lock:
            self._paused_tasks.add(task_id)
        self.storage.update_task_status(task_id, TaskStatus.PAUSED)
        self.broadcast_event("task_paused", {"task_id": task_id})

    def resume_task(self, task_id: str):
        with self._state_lock:
            self._paused_tasks.discard(task_id)
        task = self.storage.get_task(task_id)
        if task:
            stage = task.get("current_stage") or StageName.SEPARATOR.value
            self.storage.update_task_status(task_id, TaskStatus.PENDING)
            self.broadcast_event("task_resumed", {"task_id": task_id})
            self.schedule_stage(task_id, stage, force=True)

    def is_paused(self, task_id: str) -> bool:
        with self._state_lock:
            if task_id in self._paused_tasks:
                return True
            task = self.storage.get_task(task_id)
            return bool(task and task.get("session_id") in self._paused_sessions)

    def start_session(self, session_id: str, mode: str = "batch"):
        tasks = self.storage.list_tasks(session_id)
        session = self.storage.get_session(session_id)
        if not session or session.status == "paused" or session_id in self._paused_sessions:
            return
        if not self.gpu_scheduler.is_active_session(session_id) and not self.idle_background_inference:
            return
        active_stages = session.active_stages
        if not active_stages:
            return
        first_stage = active_stages[0]
        pw = getattr(self, "max_prefetch_pages", 3)
        if mode == "all" or (pw is not None and pw <= 0):
            limit = len(tasks)
        elif mode == "single":
            limit = 1
        else:
            first_doc = getattr(tasks[0], "source_doc", None) if tasks else None
            doc_cnt = sum(1 for t in tasks if getattr(t, "source_doc", None) == first_doc) if first_doc else 0
            limit = max(min(doc_cnt, 30), 10, pw or 3) if getattr(session, "mode", "full") == "full" and doc_cnt > 0 else max(10, pw or 3)
        in_flight = 0
        for t in tasks:
            if limit > 0 and in_flight >= limit:
                break
            if t.status == TaskStatus.PAUSED or t.is_archived:
                continue
            if t.stage_statuses.get(first_stage) in (StageStatus.PENDING, StageStatus.INVALIDATED):
                if not self.priority_queue.is_active(t.id, first_stage):
                    self.schedule_stage(t.id, first_stage, force=True)
                    in_flight += 1
                    if mode == "single":
                        break
        if getattr(session, "auto_advance", True) and mode != "single":
            TaskOrchestrator.refill_speculative_window(self, session_id)

    def schedule_separator_batch(self, task_list: List[Any]):
        for t in task_list:
            tid = getattr(t, "id", None) or (t["id"] if isinstance(t, dict) else str(t))
            self.schedule_stage(tid, StageName.SEPARATOR.value, force=True)

    def _run_separator_batch_sync(self, valid_tasks: List[Tuple[Any, int]]):
        BatchExecutor.run_separator_batch_sync(self, valid_tasks)

    def _run_mol_batch_sync(self, valid_tasks: List[Tuple[Any, int]]):
        BatchExecutor.run_mol_batch_sync(self, valid_tasks)

    def schedule_stage(
        self, task_id: str, stage_name: str, priority: int = PRIORITY_NORMAL,
        force: bool = False, bump_version: bool = False,
    ):
        if self.is_paused(task_id):
            return
        task = self.storage.get_task(task_id)
        if not task or task.get("is_archived"):
            return
        session_id = task.get("session_id", "")
        session = self.storage.get_session(session_id)
        active_stages = session.active_stages if session else []
        resolved_stage = TaskOrchestrator.resolve_executable_stage(self, task_id, stage_name, active_stages)
        if not resolved_stage:
            return
        stage_name = resolved_stage
        if priority > PRIORITY_PREEMPT and not force and not self.can_schedule_session(session_id):
            return
        task_key = f"{task_id}:{stage_name}"
        with self._running_lock:
            if task_key in self._running_tasks:
                if bump_version:
                    self._pending_rerun_tasks.add(task_key)
                return
            self._pending_rerun_tasks.discard(task_key)
            curr_ver = self.storage.get_stage_run_version(task_id, stage_name)
            if self.priority_queue.is_active(task_id, stage_name):
                if priority < PRIORITY_NORMAL:
                    self.priority_queue.enqueue(
                        task_id=task_id, stage_name=stage_name, session_id=session_id,
                        expected_version=max(1, curr_ver), priority=priority,
                    )
                return
            expected_version = self.storage.bump_stage_run_version(task_id, stage_name) if (bump_version or curr_ver <= 0) else curr_ver
            self.storage.update_stage_status(task_id, stage_name, StageStatus.PENDING)
            self.storage.update_task_status(task_id, TaskStatus.PROCESSING, current_stage=stage_name)
            self.priority_queue.enqueue(
                task_id=task_id, stage_name=stage_name, session_id=session_id,
                expected_version=expected_version, priority=priority,
            )
        q_status = self.priority_queue.get_queue_status(task_id, stage_name)
        self.broadcast_event("stage_status", {
            "task_id": task_id, "session_id": session_id, "stage": stage_name,
            "status": StageStatus.PENDING.value, "version": expected_version,
            "queue_position": q_status.get("queue_position", 0),
            "total_queued": q_status.get("total_queued", 0), "priority": priority,
        })

    def _run_stage_sync(self, task_id: str, stage_name: str, expected_version: int):
        task_key = f"{task_id}:{stage_name}"
        need_rerun = False
        with self._running_lock:
            self._running_tasks.add(task_key)
        try:
            if self.is_paused(task_id):
                return
            task = self.storage.get_task(task_id)
            if not task:
                return
            session_id = task.get("session_id")
            start_time = time.time()
            rec_before = self.storage.get_stage_record(task_id, stage_name)
            if rec_before and rec_before.get("status") == StageStatus.CONFIRMED.value:
                if self.storage.get_stage_run_version(task_id, stage_name) == expected_version:
                    return
            self.storage.update_stage_status(task_id, stage_name, StageStatus.RUNNING)
            self.storage.update_task_status(task_id, TaskStatus.PROCESSING, current_stage=stage_name)
            self.broadcast_event("stage_status", {
                "task_id": task_id, "session_id": session_id, "stage": stage_name,
                "status": StageStatus.RUNNING.value, "version": expected_version,
            })

            def on_progress(pct: int, msg: str):
                if self.storage.get_stage_run_version(task_id, stage_name) == expected_version:
                    self.broadcast_event("stage_progress", {
                        "task_id": task_id, "session_id": session_id, "stage": stage_name,
                        "progress": pct, "message": msg, "elapsed": round(time.time() - start_time, 1),
                        "version": expected_version,
                    })

            import contextlib
            ctx = (
                contextlib.nullcontext()
                if stage_name == StageName.COMPOUND.value
                else self.gpu_scheduler.acquire(session_id, stage_name=stage_name)
            )
            with ctx:
                on_progress(5, f"Computing resources allocated, executing stage [{stage_name}]...")
                output = self.runner.run_stage(stage_name, task, task_id, progress_callback=on_progress)
                on_progress(100, f"Stage [{stage_name}] processing and data verification completed")

            if not self.storage.get_task(task_id):
                return
            if self.storage.get_stage_run_version(task_id, stage_name) != expected_version:
                record_superseded_result(task_id, stage_name, expected_version)
                return
            rec_after = self.storage.get_stage_record(task_id, stage_name)
            if rec_after and rec_after.get("status") == StageStatus.CONFIRMED.value:
                return
            self.storage.save_stage_data(task_id, stage_name, output, is_confirmed=False)

            if stage_name == StageName.MOL.value:
                mols = output.get("molecules", [])
                if mols and all(not m.get("atoms") for m in mols):
                    persist_stage_failure(
                        self, task_id, stage_name,
                        "OCSR scaffold extraction failed: no chemical atoms recognized "
                        "across all slices (brackets alone are not valid molecules)",
                    )
                    return

            if stage_name == StageName.SEPARATOR.value and not output.get("boxes"):
                self.storage.set_task_archived(task_id, True)
                self.broadcast_event("task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": True})

            self.storage.update_stage_status(task_id, stage_name, StageStatus.AWAITING_REVIEW)
            self.storage.update_task_status(task_id, TaskStatus.AWAITING_REVIEW, current_stage=stage_name)
            self.broadcast_event("stage_status", {
                "task_id": task_id, "stage": stage_name,
                "status": StageStatus.AWAITING_REVIEW.value, "version": expected_version,
            })
            if stage_name != StageName.SEPARATOR.value or bool(output.get("boxes")):
                DAGResolver.schedule_downstream_in_background_mode(self, task_id, stage_name)
            DAGResolver.feed_next_downstream_tasks(self, session_id)
        except PageImageUnavailable as e:
            log.error(f"Engine: page image unavailable for {task_id} stage {stage_name}: {e}")
            persist_stage_failure(self, task_id, stage_name, str(e), error_code="page_image_unavailable")
        except AssetError as e:
            log.error(f"Engine: Asset missing for {task_id} stage {stage_name}: {e}")
            err_code = getattr(e, "payload", {}).get("code", "ASSET_MISSING")
            persist_stage_failure(self, task_id, stage_name, str(e), error_code=err_code, details=getattr(e, "payload", {}))
        except Exception as e:
            log.exception(f"Engine: Error executing {task_id} stage {stage_name}: {e}")
            persist_stage_failure(self, task_id, stage_name, str(e))
        finally:
            with self._running_lock:
                self._running_tasks.discard(task_key)
                if task_key in self._pending_rerun_tasks:
                    self._pending_rerun_tasks.discard(task_key)
                    need_rerun = True
            self.priority_queue.mark_completed(task_id, stage_name)
            smart_clean_gpu_memory(is_idle=self.priority_queue.is_idle())
            if need_rerun:
                self.schedule_stage(task_id, stage_name, priority=PRIORITY_PREEMPT, force=True, bump_version=False)

    def prioritize_task(self, task_id: str, stage_name: Optional[str] = None) -> Dict[str, Any]:
        """User priority preemption: promote task to head of queue (PRIORITY_PREEMPT) without invalidating in-flight inference"""
        task = self.storage.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        session_id = task.get("session_id", "")
        if session_id:
            self._focus_tasks[session_id] = task_id
        session = self.storage.get_session(session_id)
        active = session.active_stages if session else []
        if not stage_name:
            for s in active:
                if task.get("stage_statuses", {}).get(s) in (
                    StageStatus.PENDING.value, StageStatus.INVALIDATED.value, StageStatus.RUNNING.value
                ):
                    stage_name = s
                    break
            if not stage_name:
                stage_name = task.get("current_stage") or StageName.MOL.value
        resolved_stage = TaskOrchestrator.resolve_executable_stage(self, task_id, stage_name, active)
        if resolved_stage:
            stage_name = resolved_stage
        if not self.priority_queue.prioritize(task_id, stage_name):
            self.schedule_stage(task_id, stage_name, priority=PRIORITY_PREEMPT, force=True, bump_version=False)
        q_status = self.priority_queue.get_queue_status(task_id, stage_name)
        self.broadcast_event("queue_updated", {
            "task_id": task_id, "session_id": session_id, "stage": stage_name,
            "status": q_status.get("status", "queued"), "queue_position": q_status.get("queue_position", 1),
            "total_queued": q_status.get("total_queued", 1), "priority": PRIORITY_PREEMPT,
        })
        return q_status

    def get_queue_status(self, task_id: str, stage_name: Optional[str] = None) -> Dict[str, Any]:
        return self.priority_queue.get_queue_status(task_id, stage_name)

    def re_recognize_separator(self, task_id: str, boxes: List[dict]) -> Dict[str, Any]:
        return BatchExecutor.re_recognize_separator(self, task_id, boxes)

    def invalidate_downstream(self, task_id: str, upstream_stage: str, active_stages: List[str]):
        return BatchExecutor.invalidate_downstream(self, task_id, upstream_stage, active_stages)

    def confirm_stage(self, task_id: str, stage_name: str, modified_data: Optional[dict] = None):
        return BatchExecutor.confirm_stage(self, task_id, stage_name, modified_data)

    def retry_stage(self, task_id: str, stage_name: str):
        return BatchExecutor.retry_stage(self, task_id, stage_name)

    def skip_stage(self, task_id: str, stage_name: str):
        return BatchExecutor.skip_stage(self, task_id, stage_name)
