# -*- coding: utf-8 -*-
"""Base definitions and interfaces for Document-to-Markush pipeline stages."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from markushreco.pipeline.document.context import DocumentPipelineContext


class StageError(Exception):
    """Exception raised when a pipeline stage encounters an unrecoverable failure."""

    def __init__(self, message: str, stage_name: str = "") -> None:
        super().__init__(f"[{stage_name}] {message}" if stage_name else message)
        self.stage_name = stage_name


class BasePipelineStage(ABC):
    """Abstract base class for all Document-to-Markush pipeline stages."""

    name: str = "base"

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        """Predicate determining whether this stage should execute given the context."""
        return True

    @abstractmethod
    def run(self, ctx: DocumentPipelineContext) -> None:
        """Execute the stage logic, mutating the shared context.

        Args:
            ctx: Shared DocumentPipelineContext.
        """
        pass

    def release(self) -> None:
        """Release stage-specific models, caches, and GPU memory."""
        pass

