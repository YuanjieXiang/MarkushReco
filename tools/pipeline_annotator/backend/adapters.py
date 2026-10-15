"""Adapters facade module.

Re-exports all adapters, helper functions, and inference synchronization locks
from the modular backend.adapters_impl package.
"""

from tools.pipeline_annotator.backend.adapters_impl.common import (
    _MOL_INFERENCE_LOCK,
    _BRACKET_INFERENCE_LOCK,
    _DOC_INFERENCE_LOCK,
    _MOLSCRIBE_PARENT,
    PROJECT_ROOT,
    _parse_html_table,
    _rows_to_markdown,
    _rows_to_html,
    normalize_atom_dict,
    graph_to_smiles,
)
from tools.pipeline_annotator.backend.adapters_impl.separator import (
    _extract_molecule_candidates,
    SeparatorAdapter,
)
from tools.pipeline_annotator.backend.adapters_impl.mol import (
    MolAdapter,
)
from tools.pipeline_annotator.backend.adapters_impl.doc import (
    DocAdapter,
)
from tools.pipeline_annotator.backend.adapters_impl.compound import (
    CompoundAdapter,
)

__all__ = [
    "_MOL_INFERENCE_LOCK",
    "_BRACKET_INFERENCE_LOCK",
    "_DOC_INFERENCE_LOCK",
    "_MOLSCRIBE_PARENT",
    "PROJECT_ROOT",
    "_parse_html_table",
    "_rows_to_markdown",
    "_rows_to_html",
    "normalize_atom_dict",
    "graph_to_smiles",
    "_extract_molecule_candidates",
    "SeparatorAdapter",
    "MolAdapter",
    "DocAdapter",
    "CompoundAdapter",
]
