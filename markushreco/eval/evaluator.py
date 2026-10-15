#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprehensive Markush Evaluator.

Provides high-level dataset evaluation, multi-model benchmarking against ground truth,
summary table formatting, and export (JSON / CSV).
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from markushreco.eval.canonicalize import canonicalize_markush
from markushreco.eval.markush_graph import markush_graph_equal
from markushreco.eval.metrics import (
    compute_markush_prediction_quality,
    evaluate_markush_both_protocols,
    grade,
    grade_both,
)


class MarkushEvaluator:
    """Evaluator for Markush CXSMILES predictions supporting dual protocols:
    - Glyph Strict Graph Isomorphism ("ours" / "strict")
    - MarkushGrapher-2 compatible protocol ("mg2")
    """

    def __init__(self, verbose: bool = False):
        self.verbose = verbose

    @staticmethod
    def load_data(source: str | Path | dict[str, str] | Sequence[dict[str, Any]]) -> dict[str, str]:
        """Load data from file path (CSV or JSONL), dict, or list of dicts.

        Returns a mapping of ``{sample_id: cxsmiles_str}``.
        """
        if isinstance(source, dict):
            return {str(k).strip(): str(v).strip() for k, v in source.items() if str(k).strip()}

        if isinstance(source, (list, tuple)):
            res: dict[str, str] = {}
            for item in source:
                if not isinstance(item, dict):
                    continue
                sid = str(item.get("id") or item.get("image_name") or item.get("name") or "").strip()
                val = str(
                    item.get("cxsmiles")
                    or item.get("prediction")
                    or item.get("annotation")
                    or item.get("target")
                    or item.get("cxsmiles_opt")
                    or ""
                ).strip()
                if sid:
                    res[sid] = val
            return res

        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        ext = path.suffix.lower()
        if ext == ".jsonl":
            return MarkushEvaluator._load_jsonl(path)
        if ext in (".csv", ".tsv", ".txt"):
            return MarkushEvaluator._load_csv(path)
        if ext == ".json":
            return MarkushEvaluator._load_json(path)

        raise ValueError(f"Unsupported file format: {ext} for {path}")

    @staticmethod
    def _load_csv(filepath: Path) -> dict[str, str]:
        data: dict[str, str] = {}
        with open(filepath, "r", encoding="utf-8-sig", errors="ignore") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if not header:
                return data

            h_lower = [h.strip().lower() for h in header]
            img_idx = -1
            for cand in ("image_name", "id", "image", "img", "filename", "name"):
                if cand in h_lower:
                    img_idx = h_lower.index(cand)
                    break
            if img_idx == -1:
                img_idx = 0

            cxs_idx = -1
            for cand in ("cxsmiles", "prediction", "pred", "annotation", "target", "cxsmiles_opt", "smiles"):
                if cand in h_lower:
                    cxs_idx = h_lower.index(cand)
                    break
            if cxs_idx == -1:
                cxs_idx = 1 if len(header) > 1 else 0

            for row in reader:
                if not row or len(row) <= max(img_idx, cxs_idx):
                    continue
                img_name = row[img_idx].strip()
                cxs = row[cxs_idx].strip()
                if img_name:
                    data[img_name] = cxs
        return data

    @staticmethod
    def _load_jsonl(filepath: Path) -> dict[str, str]:
        data: dict[str, str] = {}
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                sid = str(item.get("id") or item.get("image_name") or "").strip()
                cxs = str(
                    item.get("cxsmiles")
                    or item.get("prediction")
                    or item.get("annotation")
                    or item.get("cxsmiles_opt")
                    or ""
                ).strip()
                if sid:
                    data[sid] = cxs
        return data

    @staticmethod
    def _load_json(filepath: Path) -> dict[str, str]:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = json.load(f)
        if isinstance(content, dict):
            return {str(k).strip(): str(v).strip() for k, v in content.items()}
        if isinstance(content, list):
            return MarkushEvaluator.load_data(content)
        return {}

    def evaluate_single(
        self,
        pred_cxsmiles: str,
        gt_cxsmiles: str,
        *,
        remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True,
    ) -> dict[str, Any]:
        """Evaluate a single prediction against a single ground-truth Markush CXSMILES."""
        # 1. Glyph Strict Graph Isomorphism
        try:
            g_res = markush_graph_equal(gt_cxsmiles, pred_cxsmiles, remove_stereo=remove_stereo)
            glyph_strict = bool(g_res.equal and g_res.valid_gt and g_res.valid_pred)
            valid_pred = bool(g_res.valid_pred)
            valid_gt = bool(g_res.valid_gt)
        except Exception:
            glyph_strict = False
            valid_pred = False
            valid_gt = False

        # 2. MG2 Protocol (with canonicalization)
        is_mg2_official = False
        tanimoto = 0.0
        inchi_equality = False
        r_score = None
        m_score = None
        sg_score = None

        try:
            gt_canon = canonicalize_markush(gt_cxsmiles)
            pred_canon = canonicalize_markush(pred_cxsmiles) if pred_cxsmiles else None
            if gt_canon and pred_canon:
                scores = compute_markush_prediction_quality(
                    pred_canon,
                    gt_canon,
                    remove_stereo=remove_stereo,
                    remove_double_bond_stereo=remove_double_bond_stereo,
                    protocol="mg2",
                )
                is_mg2_official = bool(scores.get("cxsmi_equality", False))
                tanimoto = float(scores.get("tanimoto", 0.0))
                inchi_equality = bool(scores.get("inchi_equality", False))
                r_score = scores.get("r")
                m_score = scores.get("m")
                sg_score = scores.get("sg")
        except Exception:
            pass

        return {
            "glyph_strict": glyph_strict,
            "mg2_official": is_mg2_official,
            "valid_pred": valid_pred,
            "valid_gt": valid_gt,
            "tanimoto": tanimoto,
            "inchi_equality": inchi_equality,
            "r": r_score,
            "m": m_score,
            "sg": sg_score,
            "string_equality": (pred_cxsmiles.strip() == gt_cxsmiles.strip()),
        }

    def evaluate_predictions(
        self,
        predictions: dict[str, str],
        ground_truths: dict[str, str],
        *,
        common_keys_only: bool = True,
        remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True,
        return_details: bool = False,
    ) -> dict[str, Any] | tuple[dict[str, Any], list[dict[str, Any]]]:
        """Evaluate a full dataset of predictions against ground truths.

        Parameters
        ----------
        predictions : dict[str, str]
            {sample_id: pred_cxsmiles}
        ground_truths : dict[str, str]
            {sample_id: gt_cxsmiles}
        common_keys_only : bool, default=True
            If True, only evaluate samples present in both predictions and ground_truths.
            If False, evaluate all ground_truth samples (missing counted as invalid).
        return_details : bool, default=False
            If True, return (aggregate_metrics, per_sample_details).
        """
        if common_keys_only:
            keys = [k for k in ground_truths if k in predictions]
        else:
            keys = list(ground_truths.keys())

        total = len(keys)
        glyph_strict_hits = 0
        mg2_official_hits = 0
        valid_count = 0
        string_hits = 0
        tanimoto_list: list[float] = []
        inchi_list: list[float] = []
        r_list: list[float] = []
        m_list: list[float] = []
        sg_list: list[float] = []

        details: list[dict[str, Any]] = []

        for k in keys:
            gt_cxs = ground_truths[k]
            pred_cxs = predictions.get(k, "")

            sample_eval = self.evaluate_single(
                pred_cxs,
                gt_cxs,
                remove_stereo=remove_stereo,
                remove_double_bond_stereo=remove_double_bond_stereo,
            )
            sample_eval["id"] = k
            sample_eval["gt_cxsmiles"] = gt_cxs
            sample_eval["pred_cxsmiles"] = pred_cxs
            details.append(sample_eval)

            if sample_eval["glyph_strict"]:
                glyph_strict_hits += 1
            if sample_eval["mg2_official"]:
                mg2_official_hits += 1
            if sample_eval["valid_pred"]:
                valid_count += 1
            if sample_eval["string_equality"]:
                string_hits += 1

            tanimoto_list.append(sample_eval["tanimoto"])
            inchi_list.append(1.0 if sample_eval["inchi_equality"] else 0.0)

            if sample_eval["r"] is not None:
                r_list.append(sample_eval["r"])
            if sample_eval["m"] is not None:
                m_list.append(sample_eval["m"])
            if sample_eval["sg"] is not None:
                sg_list.append(sample_eval["sg"])

        metrics = {
            "total": total,
            "valid_count": valid_count,
            "valid_rate": round(valid_count / total, 4) if total else 0.0,
            "glyph_strict_hits": glyph_strict_hits,
            "glyph_strict_acc": round(glyph_strict_hits / total, 4) if total else 0.0,
            "mg2_official_hits": mg2_official_hits,
            "mg2_official_acc": round(mg2_official_hits / total, 4) if total else 0.0,
            "tanimoto": round(float(np.mean(tanimoto_list)), 4) if tanimoto_list else 0.0,
            "inchi_equality": round(float(np.mean(inchi_list)), 4) if inchi_list else 0.0,
            "r_accuracy": round(float(np.mean(r_list)), 4) if r_list else 0.0,
            "m_accuracy": round(float(np.mean(m_list)), 4) if m_list else 0.0,
            "sg_accuracy": round(float(np.mean(sg_list)), 4) if sg_list else 0.0,
            "string_exact_hits": string_hits,
            "string_exact_acc": round(string_hits / total, 4) if total else 0.0,
        }

        if return_details:
            return metrics, details
        return metrics

    def evaluate_models(
        self,
        models: dict[str, str | Path | dict[str, str]],
        ground_truth: str | Path | dict[str, str],
        *,
        common_keys_only: bool = True,
        remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """Evaluate multiple models against a single ground truth dataset."""
        gt_data = self.load_data(ground_truth)
        active_models: dict[str, dict[str, str]] = {}

        for name, src in models.items():
            try:
                active_models[name] = self.load_data(src)
            except Exception as exc:
                print(f"[-] Warning: Failed to load model [{name}]: {exc}")

        # Compute intersection of keys across all models if common_keys_only
        if common_keys_only and active_models:
            common_keys = set(gt_data.keys())
            for m_data in active_models.values():
                common_keys &= set(m_data.keys())
            filtered_gt = {k: gt_data[k] for k in common_keys}
            print(f"[+] Common samples across all models: {len(filtered_gt)} / Total GT: {len(gt_data)}")
        else:
            filtered_gt = gt_data

        results: dict[str, dict[str, Any]] = {}
        for model_name, model_preds in active_models.items():
            if self.verbose:
                print(f"[EVAL] Evaluating model [{model_name}] ({len(filtered_gt)} samples)...")
            res = self.evaluate_predictions(
                model_preds,
                filtered_gt,
                common_keys_only=True,
                remove_stereo=remove_stereo,
                remove_double_bond_stereo=remove_double_bond_stereo,
                return_details=False,
            )
            results[model_name] = res  # type: ignore[assignment]

        return results

    @staticmethod
    def format_summary_table(
        results: dict[str, dict[str, Any]],
        dataset_name: str = "Markush Evaluation",
    ) -> str:
        """Format evaluation results into a clean CLI markdown / ASCII table."""
        lines = []
        lines.append(f"\n==================== 【{dataset_name}】评测结果对比汇总 ====================")
        header = f"{'模型名称 (Model)':<26} | {'Glyph严格匹配':<16} | {'MG2官方指标':<14} | {'骨架InChI':<10} | {'指纹Tanimoto':<12} | {'有效率':<8} | {'R基团准确率':<10} | {'位置变体(m)':<10}"
        lines.append(header)
        lines.append("-" * len(header))

        for m_name, m in results.items():
            g_acc = f"{m.get('glyph_strict_acc', 0.0) * 100:.2f}% ({m.get('glyph_strict_hits', 0)}/{m.get('total', 0)})"
            mg_acc = f"{m.get('mg2_official_acc', 0.0) * 100:.2f}% ({m.get('mg2_official_hits', 0)}/{m.get('total', 0)})"
            inchi_str = f"{m.get('inchi_equality', 0.0) * 100:.2f}%"
            tani_str = f"{m.get('tanimoto', 0.0):.4f}"
            val_str = f"{m.get('valid_rate', 0.0) * 100:.2f}%"
            r_str = f"{m.get('r_accuracy', 0.0) * 100:.2f}%"
            m_str = f"{m.get('m_accuracy', 0.0) * 100:.2f}%"

            row = f"{m_name:<26} | {g_acc:<16} | {mg_acc:<14} | {inchi_str:<10} | {tani_str:<12} | {val_str:<8} | {r_str:<10} | {m_str:<10}"
            lines.append(row)

        lines.append("-" * len(header))
        return "\n".join(lines)

    @staticmethod
    def save_report(
        results: dict[str, Any],
        output_path: str | Path,
    ) -> None:
        """Save evaluation results to JSON or CSV."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        if out_p.suffix.lower() == ".csv":
            with open(out_p, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                header = [
                    "model",
                    "total",
                    "valid_rate",
                    "glyph_strict_acc",
                    "glyph_strict_hits",
                    "mg2_official_acc",
                    "mg2_official_hits",
                    "inchi_equality",
                    "tanimoto",
                    "r_accuracy",
                    "m_accuracy",
                    "sg_accuracy",
                    "string_exact_acc",
                ]
                writer.writerow(header)
                for m_name, m in results.items():
                    if not isinstance(m, dict):
                        continue
                    writer.writerow([
                        m_name,
                        m.get("total", 0),
                        m.get("valid_rate", 0.0),
                        m.get("glyph_strict_acc", 0.0),
                        m.get("glyph_strict_hits", 0),
                        m.get("mg2_official_acc", 0.0),
                        m.get("mg2_official_hits", 0),
                        m.get("inchi_equality", 0.0),
                        m.get("tanimoto", 0.0),
                        m.get("r_accuracy", 0.0),
                        m.get("m_accuracy", 0.0),
                        m.get("sg_accuracy", 0.0),
                        m.get("string_exact_acc", 0.0),
                    ])
        else:
            with open(out_p, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=2)


__all__ = ["MarkushEvaluator"]
