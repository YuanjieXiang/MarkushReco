# -*- coding: utf-8 -*-
"""Markush Batch Aggregated OCR Scheduler Facade (Facade for ocr_batching).

Exports aggregated inference interfaces from markushreco.pipeline.ocr_batching for backward compatibility.
"""

from markushreco.pipeline.ocr_batching import (
    run_batch_aggregated_ocr,
    _run_batch_aggregated_ocr,
)

__all__ = ["run_batch_aggregated_ocr", "_run_batch_aggregated_ocr"]
