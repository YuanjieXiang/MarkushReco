# -*- coding: utf-8 -*-
"""MolRecBench-Wild dataset format converter.

Converts molecular graphs, repeat units, position variations, attachment points, and OCR results
into dictionary structures conforming to MolRecBench-Wild (CARBON format and SMILES track).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from markushreco.chemistry.serialization.carbon_expansion import (
    expand_position_variations_for_carbon,
)
from markushreco.chemistry.serialization.carbon_helpers import (
    _format_symbol_for_carbon,
    _is_attach_marker,
    _normalize_bond_type,
    _radial_outward_coord,
)

logger = logging.getLogger(__name__)


def mol_pred_to_carbon_dict(
    mol_pred: Dict[str, Any],
    repeat_units: Optional[List[Dict[str, Any]]] = None,
    position_variations: Optional[List[Dict[str, Any]]] = None,
    attachment_points: Optional[List[Dict[str, Any]]] = None,
    image_id: str = "",
    expand_position_variations: bool = True,
    image_size: Optional[Tuple[int, int]] = None,
) -> Dict[str, Any]:
    """Convert MarkushReco predictions into MolRecBench-Wild CARBON format dictionary.

    :param mol_pred: Prediction dictionary containing 'atoms' and 'bonds'
    :param repeat_units: Repeat units list (from extract_repeat_units / _process_subscript_ocr)
    :param position_variations: Position variations list (from extract_position_variations)
    :param attachment_points: Attachment points list (from _match_attach_polygons_to_terminal_carbons)
    :param image_id: Sample identifier (e.g. "10.1002_anie...jpg")
    :param expand_position_variations: If True, expands variation groups with Greek locants to candidate ring atoms
    :param image_size: (width, height). Restores coordinates to isotropic pixel space
        so radial outward positioning of variation pseudo-atoms maintains correct proportions
        on non-square images.
    :return: CARBON format dictionary
    """
    raw_atoms = mol_pred.get("atoms", []) if mol_pred else []
    raw_bonds = mol_pred.get("bonds", []) if mol_pred else []

    _W = float(image_size[0]) if image_size else 1.0
    _H = float(image_size[1]) if image_size else 1.0

    def _atom_px(index: int) -> Tuple[float, float]:
        """Atom coordinates -> (pixel_x, pixel_y); falls back to normalized coordinates if image_size is None."""
        if index < 0 or index >= len(raw_atoms):
            return 0.0, 0.0
        a = raw_atoms[index]
        return float(a.get("x", 0.0)) * _W, float(a.get("y", 0.0)) * _H

    # 1. Attachment point absorption (MolRecBench records attachments as attributes on real scaffold atoms)
    absorbed_attach_map: Dict[int, int] = {}
    if attachment_points:
        for idx_order, ap in enumerate(attachment_points, start=1):
            idx = ap.get("atom_idx")
            if idx is not None and 0 <= idx < len(raw_atoms):
                absorbed_attach_map[int(idx)] = idx_order

    removed_atom_indices: set[int] = set()

    # Pseudo-atom set to absorb must be fixed once: neighbors written back to absorbed_attach_map
    # must never re-enter set, preventing chain-deletion of real atoms (e.g. -O-[_AP]).
    marker_indices = sorted({
        idx for idx, a in enumerate(raw_atoms)
        if _is_attach_marker(a.get("atom_symbol", "")) or a.get("attachment_point") is True
    } | set(absorbed_attach_map))

    _next_ordinal = max(absorbed_attach_map.values()) if absorbed_attach_map else 0
    for idx in marker_indices:
        # Locate connected real atom neighbors
        real_neighbors = []
        for b in raw_bonds:
            if "endpoint_atoms" in b:
                u, v = b["endpoint_atoms"]
            else:
                u, v = b.get("source"), b.get("target")
            if u is None or v is None:
                continue
            try:
                u, v = int(u), int(v)
            except (ValueError, TypeError):
                continue
            if u == idx and v != idx and v < len(raw_atoms) and not _is_attach_marker(raw_atoms[v].get("atom_symbol", "")):
                real_neighbors.append(v)
            elif v == idx and u != idx and u < len(raw_atoms) and not _is_attach_marker(raw_atoms[u].get("atom_symbol", "")):
                real_neighbors.append(u)

        if len(real_neighbors) == 1 and real_neighbors[0] not in removed_atom_indices:
            nbr = real_neighbors[0]
            removed_atom_indices.add(idx)
            if nbr not in absorbed_attach_map:
                assigned = absorbed_attach_map.get(idx)
                if assigned is None:
                    _next_ordinal += 1
                    assigned = _next_ordinal
                absorbed_attach_map[nbr] = assigned

    # 2. Analyze uncertain position variations (delegated to carbon_expansion module)
    expanded_additions, extra_atoms, extra_bonds = expand_position_variations_for_carbon(
        raw_atoms=raw_atoms,
        raw_bonds=raw_bonds,
        position_variations=position_variations,
        expand_position_variations=expand_position_variations,
        removed_atom_indices=removed_atom_indices,
        _W=_W,
        _H=_H,
        image_size=image_size,
    )

    # 3. Extract and re-index base atoms (filtering removed_atom_indices)
    old_to_new: Dict[int, int] = {}
    symbols: List[str] = []
    charges: List[Optional[int]] = []
    radicals: List[Optional[int]] = []
    valences: List[Optional[int]] = []
    isotopes: List[Optional[int]] = []
    attach_points: List[Optional[int]] = []
    coords: List[List[float]] = []

    for i, a in enumerate(raw_atoms):
        if i in removed_atom_indices:
            continue
        old_to_new[i] = len(symbols)
        sym = a.get("atom_symbol", "C")
        if _is_attach_marker(sym):
            sym = "C"

        symbols.append(_format_symbol_for_carbon(sym))
        attach_points.append(absorbed_attach_map.get(i))

        charge = a.get("charge")
        charges.append(int(charge) if charge is not None and charge != 0 else None)
        radicals.append(a.get("radical"))
        valences.append(a.get("valence"))
        isotopes.append(a.get("isotope"))

        x, y = _atom_px(i)
        coords.append([round(x, 4), round(y, 4)])

    # 4. Construct base covalent bonds
    bonds_list: List[List[int]] = []
    existing_edges = set()

    for b in raw_bonds:
        if "endpoint_atoms" in b:
            u, v = b["endpoint_atoms"]
        else:
            u, v = b.get("source"), b.get("target")
        if u is None or v is None:
            continue
        try:
            u, v = int(u), int(v)
        except (ValueError, TypeError):
            continue

        if u in removed_atom_indices or v in removed_atom_indices:
            continue
        if u not in old_to_new or v not in old_to_new or u == v:
            continue

        u_new, v_new = old_to_new[u], old_to_new[v]
        bond_type_int = _normalize_bond_type(b.get("bond_type", 1))
        edge_key = (min(u_new, v_new), max(u_new, v_new))
        if edge_key not in existing_edges:
            existing_edges.add(edge_key)
            bonds_list.append([u_new, v_new, bond_type_int])

    # 5. Add expanded position variation pseudo-atoms and connecting bonds
    for sym_greek, target_r_old, ring_old in expanded_additions:
        if target_r_old not in old_to_new:
            continue
        target_r_new = old_to_new[target_r_old]
        new_atom_idx = len(symbols)
        symbols.append(sym_greek)
        charges.append(None)
        radicals.append(None)
        valences.append(None)
        isotopes.append(None)
        attach_points.append(None)

        # Position variation pseudo-atoms must be placed outside the ring (radially outward),
        # preventing overlap on ring atoms.
        ra_coord = _radial_outward_coord(
            _atom_px(target_r_old),
            [_atom_px(r) for r in (ring_old or [])],
        )
        coords.append([round(ra_coord[0], 4), round(ra_coord[1], 4)])

        edge_key = (min(new_atom_idx, target_r_new), max(new_atom_idx, target_r_new))
        if edge_key not in existing_edges:
            existing_edges.add(edge_key)
            bonds_list.append([new_atom_idx, target_r_new, 1])

    # 6. Add wildcard node [?] (from concrete functional group variation)
    extra_base_idx = len(symbols)
    for ex_a in extra_atoms:
        symbols.append(ex_a["symbol"])
        charges.append(None)
        radicals.append(None)
        valences.append(None)
        isotopes.append(None)
        attach_points.append(None)
        coords.append(ex_a.get("coord", [0.0, 0.0]))

    for old_u, ex_offset, bt in extra_bonds:
        if old_u in old_to_new:
            u_new = old_to_new[old_u]
            v_new = extra_base_idx + ex_offset
            edge_key = (min(u_new, v_new), max(u_new, v_new))
            if edge_key not in existing_edges:
                existing_edges.add(edge_key)
                bonds_list.append([u_new, v_new, bt])

    # 7. Construct repeat unit brackets (mapped to re-indexed atoms)
    brackets_list: List[Dict[str, Any]] = []
    if repeat_units:
        for unit in repeat_units:
            atoms_inside = unit.get("inside_atoms") or unit.get("atoms") or []
            valid_inside = [
                old_to_new[int(idx)]
                for idx in atoms_inside
                if isinstance(idx, (int, str)) and str(idx).isdigit() and int(idx) in old_to_new
            ]
            if not valid_inside:
                continue

            alias = str(unit.get("subscript_label") or unit.get("alias") or "n").strip()
            if not alias:
                alias = "n"

            bracket_entry: Dict[str, Any] = {
                "alias": alias,
                "atoms": sorted(set(valid_inside)),
            }
            if "display_rects" in unit:
                bracket_entry["display_rects"] = unit["display_rects"]
            brackets_list.append(bracket_entry)

    return {
        "id": image_id,
        "symbols": symbols,
        "charges": charges,
        "radicals": radicals,
        "valences": valences,
        "isotopes": isotopes,
        "attach_points": attach_points,
        "coords": coords,
        "bonds": bonds_list,
        "brackets": brackets_list,
    }


def mol_pred_to_smiles_record(
    cxsmi: str,
    carbon_dict: Optional[Dict[str, Any]] = None,
    image_id: str = "",
) -> Dict[str, str]:
    """Convert pipeline results to MolRecBench-Wild SMILES track format.

    Uses canonical SMILES without CXSMILES extensions, falling back to carbon_to_smiles if empty.
    """
    clean_smiles = ""
    if cxsmi and not cxsmi.startswith("ERROR"):
        clean_smiles = cxsmi.split("|")[0].strip()

    if not clean_smiles and carbon_dict:
        try:
            from evaluate.utils import carbon_to_smiles  # type: ignore
            clean_smiles = carbon_to_smiles(carbon_dict)
        except Exception:
            clean_smiles = ""

    return {
        "id": image_id,
        "smiles": clean_smiles or "",
    }
