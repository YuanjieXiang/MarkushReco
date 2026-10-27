#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI reporting, JSONL I/O, summary formatting, and grading entry points."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path
from typing import Any, Literal

from markushreco.eval.metrics_core.evaluator import (
    _aggregate_sample_results,
    _bool_mean,
    _safe_mean,
    evaluate_markush_both_protocols,
    evaluate_markush_mcs,
    flatten_both_protocol_metrics,
)


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                warnings.warn(f"{path}:{line_no}: invalid JSON skipped: {exc}", stacklevel=2)
    return rows


def _format_percent(value: float | None, *, none_text: str = "N/A") -> str:
    if value is None:
        return none_text
    return f"{value * 100:5.1f}%"


def format_metrics_summary(metrics: dict[str, Any], *, label: str = "Markush MCS") -> str:
    n = metrics.get("n_samples", 0)
    lines = [f"=== {label} ({n} samples) ==="]
    lines.append(f"Backbone InChI match:  {_format_percent(metrics.get('backbone_inchi_match'))}")
    lines.append(
        f"R-group accuracy:      {_format_percent(metrics.get('r_group_accuracy'), none_text=f'N/A (0/{n} have R-groups)')}"
    )
    lines.append(
        f"M-section match:       {_format_percent(metrics.get('m_section_match'), none_text=f'N/A (0/{n} have M sections)')}"
    )
    lines.append(
        f"Sg-section match:      {_format_percent(metrics.get('sg_section_match'), none_text=f'N/A (0/{n} have Sg sections)')}"
    )
    stable_n = metrics.get("stable_match_n", 0)
    lines.append(
        f"Stable match:          {_format_percent(metrics.get('stable_match'), none_text=f'N/A ({stable_n}/{n} have stable)')}"
    )
    lines.append(f"CXSMILES full match:   {_format_percent(metrics.get('cxsmiles_full_match'))}")
    lines.append(f"Markush full match:    {_format_percent(metrics.get('markush_full_match'))}")
    lines.append(f"Tanimoto similarity:   {metrics.get('tanimoto_similarity', 0.0):.3f}")
    lines.append(f"String exact match:    {_format_percent(metrics.get('string_exact_match'))}")
    lines.append(
        f"Valid predictions:     {metrics.get('n_valid', 0)}/{n} ({metrics.get('valid_rate', 0.0) * 100:.1f}%)"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MCS-based Markush/CXSMILES evaluator.")
    parser.add_argument(
        "--predictions", required=True, help="JSONL with id and prediction/cxsmiles_opt fields"
    )
    parser.add_argument(
        "--ground-truth", required=True, help="JSONL with id and cxsmiles_opt/annotation fields"
    )
    parser.add_argument("--output", help="Optional path to write metrics JSON")
    parser.add_argument("--details", help="Optional path to write per-sample details JSONL")
    parser.add_argument("--id-key", default="id", help="Field name for sample id")
    parser.add_argument(
        "--keep-stereo",
        action="store_true",
        help="Do not strip stereochemistry before matching",
    )
    parser.add_argument(
        "--protocol",
        choices=["ours", "strict", "mg2", "both"],
        default="ours",
        help="Evaluation protocol: 'ours' (strict, default), 'mg2' (approximate MarkushGrapher-2 replication), or 'both'",
    )
    parser.add_argument(
        "--ignore-missing",
        action="store_true",
        help="Evaluate only intersection of prediction and GT ids",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Print debug information")
    args = parser.parse_args(argv)

    predictions = load_jsonl(args.predictions)
    ground_truths = load_jsonl(args.ground_truth)

    if args.protocol == "both":
        metrics, details = evaluate_markush_both_protocols(
            predictions,
            ground_truths,
            id_key=args.id_key,
            remove_stereo=not args.keep_stereo,
            include_missing=not args.ignore_missing,
            return_details=True,
            verbose=args.verbose,
        )
        print(format_metrics_summary(metrics["ours"], label="Markush MCS (ours)"))
        print()
        print(format_metrics_summary(metrics["mg2"], label="Markush MCS (mg2)"))
        out_metrics: dict[str, Any] = metrics
        out_details: Any = details
    else:
        metrics, details = evaluate_markush_mcs(
            predictions,
            ground_truths,
            id_key=args.id_key,
            remove_stereo=not args.keep_stereo,
            include_missing=not args.ignore_missing,
            return_details=True,
            verbose=args.verbose,
            protocol=args.protocol,
        )
        print(format_metrics_summary(metrics, label=f"Markush MCS ({args.protocol})"))
        out_metrics = metrics
        out_details = details

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(out_metrics, handle, indent=2)
            handle.write("\n")

    if args.details:
        det_path = Path(args.details)
        det_path.parent.mkdir(parents=True, exist_ok=True)
        with open(det_path, "w", encoding="utf-8") as handle:
            if args.protocol == "both":
                for sample_ours, sample_mg2 in zip(
                    out_details["ours"], out_details["mg2"], strict=False
                ):
                    handle.write(json.dumps({"ours": sample_ours, "mg2": sample_mg2}) + "\n")
            else:
                for row in out_details:
                    handle.write(json.dumps(row) + "\n")

    return 0


Protocol = Literal["ours", "mg2", "both", "strict"]


def _single_prediction_row(prediction: str) -> dict[str, str]:
    return {"id": "0", "prediction": prediction}


def _single_ground_truth_row(reference: str) -> dict[str, str]:
    return {"id": "0", "annotation": reference}


def grade(
    prediction: str,
    reference: str,
    *,
    protocol: Protocol = "ours",
    include_missing: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Grade one prediction against one reference Markush annotation."""
    if protocol == "both":
        return grade_both(
            prediction,
            reference,
            include_missing=include_missing,
            verbose=verbose,
        )
    if protocol not in {"ours", "mg2", "strict"}:
        raise ValueError(f"Unknown grading protocol: {protocol}")

    metrics, details = evaluate_markush_mcs(
        [_single_prediction_row(prediction)],
        [_single_ground_truth_row(reference)],
        include_missing=include_missing,
        return_details=True,
        verbose=verbose,
        protocol=protocol,
    )
    return {
        "protocol": protocol,
        "metrics": metrics,
        "sample": details[0] if details else {},
    }


def grade_both(
    prediction: str,
    reference: str,
    *,
    include_missing: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Grade one prediction under both strict and MG2-compatible protocols."""
    metrics, details = evaluate_markush_both_protocols(
        [_single_prediction_row(prediction)],
        [_single_ground_truth_row(reference)],
        include_missing=include_missing,
        return_details=True,
        verbose=verbose,
    )
    return {
        "protocol": "both",
        "metrics": metrics,
        "sample": {name: rows[0] if rows else {} for name, rows in details.items()},
    }


def grade_rows(
    predictions: list[dict[str, Any]],
    ground_truths: list[dict[str, Any]],
    *,
    protocol: Protocol = "ours",
    include_missing: bool = True,
    verbose: bool = False,
    return_details: bool = True,
) -> dict[str, Any]:
    """Grade JSONL-style prediction and ground-truth rows."""
    if protocol == "both":
        if return_details:
            metrics, details = evaluate_markush_both_protocols(
                predictions,
                ground_truths,
                include_missing=include_missing,
                return_details=True,
                verbose=verbose,
            )
            return {"protocol": "both", "metrics": metrics, "per_sample": details}
        metrics = evaluate_markush_both_protocols(
            predictions,
            ground_truths,
            include_missing=include_missing,
            return_details=False,
            verbose=verbose,
        )
        return {"protocol": "both", "metrics": metrics}

    if protocol not in {"ours", "mg2", "strict"}:
        raise ValueError(f"Unknown grading protocol: {protocol}")

    if return_details:
        metrics, details = evaluate_markush_mcs(
            predictions,
            ground_truths,
            include_missing=include_missing,
            return_details=True,
            verbose=verbose,
            protocol=protocol,
        )
        return {"protocol": protocol, "metrics": metrics, "per_sample": details}
    metrics = evaluate_markush_mcs(
        predictions,
        ground_truths,
        include_missing=include_missing,
        return_details=False,
        verbose=verbose,
        protocol=protocol,
    )
    return {"protocol": protocol, "metrics": metrics}


__all__ = [
    "Protocol",
    "_safe_mean",
    "_bool_mean",
    "_aggregate_sample_results",
    "evaluate_markush_mcs",
    "evaluate_markush_both_protocols",
    "flatten_both_protocol_metrics",
    "load_jsonl",
    "_format_percent",
    "format_metrics_summary",
    "main",
    "_single_prediction_row",
    "_single_ground_truth_row",
    "grade",
    "grade_both",
    "grade_rows",
]
