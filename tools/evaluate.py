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
from markushreco.eval.entity_counter import evaluate_dataset_entities, format_entity_summary_table
from markushreco.eval.human_edit_distance import evaluate_dataset_hed, format_hed_summary_table
from markushreco.core.utils.system_limits import (
    apply_system_resource_limits,
    enforce_process_memory_limit,
)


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


def _evaluate_and_display_all(
    evaluator: MarkushEvaluator,
    models: dict[str, str | Path | dict[str, str]],
    gt_source: str | Path | dict[str, str],
    dataset_name: str,
    common_keys_only: bool = True,
    output_path: str | Path | None = None,
    verbose: bool = False,
    include_mg2: bool = False,
    remove_stereo: bool = True,
) -> dict[str, Any]:
    """Shared evaluation and multi-dimensional display helper."""
    gt_data = evaluator.load_data(gt_source)
    loaded_models: dict[str, dict[str, str]] = {}
    for m_name, m_src in models.items():
        try:
            loaded_models[m_name] = evaluator.load_data(m_src)
        except Exception as exc:
            print(f"[-] Warning: Failed to load model [{m_name}]: {exc}")

    if common_keys_only and loaded_models:
        eval_keys = set(gt_data.keys())
        for m_data in loaded_models.values():
            eval_keys &= set(m_data.keys())
        print(f"[+] Common samples across all models: {len(eval_keys)} / Total GT: {len(gt_data)}")
    else:
        eval_keys = set(gt_data.keys())

    eval_gt = {k: gt_data[k] for k in eval_keys}
    eval_models = {
        m_name: {k: m_data.get(k, "") for k in eval_keys}
        for m_name, m_data in loaded_models.items()
    }

    results = evaluator.evaluate_models(
        eval_models,
        eval_gt,
        common_keys_only=False,
        remove_stereo=remove_stereo,
        remove_double_bond_stereo=remove_stereo,
        include_mg2=include_mg2,
    )
    table_str = evaluator.format_summary_table(results, dataset_name=dataset_name)
    print(table_str)

    hed_summaries: dict[str, dict[str, Any]] = {}
    entity_summaries: dict[str, dict[str, Any]] = {}

    for m_name, m_preds in eval_models.items():
        try:
            hed_summaries[m_name] = evaluate_dataset_hed(m_preds, eval_gt)
            entity_summaries[m_name] = evaluate_dataset_entities(m_preds, eval_gt)
        except Exception as exc:
            if verbose:
                print(f"[-] Warning: Failed to compute HED/Entities for {m_name}: {exc}")

    if hed_summaries:
        print(format_hed_summary_table(hed_summaries))
    if entity_summaries:
        print(format_entity_summary_table(entity_summaries))

    full_export = {
        "summary": results,
        "human_edit_distance": hed_summaries,
        "entity_diagnostics": entity_summaries,
    }
    if output_path:
        evaluator.save_report(full_export, output_path)
        print(f"\n[+] Full multi-dimensional evaluation report saved to: {output_path}")

    return full_export


def _find_gt_path(dataset_name: str, base_dir: Path) -> Path | None:
    """Resolve ground truth file for a given dataset."""
    gt_file = base_dir / f"{dataset_name}_gt.csv"
    if gt_file.exists():
        return gt_file
    for cand in (
        REPO_ROOT / "data" / "benchmark" / dataset_name / "gt.csv",
        REPO_ROOT / "data" / dataset_name / "gt.csv",
    ):
        if cand.exists():
            return cand
    return None


def _find_candidate_models(b_dir: Path, dataset_name: str) -> dict[str, str]:
    """Find active candidate model prediction files for a dataset."""
    prefix = "molrecbench" if dataset_name.startswith("molrecbench") else dataset_name
    specs = [
        ("MarkushGrapher-2", [b_dir / "eval" / f"{prefix}_markushgrapher.csv", b_dir / "eval" / f"{prefix}_mg2.csv"]),
        ("MarkushGlyph", [b_dir / "eval" / f"{prefix}_markushglyph.csv"]),
        ("MolParser-Mobile V2", [b_dir / "eval" / f"{prefix}_molparser.csv"]),
        ("MarkushReco (Ours)", [b_dir / "eval" / f"{prefix}_markushreco.csv", b_dir / "eval" / f"{prefix}_v3.csv"]),
    ]
    models = {}
    for name, paths in specs:
        for p in paths:
            if p.exists():
                models[name] = str(p)
                break
    return models


def evaluate_from_base_dir(
    base_dir: str | Path,
    dataset_name: str,
    evaluator: MarkushEvaluator,
    verbose: bool = False,
    include_mg2: bool = False,
    remove_stereo: bool = True,
) -> dict[str, Any] | None:
    """Evaluate standard benchmark layout in base_dir."""
    b_dir = Path(base_dir)
    gt_file = _find_gt_path(dataset_name, b_dir)
    if not gt_file:
        print(f"[-] Ground Truth file not found for dataset '{dataset_name}'")
        return None

    active_models = _find_candidate_models(b_dir, dataset_name)
    if not active_models:
        print(f"[-] No candidate model predictions found in {b_dir} for '{dataset_name}'")
        return None

    print(f"\n=======================================================")
    print(f" Evaluating dataset: {dataset_name} (GT: {gt_file.name})")
    print(f"=======================================================")

    return _evaluate_and_display_all(
        evaluator,
        active_models,
        str(gt_file),
        dataset_name=dataset_name,
        common_keys_only=True,
        verbose=verbose,
        include_mg2=include_mg2,
        remove_stereo=remove_stereo,
    )


