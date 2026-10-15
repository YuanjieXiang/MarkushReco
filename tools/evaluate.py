#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Command-Line Interface for Standard Markush Evaluation.

Supports single-model and multi-model benchmarking against Ground Truth,
producing Glyph Strict Graph Isomorphism and MG2-compatible metrics.

Examples:
    # Single model evaluation:
    python tools/evaluate.py --gt data/journal/gt.csv --pred run/journal_output.csv

    # Multiple models comparison:
    python tools/evaluate.py --gt data/journal/gt.csv \
        --pred MarkushReco=run/journal_output.csv \
               MolScribe=run/journal_output_ms.csv \
               MarkushGrapher=run/markushgrapher_journal_output.csv \
        --output results.json

    # Base directory evaluation (journal / uspto_markush / ip5):
    python tools/evaluate.py --base-dir experiments --dataset journal
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

# Ensure stdout handles UTF-8 on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Ensure repo root is in sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from markushreco.eval.evaluator import MarkushEvaluator


def parse_model_args(pred_args: list[str]) -> dict[str, str]:
    """Parse prediction file arguments into a {model_name: filepath} dictionary.

    Supports:
        --pred path1.csv path2.csv
        --pred ModelA=path1.csv ModelB=path2.csv
    """
    models: dict[str, str] = {}
    for item in pred_args:
        if "=" in item:
            name, path = item.split("=", 1)
            models[name.strip()] = path.strip()
        else:
            p = Path(item)
            name = p.stem
            # Clean up common suffixes
            for suffix in ("_output", "_pred", "_predictions", "_results"):
                if name.endswith(suffix):
                    name = name[: -len(suffix)]
            models[name] = item
    return models


def evaluate_from_base_dir(
    base_dir: str | Path,
    dataset_name: str,
    evaluator: MarkushEvaluator,
) -> dict[str, dict[str, Any]] | None:
    """Evaluate standard benchmark layout in base_dir."""
    b_dir = Path(base_dir)
    gt_file = b_dir / f"{dataset_name}_gt.csv"
    if not gt_file.exists():
        # Fallback to data/{dataset_name}/gt.csv
        data_gt = REPO_ROOT / "data" / dataset_name / "gt.csv"
        if data_gt.exists():
            gt_file = data_gt
        else:
            print(f"[-] Ground Truth file not found for dataset '{dataset_name}': {gt_file}")
            return None

    # Common model search paths
    candidate_models = [
        ("MarkushReco", b_dir / "run" / f"{dataset_name}_output.csv"),
        ("MolScribe_finetuned", b_dir / "run" / f"{dataset_name}_output_ms_finetuned.csv"),
        ("MolNexTR_finetuned", b_dir / "run" / f"{dataset_name}_output_molnextr_finetuned.csv"),
        ("MarkushGrapher (Baseline)", b_dir / "run" / f"markushgrapher_{dataset_name}_output.csv"),
    ]

    active_models: dict[str, str] = {}
    for name, path in candidate_models:
        if path.exists():
            active_models[name] = str(path)

    if not active_models:
        print(f"[-] No candidate model predictions found in {b_dir / 'run'} for '{dataset_name}'")
        return None

    print(f"\n=======================================================")
    print(f" 开始评估数据集: {dataset_name} (GT: {gt_file.name})")
    print(f"=======================================================")

    results = evaluator.evaluate_models(
        active_models,
        str(gt_file),
        common_keys_only=True,
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Markush evaluation tool (Glyph Strict Graph Match + MG2 official metrics)"
    )
    parser.add_argument("--gt", type=str, help="Path to Ground Truth CSV or JSONL file")
    parser.add_argument(
        "--pred",
        nargs="+",
        help="Path(s) to prediction CSV/JSONL files. Can be 'ModelName=path.csv' or just 'path.csv'",
    )
    parser.add_argument(
        "--base-dir",
        type=str,
        default=None,
        help="Base directory containing standard dataset GTs and run/ model outputs (e.g. experiments/)",
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default=None,
        help="Dataset name for base-dir mode: 'journal', 'uspto_markush', 'ip5', or 'all'",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Output path to save evaluation summary (JSON or CSV)",
    )
    parser.add_argument(
        "--dataset-name",
        type=str,
        default="Markush Evaluation",
        help="Display title for the summary table",
    )
    parser.add_argument(
        "--all-gt",
        action="store_true",
        help="Evaluate all GT samples even if missing in predictions (default: evaluate common samples)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable detailed progress logging",
    )

    args = parser.parse_args()
    evaluator = MarkushEvaluator(verbose=args.verbose)

    # Mode 1: Base directory multi-dataset evaluation
    if args.base_dir and (args.dataset or not args.gt):
        datasets = ["journal", "uspto_markush", "ip5"] if (args.dataset in ("all", None)) else [args.dataset]
        all_results: dict[str, Any] = {}
        for d in datasets:
            res = evaluate_from_base_dir(args.base_dir, d, evaluator)
            if res:
                all_results[d] = res
                print(evaluator.format_summary_table(res, dataset_name=d))

        if args.output and all_results:
            evaluator.save_report(all_results, args.output)
            print(f"\n[+] Full evaluation results saved to: {args.output}")
        return 0

    # Mode 2: Explicit --gt and --pred files
    if not args.gt:
        parser.error("Either --gt must be provided, or --base-dir with --dataset.")
    if not args.pred:
        parser.error("At least one prediction file must be provided via --pred.")

    models = parse_model_args(args.pred)
    common_keys_only = not args.all_gt

    print(f"\n[+] Ground Truth: {args.gt}")
    print(f"[+] Evaluating {len(models)} model(s): {', '.join(models.keys())}")

    results = evaluator.evaluate_models(
        models,
        args.gt,
        common_keys_only=common_keys_only,
    )

    # Print summary table
    table_str = evaluator.format_summary_table(results, dataset_name=args.dataset_name)
    print(table_str)

    # Save report if requested
    if args.output:
        evaluator.save_report(results, args.output)
        print(f"\n[+] Evaluation report successfully saved to: {args.output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
