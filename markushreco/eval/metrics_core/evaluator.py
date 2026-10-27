#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dataset aggregation and MCS evaluation engine across protocols."""

from __future__ import annotations

from statistics import mean
from typing import Any

from markushreco.eval.metrics_core.parser import (
    SampleEvaluation,
    _ground_truth_text_from_entry,
    _normalize_protocol,
    _prediction_text_from_entry,
    parse_markush_text,
)
from markushreco.eval.metrics_core.quality import compute_markush_prediction_quality
from markushreco.eval.metrics_core.stable_score import get_stable_score


def _safe_mean(values: list[float]) -> float | None:
    return mean(values) if values else None


def _bool_mean(values: list[Any]) -> float | None:
    return mean(float(bool(v)) for v in values) if values else None


def _aggregate_sample_results(results: list[SampleEvaluation]) -> dict[str, Any]:
    n = len(results)
    valid_results = [r for r in results if r.valid_pred and r.valid_gt and r.scores.get("valid")]
    scores = [r.scores for r in results]

    r_values = [s["r_group_accuracy"] for s in scores if s.get("r_group_accuracy") is not None]
    m_values = [s["m_section_match"] for s in scores if s.get("m_section_match") is not None]
    sg_values = [s["sg_section_match"] for s in scores if s.get("sg_section_match") is not None]
    stable_values = [s["stable_equality"] for s in scores if s.get("gt_has_stable")]

    metrics: dict[str, Any] = {
        "n_samples": n,
        "n_valid": len(valid_results),
        "valid_rate": len(valid_results) / n if n else 0.0,
        "string_exact_match": _bool_mean([s.get("string_equality") for s in scores]) or 0.0,
        "string_equality": _bool_mean([s.get("string_equality") for s in scores]) or 0.0,
        "backbone_inchi_match": _bool_mean([s.get("backbone_inchi_match") for s in scores]) or 0.0,
        "backbone_inchi_match_n": sum(1 for s in scores if "backbone_inchi_match" in s),
        "r_group_accuracy": _safe_mean([float(v) for v in r_values]),
        "r_group_accuracy_n": len(r_values),
        "m_section_match": _safe_mean([float(v) for v in m_values]),
        "m_section_match_n": len(m_values),
        "sg_section_match": _safe_mean([float(v) for v in sg_values]),
        "sg_section_match_n": len(sg_values),
        "stable_match": _bool_mean(stable_values),
        "stable_match_n": len(stable_values),
        "stable_equality_all": _bool_mean([s.get("stable_equality") for s in scores]) or 0.0,
        "cxsmiles_full_match": _bool_mean([s.get("cxsmiles_full_match") for s in scores]) or 0.0,
        "cxsmi_equality": _bool_mean([s.get("cxsmi_equality") for s in scores]) or 0.0,
        "markush_full_match": _bool_mean([s.get("markush_full_match") for s in scores]) or 0.0,
        "markush_equality": _bool_mean([s.get("markush_full_match") for s in scores]) or 0.0,
        "tanimoto_similarity": _safe_mean(
            [float(s.get("tanimoto_similarity", 0.0)) for s in scores]
        )
        or 0.0,
    }
    # Short aliases matching MarkushGrapher's reduced keys.
    metrics["r"] = metrics["r_group_accuracy"]
    metrics["m"] = metrics["m_section_match"]
    metrics["sg"] = metrics["sg_section_match"]
    return metrics


