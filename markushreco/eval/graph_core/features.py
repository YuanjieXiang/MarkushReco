#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Topological atom and bond features and invariants for Markush graph matching."""

from __future__ import annotations

from typing import Any

from markushreco.eval.graph_core.schemas import ParsedMarkushGraph
from markushreco.eval.graph_core.signatures import (
    _NUMERIC_INDEX_FIELD,
    _bond_stereo_signature,
    _component_group_signature,
    _effective_bond_stereo_sections,
    _extension_features_match,
    _link_node_signature,
    _m_signature,
    _map_numeric_field,
    _numeric_field_references_atom,
    _removable_explicit_hydrogen_atoms,
    _sg_signature,
    _without_removable_explicit_hydrogens,
)


def _atom_feature(
    parsed: ParsedMarkushGraph, atom_idx: int, *, include_stereo: bool
) -> tuple[Any, ...]:
    assert parsed.mol is not None
    atom = parsed.mol.GetAtomWithIdx(atom_idx)
    chiral = str(atom.GetChiralTag()) if include_stereo else ""
    label = parsed.atom_labels.get(atom_idx, "")

    if label:
        # In a Markush graph, a labeled atom's elemental identity is its label.
        # Placeholder atomic numbers (6 for C, 0 for *) and implicit hydrogens
        # added by RDKit to placeholder C are unified under the label.
        atomic_num = 0
        h_count = 0
    else:
        # An unlabeled degree-1 stick anchor for an m: section (e.g. *C vs CC with m:0:...)
        # is an attachment anchor point, whether serialized as '*' (0) or 'C' (6).
        is_m_stick_anchor = False
        for sec in parsed.m_sections:
            if sec.connector == atom_idx and atom.GetDegree() == 1 and atom.GetAtomicNum() in (0, 6):
                is_m_stick_anchor = True
                break
        if is_m_stick_anchor:
            atomic_num = 0
            h_count = 0
        else:
            atomic_num = atom.GetAtomicNum()
            h_count = atom.GetTotalNumHs()

    return (
        atomic_num,
        atom.GetIsAromatic(),
        atom.GetFormalCharge(),
        atom.GetIsotope(),
        h_count,
        chiral,
        label,
    )


def _bond_feature(bond: Any, *, include_stereo: bool) -> tuple[Any, ...]:
    stereo = str(bond.GetStereo()) if include_stereo else ""
    return (
        str(bond.GetBondType()),
        bond.GetIsAromatic(),
        bond.GetIsConjugated(),
        stereo,
    )


def _annotation_invariant(parsed: ParsedMarkushGraph, atom_idx: int) -> tuple[Any, ...]:
    """Return local Markush annotation roles safe for isomorphism pruning."""
    pieces = []
    for section in parsed.m_sections:
        roles = []
        if atom_idx == section.connector:
            roles.append("connector")
        if atom_idx in section.atoms:
            roles.append("member")
        if roles:
            pieces.append(("m", tuple(roles), len(section.atoms)))
    if atom_idx in parsed.connection_points:
        pieces.append(("connection_point",))
    for section in parsed.sg_sections:
        if atom_idx not in section.atoms:
            continue
        stable_fields = tuple(
            field
            for idx, field in enumerate(section.fields)
            if idx < 2 or not _NUMERIC_INDEX_FIELD.fullmatch(field)
        )
        pieces.append(("Sg", section.kind, len(section.atoms), stable_fields))
    for group in parsed.component_groups:
        for component in group.components:
            if atom_idx in component:
                pieces.append(("f", len(component), len(group.components)))
                break
    for section in parsed.link_nodes:
        roles = []
        if atom_idx == section.center:
            roles.append("center")
        if atom_idx in section.outer_atoms:
            roles.append("outer")
        if roles:
            pieces.append(("LN", tuple(roles), section.bounds, len(section.outer_atoms)))
    return tuple(sorted(pieces))


def _node_feature(
    parsed: ParsedMarkushGraph, atom_idx: int, *, include_stereo: bool
) -> tuple[Any, ...]:
    return (
        _atom_feature(parsed, atom_idx, include_stereo=include_stereo),
        _annotation_invariant(parsed, atom_idx),
    )


def _neighbor_signature(
    parsed: ParsedMarkushGraph, atom_idx: int, *, include_stereo: bool
) -> tuple[Any, ...]:
    assert parsed.mol is not None
    atom = parsed.mol.GetAtomWithIdx(atom_idx)
    pieces = []
    for bond in atom.GetBonds():
        other_idx = bond.GetOtherAtomIdx(atom_idx)
        pieces.append(
            (
                _bond_feature(bond, include_stereo=include_stereo),
                _node_feature(parsed, other_idx, include_stereo=include_stereo),
            )
        )
    return tuple(sorted(pieces))


__all__ = [
    "_atom_feature",
    "_bond_feature",
    "_annotation_invariant",
    "_node_feature",
    "_neighbor_signature",
    "_map_numeric_field",
    "_m_signature",
    "_sg_signature",
    "_bond_stereo_signature",
    "_effective_bond_stereo_sections",
    "_component_group_signature",
    "_link_node_signature",
    "_numeric_field_references_atom",
    "_removable_explicit_hydrogen_atoms",
    "_without_removable_explicit_hydrogens",
    "_extension_features_match",
]
