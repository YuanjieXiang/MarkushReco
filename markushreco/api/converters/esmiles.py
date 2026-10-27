# -*- coding: utf-8 -*-
"""
E-SMILES (Enhanced / Extended SMILES) Format Converter for MolGraph.
Represents polymeric and Markush variation topologies using enhanced SMILES notation.
"""

from __future__ import annotations
import logging
from markushreco.api.schema import MolGraph
from .cxsmiles import molgraph_to_cxsmiles
from .smiles import molgraph_to_smiles

log = logging.getLogger(__name__)


def molgraph_to_esmiles(graph: Any) -> str:
    """
    Convert standard MolGraph or MarkushMolecule to E-SMILES (Enhanced SMILES) representation.
    Includes extension tags if polymer brackets or position variations exist; otherwise canonical SMILES.
    """
    if hasattr(graph, "to_molgraph"):
        graph = graph.to_molgraph()
    if not graph.atoms:
        return ""

    if graph.brackets or graph.position_variations or graph.repeat_units:
        return molgraph_to_cxsmiles(graph, expand_superatoms=False)
    return molgraph_to_smiles(graph)
