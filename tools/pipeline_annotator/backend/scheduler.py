import contextlib
import heapq
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

log = logging.getLogger(__name__)

PRIORITY_PREEMPT = 0  # 立即插队 / 重新推理（最优先抢占）
PRIORITY_FOCUS = 1    # 用户当前正在查看/确认推进的任务
PRIORITY_NORMAL = 2   # 普通后台批处理排队


def get_stage_slot(stage_name: Optional[str]) -> str:
    """将阶段映射至独立的硬件执行槽位。
    包含 PyTorch / YOLO GPU 调用的阶段 (separator, mol, doc, doc_layout) 统一映射至 gpu 槽位，
    避免多工作线程在单 GPU 下并发争抢显存与内核上下文。纯 CPU/ONNX 阶段可独立并行调度。
    """
    if stage_name in ("separator", "mol", "doc", "doc_layout"):
        return "gpu"
    return "cpu"


def get_stage_rank(stage_name: str) -> int:
    """同优先级下的阶段拓扑序：下行消费阶段 (mol/doc) 优先于上行注入阶段 (separator)，防止上行垄断硬件与下游饥饿。"""
    if stage_name == "compound":
        return 0
    if stage_name == "doc_ocr":
        return 1
    if stage_name in ("mol", "doc", "doc_layout"):
        return 2
    if stage_name == "separator":
        return 3
    return 4