def evaluate_markush_mcs(
    predictions: list[dict[str, Any]],
    ground_truths: list[dict[str, Any]],
    *,
    id_key: str = "id",
    remove_stereo: bool = True,
    include_missing: bool = True,
    return_details: bool = False,
    verbose: bool = False,
    protocol: str = "ours",
) -> tuple[dict[str, Any], list[dict[str, Any]]] | dict[str, Any]:
    """Pair predictions with ground truth by ID and evaluate MCS Markush metrics."""
    protocol = _normalize_protocol(protocol)
    preds_by_id: dict[str, dict[str, Any]] = {}
    for row in predictions:
        sample_id = str(row.get(id_key, len(preds_by_id)))
        preds_by_id[sample_id] = row

    gt_by_id: dict[str, dict[str, Any]] = {}
    for row in ground_truths:
        sample_id = str(row.get(id_key, len(gt_by_id)))
        gt_by_id[sample_id] = row

    if include_missing:
        all_ids = list(dict.fromkeys([*gt_by_id.keys(), *preds_by_id.keys()]))
    else:
        all_ids = [sample_id for sample_id in gt_by_id if sample_id in preds_by_id]

    results: list[SampleEvaluation] = []
    for sample_id in all_ids:
        pred_entry = preds_by_id.get(sample_id)
        gt_entry = gt_by_id.get(sample_id)

        if pred_entry is None or gt_entry is None:
            results.append(
                SampleEvaluation(
                    sample_id=sample_id,
                    valid_pred=pred_entry is not None,
                    valid_gt=gt_entry is not None,
                    prediction_error="missing prediction" if pred_entry is None else "",
                    ground_truth_error="missing ground truth" if gt_entry is None else "",
                    scores={"valid": False, "string_equality": False, "cxsmi_equality": False},
                )
            )
            continue

        pred_text = _prediction_text_from_entry(pred_entry)
        gt_text = _ground_truth_text_from_entry(gt_entry)

        parsed_pred = parse_markush_text(pred_text)
        parsed_gt = parse_markush_text(gt_text)

        if not parsed_pred.valid or not parsed_gt.valid:
            results.append(
                SampleEvaluation(
                    sample_id=sample_id,
                    valid_pred=parsed_pred.valid,
                    valid_gt=parsed_gt.valid,
                    prediction_error=parsed_pred.parse_error,
                    ground_truth_error=parsed_gt.parse_error,
                    pred_cxsmiles=parsed_pred.cxsmiles,
                    gt_cxsmiles=parsed_gt.cxsmiles,
                    scores={
                        "valid": False,
                        "string_equality": pred_text == gt_text,
                        "cxsmi_equality": False,
                        "cxsmiles_full_match": False,
                        "markush_full_match": False,
                        "tanimoto_similarity": 0.0,
                    },
                )
            )
            continue

        sample_scores = compute_markush_prediction_quality(
            parsed_pred.cxsmiles,
            parsed_gt.cxsmiles,
            pred_atom_labels=parsed_pred.atom_labels,
            gt_atom_labels=parsed_gt.atom_labels,
            remove_stereo=remove_stereo,
            verbose=verbose,
            protocol=protocol,
        )

        gt_has_stable = bool(parsed_gt.stable)
        sample_scores["gt_has_stable"] = gt_has_stable
        if gt_has_stable or parsed_pred.stable:
            stable_scores = get_stable_score(
                parsed_gt.stable,
                parsed_pred.stable,
                verbose=verbose,
                protocol=protocol,
            )
            sample_scores.update(stable_scores)
            sample_scores["markush_full_match"] = bool(
                sample_scores["cxsmi_equality"] and sample_scores["stable_equality"]
            )
        else:
            sample_scores["stable_equality"] = None
            sample_scores["stable_recall"] = None
            sample_scores["stable_precision"] = None
            sample_scores["markush_full_match"] = sample_scores["cxsmi_equality"]

        results.append(
            SampleEvaluation(
                sample_id=sample_id,
                valid_pred=True,
                valid_gt=True,
                pred_cxsmiles=parsed_pred.cxsmiles,
                gt_cxsmiles=parsed_gt.cxsmiles,
                scores=sample_scores,
            )
        )

    aggregated = _aggregate_sample_results(results)
    aggregated["protocol"] = protocol
    if return_details:
        details = [
            {
                "id": r.sample_id,
                "valid_pred": r.valid_pred,
                "valid_gt": r.valid_gt,
                "prediction_error": r.prediction_error,
                "ground_truth_error": r.ground_truth_error,
                "pred_cxsmiles": r.pred_cxsmiles,
                "gt_cxsmiles": r.gt_cxsmiles,
                **r.scores,
            }
            for r in results
        ]
        return aggregated, details
    return aggregated


def evaluate_markush_both_protocols(
    predictions: list[dict[str, Any]],
    ground_truths: list[dict[str, Any]],
    *,
    id_key: str = "id",
    remove_stereo: bool = True,
    include_missing: bool = True,
    return_details: bool = False,
    verbose: bool = False,
) -> (
    tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]
    | dict[str, dict[str, Any]]
):
    """Run evaluation under both ``"ours"`` and ``"mg2"`` protocols."""
    if return_details:
        metrics_ours, details_ours = evaluate_markush_mcs(
            predictions,
            ground_truths,
            id_key=id_key,
            remove_stereo=remove_stereo,
            include_missing=include_missing,
            return_details=True,
            verbose=verbose,
            protocol="ours",
        )
        metrics_mg2, details_mg2 = evaluate_markush_mcs(
            predictions,
            ground_truths,
            id_key=id_key,
            remove_stereo=remove_stereo,
            include_missing=include_missing,
            return_details=True,
            verbose=verbose,
            protocol="mg2",
        )
        return {"ours": metrics_ours, "mg2": metrics_mg2}, {
            "ours": details_ours,
            "mg2": details_mg2,
        }

    metrics_ours = evaluate_markush_mcs(
        predictions,
        ground_truths,
        id_key=id_key,
        remove_stereo=remove_stereo,
        include_missing=include_missing,
        return_details=False,
        verbose=verbose,
        protocol="ours",
    )
    metrics_mg2 = evaluate_markush_mcs(
        predictions,
        ground_truths,
        id_key=id_key,
        remove_stereo=remove_stereo,
        include_missing=include_missing,
        return_details=False,
        verbose=verbose,
        protocol="mg2",
    )
    return {"ours": metrics_ours, "mg2": metrics_mg2}


def flatten_both_protocol_metrics(
    both_metrics: dict[str, dict[str, Any]],
    *,
    prefix: str = "eval",
) -> dict[str, Any]:
    """Flatten a ``{"ours": {...}, "mg2": {...}}`` dictionary into key prefixes."""
    flat: dict[str, Any] = {}
    for protocol, metrics in both_metrics.items():
        for key, value in metrics.items():
            flat[f"{prefix}/{protocol}/{key}"] = value
    return flat


__all__ = [
    "_safe_mean",
    "_bool_mean",
    "_aggregate_sample_results",
    "evaluate_markush_mcs",
    "evaluate_markush_both_protocols",
    "flatten_both_protocol_metrics",
]
