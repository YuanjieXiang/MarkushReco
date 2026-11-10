# -*- coding: utf-8 -*-
"""How many pages one micro-batch carries, and how far detection may run ahead.

Two different numbers used to be conflated in one place:

* **how big a model forward may be** -- this is a VRAM question, answered by
  :func:`markushreco.api.lifecycle.get_dynamic_batch_size`;
* **how many pages a stage should process per turn** -- this is a throughput
  question, and answering it from free VRAM made the annotator detect page 1,
  run its OCR, then detect page 2, even when a hundred pages were waiting.

The second number lives here. A stage keeps a *detection frontier* of pages big
enough to fill one batch, so molecules are detected in batches of ~10 pages and
recognition follows; the speculative window still bounds how many pages advance
into recognition, which is what keeps queue depth and VRAM predictable.
"""

from typing import Any, Optional

from .schemas import StageName

DETECTION_STAGES = (StageName.SEPARATOR.value, StageName.MOL.value)
DEFAULT_DETECTION_BATCH_PAGES = 10


def detection_batch_pages(engine: Any) -> int:
    """Pages one detection micro-batch may hold (configurable, never below 1)."""
    try:
        value = int(getattr(engine, "detection_batch_pages", DEFAULT_DETECTION_BATCH_PAGES))
    except (TypeError, ValueError):
        value = DEFAULT_DETECTION_BATCH_PAGES
    return max(1, value)


def is_detection_stage(stage_name: str) -> bool:
    return stage_name in DETECTION_STAGES


def batch_target(engine: Any, stage_name: str) -> int:
    """Preferred number of items per batch for ``stage_name``."""
    return detection_batch_pages(engine) if is_detection_stage(stage_name) else 1


def collection_limit(
    engine: Any,
    stage_name: str,
    dynamic: bool = True,
    pending: Optional[int] = None,
) -> int:
    """How many queued items to pull into one batch.

    ``pending`` lets the caller avoid asking for more than is queued; the VRAM
    limit is applied later, per model forward, inside the batch adapters.
    """
    if not dynamic:
        return 1
    target = batch_target(engine, stage_name)
    if pending is not None:
        return max(1, min(target, pending))
    return target
