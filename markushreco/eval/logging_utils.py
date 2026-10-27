# -*- coding: utf-8 -*-
"""Evaluation dependency logging and warning suppression utility module."""

from __future__ import annotations

import logging
import warnings


class _FlashLinearAttentionNoiseFilter(logging.Filter):
    """Drop the ``flash-linear-attention`` availability chatter from any logger."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage().lower()
        return "flash-linear-attention" not in message and "flash_linear_attention" not in message


def silence_dependency_logging() -> None:
    """Quiet third-party log/warning noise that never changes eval output.

    Loading the Qwen base can emit a ``flash-linear-attention`` availability
    warning, and Hugging Face downloads emit a per-request ``httpx`` INFO line.
    Neither affects predictions, so keep the predictor's stderr focused on
    evaluation progress.
    """
    warnings.filterwarnings("ignore", message=r".*flash.linear.attention.*")
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    root = logging.getLogger()
    noise_filter = _FlashLinearAttentionNoiseFilter()
    for handler in root.handlers:
        if not any(
            isinstance(existing, _FlashLinearAttentionNoiseFilter) for existing in handler.filters
        ):
            handler.addFilter(noise_filter)
