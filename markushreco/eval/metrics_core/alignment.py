#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Molecular backbone, fingerprint, and fragment alignment by MCS."""

from __future__ import annotations

import contextlib
from collections import defaultdict
from typing import Any
import logging

logger = logging.getLogger(__name__)

from markushreco.eval.metrics_core.backbone import (
    _aromatize_via_carbon,
    _copy_with_wildcards_as_carbon,
    _fingerprint_tanimoto,
    _fragment_mols_and_indices,
    _inchi_for_backbone,
    _replace_wildcards_for_fragment,
)
from markushreco.eval.metrics_core.parser import (
    Chem,
    DataStructs,
    MolToInchi,
    _normalize_protocol,
    rdFMCS,
    rdMolDraw2D,
)


def _safe_find_mcs(pred_frag: Any, gt_frag: Any, timeout: int = 1) -> Any | None:
    """Safely invoke rdFMCS.FindMCS with size/complexity guards to prevent C++ memory explosion."""
    if pred_frag is None or gt_frag is None:
        return None
    if (
        pred_frag.GetNumAtoms() > 85
        or gt_frag.GetNumAtoms() > 85
        or pred_frag.GetNumBonds() > 105
        or gt_frag.GetNumBonds() > 105
    ):
        return None
    with contextlib.suppress(Exception):
        return rdFMCS.FindMCS([pred_frag, gt_frag], timeout=timeout)
    return None


def _score_fragment_pair(
    pred_fragment: Any,
    gt_fragment: Any,
    *,
    pred_smiles: str | None = None,
    gt_smiles: str | None = None,
    remove_stereo: bool = True,
    protocol: str = "ours",
) -> dict[str, Any]:
    """Compute Tanimoto and InChI equality for an aligned (pred, gt) fragment pair."""
    out = {"tanimoto": 0.0, "tanimoto1": False, "inchi_equality": False}
    try:
        if not pred_smiles:
            pred_smiles = Chem.MolToSmiles(pred_fragment)
        if not gt_smiles:
            gt_smiles = Chem.MolToSmiles(gt_fragment)
    except Exception:
        return out

    pred_mol = _copy_with_wildcards_as_carbon(pred_smiles, remove_stereo=remove_stereo)
    gt_mol = _copy_with_wildcards_as_carbon(gt_smiles, remove_stereo=remove_stereo)
    if pred_mol is None or gt_mol is None:
        return out

    if protocol == "mg2" and rdMolDraw2D is not None:
        with contextlib.suppress(Exception):
            rdMolDraw2D.PrepareMolForDrawing(pred_mol, addChiralHs=False)
        with contextlib.suppress(Exception):
            rdMolDraw2D.PrepareMolForDrawing(gt_mol, addChiralHs=False)

    with contextlib.suppress(Exception):
        tanimoto = float(
            DataStructs.FingerprintSimilarity(
                Chem.RDKFingerprint(gt_mol), Chem.RDKFingerprint(pred_mol)
            )
        )
        out["tanimoto"] = tanimoto
        out["tanimoto1"] = tanimoto == 1.0

    with contextlib.suppress(Exception):
        options = "/SNon" if remove_stereo else ""
        gt_inchi = MolToInchi(gt_mol, options=options)
        pred_inchi = MolToInchi(pred_mol, options=options)
        if gt_inchi and pred_inchi:
            out["inchi_equality"] = gt_inchi == pred_inchi
        else:
            out["inchi_equality"] = Chem.MolToSmiles(gt_mol, canonical=True) == Chem.MolToSmiles(
                pred_mol, canonical=True
            )

    return out


