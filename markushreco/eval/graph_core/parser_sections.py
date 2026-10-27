#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Section parsers for CXSMILES extensions ($...$, atomProp, m, Sg, stereo, f, LN)."""

from __future__ import annotations

import re
from typing import Any

from rdkit import Chem

from markushreco.eval import common
from markushreco.eval.graph_core.schemas import (
    BondStereoSection,
    ComponentGroup,
    LinkNodeSection,
    MSection,
    ParsedMarkushGraph,
    SGroupSection,
)
from markushreco.eval.graph_core.smiles_bonds import _smiles_bond_atom_pairs_in_cx_order

_R_TAG = common.RE_R_TAG
_MARKER_BASE = 9000
_BOND_STEREO_MARKERS: tuple[str, ...] = ("c:", "t:", "ctu:")
_BOND_STEREO_MARKER_RE = re.compile(r"ctu:|c:|t:")
_MOLPARSER_CONNECTION_POINT_PROP = "molparserConnectionPoint"


def _replace_r_tags_with_markers(core: str) -> tuple[str, dict[int, str]]:
    marker_to_label: dict[int, str] = {}
    next_marker = _MARKER_BASE

    def replace_label(label: str) -> str:
        nonlocal next_marker
        marker = next_marker
        next_marker += 1
        marker_to_label[marker] = label.strip()
        return f"[*:{marker}]"

    def replace_r_tag(match: re.Match[str]) -> str:
        return replace_label(match.group(1))

    marked = _R_TAG.sub(replace_r_tag, core)
    marked = re.sub(r"\[Ar\]", lambda _match: replace_label("Ar"), marked)
    return marked, marker_to_label


def _dollar_labels(sections: list[str]) -> tuple[dict[int, str], int]:
    for section in sections:
        if section.startswith("$") and section.endswith("$"):
            labels = section[1:-1].split(";")
            while labels and not labels[-1].strip():
                labels.pop()
            return (
                {idx: label.strip() for idx, label in enumerate(labels) if label.strip()},
                len(labels),
            )
    return {}, 0


def _atom_prop_labels(sections: list[str]) -> dict[int, str]:
    labels: dict[int, str] = {}
    for section in sections:
        if not section.startswith("atomProp:"):
            continue
        for entry in section.removeprefix("atomProp:").split(":"):
            try:
                atom_idx_text, prop, value = entry.split(".", 2)
                atom_idx = int(atom_idx_text)
            except ValueError:
                continue
            if prop == "dummyLabel" and value.strip():
                labels[atom_idx] = value.strip()
    return labels


def _atom_prop_connection_points(sections: list[str]) -> tuple[int, ...]:
    connection_points = []
    for section in sections:
        if not section.startswith("atomProp:"):
            continue
        for entry in section.removeprefix("atomProp:").split(":"):
            try:
                atom_idx_text, prop, value = entry.split(".", 2)
                atom_idx = int(atom_idx_text)
            except ValueError:
                continue
            if prop == _MOLPARSER_CONNECTION_POINT_PROP and value.strip() not in {
                "",
                "0",
                "false",
                "False",
            }:
                connection_points.append(atom_idx)
    return tuple(connection_points)


def _bind_atom_label(
    parsed: ParsedMarkushGraph,
    atom_labels: dict[int, str],
    atom_idx: int,
    label: str,
) -> None:
    existing = atom_labels.get(atom_idx)
    if existing is not None and existing != label:
        parsed.error = f"conflicting atom labels for atom {atom_idx}: {existing!r} vs {label!r}"
        return
    atom_labels[atom_idx] = label


def _parse_int_list(text: str, separator: str) -> list[int]:
    if not text:
        return []
    return [int(part) for part in text.split(separator) if part != ""]


def _parse_m_section(section: str) -> MSection | None:
    parts = section.split(":")
    if len(parts) < 3:
        return None
    try:
        connector = int(parts[1])
        atoms = frozenset(_parse_int_list(parts[2], "."))
    except ValueError:
        return None
    return MSection(connector=connector, atoms=atoms)


def _parse_sgroup_section(section: str) -> SGroupSection | None:
    parts = section.rstrip(",").split(":")
    while parts and parts[-1] == "":
        parts.pop()
    if len(parts) < 3:
        return None
    try:
        atoms = frozenset(_parse_int_list(parts[2], ","))
    except ValueError:
        return None
    return SGroupSection(kind=parts[1], atoms=atoms, fields=tuple(parts[3:]))


