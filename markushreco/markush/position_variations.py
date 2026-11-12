# -*- coding: utf-8 -*-
"""Position Variation and In-Ring Placeholder Pruning Integration (Category 2).

Responsibilities:
1. Extract variable attachment bonds pointing to ring centers or ambiguous sites
2. Calculate ring candidate vacancies
3. Execute physical placeholder carbon pruning
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING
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

from markushreco.chemistry.variations import position_variation

logger = logging.getLogger(__name__)


def integrate_position_variations(
    orig_img: Optional[np.ndarray],
    mol_pred: MolPredDict,
    prune_placeholders: bool = False,
    repeat_units: Optional[List[RepeatUnitDict]] = None,
    attachment_points: Optional[List[AttachmentPointDict]] = None,
) -> Tuple[
    MolPredDict,
    List[PositionVariationDict],
    Optional[List[RepeatUnitDict]],
    Optional[List[AttachmentPointDict]],
]:
    """Extract position variations, compute ring vacancies, and prune placeholder carbons."""
    pos_variations = position_variation.extract_position_variations(orig_img, mol_pred)
    if not pos_variations and mol_pred.get("position_variations"):
        pos_variations = mol_pred["position_variations"]
    if not pos_variations:
        return mol_pred, [], repeat_units, attachment_points

    # Calculate ring candidate vacancies
    for pv in pos_variations:
        pv["candidate_atoms"] = position_variation.calculate_ring_vacancies(
            mol_pred.get("atoms", []),
            mol_pred.get("bonds", []),
            pv.get("ring_atoms", []),
            pv.get("branch_nodes", []),
        )

    # Prune in-ring placeholder carbon atoms (if prune_placeholders enabled)
    if prune_placeholders:
        mol_pred["atoms"], mol_pred["bonds"], pos_variations, _, repeat_units = (
            position_variation.prune_position_variation_placeholders(
                mol_pred.get("atoms", []),
                mol_pred.get("bonds", []),
                pos_variations,
                repeat_units=repeat_units,
                attachment_points=attachment_points,
            )
        )
        mol_pred["_placeholders_pruned"] = True

    return mol_pred, pos_variations, repeat_units, attachment_points
