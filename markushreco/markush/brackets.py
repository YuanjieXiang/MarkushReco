# -*- coding: utf-8 -*-
"""Bracket and Repeat Unit Integration Sub-module (Category 2).

Responsibilities:
1. Extract repeat units from paired brackets and molecular graph
2. Subscript OCR association
3. Condensed composite atom expansion (e.g. (CH2)3 -> SRU repeat unit)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from markushreco.pipeline.schemas import MolPredDict, RepeatUnitDict, PositionVariationDict
else:
    MolPredDict = Dict[str, Any]
    RepeatUnitDict = Dict[str, Any]
    PositionVariationDict = Dict[str, Any]

from markushreco.chemistry.variations import frequency_variation
from markushreco.chemistry.serialization.cxsmiles_helpers import _parse_superatom_repeat_variation

logger = logging.getLogger(__name__)


def extract_brackets_and_repeat_units(
    orig_img: Optional[np.ndarray],
    mol_pred: MolPredDict,
    pair_info: Dict[str, Any],
    text_recognizer: Any = None,
    early_ocr_map: Optional[Dict[str, str]] = None,
    position_variations: Optional[List[PositionVariationDict]] = None,
) -> Tuple[MolPredDict, List[RepeatUnitDict]]:
    """Extract repeat units, perform subscript OCR, and expand condensed composite atoms."""
    repeat_units: List[RepeatUnitDict] = []
    if orig_img is not None and pair_info:
        repeat_units = frequency_variation.extract_repeat_units(
            orig_img, mol_pred, pair_info, position_variations=position_variations
        )

        from markushreco.pipeline.subscript_ocr import _process_subscript_ocr
        repeat_units = _process_subscript_ocr(
            orig_img, pair_info, repeat_units, text_recognizer,
            early_ocr_map=early_ocr_map,
        )

    # Expand condensed composite atoms (e.g. (CH2)3, [(CH2)m])
    for i, a in enumerate(mol_pred.get("atoms", [])):
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip()
        raw_lbl = str(a.get("label", "") or "").strip()
        cand_sym = raw_lbl if (raw_sym in ("*", "[*]") and raw_lbl) else raw_sym
        repeat_var = _parse_superatom_repeat_variation(cand_sym)
        if repeat_var is not None:
            inner_formula, subscript_label = repeat_var
            if inner_formula.upper() in ("CH2", "C", "[CH2]", "CH") and subscript_label.isalpha():
                a["atom_symbol"] = "C"
                a["label"] = None
                a["attachment_point"] = False
            else:
                a["atom_symbol"] = "*"
                a["label"] = inner_formula
                a["attachment_point"] = True
            repeat_units.append({
                "inside_atoms": [i],
                "subscript_label": subscript_label,
                "bracket_type": "SRU",
            })

    return mol_pred, repeat_units
