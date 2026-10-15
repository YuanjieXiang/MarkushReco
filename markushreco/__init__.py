# -*- coding: utf-8 -*-
"""MarkushReco - Optical Chemical Structure Recognition for Markush Structures."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure external dependencies (e.g. molscribe) are dynamically resolved
from markushreco.core.utils.dependency_resolver import ensure_molscribe_available

ensure_molscribe_available(required=False)

# 1. 核心图数据模型与格式转换器
from markushreco.api import (
    AtomNode,
    BondEdge,
    BracketData,
    MolGraph,
    PositionVariationData,
    RepeatUnitData,
    detect_molecules,
    detect_molecules_batch,
    molgraph_to_carbon_graph,
    molgraph_to_cxsmiles,
    molgraph_to_esmiles,
    molgraph_to_smiles,
    recognize_molecule,
    recognize_molecule_batch,
)

# 2. 全流程调度流水线 (Pipelines)
from markushreco.pipeline.document import DocumentMarkushPipeline
from markushreco.pipeline.markush_pipeline import (
    process_markush_images_to_cxsmiles,
    process_markush_images_to_molrecbench,
)

# 语义别名
run_markush_pipeline = process_markush_images_to_cxsmiles

__all__ = [
    # Data Models
    "AtomNode",
    "BondEdge",
    "BracketData",
    "PositionVariationData",
    "RepeatUnitData",
    "MolGraph",
    # Detection & Recognition APIs
    "detect_molecules",
    "detect_molecules_batch",
    "recognize_molecule",
    "recognize_molecule_batch",
    # Serialization & Converters
    "molgraph_to_cxsmiles",
    "molgraph_to_smiles",
    "molgraph_to_esmiles",
    "molgraph_to_carbon_graph",
    # Pipelines
    "DocumentMarkushPipeline",
    "process_markush_images_to_cxsmiles",
    "process_markush_images_to_molrecbench",
    "run_markush_pipeline",
]
