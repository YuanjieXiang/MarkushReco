#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Signatures and extension feature comparison for Markush graphs."""

from __future__ import annotations

import re
from typing import Any

from rdkit import Chem

from markushreco.eval.graph_core.schemas import (
    BondStereoSection,
    ComponentGroup,
    LinkNodeSection,
    MSection,
    ParsedMarkushGraph,
    SGroupSection,
)

_NUMERIC_INDEX_FIELD = re.compile(r"\d+(?:[,.]\d+)*")


def _map_numeric_field(field: str, mapping: dict[int, int]) -> str:
    if not _NUMERIC_INDEX_FIELD.fullmatch(field):
        return field
    if "," in field:
        sep = ","
    elif "." in field:
        sep = "."
    else:
        sep = ""
    values = re.split(r"[,.]", field)
    if any(int(value) not in mapping for value in values if value != ""):
        return field
    mapped = [str(mapping[int(value)]) for value in values if value != ""]
    return sep.join(mapped) if sep else mapped[0]


def _m_signature(sections: tuple[MSection, ...], mapping: dict[int, int]) -> tuple[Any, ...]:
    return tuple(
        sorted(
            (
                mapping[section.connector],
                tuple(sorted(mapping[idx] for idx in section.atoms)),
            )
            for section in sections
        )
    )


def _sg_signature(sections: tuple[SGroupSection, ...], mapping: dict[int, int]) -> tuple[Any, ...]:
    def mapped_fields(section: SGroupSection) -> tuple[str, ...]:
        values = []
        for idx, raw_field in enumerate(section.fields):
            values.append(_map_numeric_field(raw_field, mapping) if idx >= 2 else raw_field)
        return tuple(values)

    return tuple(
        sorted(
            (
                section.kind,
                tuple(sorted(mapping[idx] for idx in section.atoms)),
                mapped_fields(section),
            )
            for section in sections
        )
    )


def _bond_stereo_signature(
    sections: tuple[BondStereoSection, ...],
    mapping: dict[int, int],
) -> tuple[Any, ...]:
    return tuple(
        sorted(
            (
                section.kind,
                tuple(sorted((mapping[section.begin], mapping[section.end]))),
            )
            for section in sections
        )
    )


def _effective_bond_stereo_sections(
    parsed: ParsedMarkushGraph,
    *,
    use_core_fallback: bool,
) -> tuple[BondStereoSection, ...]:
    sections = list(parsed.bond_stereo_sections)
    if use_core_fallback:
        explicit_pairs = {
            tuple(sorted((section.begin, section.end))) for section in parsed.bond_stereo_sections
        }
        sections.extend(
            section
            for section in parsed.core_bond_stereo_sections
            if tuple(sorted((section.begin, section.end))) not in explicit_pairs
        )
    return tuple(sections)


def _component_group_signature(
    groups: tuple[ComponentGroup, ...],
    mapping: dict[int, int],
) -> tuple[Any, ...]:
    return tuple(
        sorted(
            tuple(
                sorted(
                    tuple(sorted(mapping[idx] for idx in component))
                    for component in group.components
                )
            )
            for group in groups
        )
    )


def _link_node_signature(
    sections: tuple[LinkNodeSection, ...],
    mapping: dict[int, int],
) -> tuple[Any, ...]:
    return tuple(
        sorted(
            (
                mapping[section.center],
                section.bounds,
                tuple(sorted(mapping[idx] for idx in section.outer_atoms)),
            )
            for section in sections
        )
    )


def _numeric_field_references_atom(field: str, atom_idx: int) -> bool:
    if not _NUMERIC_INDEX_FIELD.fullmatch(field):
        return False
    return any(int(value) == atom_idx for value in re.split(r"[,.]", field) if value != "")


def _removable_explicit_hydrogen_atoms(parsed: ParsedMarkushGraph) -> frozenset[int]:
    """Return explicit H atoms safe to collapse into ordinary implicit H counts."""
    assert parsed.mol is not None
    explicit_h = {atom.GetIdx() for atom in parsed.mol.GetAtoms() if atom.GetAtomicNum() == 1}
    if not explicit_h:
        return frozenset()

    m_atoms = {section.connector for section in parsed.m_sections}
    for section in parsed.m_sections:
        m_atoms.update(section.atoms)
    connection_points = set(parsed.connection_points)
    link_node_atoms = {section.center for section in parsed.link_nodes}
    for section in parsed.link_nodes:
        link_node_atoms.update(section.outer_atoms)
    bond_stereo_atoms = {
        idx
        for section in (*parsed.bond_stereo_sections, *parsed.core_bond_stereo_sections)
        for idx in (section.begin, section.end)
    }

    removable: set[int] = set()
    for atom_idx in explicit_h:
        atom = parsed.mol.GetAtomWithIdx(atom_idx)
        if (
            atom.GetIsotope() != 0
            or atom.GetFormalCharge() != 0
            or atom.GetDegree() != 1
            or parsed.atom_labels.get(atom_idx)
            or atom_idx in m_atoms
            or atom_idx in connection_points
            or atom_idx in link_node_atoms
            or atom_idx in bond_stereo_atoms
        ):
            continue

        neighbor_idx = atom.GetNeighbors()[0].GetIdx()
        valid_sgroup_membership = True
        for section in parsed.sg_sections:
            if atom_idx not in section.atoms:
                continue
            if neighbor_idx not in section.atoms:
                valid_sgroup_membership = False
                break
            if any(_numeric_field_references_atom(field, atom_idx) for field in section.fields):
                valid_sgroup_membership = False
                break
        if valid_sgroup_membership:
            removable.add(atom_idx)
    return frozenset(removable)


