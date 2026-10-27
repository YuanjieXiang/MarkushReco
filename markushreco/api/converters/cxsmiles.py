# -*- coding: utf-8 -*-
"""
CXSMILES Format Converter for MolGraph.
"""

from __future__ import annotations
import logging
from typing import Optional
from markushreco.api.schema import MolGraph
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles

log = logging.getLogger(__name__)


def molgraph_to_cxsmiles(
    graph: Any,
    expand_superatoms: bool = False,
    b_as_element: bool = False,
) -> str:
    """Convert standard MolGraph or MarkushMolecule to CXSMILES with Markush extension tags (|Sg:..., m:...|)"""
    if hasattr(graph, "to_molgraph"):
        graph = graph.to_molgraph()
    if not graph.atoms:
        return ""

    pred = graph.to_pred(normalized_coords=True)
    repeat_units = [ru.to_dict() for ru in graph.repeat_units]
    pos_variations = [pv.to_dict() for pv in graph.position_variations]

    attachment_points = [
        {"atom_idx": a.id, "label": a.label or "_AP"}
        for a in graph.atoms
        if a.is_attachment_point or a.symbol in ("*", "[*]")
    ]

    try:
        cxsmi = convert_to_cxsmiles(
            prediction=pred,
            repeat_units=repeat_units,
            position_variations=pos_variations,
            attachment_points=attachment_points,
            expand_superatoms=expand_superatoms,
            b_as_element=b_as_element,
        )
        return cxsmi or ""
    except Exception as e:
        log.warning(f"molgraph_to_cxsmiles conversion failed: {e}")
        return ""
