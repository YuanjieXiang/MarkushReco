# -*- coding: utf-8 -*-
"""MolRecBench-Wild CARBON format conversion helper module.

Contains bond type mapping, ring topology detection, valence calculations, and atom formatting.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple, Set

from markushreco.chemistry.graph_utils import extract_bond_endpoints, build_adjacency
from markushreco.core.constants import ELEMENT_SYMBOLS as _PERIODIC_ELEMENTS

logger = logging.getLogger(__name__)

# MolRecBench-Wild Greek alphabet locants (for position variation expansion)
GREEK_LETTERS = list("αβγδεζηθικλμνξοπρστυφχψω")

# Mapping from bond type string to MolRecBench integer ID
BOND_TYPE_MAP = {
    # Standard covalent bonds
    "single": 1,
    "1": 1,
    1: 1,
    "double": 2,
    "2": 2,
    2: 2,
    "triple": 3,
    "3": 3,
    3: 3,
    "aromatic": 4,
    "4": 4,
    4: 4,
    # Stereochemical wedged bonds
    "wedge": 5,
    "solid_wedge": 5,
    "solid wedge": 5,
    5: 5,
    "dash": 6,
    "dashed_wedge": 6,
    "dashed wedge": 6,
    6: 6,
    # Position variation / floating bonds
    "any": 7,
    "crossing": 7,
    7: 7,
    # Coordination dative bonds
    "dative": 11,
    "dipolar": 11,
    11: 11,
    # Hydrogen bonds
    "hydrogen": 12,
    12: 12,
    # Squiggly bonds (unknown stereochemistry)
    "wavy": 13,
    13: 13,
    # Crossed double bonds
    "crossed_double": 14,
    "double either": 14,
    14: 14,
}

from markushreco.core.constants import ELEMENT_SYMBOLS as _PERIODIC_ELEMENTS


# Specific functional groups (in position variation leads, MolRecBench Case 4 specifies connection to [?] with single bond)
SPECIFIC_FUNCTIONAL_GROUPS = {
    "NO2", "O2N", "OH", "HO", "OME", "MEO", "CF3", "ME", "ET", "PR", "IPR", "BU", "TBU",
    "CN", "NC", "NH2", "H2N", "COOH", "HOOC", "SO3H", "F", "CL", "BR", "I",
    "CLO", "OCL", "BRO", "OBR", "IO", "OI", "CO2ME", "CO2ET", "ACO", "OAC", "AC",
    "PO3H2", "PO4H2", "N3", "CHO", "COOME", "CO2H", "SO2ME", "SO2ET", "SME", "SET"
}


def _normalize_bond_type(raw_type: Any) -> int:
    """Standardize various bond type representations into MolRecBench integer IDs (1..23)."""
    if raw_type is None:
        return 1
    if isinstance(raw_type, int) and 1 <= raw_type <= 23:
        return raw_type
    key = str(raw_type).strip().lower()
    return BOND_TYPE_MAP.get(key, 1)


# Attachment point pseudo-atom tag: fine-tuned OCSR often outputs "_AP" (rendered as [_AP]),
# whereas MolRecBench requires attachment points recorded as properties on real scaffold atoms.
# Therefore "_AP" must be treated identically to "*" (see mol_pred_to_carbon_dict step 1).
_ATTACH_MARKERS = {"*", "[*]", "_AP", "[_AP]", "_ap", "[_ap]"}


def _is_attach_marker(sym: Any) -> bool:
    """Determine if an atom symbol represents an attachment point pseudo-atom (* or _AP)."""
    return str(sym).strip() in _ATTACH_MARKERS


# ---------------------------------------------------------------------------
# Position Variation helpers
# ---------------------------------------------------------------------------

# Common concrete abbreviation/functional group labels: definite chemical meaning, not position variations
KNOWN_ABBREVIATIONS = {
    "PH", "ME", "ET", "PR", "IPR", "NPR", "BU", "NBU", "TBU", "SBU", "IBU",
    "BN", "BZ", "AC", "ACO", "OAC", "BOC", "CBZ", "TS", "TF", "MS", "TMS",
    "TBS", "TBDMS", "TBDPS", "OME", "OET", "OPH", "OBN", "OTS", "OTF", "OMS",
    "CF3", "CCL3", "CBR3", "NO2", "CN", "NC", "COOH", "CO2H", "CO2ME", "CO2ET",
    "NH2", "OH", "SH", "CHO", "SO3H", "SO2ME", "BPIN", "PIN", "N3", "OTBS",
    "TFA", "DMSO", "THF", "DCM", "DMF", "EDG", "EWG", "PH2", "PY", "PYR",
}

# Generic position variation variable letters (consistent with Case 9 normalization)
_GENERIC_VARIABLE_TOKENS = {
    "A", "B", "D", "E", "G", "J", "K", "L", "M", "Q", "R", "T", "U", "V",
    "W", "X", "Y", "Z", "AR", "HET", "R'", "R’", "*",
}


def _clean_label(sym: Any) -> str:
    s = str(sym).strip()
    return s[1:-1].strip() if s.startswith("[") and s.endswith("]") else s


def _is_plain_element(sym: str) -> bool:
    """Check if string is a standard elemental atom symbol (C, N, Cl, Fe, [O-], [nH], CH3, etc.)."""
    s = sym.strip()
    if not s:
        return False
    if s in _PERIODIC_ELEMENTS:
        return True
    if len(s) == 1 and s.islower() and s.upper() in _PERIODIC_ELEMENTS:   # Aromatic c/n/o/s
        return True
    m = re.fullmatch(r"(\d+)?([A-Za-z]{1,2})(H\d*)?([+-]\d*)?", s)
    if not m:
        return False
    return m.group(2).capitalize() in _PERIODIC_ELEMENTS


def _is_generic_variable_label(sym: str) -> bool:
    """Check for generic variable markers such as R, Ar, X, R1, R', A, B."""
    s = sym.strip()
    if s.upper() in _GENERIC_VARIABLE_TOKENS:
        return True
    # Numbered generic markers (R1, Ar1, X2, R1')
    m = re.fullmatch(r"(R|AR|X|Y|Z|HET|E|L|M|A|B|G|D)['’]?\d*", s, re.IGNORECASE)
    return bool(m)