def _without_removable_explicit_hydrogens(parsed: ParsedMarkushGraph) -> ParsedMarkushGraph:
    """Return a parsed graph with ordinary explicit H atoms folded into neighbors."""
    if not parsed.valid or parsed.mol is None:
        return parsed

    removable_h = _removable_explicit_hydrogen_atoms(parsed)
    if not removable_h:
        return parsed

    explicit_h = {atom.GetIdx() for atom in parsed.mol.GetAtoms() if atom.GetAtomicNum() == 1}
    if explicit_h - removable_h:
        return parsed

    mol = Chem.Mol(parsed.mol)
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(atom.GetIdx() + 1)
    try:
        normalized_mol = Chem.RemoveHs(mol)
    except Exception:
        return parsed

    old_to_new: dict[int, int] = {}
    for atom in normalized_mol.GetAtoms():
        marker = atom.GetAtomMapNum()
        if marker <= 0:
            return parsed
        old_to_new[marker - 1] = atom.GetIdx()
        atom.SetAtomMapNum(0)

    removed_by_rdkit = set(range(parsed.mol.GetNumAtoms())) - set(old_to_new)
    if removed_by_rdkit != set(removable_h):
        return parsed

    def remap_atom_set(indices: frozenset[int]) -> frozenset[int]:
        return frozenset(old_to_new[idx] for idx in indices if idx in old_to_new)

    remapped_sgroups = tuple(
        SGroupSection(section.kind, remap_atom_set(section.atoms), section.fields)
        for section in parsed.sg_sections
        if remap_atom_set(section.atoms)
    )
    remapped_component_groups = tuple(
        ComponentGroup(
            tuple(
                component
                for component in (remap_atom_set(component) for component in group.components)
                if component
            )
        )
        for group in parsed.component_groups
    )

    return ParsedMarkushGraph(
        raw=parsed.raw,
        core=parsed.core,
        extension=parsed.extension,
        mol=normalized_mol,
        atom_labels={old_to_new[idx]: label for idx, label in parsed.atom_labels.items()},
        connection_points=tuple(old_to_new[idx] for idx in parsed.connection_points),
        m_sections=tuple(
            MSection(
                old_to_new[section.connector],
                frozenset(old_to_new[idx] for idx in section.atoms),
            )
            for section in parsed.m_sections
        ),
        sg_sections=remapped_sgroups,
        bond_stereo_sections=tuple(
            BondStereoSection(section.kind, old_to_new[section.begin], old_to_new[section.end])
            for section in parsed.bond_stereo_sections
        ),
        core_bond_stereo_sections=tuple(
            BondStereoSection(section.kind, old_to_new[section.begin], old_to_new[section.end])
            for section in parsed.core_bond_stereo_sections
        ),
        component_groups=remapped_component_groups,
        link_nodes=tuple(
            LinkNodeSection(
                old_to_new[section.center],
                section.bounds,
                tuple(old_to_new[idx] for idx in section.outer_atoms),
            )
            for section in parsed.link_nodes
        ),
        valid=True,
    )


def _extension_features_match(
    gt: ParsedMarkushGraph,
    pred: ParsedMarkushGraph,
    gt_to_pred: dict[int, int],
) -> bool:
    assert pred.mol is not None
    identity = {idx: idx for idx in range(pred.mol.GetNumAtoms())}
    use_core_bond_stereo = bool(gt.bond_stereo_sections or pred.bond_stereo_sections)
    return (
        _m_signature(gt.m_sections, gt_to_pred) == _m_signature(pred.m_sections, identity)
        and _sg_signature(gt.sg_sections, gt_to_pred) == _sg_signature(pred.sg_sections, identity)
        and _bond_stereo_signature(
            _effective_bond_stereo_sections(
                gt,
                use_core_fallback=use_core_bond_stereo,
            ),
            gt_to_pred,
        )
        == _bond_stereo_signature(
            _effective_bond_stereo_sections(
                pred,
                use_core_fallback=use_core_bond_stereo,
            ),
            identity,
        )
        and _component_group_signature(gt.component_groups, gt_to_pred)
        == _component_group_signature(pred.component_groups, identity)
        and _link_node_signature(gt.link_nodes, gt_to_pred)
        == _link_node_signature(pred.link_nodes, identity)
    )


__all__ = [
    "_NUMERIC_INDEX_FIELD",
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
