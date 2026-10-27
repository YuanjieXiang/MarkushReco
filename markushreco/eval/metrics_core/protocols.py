#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Protocol evaluation logic, quality metrics, and batch scoring."""

from __future__ import annotations

from typing import Any

from markushreco.eval.markush_graph import markush_graph_equal
from markushreco.eval.metrics_core.parser import (
    _ground_truth_text_from_entry,
    _normalize_protocol,
    _prediction_text_from_entry,
    parse_markush_text,
)
from markushreco.eval.metrics_core.quality import (
    compute_markush_prediction_quality,
    compute_molecule_prediction_quality,
)
from markushreco.eval.metrics_core.stable_score import (
    _mg2_normalize_substituent,
    _mg2_permissive_text,
    _stable_normalized_text,
    get_stable_score,
)


def _apply_position_graph_equality(
    scores: dict[str, Any],
    gt_smiles: str,
    predicted_smiles: str,
    *,
    remove_stereo: bool,
) -> None:
    """Stamp the position-aware Markush equality verdict onto a score dict."""
    result = markush_graph_equal(gt_smiles, predicted_smiles, remove_stereo=remove_stereo)
    error = result.error or result.gt_error or result.pred_error
    scores["position_graph_equal"] = result.equal
    scores["position_graph_valid_gt"] = result.valid_gt
    scores["position_graph_valid_pred"] = result.valid_pred
    scores["position_graph_error"] = error
    scores["position_graph_states_visited"] = result.states_visited
    scores["cxsmi_equality"] = bool(result.equal and result.valid_gt and result.valid_pred)
    scores["cxsmiles_full_match"] = scores["cxsmi_equality"]
    if not result.valid_gt or not result.valid_pred:
        scores["valid"] = False


def get_scores(
    gt_smiles_list: list[str],
    predicted_smiles_list: list[str],
    training_smiles: set[str] | list[str] | tuple[str, ...] | None = None,
    gt_stable_list: list[dict[str, list[str]]] | None = None,
    predicted_stable_list: list[dict[str, list[str]]] | None = None,
    cxsmiles: bool = True,
    markush: bool = False,
    get_unreduced_scores: bool = True,
    verbose: bool = False,
    remove_stereo: bool = True,
    protocol: str = "ours",
):
    """Batch evaluator with MarkushGrapher-compatible naming."""
    protocol = _normalize_protocol(protocol)
    if training_smiles is not None:
        training_smiles = set(training_smiles)

    n = len(gt_smiles_list)
    unreduced_scores: list[dict[str, Any]] = []

    for idx in range(n):
        gt_entry: dict[str, Any] = {"raw": gt_smiles_list[idx]}
        pred_entry: dict[str, Any] = {"raw": predicted_smiles_list[idx]}
        if gt_stable_list is not None and idx < len(gt_stable_list):
            gt_entry["stable"] = gt_stable_list[idx]
        if predicted_stable_list is not None and idx < len(predicted_stable_list):
            pred_entry["stable"] = predicted_stable_list[idx]

        gt_text = _ground_truth_text_from_entry(gt_entry) or gt_smiles_list[idx]
        pred_text = _prediction_text_from_entry(pred_entry) or predicted_smiles_list[idx]

        parsed_gt = parse_markush_text(gt_text)
        parsed_pred = parse_markush_text(pred_text)

        if not parsed_gt.valid or not parsed_pred.valid:
            scores = {
                "string_equality": False,
                "tanimoto_similarity": 0.0,
                "backbone_inchi_match": False,
                "cxsmi_equality": False,
                "valid": False,
                "r": None,
                "r_group_accuracy": None,
                "m": None,
                "m_section_match": None,
                "sg": None,
                "sg_section_match": None,
                "stable_equality": False,
                "stable_recall": 0.0,
                "stable_precision": 0.0,
                "markush_full_match": False,
            }
        else:
            if cxsmiles:
                scores = compute_markush_prediction_quality(
                    parsed_pred.cxsmiles,
                    parsed_gt.cxsmiles,
                    pred_atom_labels=parsed_pred.atom_labels,
                    gt_atom_labels=parsed_gt.atom_labels,
                    remove_stereo=remove_stereo,
                    verbose=verbose,
                    protocol=protocol,
                )
            else:
                scores = compute_molecule_prediction_quality(
                    parsed_pred.cxsmiles,
                    parsed_gt.cxsmiles,
                    remove_stereo=remove_stereo,
                )

            if markush:
                gt_stable = (
                    parsed_gt.stable
                    if parsed_gt.stable
                    else (gt_stable_list[idx] if gt_stable_list and idx < len(gt_stable_list) else {})
                )
                pred_stable = (
                    parsed_pred.stable
                    if parsed_pred.stable
                    else (
                        predicted_stable_list[idx]
                        if predicted_stable_list and idx < len(predicted_stable_list)
                        else {}
                    )
                )
                stable_scores = get_stable_score(
                    gt_stable,
                    pred_stable,
                    verbose=verbose,
                    protocol=protocol,
                )
                scores.update(stable_scores)
                scores["markush_full_match"] = bool(
                    scores["cxsmi_equality"] and scores.get("stable_equality")
                )

        unreduced_scores.append(scores)

    if not get_unreduced_scores:
        from markushreco.eval.metrics_core.evaluator import _aggregate_sample_results
        from markushreco.eval.metrics_core.parser import SampleEvaluation

        sample_evals = [
            SampleEvaluation(
                sample_id=str(i),
                valid_pred=s.get("valid", False),
                valid_gt=s.get("valid", False),
                scores=s,
            )
            for i, s in enumerate(unreduced_scores)
        ]
        return _aggregate_sample_results(sample_evals)

    return unreduced_scores


__all__ = [
    "compute_molecule_prediction_quality",
    "compute_markush_prediction_quality",
    "_stable_normalized_text",
    "_mg2_normalize_substituent",
    "_mg2_permissive_text",
    "get_stable_score",
    "get_scores",
    "_apply_position_graph_equality",
]
