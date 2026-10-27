#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Substituent table (stable section) scoring and normalization."""

from __future__ import annotations

from statistics import mean
from typing import Any

from markushreco.eval.metrics_core.parser import _normalize_protocol


def _stable_normalized_text(value: str) -> str:
    return value.lower().replace("a ", "").replace(" group", "").replace(" ", "").strip()


def _mg2_normalize_substituent(value: str) -> str:
    """MG2's stable-text normalizer: replace ``"a "`` and ``" group"`` only."""
    if not isinstance(value, str):
        return value
    return value.replace("a ", "").replace(" group", "")


def _mg2_permissive_text(value: str) -> str:
    """MG2's permissive comparison form: lowercase + strip inner whitespace."""
    if not isinstance(value, str):
        return value
    return value.lower().replace(" ", "")


def get_stable_score(
    gt_stable: dict[str, list[str]] | None,
    predicted_stable: dict[str, list[str]] | None,
    permissive: bool = True,
    verbose: bool = False,
    normalize: bool = True,
    *,
    protocol: str = "ours",
) -> dict[str, Any]:
    """Compare substituent tables (stable sections)."""
    protocol = _normalize_protocol(protocol)
    gt_stable = gt_stable or {}
    predicted_stable = predicted_stable or {}
    scores: dict[str, Any] = {
        "stable_equality": False,
        "stable_recall": 0.0,
        "stable_precision": 0.0,
    }

    if verbose:
        print("gt_stable", gt_stable)
        print("predicted_stable", predicted_stable)

    if gt_stable == {}:
        if predicted_stable == {}:
            scores.update({"stable_equality": True, "stable_recall": 1.0, "stable_precision": 1.0})
        return scores

    norm_fn = _mg2_normalize_substituent if protocol == "mg2" else _stable_normalized_text
    permissive_fn = _mg2_permissive_text if protocol == "mg2" else _stable_normalized_text

    if normalize:
        remapped_prediction: dict[str, list[str]] = {}
        for label, predicted_substituents in predicted_stable.items():
            if label not in gt_stable:
                remapped_prediction[label] = predicted_substituents
                continue
            normalized_gt = [norm_fn(s) for s in gt_stable[label]]
            remapped: list[str] = []
            for substituent in predicted_substituents:
                if substituent in gt_stable[label]:
                    remapped.append(substituent)
                    continue
                normalized_pred = norm_fn(substituent)
                if normalized_pred in normalized_gt:
                    remapped.append(gt_stable[label][normalized_gt.index(normalized_pred)])
                else:
                    remapped.append(substituent)
            remapped_prediction[label] = remapped
        predicted_stable = remapped_prediction

    if permissive:
        gt_cmp = {k.lower(): [permissive_fn(v) for v in values] for k, values in gt_stable.items()}
        pred_cmp = {
            k.lower(): [permissive_fn(v) for v in values] for k, values in predicted_stable.items()
        }
    else:
        gt_cmp = gt_stable
        pred_cmp = predicted_stable

    perfect_match: list[bool] = []
    recall_rows: list[float] = []
    extra_predicted_labels = set(pred_cmp) - set(gt_cmp)
    for label, gt_values in gt_cmp.items():
        pred_values = pred_cmp.get(label)
        if pred_values is None:
            perfect_match.append(False)
            recall_rows.append(0.0 if gt_values else 1.0)
            continue
        perfect_match.append(set(gt_values) == set(pred_values))
        recall_rows.append(
            1.0
            if not gt_values
            else sum(value in pred_values for value in gt_values) / len(gt_values)
        )

    precision_rows: list[float] = []
    for label, pred_values in pred_cmp.items():
        if not pred_values:
            continue
        gt_values = gt_cmp.get(label)
        if gt_values is None:
            precision_rows.append(0.0)
        else:
            precision_rows.append(
                sum(value in gt_values for value in pred_values) / len(pred_values)
            )

    if protocol == "mg2":
        scores["stable_equality"] = bool(perfect_match) and all(perfect_match)
    else:
        scores["stable_equality"] = all(perfect_match) and not extra_predicted_labels
    scores["stable_recall"] = round(mean(recall_rows), 3) if recall_rows else 0.0
    scores["stable_precision"] = round(mean(precision_rows), 3) if precision_rows else 0.0
    return scores


__all__ = [
    "_stable_normalized_text",
    "_mg2_normalize_substituent",
    "_mg2_permissive_text",
    "get_stable_score",
]