def _is_variable_position_label(sym: Any) -> bool:
    """Determine whether a substituent label should be treated as a position variation on the ring.

    Rules:
      - Standard element atom -> No;
      - Definite functional groups / abbreviations (NO2, CF3, Ph, OMe) -> No;
      - Generic variables (R, Ar, X1, A, B, R') -> Yes;
      - Unparsed unknown superatoms (EoA, EnoA, FG, TTIF3) -> Yes.
    """
    s = _clean_label(sym)
    if not s:
        return False
    if _is_attach_marker(sym):
        return False          # Attachment pseudo-atoms are not substituents
    if _is_plain_element(s):
        return False
    if s.upper() in SPECIFIC_FUNCTIONAL_GROUPS or s.upper() in KNOWN_ABBREVIATIONS:
        return False
    return True


def _bond_endpoints(bond: Any) -> Tuple[Optional[int], Optional[int]]:
    ep = extract_bond_endpoints(bond)
    return ep if ep is not None else (None, None)


def _build_adjacency(n_atoms: int, raw_bonds: Sequence[Any]) -> Dict[int, List[int]]:
    return build_adjacency(n_atoms, raw_bonds)


def _find_rings(n_atoms: int, raw_bonds: Sequence[Any]) -> List[List[int]]:
    """Find all rings in molecule graph using NetworkX cycle basis."""
    adj = _build_adjacency(n_atoms, raw_bonds)
    try:
        import networkx as nx
        g = nx.Graph()
        g.add_nodes_from(range(n_atoms))
        for u, vs in adj.items():
            for v in vs:
                if u < v:
                    g.add_edge(u, v)
        return [list(c) for c in nx.cycle_basis(g)]
    except Exception:
        return []


