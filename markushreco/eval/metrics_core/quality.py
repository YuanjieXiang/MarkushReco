#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prediction quality scoring functions for molecules and Markush structures."""

from __future__ import annotations

import contextlib
from typing import Any
import logging

logger = logging.getLogger(__name__)

from markushreco.eval.degenerate_guard import is_degenerate_mol
from markushreco.eval.metrics_core.alignment import _align_fragments_by_mcs
from markushreco.eval.metrics_core.backbone import (
    _aromatize_via_carbon,
    _copy_with_wildcards_as_carbon,
    _fingerprint_tanimoto,
    _inchi_for_backbone,
)
from markushreco.eval.metrics_core.parser import (
    Chem,
    DataStructs,
    MolToInchi,
    _mol_from_cxsmiles,
    _normalize_protocol,
    _parse_m_sections,
    _rdkit_atom_labels,
    rdMolDraw2D,
    strip_r_tags,
)
from markushreco.eval.metrics_core.quality_checks import (
    _check_aligned_m_sections,
    _check_aligned_r_groups,
    _check_aligned_sg_sections,
)


def compute_molecule_prediction_quality(
    predicted_smiles: str,
    gt_smiles: str,
    *,
    remove_stereo: bool = True,
) -> dict[str, Any]:
    """Small RDKit-only molecule quality helper used for aligned fragments."""
    scores = {
        "tanimoto": 0.0,
        "tanimoto1": False,
        "inchi_equality": False,
        "string_equality": predicted_smiles == gt_smiles,
        "valid": False,
    }
    pred_mol = _copy_with_wildcards_as_carbon(predicted_smiles, remove_stereo=remove_stereo)
    gt_mol = _copy_with_wildcards_as_carbon(gt_smiles, remove_stereo=remove_stereo)
    if pred_mol is None or gt_mol is None or is_degenerate_mol(pred_mol) or is_degenerate_mol(gt_mol):
        return scores
    scores["valid"] = True
    if rdMolDraw2D is not None:
        with contextlib.suppress(Exception):
            rdMolDraw2D.PrepareMolForDrawing(pred_mol, addChiralHs=False)
        with contextlib.suppress(Exception):
            rdMolDraw2D.PrepareMolForDrawing(gt_mol, addChiralHs=False)
    try:
        tanimoto = float(
            DataStructs.FingerprintSimilarity(
                Chem.RDKFingerprint(gt_mol), Chem.RDKFingerprint(pred_mol)
            )
        )
        scores["tanimoto"] = tanimoto
        scores["tanimoto1"] = tanimoto == 1.0
    except Exception as e:
        logger.debug("Tanimoto similarity calculation failed: %s", e)
    try:
        options = "/SNon" if remove_stereo else ""
        gt_inchi = MolToInchi(gt_mol, options=options)
        pred_inchi = MolToInchi(pred_mol, options=options)
        scores["inchi_equality"] = bool(gt_inchi and gt_inchi == pred_inchi)
    except Exception as e:
        logger.debug("InChI equality calculation failed: %s", e)
    return scores


def compute_markush_prediction_quality(
    predicted_smiles: str,
    gt_smiles: str,
    *,
    pred_atom_labels: dict[int, str] | None = None,
    gt_atom_labels: dict[int, str] | None = None,
    remove_stereo: bool = True,
    remove_double_bond_stereo: bool = True,  # Kept for API compatibility.
    verbose: bool = False,
    protocol: str = "ours",
) -> dict[str, Any]:
    """Evaluate one CXSMILES prediction using MCS alignment."""
    protocol = _normalize_protocol(protocol)
    scores: dict[str, Any] = {
        "string_equality": predicted_smiles == gt_smiles,
        "tanimoto_similarity": _fingerprint_tanimoto(predicted_smiles, gt_smiles),
        "backbone_inchi_match": False,
        "cxsmi_equality": False,
        "valid": False,
    }

    predicted_cx = strip_r_tags(predicted_smiles)
    gt_cx = strip_r_tags(gt_smiles)

    predicted_mol = _mol_from_cxsmiles(predicted_cx, sanitize=False)
    gt_mol = _mol_from_cxsmiles(gt_cx, sanitize=False)
    if predicted_mol is None or gt_mol is None:
        return scores

    pred_labels = _rdkit_atom_labels(predicted_mol, pred_atom_labels)
    gt_labels = _rdkit_atom_labels(gt_mol, gt_atom_labels)

    pred_inchi = _inchi_for_backbone(
        predicted_cx, remove_stereo=remove_stereo, protocol=protocol
    )
    gt_inchi = _inchi_for_backbone(gt_cx, remove_stereo=remove_stereo, protocol=protocol)
    whole_mol_backbone_match = bool(pred_inchi and pred_inchi == gt_inchi)
    scores["backbone_inchi_match"] = whole_mol_backbone_match

    fragment_scores, gt_to_pred = _align_fragments_by_mcs(
        predicted_mol,
        gt_mol,
        pred_labels,
        gt_labels,
        remove_stereo=remove_stereo,
        verbose=verbose,
        protocol=protocol,
    )
    scores.update(fragment_scores)
    scores["tanimoto_similarity"] = scores["tanimoto_similarity"] or scores.get("tanimoto", 0.0)

    # R-group labels via MCS atom mapping.
    _check_aligned_r_groups(gt_labels, pred_labels, gt_to_pred, scores)

    # Positional variation (M sections) through the same atom mapping.
    gt_m_sections = _parse_m_sections(gt_cx)
    pred_m_sections = _parse_m_sections(predicted_cx)
    _check_aligned_m_sections(gt_m_sections, pred_m_sections, gt_to_pred, scores, protocol=protocol)

    # Frequency variation (Sg sections/substance groups).
    _check_aligned_sg_sections(gt_mol, predicted_mol, gt_to_pred, scores, protocol=protocol)

    # CXSMILES full match: backbone + exact feature counts/sets + fragment count.
    if protocol == "mg2":
        r_ok = (scores.get("r") == 1.0) or (scores.get("r") is None)
        m_ok = (scores.get("m") == 1.0) or (scores.get("m") is None)
        sg_ok = (scores.get("sg") == 1.0) or (scores.get("sg") is None)
        backbone_ok = bool(scores.get("inchi_equality", False))
    else:
        r_ok = bool(scores.get("r_full_match"))
        m_ok = bool(scores.get("m_full_match"))
        sg_ok = bool(scores.get("sg_full_match"))
        backbone_ok = whole_mol_backbone_match or bool(scores.get("inchi_equality", False))

    scores["cxsmi_equality"] = bool(
        r_ok and m_ok and sg_ok and backbone_ok and scores["num_fragments_equal"]
    )
    scores["cxsmiles_full_match"] = scores["cxsmi_equality"]
    scores["valid"] = True
    if protocol != "mg2" and not pred_atom_labels and not gt_atom_labels:
        from markushreco.eval.metrics_core.protocols import _apply_position_graph_equality

        _apply_position_graph_equality(
            scores,
            gt_smiles,
            predicted_smiles,
            remove_stereo=remove_stereo,
        )
    return scores


__all__ = [
    "compute_molecule_prediction_quality",
    "compute_markush_prediction_quality",
]
