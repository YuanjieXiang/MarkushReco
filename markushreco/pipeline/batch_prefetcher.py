# -*- coding: utf-8 -*-
"""Asynchronous double-buffering prefetch loader for high-throughput batch inference.

Decouples image decoding and disk I/O from GPU inference via a bounded queue.
While GPU executes batch k, background thread prefetches and decodes batch k+1,
bounding peak memory consumption to O(batch_size * max_prefetch_batches).
"""

import math
import queue
import threading
from pathlib import Path
from typing import Any, Iterator, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np


class StreamingBatchLoader:
    """Asynchronous double-buffering prefetch loader for high-throughput batch inference."""

    def __init__(
        self,
        image_sources: Sequence[Union[str, Path, np.ndarray]],
        image_names: Optional[Sequence[str]] = None,
        batch_size: int = 4,
        max_prefetch_batches: int = 2,
    ) -> None:
        self.sources = list(image_sources)
        self.names = list(image_names) if image_names else [
            Path(p).name if isinstance(p, (str, Path)) else f"img_{i}"
            for i, p in enumerate(self.sources)
        ]
        self.batch_size = max(1, int(batch_size))
        self.max_prefetch = max(1, int(max_prefetch_batches))
        self._queue: queue.Queue = queue.Queue(maxsize=self.max_prefetch)
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

    def __len__(self) -> int:
        return math.ceil(len(self.sources) / self.batch_size) if self.sources else 0

    def _worker(self) -> None:
        total = len(self.sources)
        for start_idx in range(0, total, self.batch_size):
            if self._stop_event.is_set():
                break
            end_idx = min(start_idx + self.batch_size, total)
            batch_imgs: List[Optional[np.ndarray]] = []
            batch_subnames: List[str] = []
            for idx in range(start_idx, end_idx):
                src = self.sources[idx]
                name = self.names[idx]
                if isinstance(src, np.ndarray):
                    batch_imgs.append(src)
                elif isinstance(src, (str, Path)):
                    try:
                        img = cv2.imread(str(src))
                    except Exception:
                        img = None
                    batch_imgs.append(img)
                else:
                    batch_imgs.append(None)
                batch_subnames.append(name)

            # Push into queue (blocks if queue is full, ensuring bounded memory)
            while not self._stop_event.is_set():
                try:
                    self._queue.put((start_idx, end_idx, batch_imgs, batch_subnames), timeout=0.1)
                    break
                except queue.Full:
                    continue

        if not self._stop_event.is_set():
            self._queue.put(None)  # Sentinel to mark completion

    def __iter__(self) -> Iterator[Tuple[int, int, List[Optional[np.ndarray]], List[str]]]:
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._worker, daemon=True)
        self._worker_thread.start()
        try:
            while True:
                item = self._queue.get()
                if item is None:
                    break
                yield item
        finally:
            self.close()

    def __enter__(self) -> "StreamingBatchLoader":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Signal worker to stop, drain pending queue items, and join thread safely."""
        self._stop_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.0)


__all__ = ["StreamingBatchLoader"]