def _cx_bond_index_to_atom_pair(marked_core: str, mol: Any) -> dict[int, tuple[int, int]]:
    mapping: dict[int, tuple[int, int]] = {}
    for cx_idx, (begin, end) in enumerate(_smiles_bond_atom_pairs_in_cx_order(marked_core)):
        if begin >= mol.GetNumAtoms() or end >= mol.GetNumAtoms():
            continue
        bond = mol.GetBondBetweenAtoms(begin, end)
        if bond is not None:
            mapping[cx_idx] = (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
    return mapping


def _parse_bond_stereo_sections(
    parsed: ParsedMarkushGraph,
    sections: list[str],
    marked_core: str,
) -> tuple[BondStereoSection, ...]:
    assert parsed.mol is not None
    cx_to_pair = _cx_bond_index_to_atom_pair(marked_core, parsed.mol)
    result: list[BondStereoSection] = []
    for section in sections:
        matches = list(_BOND_STEREO_MARKER_RE.finditer(section))
        if not matches or matches[0].start() != 0:
            continue
        for idx, match in enumerate(matches):
            marker = match.group(0)
            kind = marker[:-1]
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(section)
            values = section[match.end() : end].strip(",")
            for token in values.replace(".", ",").split(","):
                token = token.strip()
                if not token:
                    continue
                try:
                    cx_bond_idx = int(token)
                except ValueError:
                    parsed.error = f"malformed {marker} bond index: {token!r}"
                    return ()
                pair = cx_to_pair.get(cx_bond_idx)
                if pair is None:
                    parsed.error = f"{marker} bond index {cx_bond_idx} out of range"
                    return ()
                result.append(BondStereoSection(kind=kind, begin=pair[0], end=pair[1]))
    return tuple(result)


def _core_bond_stereo_sections(mol: Any) -> tuple[BondStereoSection, ...]:
    result: list[BondStereoSection] = []
    for bond in mol.GetBonds():
        stereo = bond.GetStereo()
        if stereo == Chem.rdchem.BondStereo.STEREOE:
            kind = "t"
        elif stereo == Chem.rdchem.BondStereo.STEREOZ:
            kind = "c"
        else:
            continue
        result.append(
            BondStereoSection(
                kind=kind,
                begin=bond.GetBeginAtomIdx(),
                end=bond.GetEndAtomIdx(),
            )
        )
    return tuple(result)


def _parse_component_groups(
    parsed: ParsedMarkushGraph,
    sections: list[str],
) -> tuple[ComponentGroup, ...]:
    assert parsed.mol is not None
    fragments = [frozenset(indices) for indices in Chem.GetMolFrags(parsed.mol)]
    groups: list[ComponentGroup] = []
    for section in sections:
        if not section.startswith("f:"):
            continue
        payload = section.removeprefix("f:")
        for group_text in payload.split(","):
            component_sets: list[frozenset[int]] = []
            for token in group_text.split("."):
                token = token.strip()
                if not token:
                    continue
                try:
                    component_idx = int(token)
                except ValueError:
                    parsed.error = f"malformed f component index: {token!r}"
                    return ()
                if component_idx < 0 or component_idx >= len(fragments):
                    parsed.error = f"f component index {component_idx} out of range"
                    return ()
                component_sets.append(fragments[component_idx])
            if not component_sets:
                parsed.error = "empty f component group"
                return ()
            groups.append(
                ComponentGroup(
                    components=tuple(sorted(component_sets, key=lambda atoms: tuple(sorted(atoms))))
                )
            )
    return tuple(groups)


def _parse_link_nodes(sections: list[str]) -> tuple[LinkNodeSection, ...]:
    result: list[LinkNodeSection] = []
    for section in sections:
        if not section.startswith("LN:"):
            continue
        parts = section.removeprefix("LN:").split(":", 1)
        if len(parts) != 2:
            return (LinkNodeSection(center=-1, bounds=(-1, -1)),)
        try:
            center = int(parts[0])
            values = [int(token) for token in parts[1].split(".") if token != ""]
        except ValueError:
            return (LinkNodeSection(center=-1, bounds=(-1, -1)),)
        if len(values) < 2:
            return (LinkNodeSection(center=-1, bounds=(-1, -1)),)
        result.append(
            LinkNodeSection(
                center=center,
                bounds=(values[0], values[1]),
                outer_atoms=tuple(values[2:]),
            )
        )
    return tuple(result)


__all__ = [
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
]