def _infer_ring_position_variations(
    raw_atoms: Sequence[Dict[str, Any]],
    raw_bonds: Sequence[Any],
    existing_pvs: Optional[Sequence[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Use the single variable/unknown substituent on the ring when no position variation is detected.

    Trigger conditions (both satisfied):
      1. No existing position variation on the ring (no crossing bond or predicted anchor);
         and no other designated in-ring anchor;
      2. Exactly one exocyclic substituent exists, being a generic variable (A/B/R/Ar/X1...)
         or an unresolvable unknown superatom (EoA/EnoA/FG...).
    When matched, expand per Case 9 as [Xα], [Xβ]... attached to vacant scaffold ring sites.
    """
    n_atoms = len(raw_atoms)
    if n_atoms == 0:
        return []

    rings = _find_rings(n_atoms, raw_bonds)
    if not rings:
        return []

    adj = _build_adjacency(n_atoms, raw_bonds)

    covered_ring_atoms: set[int] = set()
    for pv in (existing_pvs or []):
        covered_ring_atoms |= set(pv.get("ring_atoms") or [])
        anchor = pv.get("anchor_idx")
        if anchor is not None:
            covered_ring_atoms.add(int(anchor))

    inferred: List[Dict[str, Any]] = []
    for ring in rings:
        if len(ring) < 4:
            continue
        ring_set = set(ring)
        # Condition 1: Ring already contains position variation (crossing bond / in-ring anchor / detected pv)
        if ring_set & covered_ring_atoms:
            continue
        # Skip atoms belonging to another ring (fused ring) to avoid misidentifying fused atoms as substituents
        exterior = []
        for r in ring:
            for nb in adj[r]:
                if nb in ring_set:
                    continue
                if _is_attach_marker(raw_atoms[nb].get("atom_symbol", "")):
                    continue      # Attachment point pseudo-atoms are absorbed; not treated as substituents
                exterior.append(nb)
        exterior = sorted(set(exterior))
        # Condition 2: Ring has exactly one exocyclic substituent,
        # and must be a generic variable (A/B/R/Ar/X1...) or unknown superatom (EoA/EnoA/FG...).
        # Note: relaxing to allow coexisting substituents causes over-expansion of legitimate R groups;
        # hence strict criteria are maintained.
        if len(exterior) != 1:
            continue
        sub = exterior[0]
        # Substituent must be a simple terminal group connected to parent ring
        if len(adj[sub]) > 2:
            continue
        if not _is_variable_position_label(raw_atoms[sub].get("atom_symbol", "")):
            continue
        inferred.append({
            "ring_id": -1,
            "anchor_idx": sub,          # Substituent itself removed as branch root
            "branch_nodes": [sub],
            "ring_atoms": list(ring),
            "inferred": True,
        })
    return inferred


# Standard valence limits for common elements (used to assess vacant attachment sites on ring)
_VALENCE_LIMIT = {
    "C": 4, "N": 3, "O": 2, "S": 2, "P": 3, "B": 3,
    "SI": 4, "SE": 2, "TE": 2, "F": 1, "CL": 1, "BR": 1, "I": 1,
}


def _bond_order(raw_type: Any) -> float:
    """Bond type to bond order mapping for valence calculation."""
    bt = _normalize_bond_type(raw_type)
    if bt in (2, 14):
        return 2.0
    if bt == 3:
        return 3.0
    if bt == 4:
        return 1.5
    return 1.0


def _vacant_valence(idx: int, raw_atoms: Sequence[Dict[str, Any]],
                    raw_bonds: Sequence[Any], exclude: set) -> float:
    """Calculate remaining bonding capacity for atom excluding designated neighbors.

    Ring heteroatoms (pyran ring O, pyridine N) with saturated valence cannot attach
    additional position variations without hypervalence; excluded from vacancies.
    """
    if idx < 0 or idx >= len(raw_atoms):
        return 0.0
    limit = _VALENCE_LIMIT.get(_clean_label(raw_atoms[idx].get("atom_symbol", "")).upper(), 0)
    if limit <= 0:
        return 0.0
    used = 0.0
    for b in raw_bonds:
        u, v = _bond_endpoints(b)
        if u is None or v is None:
            continue
        other = v if u == idx else (u if v == idx else None)
        if other is None or other in exclude:
            continue
        bt = b.get("bond_type", b.get("bond", 1)) if isinstance(b, dict) else (
            b[2] if isinstance(b, (list, tuple)) and len(b) >= 3 else 1)
        used += _bond_order(bt)
    return limit - used


def _radial_outward_coord(    target_xy: Tuple[float, float],
    ring_xy: Sequence[Tuple[float, float]],
    step_ratio: float = 0.62,
    min_step: float = 14.0,
) -> Tuple[float, float]:
    """Position pseudo-atom outside parent ring, projecting outward along ring-center vector.

    Places variation labels outside the ring (like GT) rather than overlapping on ring atoms.
    """
    tx, ty = target_xy
    pts = [p for p in ring_xy if p is not None]
    if len(pts) < 2:
        return tx + min_step * 0.7, ty + min_step * 0.7
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    vx, vy = tx - cx, ty - cy
    norm = math.hypot(vx, vy)
    if norm < 1e-6:
        return tx + min_step * 0.7, ty + min_step * 0.7
    vx, vy = vx / norm, vy / norm
    radius = sum(math.hypot(p[0] - cx, p[1] - cy) for p in pts) / len(pts)
    ext = max(min_step, radius * step_ratio)
    return tx + vx * ext, ty + vy * ext


def _format_symbol_for_carbon(raw_symbol: str) -> str:
    """Format atom symbol into MolRecBench CARBON specification string.

    - Element symbols (C, N, O, Cl, Br): unbracketed
    - Superatoms / abbreviations (Ph, Me, Et, OTf): wrapped in brackets like [Ph], [Me]
    - R-groups / variables (R, R1, R2, X, Ar): wrapped like [R], [R1], [R2]
    - Attachment points: '*'
    """
    if not raw_symbol:
        return "C"
    s = str(raw_symbol).strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
    else:
        inner = s

    # Normalize 1* -> R1
    if inner.endswith("*") and inner[:-1].isdigit():
        inner = "R" + inner[:-1]

    # Strip leading digits (e.g. 1R1 -> R1)
    m = re.match(r"^(\d+)([A-Za-z].*)$", inner)
    if m:
        prefix_num, rest = m.group(1), m.group(2)
        if rest.startswith(("R", "X", "Y", "Z", "Ar")) or rest in ("Me", "Et", "Ph"):
            inner = rest

    if inner in ("*", "_AP", "_ap"):
        return "*"

    # Standard organic element symbol (convert lowercase aromatic to uppercase, e.g. 'c' -> 'C')
    cap = inner.capitalize()
    if cap in _PERIODIC_ELEMENTS:
        return cap

    # All other cases (superatoms, functional groups, R-groups, formulas): wrap in brackets
    return f"[{inner}]"



