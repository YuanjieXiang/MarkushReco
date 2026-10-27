# -*- coding: utf-8 -*-
"""MarkushReco - Optical Chemical Structure Recognition for Markush Structures."""

from __future__ import annotations

from typing import Any

# Ensure external dependencies (e.g. molscribe) are dynamically resolved
from markushreco.core.utils.dependency_resolver import ensure_molscribe_available

ensure_molscribe_available(required=False)

_API_EXPORTS = {
    "AtomNode",
    "BondEdge",
    "BracketData",
    "MolGraph",
    "PositionVariationData",
    "RepeatUnitData",
    "detect_molecules",
    "detect_molecules_batch",
    "molgraph_to_carbon_graph",
    "molgraph_to_cxsmiles",
    "molgraph_to_esmiles",
    "molgraph_to_smiles",
    "recognize_molecule",
    "recognize_molecule_batch",
}

_DOMAIN_EXPORTS = {
    "DocumentExtractionResult",
    "MarkushMolecule",
    "PatentDocument",
}

_GUARD_EXPORTS = {
    "ChemicalInvariantGuard",
    "InvariantIssue",
    "InvariantSeverity",
    "ValidationReport",
}


def __getattr__(name: str) -> Any:
    if name in _API_EXPORTS:
        import markushreco.api as _api
        return getattr(_api, name)
    if name == "DocumentMarkushPipeline":
        from markushreco.pipeline.document import DocumentMarkushPipeline
        return DocumentMarkushPipeline
    if name in ("process_markush_images_to_cxsmiles", "process_markush_images_to_molrecbench", "run_markush_pipeline"):
        from markushreco.pipeline import markush_pipeline as _mp
        if name == "run_markush_pipeline":
            return _mp.process_markush_images_to_cxsmiles
        return getattr(_mp, name)
    if name in _DOMAIN_EXPORTS:
        import markushreco.domain as _dom
        return getattr(_dom, name)
    if name in ("MarkushRecognizer", "PipelineExecutionError"):
        import markushreco.recognizer as _rec
        return getattr(_rec, name)
    if name in _GUARD_EXPORTS:
        import markushreco.chemistry.guards as _guards
        return getattr(_guards, name)
    raise AttributeError(f"module 'markushreco' has no attribute {name!r}")


__all__ = [
    # Top-Level SDK Facade
    "MarkushRecognizer",
    "PipelineExecutionError",
    # Chemical Invariant Guards
    "ChemicalInvariantGuard",
    "ValidationReport",
    "InvariantIssue",
    "InvariantSeverity",
    # Data Models
    "AtomNode",
    "BondEdge",
    "BracketData",
    "PositionVariationData",
    "RepeatUnitData",
    "MolGraph",
    "MarkushMolecule",
    "PatentDocument",
    "DocumentExtractionResult",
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
