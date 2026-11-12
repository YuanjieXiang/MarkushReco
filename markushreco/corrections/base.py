# -*- coding: utf-8 -*-
"""Base class for pluggable correction passes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Tuple
from markushreco.corrections.config import CorrectionStats


class BaseCorrectionPass(ABC):
    """Abstract base class for all multimodal correction passes."""

    @abstractmethod
    def apply(
        self,
        mol_pred: Dict[str, Any],
        context: Dict[str, Any],
        stats: CorrectionStats,
    ) -> Tuple[Dict[str, Any], CorrectionStats]:
        """Apply correction to mol_pred in-place or returning modified copy.

        :param mol_pred: Standard molecule prediction graph.
        :param context: Multimodal auxiliary context (orig_img, boxes, etc.).
        :param stats: CorrectionStats to update.
        :return: (updated_mol_pred, updated_stats)
        """
        pass
