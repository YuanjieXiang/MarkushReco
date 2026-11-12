# -*- coding: utf-8 -*-
"""Markush Structure Integration Master Orchestrator (Category 2).

Unifies:
1. Position variations, ring vacancies, and placeholder carbon pruning
2. Bracket detection, crossing bonds, and repeat units (SRU)
3. Persisting canonical Markush semantic fields onto mol_pred
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple, TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from markushreco.pipeline.schemas import (
        MolPredDict,
        PositionVariationDict,
        RepeatUnitDict,
        AttachmentPointDict,
    )
else:
    MolPredDict = Dict[str, Any]
    PositionVariationDict = Dict[str, Any]
    RepeatUnitDict = Dict[str, Any]
    AttachmentPointDict = Dict[str, Any]

from markushreco.markush.position_variations import integrate_position_variations
from markushreco.markush.brackets import extract_brackets_and_repeat_units
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments

logger = logging.getLogger(__name__)


class MarkushIntegrator:
    """Master orchestrator for Markush topological syntax and structural integration."""

    @classmethod
    def integrate(
        cls,
        mol_pred: MolPredDict,
        orig_img: Optional[np.ndarray] = None,
        pair_info: Optional[Dict[str, Any]] = None,
        attachment_points: Optional[List[AttachmentPointDict]] = None,
        text_recognizer: Any = None,
        early_ocr_map: Optional[Dict[str, str]] = None,
        prune_placeholders: bool = False,
        filter_noise_fragments: bool = True,
    ) -> Tuple[
        MolPredDict,
        List[RepeatUnitDict],
        List[PositionVariationDict],
        List[AttachmentPointDict],
    ]:
        """Integrate position variations, repeat units, and crossing bonds into canonical Markush graph.

        :return: (mol_pred, repeat_units, pos_variations, attachment_points)
        """
        # Step 1: Position variations & placeholder pruning
        mol_pred, pos_variations, _, attachment_points = integrate_position_variations(
            orig_img=orig_img,
            mol_pred=mol_pred,
            prune_placeholders=prune_placeholders,
            repeat_units=None,
            attachment_points=attachment_points,
        )

        if filter_noise_fragments:
            mol_pred, pos_variations, _ = _filter_noise_fragments(mol_pred, pos_variations)

        # Step 2: Bracket repeat units & composite parsing
        mol_pred, repeat_units = extract_brackets_and_repeat_units(
            orig_img=orig_img,
            mol_pred=mol_pred,
            pair_info=pair_info or {},
            text_recognizer=text_recognizer,
            early_ocr_map=early_ocr_map,
            position_variations=pos_variations,
        )

        # Persist results directly into mol_pred dictionary
        mol_pred["position_variations"] = pos_variations
        mol_pred["repeat_units"] = repeat_units
        mol_pred["attachment_points"] = attachment_points or []

        return mol_pred, repeat_units, pos_variations, attachment_points or []


def integrate_markush_structures(
    mol_pred: MolPredDict,
    orig_img: Optional[np.ndarray] = None,
    pair_info: Optional[Dict[str, Any]] = None,
    attachment_points: Optional[List[AttachmentPointDict]] = None,
    text_recognizer: Any = None,
    early_ocr_map: Optional[Dict[str, str]] = None,
    prune_placeholders: bool = False,
    filter_noise_fragments: bool = True,
) -> Tuple[
    MolPredDict,
    List[RepeatUnitDict],
    List[PositionVariationDict],
    List[AttachmentPointDict],
]:
    """Functional convenience facade delegating to MarkushIntegrator."""
    return MarkushIntegrator.integrate(
        mol_pred=mol_pred,
        orig_img=orig_img,
        pair_info=pair_info,
        attachment_points=attachment_points,
        text_recognizer=text_recognizer,
        early_ocr_map=early_ocr_map,
        prune_placeholders=prune_placeholders,
        filter_noise_fragments=filter_noise_fragments,
    )
