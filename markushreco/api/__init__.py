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
from .atom_space import (
    ATOM_SPACE_CROP_PX,
    ATOM_SPACE_KEY,
    ATOM_SPACE_NORMALIZED,
    atom_space_of,
    atoms_crop_px,
    crop_origin,
    crop_size,
    mark_crop_px,
)
from .detection import (
    detect_molecules,
    detect_molecules_batch,
    detect_obbs,
    detect_obbs_batch,
    detect_brackets,
    detect_brackets_batch,
)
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
from .document import (
    TriBranchMolecularRouter,
    TriBranchRoutingResult,
    bind_directional_proximity,
    discriminate_atom_labels,
    filter_candidate_label_boxes,
    merge_adjacent_text_boxes,
    prune_layout_boxes,
    route_document_molecules,
)
from .pdf_text import (
    extract_pdf_digital_text,
    extract_pdf_digital_text_batch,
    extract_pdf_table_from_rect,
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
    clamp_image_resolution,
    clean_gpu_memory,
    cleanup_memory,
    get_dynamic_batch_size,
    get_free_vram_bytes,
    get_vram_status,
    managed_resources,
    release_all_models,
    smart_clean_gpu_memory,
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
    # Atom Coordinate Space Contract
    "ATOM_SPACE_KEY",
    "ATOM_SPACE_CROP_PX",
    "ATOM_SPACE_NORMALIZED",
    "atom_space_of",
    "atoms_crop_px",
    "crop_origin",
    "crop_size",
    "mark_crop_px",
    # Detection
    "detect_molecules",
    "detect_molecules_batch",
    "detect_obbs",
    "detect_obbs_batch",
    "detect_brackets",
    "detect_brackets_batch",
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
    # Document Pruning & Tri-Branch Routing
    "prune_layout_boxes",
    "discriminate_atom_labels",
    "filter_candidate_label_boxes",
    "merge_adjacent_text_boxes",
    "bind_directional_proximity",
    "route_document_molecules",
    "TriBranchMolecularRouter",
    "TriBranchRoutingResult",
    # PDF Digital Text
    "extract_pdf_digital_text",
    "extract_pdf_digital_text_batch",
    "extract_pdf_table_from_rect",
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
    "clean_gpu_memory",
    "smart_clean_gpu_memory",
    "get_free_vram_bytes",
    "get_dynamic_batch_size",
    "clamp_image_resolution",
    "check_and_manage_vram",
    "release_all_models",
    "managed_resources",
    "get_vram_status",
]
