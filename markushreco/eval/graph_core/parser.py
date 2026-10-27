#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CXSMILES parsing and label binding into ParsedMarkushGraph."""

from __future__ import annotations

from typing import Any

from rdkit import Chem

from markushreco.eval import common
from markushreco.eval.graph_core.parser_sections import (
    _BOND_STEREO_MARKER_RE,
    _MARKER_BASE,
    _MOLPARSER_CONNECTION_POINT_PROP,
    _R_TAG,
    _atom_prop_connection_points,
    _atom_prop_labels,
    _bind_atom_label,
    _core_bond_stereo_sections,
    _cx_bond_index_to_atom_pair,
    _dollar_labels,
    _parse_bond_stereo_sections,
    _parse_component_groups,
    _parse_int_list,
    _parse_link_nodes,
    _parse_m_section,
    _parse_sgroup_section,
    _replace_r_tags_with_markers,
)
from markushreco.eval.graph_core.schemas import ParsedMarkushGraph
from markushreco.eval.graph_core.smiles_bonds import (
    _SMILES_BOND_TOKENS,
    _read_ring_number,
    _read_smiles_atom,
    _smiles_bond_atom_pairs_in_cx_order,
)


def networkx_available() -> bool:
    """Return whether the optional NetworkX VF2 backend can be imported."""
    try:
        import networkx  # noqa: F401
    except ImportError:
        return False
    return True


def split_cxsmiles(cxsmiles: str) -> tuple[str, str]:
    """Split standard or optimized CXSMILES into ``(core, extension)``."""
    value = (cxsmiles or "").strip()
    if "|" not in value:
        return value, ""
    core, rest = value.split("|", 1)
    if "|" in rest:
        rest = rest.rsplit("|", 1)[0]
    return core.strip(), rest.strip()


def split_extension_sections(extension: str) -> list[str]:
    """Split CXSMILES extension sections without splitting Sg atom lists."""
    return [marker + payload for marker, payload in common.parse_extension_sections(extension)]


def _validate_indices(
    parsed: ParsedMarkushGraph,
    *,
    dollar_label_count: int | None = None,
) -> None:
    assert parsed.mol is not None
    n_atoms = parsed.mol.GetNumAtoms()
    if dollar_label_count is not None and dollar_label_count > n_atoms:
        parsed.error = f"$ atom-label section has {dollar_label_count} labels for {n_atoms} atoms"
        return
    for atom_idx in parsed.atom_labels:
        if atom_idx < 0 or atom_idx >= n_atoms:
            parsed.error = f"R label atom index {atom_idx} out of range for {n_atoms} atoms"
            return
    for section in parsed.m_sections:
        indices = {section.connector, *section.atoms}
        bad = [idx for idx in indices if idx < 0 or idx >= n_atoms]
        if bad:
            parsed.error = f"m section atom index {bad[0]} out of range for {n_atoms} atoms"
            return
    for atom_idx in parsed.connection_points:
        if atom_idx < 0 or atom_idx >= n_atoms:
            parsed.error = (
                f"connection point atom index {atom_idx} out of range for {n_atoms} atoms"
            )
            return
    for section in parsed.sg_sections:
        bad = [idx for idx in section.atoms if idx < 0 or idx >= n_atoms]
        if bad:
            parsed.error = f"Sg section atom index {bad[0]} out of range for {n_atoms} atoms"
            return
    for section in parsed.bond_stereo_sections:
        bad = [idx for idx in (section.begin, section.end) if idx < 0 or idx >= n_atoms]
        if bad:
            parsed.error = (
                f"{section.kind} bond atom index {bad[0]} out of range for {n_atoms} atoms"
            )
            return
    for group in parsed.component_groups:
        for component in group.components:
            bad = [idx for idx in component if idx < 0 or idx >= n_atoms]
            if bad:
                parsed.error = f"f component atom index {bad[0]} out of range for {n_atoms} atoms"
                return
    for section in parsed.link_nodes:
        indices = [section.center, *section.outer_atoms]
        bad = [idx for idx in indices if idx < 0 or idx >= n_atoms]
        if bad:
            parsed.error = f"LN atom index {bad[0]} out of range for {n_atoms} atoms"
            return


