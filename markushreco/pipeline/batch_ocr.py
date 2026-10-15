# -*- coding: utf-8 -*-
"""Markush 批聚合 OCR 调度门面 (Facade for ocr_batching).

向后兼容导出 markushreco.core.utils.ocr_batching 中的聚合推理接口。
"""

from markushreco.pipeline.ocr_batching import (
    run_batch_aggregated_ocr,
    _run_batch_aggregated_ocr,
)

__all__ = ["run_batch_aggregated_ocr", "_run_batch_aggregated_ocr"]
