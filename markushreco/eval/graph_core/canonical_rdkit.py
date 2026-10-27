#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RDKit canonical atom ranking and equality for Markush structures."""

from __future__ import annotations

from typing import Any

from rdkit import Chem

from markushreco.eval.graph_core.canonical_signature import _signature_for_mapping
from markushreco.eval.graph_core.features import _annotation_invariant
from markushreco.eval.graph_core.parser import parse_markush_graph
from markushreco.eval.graph_core.schemas import (
    MarkushCanonicalResult,
    MarkushEqualityResult,
    ParsedMarkushGraph,
)


def _rdkit_canonical_markush_signature_from_parsed(
    parsed: ParsedMarkushGraph,
    *,
    include_stereo: bool,
    use_core_bond_stereo_fallback: bool = False,
) -> MarkushCanonicalResult:
    assert parsed.mol is not None

    mol = Chem.Mol(parsed.mol)
    markush_features = {
        atom.GetIdx(): (
            parsed.atom_labels.get(atom.GetIdx(), ""),
            _annotation_invariant(parsed, atom.GetIdx()),
        )
        for atom in parsed.mol.GetAtoms()
    }
    feature_codes = {
        feature: idx + 1
        for idx, feature in enumerate(sorted(set(markush_features.values()), key=repr))
    }
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(feature_codes[markush_features[atom.GetIdx()]])

    ranks = list(
        Chem.CanonicalRankAtoms(
            mol,
            breakTies=True,
            includeChirality=include_stereo,
            includeIsotopes=True,
            includeAtomMaps=True,
        )
    )
    atoms_by_canonical = sorted(range(mol.GetNumAtoms()), key=lambda idx: (ranks[idx], idx))
    old_to_canonical = {
        old_idx: canonical_idx for canonical_idx, old_idx in enumerate(atoms_by_canonical)
    }
    return MarkushCanonicalResult(
        True,
        signature=_signature_for_mapping(
            parsed,
            old_to_canonical,
            include_stereo=include_stereo,
            use_core_bond_stereo_fallback=use_core_bond_stereo_fallback,
        ),
        states_visited=1,
    )


def rdkit_canonical_markush_signature(
    raw: Any,
    *,
    remove_stereo: bool = True,
) -> MarkushCanonicalResult:
    """Return a Markush signature ordered by RDKit canonical atom ranks."""
    parsed = parse_markush_graph(raw, remove_stereo=remove_stereo)
    if not parsed.valid:
        return MarkushCanonicalResult(False, error=parsed.error)
    return _rdkit_canonical_markush_signature_from_parsed(
        parsed,
        include_stereo=not remove_stereo,
    )


def rdkit_canonical_markush_equal(
    gt_raw: Any,
    pred_raw: Any,
    *,
    remove_stereo: bool = True,
) -> MarkushEqualityResult:
    """Compare Markush structures using RDKit canonical atom ranking."""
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
    gt = _rdkit_canonical_markush_signature_from_parsed(
        gt_parsed,
        include_stereo=include_stereo,
        use_core_bond_stereo_fallback=use_core_bond_stereo,
    )
    pred = _rdkit_canonical_markush_signature_from_parsed(
        pred_parsed,
        include_stereo=include_stereo,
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
    "_rdkit_canonical_markush_signature_from_parsed",
    "rdkit_canonical_markush_signature",
    "rdkit_canonical_markush_equal",
]
