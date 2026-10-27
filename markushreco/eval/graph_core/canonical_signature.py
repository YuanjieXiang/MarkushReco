#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonical signature serialization for mapped Markush graphs."""

from __future__ import annotations

from rdkit import Chem

from markushreco.eval.graph_core.features import _bond_feature, _node_feature
from markushreco.eval.graph_core.schemas import ParsedMarkushGraph
from markushreco.eval.graph_core.signatures import (
    _bond_stereo_signature,
    _component_group_signature,
    _effective_bond_stereo_sections,
    _link_node_signature,
    _m_signature,
    _sg_signature,
)


def _signature_for_mapping(
    parsed: ParsedMarkushGraph,
    old_to_canonical: dict[int, int],
    *,
    include_stereo: bool,
    use_core_bond_stereo_fallback: bool = False,
) -> str:
    """Serialize one complete atom labeling into a comparable signature."""
    assert parsed.mol is not None
    n_atoms = parsed.mol.GetNumAtoms()
    atoms_by_canonical = [0] * n_atoms
    for old_idx, canonical_idx in old_to_canonical.items():
        atoms_by_canonical[canonical_idx] = old_idx

    atom_entries = tuple(
        _node_feature(parsed, old_idx, include_stereo=include_stereo)
        for old_idx in atoms_by_canonical
    )
    bond_entries = []
    for bond in parsed.mol.GetBonds():
        begin = old_to_canonical[bond.GetBeginAtomIdx()]
        end = old_to_canonical[bond.GetEndAtomIdx()]
        bond_entries.append(
            (
                min(begin, end),
                max(begin, end),
                _bond_feature(bond, include_stereo=include_stereo),
            )
        )
    fragment_entries = tuple(
        sorted(
            tuple(sorted(old_to_canonical[idx] for idx in fragment))
            for fragment in Chem.GetMolFrags(parsed.mol)
        )
    )
    payload = (
        "markush-canonical-v1",
        atom_entries,
        tuple(sorted(bond_entries)),
        fragment_entries,
        _m_signature(parsed.m_sections, old_to_canonical),
        _sg_signature(parsed.sg_sections, old_to_canonical),
        _bond_stereo_signature(
            _effective_bond_stereo_sections(
                parsed,
                use_core_fallback=use_core_bond_stereo_fallback,
            ),
            old_to_canonical,
        ),
        _component_group_signature(parsed.component_groups, old_to_canonical),
        _link_node_signature(parsed.link_nodes, old_to_canonical),
    )
    return repr(payload)


__all__ = ["_signature_for_mapping"]
