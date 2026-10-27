# -*- coding: utf-8 -*-
"""Chemical graph serialization and format conversion domain."""

from __future__ import annotations

from .carbon_expansion import expand_position_variations_for_carbon
from .convert2cxsmiles import convert_to_cxsmiles, auto_fix_brackets
from .convert2molrecbench import mol_pred_to_carbon_dict
from .superatom_expander import (
    is_multi_attachment_superatom,
    get_superatom_spec,
    SuperatomSpec,
)

__all__ = [
    "expand_position_variations_for_carbon",
    "convert_to_cxsmiles",
    "auto_fix_brackets",
    "mol_pred_to_carbon_dict",
    "is_multi_attachment_superatom",
    "get_superatom_spec",
    "SuperatomSpec",
]
