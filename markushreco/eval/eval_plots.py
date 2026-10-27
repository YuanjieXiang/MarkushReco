# -*- coding: utf-8 -*-
"""Visualization and CLI Comparison Utilities for Markush Evaluation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from markushreco.core.utils.eval_utils import (
    calculate_average_metrics,
    compute_markush_prediction_quality,
)


def plot_metrics_comparison(
    summary1: Dict[str, Any],
    summary2: Dict[str, Any],
    model1_name: str,
    model2_name: str,
    output_path: str = "metrics_comparison.png",
) -> None:
    """Plot bar chart comparing two evaluation metric summaries."""
    labels = [
        "Valid Rate",
        "Tanimoto Avg",
        "Fragments Equal",
        "R-group Avg",
        "M-section Avg",
        "Sg-section Avg",
        "Overall Exact",
    ]
    y1 = [
        summary1["valid_rate"],
        summary1["tanimoto_avg"],
        summary1["num_fragments_equal_rate"],
        summary1["r_avg"],
        summary1["m_avg"],
        summary1["sg_avg"],
        summary1["cxsmi_equality_rate"],
    ]
    y2 = [
        summary2["valid_rate"],
        summary2["tanimoto_avg"],
        summary2["num_fragments_equal_rate"],
        summary2["r_avg"],
        summary2["m_avg"],
        summary2["sg_avg"],
        summary2["cxsmi_equality_rate"],
    ]

    x = np.arange(len(labels))
    width = 0.35

    fig, ax = plt.subplots(figsize=(12, 6))
    rects1 = ax.bar(x - width / 2, y1, width, label=model1_name, color="#1f77b4")
    rects2 = ax.bar(x + width / 2, y2, width, label=model2_name, color="#ff7f0e")

    ax.set_ylabel("Scores (0.0 - 1.0)")
    ax.set_title("Markush Core Metrics Comparison")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=15)
    ax.legend()
    ax.set_ylim(0, 1.1)

    ax.bar_label(rects1, fmt="%.3f", padding=3)
    ax.bar_label(rects2, fmt="%.3f", padding=3)

    fig.tight_layout()
    plt.savefig(output_path, dpi=300)
    plt.close(fig)
    print(f"\n[+] Metric comparison figure saved to: {output_path}")


def evaluate_models(
    gt_file: str,
    pred1_file: str,
    pred2_file: str,
    save_dir: str | None = None,
) -> None:
    """Compare predictions from two models against ground truth and generate reports/charts."""
    if save_dir is None:
        repo_root = next(
            (
                p
                for p in Path(__file__).resolve().parents
                if (p / "markushreco").is_dir()
            ),
            Path(__file__).resolve().parents[2],
        )
        save_dir = os.path.join(str(repo_root / "experiments"), r"run\eval")
    os.makedirs(save_dir, exist_ok=True)

    print("Loading datasets...")
    gt_file = gt_file if gt_file.endswith(".csv") else f"{gt_file}.csv"
    pred1_file = pred1_file if pred1_file.endswith(".csv") else f"{pred1_file}.csv"
    pred2_file = pred2_file if pred2_file.endswith(".csv") else f"{pred2_file}.csv"

    df_gt = pd.read_csv(gt_file)[["image_name", "cxsmiles"]].rename(
        columns={"cxsmiles": "gt_smiles"}
    )
    df_pred1 = pd.read_csv(pred1_file)[["image_name", "cxsmiles"]].rename(
        columns={"cxsmiles": "pred1_smiles"}
    )
    df_pred2 = pd.read_csv(pred2_file)[["image_name", "cxsmiles"]].rename(
        columns={"cxsmiles": "pred2_smiles"}
    )

    df = pd.merge(df_gt, df_pred1, on="image_name", how="inner")
    df = pd.merge(df, df_pred2, on="image_name", how="inner")

    print(f"Data merged successfully, total {len(df)} images to evaluate.")

    model1_results = []
    model2_results = []
    detailed_records = []

    for _, row in df.iterrows():
        image_name = row["image_name"]
        gt_smi = row["gt_smiles"]
        pred1_smi = row["pred1_smiles"]
        pred2_smi = row["pred2_smiles"]

        # Official core evaluation functions
        res1 = compute_markush_prediction_quality(pred1_smi, gt_smi)
        res2 = compute_markush_prediction_quality(pred2_smi, gt_smi)

        model1_results.append(res1)
        model2_results.append(res2)

        record = {
            "image_name": image_name,
            "gt_smiles": gt_smi,
            "pred1_smiles": pred1_smi,
            "pred2_smiles": pred2_smi,
        }
        for k, v in res1.items():
            record[f"m1_{k}"] = v
        for k, v in res2.items():
            record[f"m2_{k}"] = v
        detailed_records.append(record)

    df_details = pd.DataFrame(detailed_records)
    details_path = os.path.join(save_dir, "detailed_evaluation_results.csv")
    df_details.to_csv(details_path, index=False)
    print(f"\n[+] Detailed comparison results saved to: {details_path}")

    summary1 = calculate_average_metrics(model1_results)
    summary2 = calculate_average_metrics(model2_results)

    df_summary = pd.DataFrame(
        [summary1, summary2],
        index=["MarkushReco_USPTO_Results", "MarkushGrapher_USPTO_Output"],
    )
    summary_path = os.path.join(save_dir, "summary_metrics.csv")
    df_summary.to_csv(summary_path)
    print(f"[+] Summary metrics saved to: {summary_path}")
    print("\n==== Summary Metrics Overview ====")
    print(df_summary.T)

    plot_metrics_comparison(
        summary1,
        summary2,
        model1_name="MarkushReco",
        model2_name="MarkushGrapher",
        output_path=os.path.join(save_dir, "metrics_comparison_bar.png"),
    )


if __name__ == "__main__":
    repo_root = next(
        (
            p
            for p in Path(__file__).resolve().parents
            if (p / "markushreco").is_dir()
        ),
        Path(__file__).resolve().parents[2],
    )
    base_dir = str(repo_root / "experiments")
    save_directory = os.path.join(base_dir, r"run\eval")
    os.makedirs(save_directory, exist_ok=True)
    GT_CSV, PRED1_CSV, PRED2_CSV = (
        os.path.join(base_dir, "uspto_markush_gt.csv"),
        os.path.join(base_dir, r"run\markushreco_uspto_output.csv"),
        os.path.join(base_dir, r"run\markushgrapher_uspto_output.csv"),
    )
    if (
        os.path.exists(GT_CSV)
        and os.path.exists(PRED1_CSV)
        and os.path.exists(PRED2_CSV)
    ):
        evaluate_models(GT_CSV, PRED1_CSV, PRED2_CSV, save_dir=save_directory)
    else:
        print("Error: Specified CSV files not found; verify input files in directory.")