def _align_fragments_by_mcs(
    predicted_mol: Any,
    gt_mol: Any,
    pred_atom_labels: dict[int, str],
    gt_atom_labels: dict[int, str],
    *,
    remove_stereo: bool,
    verbose: bool = False,
    protocol: str = "ours",
) -> tuple[dict[str, Any], dict[int, list[int]]]:
    """Align GT fragments to predicted fragments and build GT atom -> pred atom map.

    Parameters
    ----------
    protocol:
        ``"mg2"`` reproduces MG2's core-fragment exclusion-by-atom-count: any
        non-core GT fragment that *happens* to share the core's atom count is
        dropped from the weighted Tanimoto denominator.
        ``"ours"`` excludes only the core itself by *index*, so non-core
        fragments with the same atom count still contribute.
    """
    protocol = _normalize_protocol(protocol)
    predicted_fragments = _fragment_mols_and_indices(predicted_mol)
    gt_fragments = _fragment_mols_and_indices(gt_mol)
    _aromatize_via_carbon(predicted_mol)
    _aromatize_via_carbon(gt_mol)

    scores: dict[str, Any] = {
        "backbone_core_tanimoto": 0.0,
        "backbone_core_tanimoto1": False,
        "backbone_core_inchi_equality": False,
        "backbone_fragments_tanimoto": [],
        "backbone_fragments_tanimoto1": [],
        "backbone_fragments_inchi_equality": [],
        "backbone_fragments_tanimoto_reduced": 0.0,
        "backbone_fragments_tanimoto1_reduced": True,
        "backbone_fragments_inchi_equality_reduced": True,
        "tanimoto": 0.0,
        "tanimoto1": False,
        "inchi_equality": False,
        "num_fragments_gt": len(gt_fragments),
        "num_fragments_pred": len(predicted_fragments),
        "num_fragments_equal": len(gt_fragments) == len(predicted_fragments),
    }
    if not gt_fragments:
        return scores, {}

    core_gt_fragment_index = max(
        enumerate(gt_fragments), key=lambda item: item[1][0].GetNumAtoms()
    )[0]
    core_backbone_size = gt_fragments[core_gt_fragment_index][0].GetNumAtoms()

    predicted_fragments_current = dict(enumerate(predicted_fragments))
    fragments_mapping: dict[int, list[int]] = {}
    mcs_cache: dict[tuple[int, int], Any] = {}

    for gt_fragment_index, (gt_frag, gt_fragment_indices, gt_frag_smiles) in enumerate(gt_fragments):
        if len(predicted_fragments_current) == 1:
            aligned_fragments = [next(iter(predicted_fragments_current))]
        else:
            max_mcs = -1
            aligned_fragments = []
            for pred_fragment_index, (pred_frag, _, _) in predicted_fragments_current.items():
                try:
                    if (
                        gt_frag.GetNumAtoms() >= pred_frag.GetNumAtoms()
                        and gt_frag.HasSubstructMatch(pred_frag)
                    ):
                        num_atoms = pred_frag.GetNumAtoms()
                    elif (
                        pred_frag.GetNumAtoms() >= gt_frag.GetNumAtoms()
                        and pred_frag.HasSubstructMatch(gt_frag)
                    ):
                        num_atoms = gt_frag.GetNumAtoms()
                    else:
                        mcs = _safe_find_mcs(pred_frag, gt_frag, timeout=1)
                        mcs_cache[(pred_fragment_index, gt_fragment_index)] = mcs
                        num_atoms = mcs.numAtoms if mcs is not None else 0
                except Exception:
                    num_atoms = 0
                if num_atoms == max_mcs:
                    aligned_fragments.append(pred_fragment_index)
                elif num_atoms > max_mcs:
                    max_mcs = num_atoms
                    aligned_fragments = [pred_fragment_index]

        if len(aligned_fragments) > 1:
            gt_labels_in_fragment = [
                label
                for idx, label in gt_atom_labels.items()
                if idx in gt_fragment_indices
            ]
            matched_by_label: list[int] = []
            for pred_fragment_index in aligned_fragments:
                _, pred_fragment_indices, _ = predicted_fragments[pred_fragment_index]
                pred_labels_in_fragment = [
                    label
                    for idx, label in pred_atom_labels.items()
                    if idx in pred_fragment_indices
                ]
                if any(lbl in pred_labels_in_fragment for lbl in gt_labels_in_fragment):
                    matched_by_label.append(pred_fragment_index)
            if not matched_by_label:
                smallest = min(
                    aligned_fragments,
                    key=lambda idx: predicted_fragments[idx][0].GetNumAtoms(),
                )
                matched_by_label = [smallest]
            aligned_fragments = matched_by_label

        is_core = gt_fragment_index == core_gt_fragment_index
        if not aligned_fragments:
            if not is_core:
                scores["backbone_fragments_tanimoto"].append(0.0)
                scores["backbone_fragments_tanimoto1"].append(False)
                scores["backbone_fragments_inchi_equality"].append(False)
            continue

        fragments_mapping[gt_fragment_index] = aligned_fragments
        chosen_pred_idx = aligned_fragments[0]
        predicted_fragments_current.pop(chosen_pred_idx, None)

        frag_scores = _score_fragment_pair(
            predicted_fragments[chosen_pred_idx][0],
            gt_frag,
            pred_smiles=predicted_fragments[chosen_pred_idx][2],
            gt_smiles=gt_frag_smiles,
            remove_stereo=remove_stereo,
            protocol=protocol,
        )
        if is_core:
            scores["backbone_core_tanimoto"] = frag_scores["tanimoto"]
            scores["backbone_core_tanimoto1"] = frag_scores["tanimoto1"]
            scores["backbone_core_inchi_equality"] = frag_scores["inchi_equality"]
        else:
            scores["backbone_fragments_tanimoto"].append(frag_scores["tanimoto"])
            scores["backbone_fragments_tanimoto1"].append(frag_scores["tanimoto1"])
            scores["backbone_fragments_inchi_equality"].append(frag_scores["inchi_equality"])

    if protocol == "mg2":
        non_core_weights = [
            frag.GetNumAtoms()
            for frag, _, _ in gt_fragments
            if frag.GetNumAtoms() != core_backbone_size
        ]
    else:
        non_core_weights = [
            frag.GetNumAtoms()
            for idx, (frag, _, _) in enumerate(gt_fragments)
            if idx != core_gt_fragment_index
        ]
    fragments_backbone_total_size = sum(non_core_weights)

    if scores["backbone_fragments_tanimoto"] and fragments_backbone_total_size > 0:
        scores["backbone_fragments_tanimoto_reduced"] = (
            sum(
                s * w
                for s, w in zip(
                    scores["backbone_fragments_tanimoto"], non_core_weights, strict=False
                )
            )
            / fragments_backbone_total_size
        )
        scores["backbone_fragments_tanimoto1_reduced"] = all(
            scores["backbone_fragments_tanimoto1"]
        )
        scores["backbone_fragments_inchi_equality_reduced"] = all(
            scores["backbone_fragments_inchi_equality"]
        )
    else:
        scores["backbone_fragments_tanimoto_reduced"] = 0.0
        scores["backbone_fragments_tanimoto1_reduced"] = True
        scores["backbone_fragments_inchi_equality_reduced"] = True

    total_denom = core_backbone_size + fragments_backbone_total_size
    if total_denom > 0:
        scores["tanimoto"] = (
            scores["backbone_core_tanimoto"] * core_backbone_size
            + scores["backbone_fragments_tanimoto_reduced"] * fragments_backbone_total_size
        ) / total_denom
    scores["tanimoto1"] = bool(
        scores["backbone_core_tanimoto1"] and scores["backbone_fragments_tanimoto1_reduced"]
    )
    scores["inchi_equality"] = bool(
        scores["backbone_core_inchi_equality"]
        and scores["backbone_fragments_inchi_equality_reduced"]
    )

    gt_to_pred_indices_mapping: defaultdict[int, list[int]] = defaultdict(list)
    for gt_fragment_index, pred_fragment_indices_list in fragments_mapping.items():
        gt_frag, gt_fragment_indices, _ = gt_fragments[gt_fragment_index]
        for pred_fragment_index in pred_fragment_indices_list:
            pred_frag, pred_fragment_indices, _ = predicted_fragments[pred_fragment_index]
            try:
                mcs = mcs_cache.get((pred_fragment_index, gt_fragment_index))
                if mcs is None:
                    mcs = _safe_find_mcs(pred_frag, gt_frag, timeout=1)
                if mcs is None or not mcs.smartsString:
                    continue
                mcs_mol = Chem.MolFromSmarts(mcs.smartsString)
                if mcs_mol is None:
                    continue
                gt_matches = gt_mol.GetSubstructMatches(
                    mcs_mol, uniquify=False, maxMatches=600
                )
                pred_matches = predicted_mol.GetSubstructMatches(
                    mcs_mol, uniquify=False, maxMatches=600
                )
            except Exception:
                continue

            pred_matches = [
                m for m in pred_matches if all(idx in pred_fragment_indices for idx in m)
            ]
            gt_matches = [
                m for m in gt_matches if all(idx in gt_fragment_indices for idx in m)
            ]
            if gt_matches and pred_matches:
                num_q = min(len(gt_matches[0]), len(pred_matches[0]))
                for q in range(num_q):
                    gt_at_q = {m[q] for m in gt_matches}
                    pred_at_q = {m[q] for m in pred_matches}
                    for gt_idx in gt_at_q:
                        bucket = gt_to_pred_indices_mapping[gt_idx]
                        for pred_idx in pred_at_q:
                            if pred_idx not in bucket:
                                bucket.append(pred_idx)

    if verbose:
        print("GT->prediction atom mapping:", dict(gt_to_pred_indices_mapping))
    return scores, gt_to_pred_indices_mapping


__all__ = [
    "_copy_with_wildcards_as_carbon",
    "_inchi_for_backbone",
    "_fingerprint_tanimoto",
    "_replace_wildcards_for_fragment",
    "_fragment_mols_and_indices",
    "_align_fragments_by_mcs",
]