def evaluate_combined_benchmark(
    base_dir: str | Path,
    evaluator: MarkushEvaluator,
    output_path: str | Path | None = None,
    verbose: bool = False,
    include_mg2: bool = False,
    remove_stereo: bool = True,
    all_markush_only: bool = False,
) -> dict[str, Any] | None:
    """Evaluate the combined four-source benchmark (All-Markush N=2,142 or Pooled Full N=5,637)."""
    b_dir = Path(base_dir)
    datasets = (
        ["uspto_markush", "ip5", "journal", "molrecbench_markush"]
        if all_markush_only
        else ["uspto_markush", "ip5", "journal", "molrecbench_wild_4636"]
    )
    label = "All-Markush (2,142 Samples)" if all_markush_only else "Pooled Full (5,637 Samples)"
    combined_gt: dict[str, str] = {}
    combined_models: dict[str, dict[str, str]] = {}

    for d in datasets:
        gt_path = _find_gt_path(d, b_dir)
        if not gt_path:
            print(f"[-] Cannot run combined benchmark: missing GT for {d}")
            return None
        for k, v in evaluator.load_data(gt_path).items():
            combined_gt[f"{d}__{k}"] = v
        for name, p in _find_candidate_models(b_dir, d).items():
            for k, v in evaluator.load_data(p).items():
                combined_models.setdefault(name, {})[f"{d}__{k}"] = v

    active_models = {k: v for k, v in combined_models.items() if len(v) > 0}
    if not active_models:
        print("[-] No active models found for combined benchmark.")
        return None

    print(f"\n=======================================================")
    print(f" Evaluating {label}")
    print(f"=======================================================")

    return _evaluate_and_display_all(
        evaluator,
        active_models,
        combined_gt,
        dataset_name=label,
        common_keys_only=False,
        output_path=output_path,
        verbose=verbose,
        include_mg2=include_mg2,
        remove_stereo=remove_stereo,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Markush evaluation tool (Glyph Strict Graph Match + MG2 official metrics + HED + Entities)"
    )
    parser.add_argument("--gt", type=str, help="Path to Ground Truth CSV or JSONL file")
    parser.add_argument("--pred", nargs="+", help="Path(s) to prediction CSV/JSONL files (Model=path.csv)")
    parser.add_argument("--base-dir", type=str, default=None, help="Base directory with dataset GTs and outputs")
    parser.add_argument("--dataset", type=str, default=None, help="Dataset: 'uspto_markush', 'ip5', 'journal', 'molrecbench_markush', 'molrecbench_wild_4636', 'all_markush', 'combined', 'all'")
    parser.add_argument("--output", type=str, default=None, help="Output path to save evaluation summary (JSON or CSV)")
    parser.add_argument("--dataset-name", type=str, default="Markush Evaluation", help="Display title for table")
    parser.add_argument("--all-gt", action="store_true", help="Evaluate all GT samples even if missing in predictions")
    parser.add_argument("-w", "--workers", type=int, default=1, help="Number of parallel worker processes")
    parser.add_argument("--verbose", action="store_true", help="Enable detailed progress logging")
    parser.add_argument("--include-mg2", action="store_true", help="Compute Subgraph Score & bidirectional-expanded Scaffold InChI (default: False)")
    parser.add_argument("--stereo", action="store_true", help="Enforce tetrahedral and E/Z stereochemistry (Table S5 protocol)")
    parser.add_argument("--max-mem-mb", type=int, default=2048, help="Max OS memory limit in MiB (default: 2048)")

    args = parser.parse_args()
    remove_stereo = not args.stereo
    apply_system_resource_limits(args.workers or 1)
    enforce_process_memory_limit(args.max_mem_mb)

    evaluator = MarkushEvaluator(verbose=args.verbose, workers=args.workers)

    # Mode 1: Base directory multi-dataset evaluation
    if args.base_dir and (args.dataset or not args.gt):
        if args.dataset in ("all_markush", "combined", "overall", "total"):
            evaluate_combined_benchmark(
                args.base_dir,
                evaluator,
                output_path=args.output,
                verbose=args.verbose,
                include_mg2=args.include_mg2,
                remove_stereo=remove_stereo,
                all_markush_only=(args.dataset == "all_markush"),
            )
            return 0

        datasets = ["uspto_markush", "ip5", "journal", "molrecbench_markush", "molrecbench_wild_4636"] if (args.dataset in ("all", None)) else [args.dataset]
        all_results: dict[str, Any] = {}
        for d in datasets:
            res = evaluate_from_base_dir(
                args.base_dir,
                d,
                evaluator,
                verbose=args.verbose,
                include_mg2=args.include_mg2,
                remove_stereo=remove_stereo,
            )
            if res:
                all_results[d] = res

        if args.dataset in ("all", None):
            am_res = evaluate_combined_benchmark(
                args.base_dir,
                evaluator,
                verbose=args.verbose,
                include_mg2=args.include_mg2,
                remove_stereo=remove_stereo,
                all_markush_only=True,
            )
            if am_res:
                all_results["all_markush"] = am_res
            comb_res = evaluate_combined_benchmark(
                args.base_dir,
                evaluator,
                verbose=args.verbose,
                include_mg2=args.include_mg2,
                remove_stereo=remove_stereo,
                all_markush_only=False,
            )
            if comb_res:
                all_results["combined"] = comb_res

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

    _evaluate_and_display_all(
        evaluator,
        models,
        args.gt,
        dataset_name=args.dataset_name,
        common_keys_only=common_keys_only,
        output_path=args.output,
        verbose=args.verbose,
        include_mg2=args.include_mg2,
        remove_stereo=remove_stereo,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
