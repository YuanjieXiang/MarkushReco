#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backtracking and NetworkX VF2 isomorphism algorithms for Markush graphs."""

from __future__ import annotations

from typing import Any

from rdkit import Chem

from markushreco.eval.graph_core.features import (
    _bond_feature,
    _neighbor_signature,
    _node_feature,
)
from markushreco.eval.graph_core.parser import parse_markush_graph
from markushreco.eval.graph_core.schemas import (
    MarkushEqualityResult,
    ParsedMarkushGraph,
    _SearchLimitExceededError,
)
from markushreco.eval.graph_core.signatures import (
    _extension_features_match,
    _without_removable_explicit_hydrogens,
)


def _candidate_map(
    gt: ParsedMarkushGraph,
    pred: ParsedMarkushGraph,
    *,
    include_stereo: bool,
) -> dict[int, list[int]]:
    assert gt.mol is not None and pred.mol is not None
    pred_by_feature: dict[tuple[Any, ...], list[int]] = {}
    for atom in pred.mol.GetAtoms():
        idx = atom.GetIdx()
        feature = (
            _node_feature(pred, idx, include_stereo=include_stereo),
            atom.GetDegree(),
            _neighbor_signature(pred, idx, include_stereo=include_stereo),
        )
        pred_by_feature.setdefault(feature, []).append(idx)

    candidates: dict[int, list[int]] = {}
    for atom in gt.mol.GetAtoms():
        idx = atom.GetIdx()
        feature = (
            _node_feature(gt, idx, include_stereo=include_stereo),
            atom.GetDegree(),
            _neighbor_signature(gt, idx, include_stereo=include_stereo),
        )
        candidates[idx] = list(pred_by_feature.get(feature, []))
    return candidates


def _find_isomorphism(
    gt: ParsedMarkushGraph,
    pred: ParsedMarkushGraph,
    *,
    include_stereo: bool,
    max_states: int,
) -> tuple[dict[int, int] | None, int]:
    assert gt.mol is not None and pred.mol is not None
    candidates = _candidate_map(gt, pred, include_stereo=include_stereo)
    if any(not values for values in candidates.values()):
        return None, 0

    order = sorted(
        range(gt.mol.GetNumAtoms()),
        key=lambda idx: (len(candidates[idx]), -gt.mol.GetAtomWithIdx(idx).GetDegree(), idx),
    )
    mapping: dict[int, int] = {}
    used_pred: set[int] = set()
    states = 0

    def compatible(gt_idx: int, pred_idx: int) -> bool:
        for mapped_gt_idx, mapped_pred_idx in mapping.items():
            gt_bond = gt.mol.GetBondBetweenAtoms(gt_idx, mapped_gt_idx)
            pred_bond = pred.mol.GetBondBetweenAtoms(pred_idx, mapped_pred_idx)
            if gt_bond is None or pred_bond is None:
                if gt_bond is not None or pred_bond is not None:
                    return False
                continue
            if _bond_feature(gt_bond, include_stereo=include_stereo) != _bond_feature(
                pred_bond, include_stereo=include_stereo
            ):
                return False
        return True

    def search(pos: int) -> dict[int, int] | None:
        nonlocal states
        states += 1
        if states > max_states:
            raise _SearchLimitExceededError(f"isomorphism search exceeded {max_states} states")
        if pos == len(order):
            return dict(mapping) if _extension_features_match(gt, pred, mapping) else None

        gt_idx = order[pos]
        for pred_idx in candidates[gt_idx]:
            if pred_idx in used_pred or not compatible(gt_idx, pred_idx):
                continue
            mapping[gt_idx] = pred_idx
            used_pred.add(pred_idx)
            found = search(pos + 1)
            if found is not None:
                return found
            used_pred.remove(pred_idx)
            del mapping[gt_idx]
        return None

    return search(0), states


def _to_networkx_graph(parsed: ParsedMarkushGraph, *, include_stereo: bool):
    """Build a NetworkX graph with exact atom/bond feature attributes."""
    import networkx as nx

    assert parsed.mol is not None
    graph = nx.Graph()
    for atom in parsed.mol.GetAtoms():
        idx = atom.GetIdx()
        graph.add_node(idx, feature=_node_feature(parsed, idx, include_stereo=include_stereo))
    for bond in parsed.mol.GetBonds():
        graph.add_edge(
            bond.GetBeginAtomIdx(),
            bond.GetEndAtomIdx(),
            feature=_bond_feature(bond, include_stereo=include_stereo),
        )
    return graph


