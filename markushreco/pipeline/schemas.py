# -*- coding: utf-8 -*-
"""MarkushReco Domain Schemas and Type Contracts (Schemas & Contracts).

Provides non-intrusive TypedDicts and data contracts:
1. 100% compatible with native dict access (mol_pred["atoms"], unit["inside_atoms"], etc.)
2. Provides IDE auto-completion, type hints, and static type checking
3. Provides lightweight runtime contract validation helpers (validate_mol_pred, etc.)
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    from typing import TypedDict
except ImportError:
    from typing_extensions import TypedDict  # type: ignore

logger = logging.getLogger(__name__)


# ==============================================================================
# 1. Core Topology, Atom, and Bond Contracts
# ==============================================================================

class AtomDict(TypedDict, total=False):
    """Molecular Atom Node Contract (Atom Node Contract).

    Covers low-level OCSR output, postprocessing modifications, and downstream conversions.
    """
    id: int
    x: float
    y: float
    coords: Tuple[float, float]
    atom_symbol: str
    symbol: str
    charge: int
    label: Optional[str]
    is_attachment: bool
    is_attachment_point: bool
    attachment_point: bool
    is_variable: bool
    ocr_overridden: bool
    radical: Optional[int]
    valence: Optional[int]
    isotope: Optional[int]
    text: Optional[str]


class BondDict(TypedDict, total=False):
    """Molecular Bond Edge Contract (Bond Edge Contract).

    Accommodates diverse endpoint representations and bond types/orders.
    """
    id: int
    endpoint_atoms: Tuple[int, int]
    atom1: int
    atom2: int
    u: int
    v: int
    source: int
    target: int
    order: Union[int, float]
    type: Union[int, str]
    bond_type: Union[str, int]


class CrossingBondDict(TypedDict, total=False):
    """Information on chemical bonds crossing bracket boundaries (Crossing Bond Contract)."""
    bond_idx: int
    inside_atom: int
    outside_atom: int
    bond_type: Union[str, int]
    endpoint_atoms: Tuple[int, int]


# ==============================================================================
# 2. Markush Domain Structures (Repeat Units, Position Variations, Attachment Points)
# ==============================================================================

class RepeatUnitDict(TypedDict, total=False):
    """Repeat Unit (polymer / bracket frequency variation) Contract (Repeat Unit Contract)."""
    pair_name: str
    group_id: int
    bracket_type: str
    bracket_box: Union[List[int], List[float], Tuple[float, ...]]
    rotated_box: List[List[int]]
    subscript_box: Optional[Union[List[int], List[float]]]
    subscript_label: str
    index_text: str
    alias: str
    inside_atoms: List[int]
    inner_atom_indices: List[int]
    atoms: List[int]
    internal_bonds: List[int]
    crossing_bonds: List[Union[CrossingBondDict, Dict[str, Any], Tuple[int, int]]]
    cross_bonds: List[Union[CrossingBondDict, Dict[str, Any], Tuple[int, int]]]
    display_rects: List[Any]


class PositionVariationDict(TypedDict, total=False):
    """Position Variation (variable attachment) Contract."""
    ring_id: int
    anchor_idx: int
    placeholder_atom_idx: int
    ring_atoms: List[int]
    ring_atom_indices: List[int]
    branch_nodes: List[int]
    substituent_atom_indices: List[int]
    candidate_atoms: List[int]
    bond_type: Union[str, int]
    _placeholder_pruned: bool


class AttachmentPointDict(TypedDict, total=False):
    """Attachment Point (R-group connection) Contract."""
    atom_idx: int
    label: str
    polygon: Union[List[List[float]], Any]
    score: float
    box: List[float]


# ==============================================================================
# 3. Full Image Prediction and Intermediate Debug Contracts
# ==============================================================================

class MolPredDict(TypedDict, total=False):
    """Single-image OCSR prediction result dictionary contract (Molecule Prediction Contract)."""
    atoms: List[AtomDict]
    bonds: List[BondDict]
    image_size: Tuple[int, int]
    image_shape: Tuple[int, ...]
    scale: float


class SubstituentDebugDict(TypedDict, total=False):
    """Substituent detection and repair debug info contract."""
    text_only_image: Any
    ocr_boxes: List[Any]
    replaced_atom_indices: List[int]
    repair_mode: str


# ==============================================================================
# 3.5. Pipeline Postprocessing Options
# ==============================================================================

@dataclass
class PostprocessOptions:
    """Strongly-typed configuration options for Markush topological postprocessing."""
    dedup_coincident_atoms: bool = True
    normalize_explicit_hydrogen: bool = True
    dedup_thr_px: float = 2.0
    expand_superatoms: bool = True
    filter_noise_fragments: bool = True
    expand_position_variations: bool = True
    ocr_repair_mode: str = "competitive"
    b_as_element: bool = False
    cache_dir: Optional[str] = None
    cache_key: Optional[str] = None
    prune_placeholders: bool = True
    connect_position_variations: bool = True
    include_occupied_ring_atoms: bool = False
    correction_preset: Optional[str] = None
    correction_config: Optional[Any] = None


# ==============================================================================
# 4. Benchmark Target Format Contracts (MolRecBench Contracts)
# ==============================================================================

class MolRecBenchCarbonDict(TypedDict, total=False):
    """MolRecBench-Wild CARBON topology evaluation contract."""
    id: str
    symbols: List[str]
    charges: List[Optional[int]]
    radicals: List[Optional[int]]
    valences: List[Optional[int]]
    isotopes: List[Optional[int]]
    attach_points: List[Optional[int]]
    coords: List[List[float]]
    bonds: List[List[int]]
    brackets: List[Dict[str, Any]]


class MolRecBenchSmilesRecord(TypedDict):
    """MolRecBench-Wild SMILES evaluation output record contract."""
    id: str
    smiles: str


# ==============================================================================
# 5. Contract Validation and Extraction Helper Functions
# ==============================================================================

def get_atom_symbol(atom: Union[AtomDict, Dict[str, Any]], default: str = "C") -> str:
    """Safely extract atom symbol, accommodating atom_symbol and symbol keys."""
    sym = atom.get("atom_symbol", atom.get("symbol", default))
    return str(sym) if sym is not None else default


def get_atom_coords(
    atom: Union[AtomDict, Dict[str, Any]],
    image_shape: Optional[Tuple[int, int]] = None,
) -> Tuple[float, float]:
    """Safely extract atom coordinates (x, y); converts normalized [0, 1] to absolute pixel coordinates if image_shape given."""
    if "coords" in atom and isinstance(atom["coords"], (list, tuple)) and len(atom["coords"]) >= 2:
        x, y = float(atom["coords"][0]), float(atom["coords"][1])
    else:
        x = float(atom.get("x", 0.0))
        y = float(atom.get("y", 0.0))

    if image_shape is not None:
        h, w = float(image_shape[0]), float(image_shape[1])
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and w > 1.0 and h > 1.0:
            return x * w, y * h
    return x, y


def get_bond_endpoints(bond: Union[BondDict, Dict[str, Any], Sequence[Any]]) -> Optional[Tuple[int, int]]:
    """Safely extract bond endpoints (u, v)."""
    if isinstance(bond, dict):
        if "endpoint_atoms" in bond and isinstance(bond["endpoint_atoms"], (list, tuple)) and len(bond["endpoint_atoms"]) >= 2:
            u, v = bond["endpoint_atoms"][0], bond["endpoint_atoms"][1]
        else:
            u = bond.get("source", bond.get("u", bond.get("atom1")))
            v = bond.get("target", bond.get("v", bond.get("atom2")))
    elif isinstance(bond, (list, tuple)) and len(bond) >= 2:
        u, v = bond[0], bond[1]
    else:
        return None

    if u is None or v is None:
        return None
    try:
        return int(u), int(v)
    except (ValueError, TypeError):
        return None


def validate_mol_pred(
    mol_pred: Any,
    strict: bool = False,
) -> Tuple[bool, List[str]]:
    """Lightweight fast contract validation of mol_pred structure to detect malformed data.

    :param mol_pred: Molecule prediction dictionary to check
    :param strict: If True, raises ValueError immediately on critical errors
    :return: (is_valid, errors_list)
    """
    errors: List[str] = []

    if not isinstance(mol_pred, dict):
        errors.append(f"mol_pred must be a dict, got: {type(mol_pred)}")
        if strict:
            raise ValueError("; ".join(errors))
        return False, errors

    atoms = mol_pred.get("atoms")
    bonds = mol_pred.get("bonds")

    if atoms is None:
        errors.append("mol_pred missing required key 'atoms'")
    elif not isinstance(atoms, list):
        errors.append(f"mol_pred['atoms'] must be a list, got: {type(atoms)}")

    if bonds is None:
        errors.append("mol_pred missing required key 'bonds'")
    elif not isinstance(bonds, list):
        errors.append(f"mol_pred['bonds'] must be a list, got: {type(bonds)}")

    num_atoms = len(atoms) if isinstance(atoms, list) else 0

    # Validate atom formatting
    if isinstance(atoms, list):
        for idx, a in enumerate(atoms):
            if not isinstance(a, dict):
                errors.append(f"atoms[{idx}] must be a dict")
                continue
            has_x = "x" in a or "coords" in a
            has_y = "y" in a or "coords" in a
            if not (has_x and has_y):
                errors.append(f"atoms[{idx}] missing coordinates (requires 'x','y' or 'coords')")
            if "atom_symbol" not in a and "symbol" not in a:
                errors.append(f"atoms[{idx}] missing symbol (requires 'atom_symbol' or 'symbol')")

    # Validate bond formatting
    if isinstance(bonds, list):
        for idx, b in enumerate(bonds):
            ep = get_bond_endpoints(b)
            if ep is None:
                errors.append(f"bonds[{idx}] unable to resolve endpoints")
                continue
            u, v = ep
            if u < 0 or u >= num_atoms or v < 0 or v >= num_atoms:
                errors.append(f"bonds[{idx}] endpoints out of bounds: ({u}, {v}) with {num_atoms} total atoms")

    is_valid = len(errors) == 0
    if not is_valid and strict:
        raise ValueError("; ".join(errors))
    return is_valid, errors


def validate_repeat_unit(
    unit: Any,
    num_atoms: Optional[int] = None,
) -> Tuple[bool, List[str]]:
    """Validate single RepeatUnitDict contract validity."""
    errors: List[str] = []
    if not isinstance(unit, dict):
        return False, [f"RepeatUnit must be a dict, got {type(unit)}"]

    inside = unit.get("inside_atoms", unit.get("atoms", unit.get("inner_atom_indices")))
    if inside is None or not isinstance(inside, (list, tuple, set)):
        errors.append("RepeatUnit missing internal atoms list (requires 'inside_atoms' or 'atoms')")
    elif num_atoms is not None:
        for a_idx in inside:
            try:
                if int(a_idx) < 0 or int(a_idx) >= num_atoms:
                    errors.append(f"inside_atoms index out of bounds: {a_idx} >= {num_atoms}")
            except (ValueError, TypeError):
                errors.append(f"Cannot cast inside_atom to integer: {a_idx}")

    return len(errors) == 0, errors


def validate_position_variation(
    pv: Any,
    num_atoms: Optional[int] = None,
) -> Tuple[bool, List[str]]:
    """Validate single PositionVariationDict contract validity."""
    errors: List[str] = []
    if not isinstance(pv, dict):
        return False, [f"PositionVariation must be a dict, got {type(pv)}"]

    anchor = pv.get("anchor_idx", pv.get("placeholder_atom_idx"))
    if anchor is not None and num_atoms is not None:
        try:
            if int(anchor) < 0 or int(anchor) >= num_atoms:
                errors.append(f"anchor_idx out of bounds: {anchor} >= {num_atoms}")
        except (ValueError, TypeError):
            errors.append(f"Cannot cast anchor_idx to integer: {anchor}")

    ring = pv.get("ring_atoms", pv.get("ring_atom_indices"))
    if ring is None or not isinstance(ring, (list, tuple, set)):
        errors.append("PositionVariation missing parent ring atoms list (requires 'ring_atoms')")

    return len(errors) == 0, errors


def clone_mol_pred(mol_pred: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Fast structured clone of mol_pred, bypassing high reflection overhead of copy.deepcopy.

    Performs shallow copy on dictionary and key atoms/bonds lists,
    guaranteeing in-place mutations (e.g. in pred_normalize) do not pollute original data.
    """
    if mol_pred is None:
        return None
    cloned = dict(mol_pred)
    if "atoms" in mol_pred and mol_pred["atoms"] is not None:
        cloned["atoms"] = [dict(a) for a in mol_pred["atoms"]]
    if "bonds" in mol_pred and mol_pred["bonds"] is not None:
        cloned["bonds"] = [dict(b) for b in mol_pred["bonds"]]
    return cloned


__all__ = [
    "AtomDict",
    "BondDict",
    "CrossingBondDict",
    "RepeatUnitDict",
    "PositionVariationDict",
    "AttachmentPointDict",
    "MolPredDict",
    "SubstituentDebugDict",
    "PostprocessOptions",
    "MolRecBenchCarbonDict",
    "MolRecBenchSmilesRecord",
    "get_atom_symbol",
    "get_atom_coords",
    "get_bond_endpoints",
    "validate_mol_pred",
    "validate_repeat_unit",
    "validate_position_variation",
    "clone_mol_pred",
]


