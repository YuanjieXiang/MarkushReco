import asyncio
import collections
import logging
import threading
import time
from typing import Optional, Set

log = logging.getLogger(__name__)


class EventBroker:
    """具备增量事件回放、断线重连与全局状态快照补发能力的 SSE 事件调度中心"""

    def __init__(self, max_history: int = 1000):
        self._max_history = max_history
        self._history: collections.deque = collections.deque(maxlen=max_history)
        self._next_id: int = 1
        self._subscribers: Set[asyncio.Queue] = set()
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop):
        with self._lock:
            self._loop = loop

    def subscribe(
        self,
        last_event_id: Optional[int] = None,
        sync_state: Optional[dict] = None,
    ) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            # 1. 尝试增量回放丢失的事件
            replayed = False
            if isinstance(last_event_id, int) and last_event_id > 0:
                missed_events = [e for e in self._history if e["id"] > last_event_id]
                if missed_events and missed_events[0]["id"] == last_event_id + 1:
                    for ev in missed_events:
                        q.put_nowait(ev)
                    replayed = True

            # 2. 如果无法进行连续增量回放，补发全局状态快照
            if not replayed and sync_state is not None:
                q.put_nowait({
                    "id": self._next_id,
                    "event": "sync",
                    "data": sync_state,
                    "timestamp": time.time(),
                })

            self._subscribers.add(q)
            return q

    def unsubscribe(self, q: asyncio.Queue):
        with self._lock:
            self._subscribers.discard(q)

    def broadcast_event(self, event_type: str, data: dict):
        with self._lock:
            ev_id = self._next_id
            self._next_id += 1
            payload = {
                "id": ev_id,
                "event": event_type,
                "data": data,
                "timestamp": time.time(),
            }
            self._history.append(payload)

            dead_queues = []
            for q in self._subscribers:
                try:
                    if self._loop and self._loop.is_running():
                        self._loop.call_soon_threadsafe(q.put_nowait, payload)
                    else:
                        q.put_nowait(payload)
                except Exception:
                    dead_queues.append(q)

            for dq in dead_queues:
                self._subscribers.discard(dq)
            return payload

    publish = broadcast_event