def networkx_markush_equal(
    gt_raw: Any,
    pred_raw: Any,
    *,
    remove_stereo: bool = True,
    max_states: int = 200_000,
) -> MarkushEqualityResult:
    """Compare Markush structures with NetworkX's VF2 GraphMatcher."""
    try:
        from networkx.algorithms import isomorphism as nx_iso
    except ImportError:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=False,
            valid_pred=False,
            error="networkx is not installed",
        )

    gt = parse_markush_graph(gt_raw, remove_stereo=remove_stereo)
    pred = parse_markush_graph(pred_raw, remove_stereo=remove_stereo)
    if not gt.valid or not pred.valid:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=gt.valid,
            valid_pred=pred.valid,
            gt_error=gt.error,
            pred_error=pred.error,
        )

    assert gt.mol is not None and pred.mol is not None
    if gt.mol.GetNumAtoms() != pred.mol.GetNumAtoms():
        return MarkushEqualityResult(False, True, True)
    if gt.mol.GetNumBonds() != pred.mol.GetNumBonds():
        return MarkushEqualityResult(False, True, True)
    if len(Chem.GetMolFrags(gt.mol)) != len(Chem.GetMolFrags(pred.mol)):
        return MarkushEqualityResult(False, True, True)

    include_stereo = not remove_stereo
    gt_graph = _to_networkx_graph(gt, include_stereo=include_stereo)
    pred_graph = _to_networkx_graph(pred, include_stereo=include_stereo)
    matcher = nx_iso.GraphMatcher(
        gt_graph,
        pred_graph,
        node_match=lambda left, right: left["feature"] == right["feature"],
        edge_match=lambda left, right: left["feature"] == right["feature"],
    )
    states = 0
    for mapping in matcher.isomorphisms_iter():
        states += 1
        if states > max_states:
            return MarkushEqualityResult(
                equal=False,
                valid_gt=True,
                valid_pred=True,
                error=f"networkx isomorphism search exceeded {max_states} mappings",
                states_visited=max_states,
            )
        if _extension_features_match(gt, pred, mapping):
            return MarkushEqualityResult(True, True, True, states_visited=states)
    return MarkushEqualityResult(False, True, True, states_visited=states)


def markush_graph_equal(
    gt_raw: Any,
    pred_raw: Any,
    *,
    remove_stereo: bool = True,
    normalize_hydrogens: bool = False,
    max_states: int = 200_000,
) -> MarkushEqualityResult:
    """Return TRUE iff GT and prediction denote the same Markush structure."""
    gt = parse_markush_graph(gt_raw, remove_stereo=remove_stereo)
    pred = parse_markush_graph(pred_raw, remove_stereo=remove_stereo)
    if not gt.valid or not pred.valid:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=gt.valid,
            valid_pred=pred.valid,
            gt_error=gt.error,
            pred_error=pred.error,
        )

    if normalize_hydrogens:
        gt = _without_removable_explicit_hydrogens(gt)
        pred = _without_removable_explicit_hydrogens(pred)

    assert gt.mol is not None and pred.mol is not None
    if gt.mol.GetNumAtoms() != pred.mol.GetNumAtoms():
        return MarkushEqualityResult(False, True, True)
    if gt.mol.GetNumBonds() != pred.mol.GetNumBonds():
        return MarkushEqualityResult(False, True, True)
    if len(Chem.GetMolFrags(gt.mol)) != len(Chem.GetMolFrags(pred.mol)):
        return MarkushEqualityResult(False, True, True)

    include_stereo = not remove_stereo
    try:
        mapping, states = _find_isomorphism(
            gt,
            pred,
            include_stereo=include_stereo,
            max_states=max_states,
        )
    except _SearchLimitExceededError as exc:
        return MarkushEqualityResult(
            equal=False,
            valid_gt=True,
            valid_pred=True,
            error=str(exc),
            states_visited=max_states,
        )
    return MarkushEqualityResult(
        equal=mapping is not None,
        valid_gt=True,
        valid_pred=True,
        states_visited=states,
    )


def grade(gt_raw: Any, pred_raw: Any, **kwargs: Any) -> dict[str, Any]:
    """Dictionary wrapper used by validation and future scoring integrations."""
    result = markush_graph_equal(gt_raw, pred_raw, **kwargs)
    return {
        "valid_gt": result.valid_gt,
        "valid_pred": result.valid_pred,
        "cxsmi_equality": result.equal,
        "cxsmiles_full_match": result.equal,
        "error": result.error or result.gt_error or result.pred_error,
        "states_visited": result.states_visited,
    }


__all__ = [
    "_candidate_map",
    "_find_isomorphism",
    "_to_networkx_graph",
    "networkx_markush_equal",
    "markush_graph_equal",
    "grade",
]
