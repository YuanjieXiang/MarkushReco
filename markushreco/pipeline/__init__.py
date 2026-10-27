# -*- coding: utf-8 -*-
"""MarkushReco Unified Inference and Postprocessing Pipeline Package."""

from .schemas import (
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
    PostprocessOptions,
    validate_mol_pred,
    validate_repeat_unit,
    validate_position_variation,
    get_atom_symbol,
    get_atom_coords,
    get_bond_endpoints,
)
from .postprocessor import finalize_mol_pred_to_cxsmiles
from .formatters import (
    format_to_molrecbench,
    create_empty_carbon_dict,
    create_empty_smiles_record,
    try_build_from_cache,
)
from .postprocessing_batch import (
    _process_batch_postprocess,
    process_batch_postprocess,
)
from .batch_prefetcher import StreamingBatchLoader
from .markush_pipeline import (
    process_markush_images_to_molrecbench,
    process_markush_images_to_cxsmiles,
    stream_markush_images_to_cxsmiles,
)

__all__ = [
    # Schemas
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
    "PostprocessOptions",
    "validate_mol_pred",
    "validate_repeat_unit",
    "validate_position_variation",
    "get_atom_symbol",
    "get_atom_coords",
    "get_bond_endpoints",
    # Postprocessor
    "finalize_mol_pred_to_cxsmiles",
    "_process_batch_postprocess",
    "process_batch_postprocess",
    # Formatters
    "format_to_molrecbench",
    "create_empty_carbon_dict",
    "create_empty_smiles_record",
    "try_build_from_cache",
    # Runner & Streaming
    "StreamingBatchLoader",
    "process_markush_images_to_molrecbench",
    "process_markush_images_to_cxsmiles",
    "stream_markush_images_to_cxsmiles",
]