def parse_markush_graph(raw: Any, *, remove_stereo: bool = True) -> ParsedMarkushGraph:
    """Parse a Markush/CXSMILES string into a label-bound graph."""
    parsed = ParsedMarkushGraph(raw="" if raw is None else str(raw))
    if not isinstance(raw, str) or not raw.strip():
        parsed.error = "empty or non-string Markush value"
        return parsed

    cxsmiles, _stable = common.extract_cxsmiles_and_stable(raw, require_wrapper=False)
    if not cxsmiles:
        if "<markush" in raw.lower() or "<cxsmi" in raw.lower():
            parsed.error = "malformed Markush XML/CXSMILES wrapper"
            return parsed
        cxsmiles = raw.strip()

    core, extension = split_cxsmiles(cxsmiles)
    sections = split_extension_sections(extension)
    marked_core, marker_to_label = _replace_r_tags_with_markers(core)

    params = Chem.SmilesParserParams()
    params.removeHs = False
    params.strictCXSMILES = False
    try:
        mol = Chem.MolFromSmiles(marked_core, params)
    except Exception as exc:
        parsed.error = f"SMILES core does not parse: {exc}"
        return parsed
    if mol is None:
        parsed.error = "SMILES core does not parse"
        return parsed
    core_bond_stereo_sections = _core_bond_stereo_sections(mol)
    if remove_stereo:
        Chem.RemoveStereochemistry(mol)
        for bond in mol.GetBonds():
            bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)

    atom_labels: dict[int, str] = {}
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetIsotope(0)
        marker = atom.GetAtomMapNum()
        if marker in marker_to_label:
            _bind_atom_label(parsed, atom_labels, atom.GetIdx(), marker_to_label[marker])
            atom.SetAtomMapNum(0)
    if parsed.error:
        return parsed

    dollar_labels, dollar_label_count = _dollar_labels(sections)
    for atom_idx, label in dollar_labels.items():
        _bind_atom_label(parsed, atom_labels, atom_idx, label)
        if parsed.error:
            return parsed
    for atom_idx, label in _atom_prop_labels(sections).items():
        _bind_atom_label(parsed, atom_labels, atom_idx, label)
        if parsed.error:
            return parsed

    parsed.core = core
    parsed.extension = extension
    parsed.mol = mol
    parsed.atom_labels = atom_labels
    parsed.core_bond_stereo_sections = core_bond_stereo_sections
    parsed.connection_points = _atom_prop_connection_points(sections)
    parsed.m_sections = tuple(
        section
        for section in (_parse_m_section(item) for item in sections if item.startswith("m:"))
        if section is not None
    )
    parsed.sg_sections = tuple(
        section
        for section in (_parse_sgroup_section(item) for item in sections if item.startswith("Sg:"))
        if section is not None
    )
    parsed.bond_stereo_sections = _parse_bond_stereo_sections(parsed, sections, marked_core)
    if parsed.error:
        return parsed
    parsed.component_groups = _parse_component_groups(parsed, sections)
    if parsed.error:
        return parsed
    parsed.link_nodes = _parse_link_nodes(sections)

    _validate_indices(parsed, dollar_label_count=dollar_label_count or None)
    if parsed.error:
        return parsed
    parsed.valid = True
    return parsed


__all__ = [
    "networkx_available",
    "split_cxsmiles",
    "split_extension_sections",
    "_SMILES_BOND_TOKENS",
    "_read_ring_number",
    "_read_smiles_atom",
    "_smiles_bond_atom_pairs_in_cx_order",
    "_MARKER_BASE",
    "_R_TAG",
    "_MOLPARSER_CONNECTION_POINT_PROP",
    "_BOND_STEREO_MARKER_RE",
    "_replace_r_tags_with_markers",
    "_dollar_labels",
    "_atom_prop_labels",
    "_atom_prop_connection_points",
    "_bind_atom_label",
    "_parse_int_list",
    "_parse_m_section",
    "_parse_sgroup_section",
    "_cx_bond_index_to_atom_pair",
    "_parse_bond_stereo_sections",
    "_core_bond_stereo_sections",
    "_parse_component_groups",
    "_parse_link_nodes",
    "_validate_indices",
    "parse_markush_graph",
]
