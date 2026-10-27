#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic canonical signatures and partition-based canonical equality."""

from __future__ import annotations

from itertools import permutations
from math import factorial, prod
from typing import Any

from markushreco.eval.graph_core.canonical_rdkit import (
    _rdkit_canonical_markush_signature_from_parsed,
    rdkit_canonical_markush_equal,
    rdkit_canonical_markush_signature,
)
from markushreco.eval.graph_core.canonical_signature import _signature_for_mapping
from markushreco.eval.graph_core.features import _neighbor_signature, _node_feature
from markushreco.eval.graph_core.parser import parse_markush_graph
from markushreco.eval.graph_core.schemas import (
    MarkushCanonicalResult,
    MarkushEqualityResult,
    ParsedMarkushGraph,
)


def _atom_groups(
    parsed: ParsedMarkushGraph,
    *,
    include_stereo: bool,
) -> list[list[int]]:
    """Return deterministic feature-compatible atom groups for canonical search."""
    assert parsed.mol is not None
    groups: dict[tuple[Any, ...], list[int]] = {}
    for atom in parsed.mol.GetAtoms():
        idx = atom.GetIdx()
        feature = (
            _node_feature(parsed, idx, include_stereo=include_stereo),
            atom.GetDegree(),
            _neighbor_signature(parsed, idx, include_stereo=include_stereo),
        )
        groups.setdefault(feature, []).append(idx)
    return [groups[key] for key in sorted(groups)]


def _canonical_markush_signature_from_parsed(
    parsed: ParsedMarkushGraph,
    *,
    include_stereo: bool,
    max_states: int,
    use_core_bond_stereo_fallback: bool = False,
) -> MarkushCanonicalResult:
    assert parsed.mol is not None

    groups = _atom_groups(parsed, include_stereo=include_stereo)
    state_budget = prod(factorial(len(group)) for group in groups)
    if state_budget > max_states:
        return MarkushCanonicalResult(
            False,
            error=f"canonical search would require {state_budget} states > {max_states}",
            states_visited=max_states,
        )

    best: str | None = None
    states = 0

    def search(group_idx: int, next_canonical_idx: int, mapping: dict[int, int]) -> None:
        nonlocal best, states
        if group_idx == len(groups):
            states += 1
            signature = _signature_for_mapping(
                parsed,
                mapping,
                include_stereo=include_stereo,
                use_core_bond_stereo_fallback=use_core_bond_stereo_fallback,
            )
            if best is None or signature < best:
                best = signature
            return

        group = groups[group_idx]
        for ordering in permutations(group):
            additions = {
                old_idx: next_canonical_idx + offset for offset, old_idx in enumerate(ordering)
            }
            mapping.update(additions)
            search(group_idx + 1, next_canonical_idx + len(group), mapping)
            for old_idx in additions:
                del mapping[old_idx]

    search(0, 0, {})
    return MarkushCanonicalResult(True, signature=best or "", states_visited=states)


def canonical_markush_signature(
    raw: Any,
    *,
    remove_stereo: bool = True,
    max_states: int = 200_000,
) -> MarkushCanonicalResult:
    """Return a deterministic canonical signature for one Markush structure."""
    parsed = parse_markush_graph(raw, remove_stereo=remove_stereo)
    if not parsed.valid:
        return MarkushCanonicalResult(False, error=parsed.error)
    assert parsed.mol is not None

    return _canonical_markush_signature_from_parsed(
        parsed,
        include_stereo=not remove_stereo,
        max_states=max_states,
    )


def canonical_markush_equal(
    gt_raw: Any,
    pred_raw: Any,
    *,
    remove_stereo: bool = True,
    max_states: int = 200_000,
) -> MarkushEqualityResult:
    """Compare Markush structures by deterministic canonical signatures."""
    gt_parsed = parse_markush_graph(gt_raw, remove_stereo=remove_stereo)
    pred_parsed = parse_markush_graph(pred_raw, remove_stereo=remove_stereo)
    if not gt_parsed.valid or not pred_parsed.valid:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=gt_parsed.valid,
            valid_pred=pred_parsed.valid,
            gt_error=gt_parsed.error,
            pred_error=pred_parsed.error,
        )

    include_stereo = not remove_stereo
    use_core_bond_stereo = bool(gt_parsed.bond_stereo_sections or pred_parsed.bond_stereo_sections)
    gt = _canonical_markush_signature_from_parsed(
        gt_parsed,
        include_stereo=include_stereo,
        max_states=max_states,
        use_core_bond_stereo_fallback=use_core_bond_stereo,
    )
    pred = _canonical_markush_signature_from_parsed(
        pred_parsed,
        include_stereo=include_stereo,
        max_states=max_states,
        use_core_bond_stereo_fallback=use_core_bond_stereo,
    )
    if not gt.valid or not pred.valid:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=gt.valid,
            valid_pred=pred.valid,
            gt_error=gt.error,
            pred_error=pred.error,
            states_visited=max(gt.states_visited, pred.states_visited),
        )
    return MarkushEqualityResult(
        equal=gt.signature == pred.signature,
        valid_gt=True,
        valid_pred=True,
        states_visited=max(gt.states_visited, pred.states_visited),
    )


__all__ = [
    "_signature_for_mapping",
    "_atom_groups",
    "_canonical_markush_signature_from_parsed",
    "canonical_markush_signature",
    "canonical_markush_equal",
    "_rdkit_canonical_markush_signature_from_parsed",
    "rdkit_canonical_markush_signature",
    "rdkit_canonical_markush_equal",
]
