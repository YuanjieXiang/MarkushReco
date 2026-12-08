# -*- coding: utf-8 -*-
"""MolGraph Builder and Factory Helpers.

Provides topological assembly and conversion routines from raw model predictions
into structured MolGraph instances, as well as conversions back to raw dictionaries.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING
from markushreco.api.types import MolPredDict

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from markushreco.api.schema import MolGraph


def molgraph_to_pred(graph: "MolGraph", normalized_coords: bool = True) -> MolPredDict:
    """Convert MolGraph to internal model standard dict format (compatible with normalize_prediction and convert_to_cxsmiles)."""
    w, h = graph.image_size if graph.image_size else (1.0, 1.0)
    out_atoms = []
    for a in graph.atoms:
        ax = (a.x / w) if (normalized_coords and w > 1.0 and a.x > 1.0) else a.x
        ay = (a.y / h) if (normalized_coords and h > 1.0 and a.y > 1.0) else a.y
        out_atoms.append({
            "x": float(ax),
            "y": float(ay),
            "atom_symbol": a.symbol,
            "symbol": a.symbol,
            "charge": a.charge,
            "label": a.label,
            "attachment_point": a.is_attachment_point,
            "ocr_overridden": a.ocr_overridden,
        })
    out_bonds = []
    for b in graph.bonds:
        out_bonds.append({
            "endpoint_atoms": (b.u, b.v),
            "order": b.order,
            "bond_type": b.bond_type,
        })
    return {"atoms": out_atoms, "bonds": out_bonds}


def pred_to_molgraph(
    pred: Dict[str, Any],
    image_shape: Optional[Tuple[int, int]] = None,
    brackets: Optional[List[Any]] = None,
    position_variations: Optional[List[Any]] = None,
    repeat_units: Optional[List[Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    prune_placeholders: bool = False,
) -> "MolGraph":
    """Factory method to construct MolGraph from raw prediction dict and supplemental metadata."""
    from markushreco.api.schema import (
        AtomNode,
        BondEdge,
        BracketData,
        PositionVariationData,
        RepeatUnitData,
        MolGraph,
    )

    h, w = image_shape[:2] if image_shape else (1000, 1000)
    pred_atoms = list(pred.get("atoms", []))
    pred_bonds = list(pred.get("bonds", []))
    pos_vars_input = list(position_variations or [])
    rep_units_input = list(repeat_units or [])
    brackets_input = list(brackets or [])

    if prune_placeholders and pos_vars_input:
        try:
            from markushreco.chemistry.variations.position_variation import prune_position_variation_placeholders
            pred_atoms, pred_bonds, pos_vars_input, brackets_input, rep_units_input = (
                prune_position_variation_placeholders(
                    atoms=pred_atoms,
                    bonds=pred_bonds,
                    position_variations=pos_vars_input,
                    brackets=brackets_input,
                    repeat_units=rep_units_input,
                )
            )
        except (ValueError, KeyError, TypeError, IndexError) as e:
            logger.debug("Pruning position variation placeholders skipped due to invalid input: %s", e)
        except Exception as e:
            logger.warning("Unexpected error during placeholder pruning: %s", e)

    if brackets_input and not rep_units_input:
        try:
            from markushreco.chemistry.variations.bracket_matching import resolve_brackets_to_repeat_units
            rep_units_input = resolve_brackets_to_repeat_units(
                atoms=pred_atoms,
                brackets=brackets_input,
                image_shape=image_shape,
                bonds=pred_bonds,
            )
        except (ValueError, KeyError, TypeError, IndexError) as e:
            logger.debug("Resolving brackets to repeat units skipped due to invalid input: %s", e)
        except Exception as e:
            logger.warning("Unexpected error resolving brackets to repeat units: %s", e)

    atom_nodes = []
    for idx, a in enumerate(pred_atoms):
        ax = float(a.get("x", 0.0))
        ay = float(a.get("y", 0.0))
        px = ax * w if (0.0 <= ax <= 1.0 and w > 1) else ax
        py = ay * h if (0.0 <= ay <= 1.0 and h > 1) else ay
        sym = str(a.get("symbol") or a.get("atom_symbol") or "C").strip()
        if sym in ("[_AP]", "_AP", "[*]"):
            sym = "*"
        raw_lab = a.get("label")
        lab_str = str(raw_lab).strip() if raw_lab is not None else ""
        if lab_str and lab_str not in ("C", "N", "O", "S", "H", "F", "P", "Cl", "Br", "I"):
            if sym.startswith("[") and sym.endswith("]"):
                sym = "*"
        is_ap = bool(
            a.get("attachment_point", False)
            or a.get("is_attachment_point", False)
            or (sym == "*" and (not lab_str or lab_str.upper() in ("*", "[*]", "_AP", "AP")))
            or lab_str.upper() in ("*", "[*]", "_AP", "AP")
        )
        if is_ap and (not lab_str or lab_str.upper() in ("*", "[*]", "_AP", "AP")):
            sym = "*"
            raw_lab = "_AP"
        atom_nodes.append(
            AtomNode(
                id=idx,
                x=round(float(px), 2),
                y=round(float(py), 2),
                symbol=str(sym),
                charge=int(a.get("charge", 0)),
                label=raw_lab,
                is_attachment_point=is_ap,
                ocr_overridden=bool(a.get("ocr_overridden", False)),
            )
        )

    bond_edges = [BondEdge.from_dict(b, default_id=idx) for idx, b in enumerate(pred_bonds)]
    bracket_data = [
        BracketData.from_dict(br, default_id=i) if isinstance(br, dict) else br
        for i, br in enumerate(brackets_input)
    ]
    pos_vars = [
        PositionVariationData.from_dict(pv) if isinstance(pv, dict) else pv
        for pv in pos_vars_input
    ]
    rep_units = [
        RepeatUnitData.from_dict(ru) if isinstance(ru, dict) else ru
        for ru in rep_units_input
    ]

    return MolGraph(
        atoms=atom_nodes,
        bonds=bond_edges,
        brackets=bracket_data,
        position_variations=pos_vars,
        repeat_units=rep_units,
        image_size=(w, h),
        metadata=metadata or {},
    )


build_molgraph_from_pred = pred_to_molgraph

__all__ = [
    "molgraph_to_pred",
    "pred_to_molgraph",
    "build_molgraph_from_pred",
]
