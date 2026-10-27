#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SMILES parsing routines to determine bond atom pairs in CX textual order."""

from __future__ import annotations

_SMILES_BOND_TOKENS = set("-=#:$/\\~")


def _read_ring_number(smiles: str, pos: int) -> tuple[str | None, int]:
    if pos >= len(smiles):
        return None, pos
    if smiles[pos].isdigit():
        return smiles[pos], pos + 1
    if smiles[pos] == "%" and pos + 2 < len(smiles) and smiles[pos + 1 : pos + 3].isdigit():
        return smiles[pos + 1 : pos + 3], pos + 3
    return None, pos


def _read_smiles_atom(smiles: str, pos: int) -> tuple[bool, int]:
    if pos >= len(smiles):
        return False, pos
    char = smiles[pos]
    if char == "[":
        end = smiles.find("]", pos + 1)
        return (end != -1), (end + 1 if end != -1 else pos + 1)
    if char == "*":
        return True, pos + 1
    if smiles.startswith(("Cl", "Br"), pos):
        return True, pos + 2
    if char in "BCNOPSFIbcnops":
        return True, pos + 1
    return False, pos


def _smiles_bond_atom_pairs_in_cx_order(smiles_core: str) -> list[tuple[int, int]]:
    """Return bond atom pairs in CXSMILES textual bond-index order."""
    pairs: list[tuple[int, int]] = []
    branch_stack: list[int | None] = []
    ring_open: dict[str, tuple[int, str | None]] = {}
    current_atom: int | None = None
    next_atom_idx = 0
    pending_bond: str | None = None
    disconnected = True
    i = 0

    while i < len(smiles_core):
        char = smiles_core[i]

        if char.isspace():
            i += 1
            continue
        if char == ".":
            disconnected = True
            pending_bond = None
            i += 1
            continue
        if char == "(":
            branch_stack.append(current_atom)
            i += 1
            continue
        if char == ")":
            current_atom = branch_stack.pop() if branch_stack else current_atom
            pending_bond = None
            disconnected = False
            i += 1
            continue
        if char in _SMILES_BOND_TOKENS:
            pending_bond = char
            i += 1
            continue

        ring_number, next_pos = _read_ring_number(smiles_core, i)
        if ring_number is not None:
            if current_atom is not None:
                if ring_number in ring_open:
                    other_atom, _open_bond = ring_open.pop(ring_number)
                    pairs.append((other_atom, current_atom))
                else:
                    ring_open[ring_number] = (current_atom, pending_bond)
            pending_bond = None
            disconnected = False
            i = next_pos
            continue

        is_atom, next_pos = _read_smiles_atom(smiles_core, i)
        if is_atom:
            atom_idx = next_atom_idx
            next_atom_idx += 1
            if current_atom is not None and not disconnected:
                pairs.append((current_atom, atom_idx))
            current_atom = atom_idx
            pending_bond = None
            disconnected = False
            i = next_pos
            continue

        i += 1

    return pairs


__all__ = [
    "_SMILES_BOND_TOKENS",
    "_read_ring_number",
    "_read_smiles_atom",
    "_smiles_bond_atom_pairs_in_cx_order",
]
