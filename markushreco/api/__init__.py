# -*- coding: utf-8 -*-
"""
MarkushReco High-Level Decoupled API Package.
"""

from .schema import (
    AtomNode,
    BondEdge,
    BracketData,
    MolGraph,
    PositionVariationData,
    RepeatUnitData,
    AtomDict,
    BondDict,
    CrossingBondDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    MolPredDict,
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
    SubstituentDebugDict,
    validate_mol_pred,
    validate_repeat_unit,
    validate_position_variation,
    get_atom_symbol,
    get_atom_coords,
    get_bond_endpoints,
)
from .detection import detect_molecules, detect_molecules_batch
from .recognition import recognize_molecule, recognize_molecule_batch
from .converters import (
    molgraph_to_carbon_graph,
    molgraph_to_cxsmiles,
    molgraph_to_esmiles,
    molgraph_to_smiles,
)
from .layout import (
    DocumentLayout,
    detect_layout_boxes,
    detect_layout_boxes_batch,
    parse_document_layout,
    parse_document_layout_batch,
)
from .pdf_text import (
    extract_pdf_digital_text,
    extract_pdf_digital_text_batch,
    extract_raster_regions_for_ocr,
    filter_text_blocks_by_mol_boxes,
)
from .ocr import (
    correct_chemical_text,
    correct_table,
    recognize_document_ocr,
    recognize_table,
    recognize_text_crop,
    recognize_text_crops_batch,
)
from .relation import resolve_scaffold_relations
from .compound import (
    assemble_compound_smiles,
    assemble_compounds,
    extract_substituents,
)
from .lifecycle import (
    check_and_manage_vram,
    cleanup_memory,
    get_vram_status,
    managed_resources,
    release_all_models,
)

__all__ = [
    # Data Models
    "AtomNode",
    "BondEdge",
    "BracketData",
    "PositionVariationData",
    "RepeatUnitData",
    "MolGraph",
    # TypedDict Contracts
    "AtomDict",
    "BondDict",
    "CrossingBondDict",
    "RepeatUnitDict",
    "PositionVariationDict",
    "AttachmentPointDict",
    "MolPredDict",
    "MolRecBenchCarbonDict",
    "MolRecBenchSmilesRecord",
    "SubstituentDebugDict",
    # Validation & Utilities
    "validate_mol_pred",
    "validate_repeat_unit",
    "validate_position_variation",
    "get_atom_symbol",
    "get_atom_coords",
    "get_bond_endpoints",
    # Detection
    "detect_molecules",
    "detect_molecules_batch",
    # Recognition
    "recognize_molecule",
    "recognize_molecule_batch",
    # Converters
    "molgraph_to_cxsmiles",
    "molgraph_to_smiles",
    "molgraph_to_esmiles",
    "molgraph_to_carbon_graph",
    # Layout
    "DocumentLayout",
    "detect_layout_boxes",
    "detect_layout_boxes_batch",
    "parse_document_layout",
    "parse_document_layout_batch",
    # PDF Digital Text
    "extract_pdf_digital_text",
    "extract_pdf_digital_text_batch",
    "filter_text_blocks_by_mol_boxes",
    "extract_raster_regions_for_ocr",
    # OCR & Table
    "recognize_document_ocr",
    "recognize_table",
    "recognize_text_crop",
    "recognize_text_crops_batch",
    "correct_chemical_text",
    "correct_table",
    # Relation
    "resolve_scaffold_relations",
    # Compound & Substituent
    "extract_substituents",
    "assemble_compounds",
    "assemble_compound_smiles",
    # Lifecycle
    "cleanup_memory",
    "check_and_manage_vram",
    "release_all_models",
    "managed_resources",
    "get_vram_status",
]
