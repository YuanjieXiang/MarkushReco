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


def molgraph_to_esmiles(graph: MolGraph) -> str:
    """
    将标准 MolGraph 转换为 E-SMILES (Enhanced SMILES) 表示。
    若含有聚合括号或位置可变结构，附带扩展属性标签；否则退化为规范 SMILES。
    """
    if not graph.atoms:
        return ""

    if graph.brackets or graph.position_variations or graph.repeat_units:
        return molgraph_to_cxsmiles(graph, expand_superatoms=False)
    return molgraph_to_smiles(graph)