class GPUPriorityScheduler:
    """支持 mol || doc 双槽位并行的抢占式调度器：前台活动会话优先，后台会话主动礼让。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._active_waiting = 0
        self._active_slots: Set[str] = set()
        self._bg_slots: Set[str] = set()
        self.active_session_id: Optional[str] = None

    def set_active_session(self, session_id: Optional[str]):
        with self._cond:
            self.active_session_id = session_id
            self._cond.notify_all()
        log.info(f"GPUPriorityScheduler: Active session switched to: {session_id}")

    def is_active_session(self, session_id: Optional[str]) -> bool:
        with self._cond:
            return bool(self.active_session_id and session_id == self.active_session_id)

    @contextlib.contextmanager
    def acquire(self, session_id: Optional[str], stage_name: Optional[str] = None):
        """按会话身份与阶段槽位 (mol / doc) 获取推理令牌，允许同会话内 mol 与 doc 并行执行。"""
        slot = get_stage_slot(stage_name)
        is_active = self.is_active_session(session_id)
        with self._cond:
            if is_active:
                self._active_waiting += 1
                try:
                    while self._bg_slots or (slot in self._active_slots):
                        self._cond.wait(timeout=0.05)
                    self._active_slots.add(slot)
                finally:
                    self._active_waiting -= 1
            else:
                while self._active_waiting > 0 or self._active_slots or (slot in self._bg_slots):
                    self._cond.wait(timeout=0.05)
                self._bg_slots.add(slot)
        try:
            yield
        finally:
            with self._cond:
                (self._active_slots if is_active else self._bg_slots).discard(slot)
                self._cond.notify_all()


@dataclass(order=True)
class PriorityQueueItem:
    priority: int
    stage_rank: int
    seq: int
    task_id: str = field(compare=False)
    stage_name: str = field(compare=False)
    session_id: str = field(compare=False)
    expected_version: int = field(compare=False)
    enqueued_at: float = field(compare=False, default_factory=time.time)
    metadata: Dict[str, Any] = field(compare=False, default_factory=dict)


class PipelinePriorityQueue:
    """具备插队特权、分层阶段序与双槽位感知 (pop_ready_item_or_batch) 的流水线优先级任务队列。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._queue: List[PriorityQueueItem] = []
        self._seq_counter = 0
        self._active_keys: Dict[str, PriorityQueueItem] = {}
        self._currently_running: Dict[str, PriorityQueueItem] = {}
        self._last_priority: Dict[str, Tuple[int, str]] = {}
        self._active_session_id: Optional[str] = None
        self._stopped = False

    def set_active_session(self, session_id: Optional[str]):
        """设置当前活动会话：活动会话始终处于高优先级 (0)，其余后台会话处于低优先级 (1)。"""
        with self._cond:
            self._active_session_id = session_id
            self._cond.notify_all()

    def _session_tier(self, session_id: str) -> int:
        if not self._active_session_id or session_id == self._active_session_id:
            return 0
        return 1

    def _sort_key(self, item: PriorityQueueItem) -> Tuple[int, int, int, int]:
        return (self._session_tier(item.session_id), item.priority, item.stage_rank, item.seq)

    def enqueue(
        self, task_id: str, stage_name: str, session_id: str, expected_version: int,
        priority: int = PRIORITY_NORMAL, metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        task_key = f"{task_id}:{stage_name}"
        with self._cond:
            if self._stopped or task_key in self._currently_running:
                return False
            self._last_priority[task_key] = (priority, stage_name)
            self._last_priority[task_id] = (priority, stage_name)
            if task_key in self._active_keys:
                existing = self._active_keys[task_key]
                existing.expected_version = expected_version
                if priority < existing.priority:
                    existing.priority = priority
                    heapq.heapify(self._queue)
                    self._cond.notify_all()
                    return True
                return False
            self._seq_counter += 1
            item = PriorityQueueItem(
                priority=priority, stage_rank=get_stage_rank(stage_name), seq=self._seq_counter,
                task_id=task_id, stage_name=stage_name, session_id=session_id,
                expected_version=expected_version, enqueued_at=time.time(), metadata=metadata or {},
            )
            self._active_keys[task_key] = item
            heapq.heappush(self._queue, item)
            self._cond.notify_all()
            return True

    def is_active(self, task_id: str, stage_name: str) -> bool:
        task_key = f"{task_id}:{stage_name}"
        with self._cond:
            return task_key in self._active_keys or task_key in self._currently_running

    def is_idle(self) -> bool:
        with self._lock:
            return not self._queue and not self._currently_running

    def prioritize(self, task_id: str, stage_name: Optional[str] = None) -> bool:
        """提升排队中的任务至队首（若任务已在运行则返回 True，绝不改动版本号）"""
        with self._cond:
            for item in self._currently_running.values():
                if item.task_id == task_id and (stage_name is None or item.stage_name == stage_name):
                    item.priority = PRIORITY_PREEMPT
                    self._last_priority[f"{item.task_id}:{item.stage_name}"] = (PRIORITY_PREEMPT, item.stage_name)
                    self._last_priority[item.task_id] = (PRIORITY_PREEMPT, item.stage_name)
                    return True
            found = False
            for item in self._active_keys.values():
                if item.task_id == task_id and (stage_name is None or item.stage_name == stage_name):
                    item.priority = PRIORITY_PREEMPT
                    self._last_priority[f"{item.task_id}:{item.stage_name}"] = (PRIORITY_PREEMPT, item.stage_name)
                    self._last_priority[item.task_id] = (PRIORITY_PREEMPT, item.stage_name)
                    found = True
            if found:
                heapq.heapify(self._queue)
                self._cond.notify_all()
                return True
            return False

    def peek(self) -> Optional[PriorityQueueItem]:
        with self._cond:
            return None if (not self._queue or self._stopped) else min(self._queue, key=self._sort_key)

    def pop_ready_item_or_batch(
        self, batch_size_fn: Callable[[str], int], timeout: float = 0.5, should_stop: Optional[Callable[[], bool]] = None
    ) -> Tuple[Optional[str], List[PriorityQueueItem]]:
        """仅当目标硬件槽位 (mol 或 doc) 空闲时才从队列弹出最高优先级任务或微批次。"""
        with self._cond:
            start_t = time.time()
            target_item: Optional[PriorityQueueItem] = None
            while not self._stopped and not (should_stop and should_stop()):
                busy_slots = {get_stage_slot(it.stage_name) for it in self._currently_running.values()}
                target_item = next(
                    (it for it in sorted(self._queue, key=self._sort_key) if get_stage_slot(it.stage_name) not in busy_slots), None
                )
                if target_item is not None:
                    break
                rem = timeout - (time.time() - start_t)
                if rem <= 0:
                    return None, []
                self._cond.wait(timeout=min(0.15, rem))
            if self._stopped or (should_stop and should_stop()) or target_item is None:
                return None, []
            stage_name = target_item.stage_name
            max_batch = batch_size_fn(stage_name) if stage_name in ("separator", "mol") else 1
            selected, remaining = [], []
            for it in sorted(self._queue, key=self._sort_key):
                if it.stage_name == stage_name and it.session_id == target_item.session_id and len(selected) < max_batch:
                    selected.append(it)
                else:
                    remaining.append(it)
            for item in selected:
                t_key = f"{item.task_id}:{item.stage_name}"
                self._active_keys.pop(t_key, None)
                self._currently_running[t_key] = item
            self._queue = remaining
            heapq.heapify(self._queue)
            return stage_name, selected

    def pop(self, timeout: float = 0.5) -> Optional[PriorityQueueItem]:
        with self._cond:
            start_t = time.time()
            while not self._queue and not self._stopped:
                rem = timeout - (time.time() - start_t)
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(0.2, rem))
            if self._stopped or not self._queue:
                return None
            item = min(self._queue, key=self._sort_key)
            self._queue.remove(item)
            heapq.heapify(self._queue)
            task_key = f"{item.task_id}:{item.stage_name}"
            self._active_keys.pop(task_key, None)
            self._currently_running[task_key] = item
            return item

    def pop_batch(self, stage_name: str, max_batch: int = 4, timeout: float = 0.5) -> List[PriorityQueueItem]:
        with self._cond:
            start_t = time.time()
            while not self._stopped and not any(it.stage_name == stage_name for it in self._queue):
                rem = timeout - (time.time() - start_t)
                if rem <= 0:
                    return []
                self._cond.wait(timeout=min(0.2, rem))
            if self._stopped or not self._queue:
                return []
            ordered = sorted(self._queue, key=self._sort_key)
            first = next((it for it in ordered if it.stage_name == stage_name), None)
            target_sid = first.session_id if first is not None else None
            selected, remaining = [], []
            for it in ordered:
                if target_sid is not None and it.stage_name == stage_name and it.session_id == target_sid and len(selected) < max_batch:
                    selected.append(it)
                else:
                    remaining.append(it)
            for item in selected:
                task_key = f"{item.task_id}:{item.stage_name}"
                self._active_keys.pop(task_key, None)
                self._currently_running[task_key] = item
            self._queue = remaining
            heapq.heapify(self._queue)
            return selected

    def mark_completed(self, task_id: str, stage_name: str):
        task_key = f"{task_id}:{stage_name}"
        with self._cond:
            self._currently_running.pop(task_key, None)
            self._active_keys.pop(task_key, None)
            self._cond.notify_all()

    def remove_session(self, session_id: str):
        with self._cond:
            self._queue = [it for it in self._queue if it.session_id != session_id]
            heapq.heapify(self._queue)
            for k in [k for k, v in self._active_keys.items() if v.session_id == session_id]:
                self._active_keys.pop(k, None)
            self._cond.notify_all()

    def prune_to_window(self, session_id: str, allowed_task_ids: Set[str], keep_stage: str = "separator") -> List[Tuple[str, str]]:
        """裁剪队列中超出预取窗口的排队任务（保留 keep_stage 与 PREEMPT 插队任务）。"""
        removed: List[Tuple[str, str]] = []
        with self._cond:
            kept: List[PriorityQueueItem] = []
            for it in self._queue:
                if it.session_id == session_id and it.stage_name != keep_stage and it.priority > PRIORITY_PREEMPT and it.task_id not in allowed_task_ids:
                    self._active_keys.pop(f"{it.task_id}:{it.stage_name}", None)
                    removed.append((it.task_id, it.stage_name))
                else:
                    kept.append(it)
            if removed:
                self._queue = kept
                heapq.heapify(self._queue)
                self._cond.notify_all()
        return removed

    def get_queue_status(self, task_id: str, stage_name: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            for item in self._currently_running.values():
                if item.task_id == task_id and (stage_name is None or item.stage_name == stage_name):
                    return {"status": "running", "is_running": True, "is_queued": False, "queue_position": 0, "ahead": 0, "total_queued": len(self._queue), "priority": item.priority, "stage": item.stage_name}
            for idx, item in enumerate(sorted(self._queue, key=self._sort_key)):
                if item.task_id == task_id and (stage_name is None or item.stage_name == stage_name):
                    pos = idx + 1
                    return {"status": "queued", "is_running": False, "is_queued": True, "queue_position": pos, "ahead": max(0, pos - 1), "total_queued": len(self._queue), "priority": item.priority, "stage": item.stage_name}
            last = self._last_priority.get(f"{task_id}:{stage_name}") if stage_name else self._last_priority.get(task_id)
            return {"status": "idle", "is_running": False, "is_queued": False, "queue_position": 0, "ahead": 0, "total_queued": len(self._queue), "priority": last[0] if last else None, "stage": stage_name or (last[1] if last else "")}

    def size(self) -> int:
        with self._lock:
            return len(self._queue)

    def stop(self):
        with self._cond:
            self._stopped = True
            self._cond.notify_all()
