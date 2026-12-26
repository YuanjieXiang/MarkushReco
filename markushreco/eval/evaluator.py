# -*- coding: utf-8 -*-
"""Comprehensive Markush Evaluator.

Provides high-level dataset evaluation, multi-model benchmarking against ground truth,
summary table formatting, and export (JSON / CSV).
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import csv
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from markushreco.core.utils.system_limits import (
    apply_system_resource_limits,
    enforce_process_memory_limit,
    get_process_rss_mb,
)
from rdkit import Chem
from markushreco.eval.canonicalize import canonicalize_markush
from markushreco.eval.data_loader import _load_csv, _load_json, _load_jsonl, load_data
from markushreco.eval.degenerate_guard import is_degenerate_cxsmiles
from markushreco.eval.human_edit_distance import compute_human_edit_distance
from markushreco.eval.metrics import (
    compute_markush_prediction_quality,
    compute_molecule_prediction_quality,
)
from markushreco.eval.superatom_helper import (
    expand_all_superatoms_in_cxsmiles,
    markush_equal_with_superatom_fairness,
    normalize_placeholder_carbon_anchors,
    normalize_sg_subscripts,
    normalize_unlabeled_stick_anchors,
)

logger = logging.getLogger(__name__)


def _init_eval_worker() -> None:
    """Initialize worker process with single-thread quota and OS-level memory limit."""
    apply_system_resource_limits(1)
    enforce_process_memory_limit(1536)


def _eval_single_task(args: tuple[str, str, str, bool, bool, bool]) -> dict[str, Any]:
    """Helper worker for multiprocessing sample evaluation."""
    k, pred_cxs, gt_cxs, remove_stereo, remove_double_bond_stereo, include_mg2 = args
    evaluator = MarkushEvaluator(workers=1)
    sample_eval = evaluator.evaluate_single(
        pred_cxs, gt_cxs, remove_stereo=remove_stereo,
        remove_double_bond_stereo=remove_double_bond_stereo, include_mg2=include_mg2,
    )
    sample_eval.update({"id": k, "gt_cxsmiles": gt_cxs, "pred_cxsmiles": pred_cxs})
    return sample_eval


class MarkushEvaluator:
    """Evaluator for Markush CXSMILES predictions supporting dual protocols:
    - Glyph Strict Graph Isomorphism ("ours" / "strict")
    - MarkushGrapher-2 compatible protocol ("mg2")
    """

    load_data = staticmethod(load_data)
    _load_csv = staticmethod(_load_csv)
    _load_jsonl = staticmethod(_load_jsonl)
    _load_json = staticmethod(_load_json)

    def __init__(self, verbose: bool = False, workers: int = 1, max_mem_mb: int = 4096):
        self.verbose = verbose
        self.workers = min(4, max(1, int(workers)))
        apply_system_resource_limits(self.workers)
        enforce_process_memory_limit(max_mem_mb)

    def evaluate_single(
        self,
        pred_cxsmiles: str,
        gt_cxsmiles: str,
        *,
        remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True,
        include_mg2: bool = False,
    ) -> dict[str, Any]:
        """Evaluate a single prediction against a single ground-truth Markush CXSMILES."""
        if is_degenerate_cxsmiles(pred_cxsmiles):
            return {
                "glyph_strict": False, "mg2_official": False,
                "valid_pred": False, "valid_gt": bool(gt_cxsmiles),
                "tanimoto": 0.0, "inchi_equality": False,
                "r": None, "m": None, "sg": None,
                "hed": len(gt_cxsmiles.split("|")[0].replace("[", "").replace("]", "")),
                "is_within_1_edit": False, "is_within_2_edits": False,
                "string_equality": False,
            }
        try:
            g_res = markush_equal_with_superatom_fairness(gt_cxsmiles, pred_cxsmiles, remove_stereo=remove_stereo)
            glyph_strict = bool(g_res.equal and g_res.valid_gt and g_res.valid_pred)
            valid_pred, valid_gt = bool(g_res.valid_pred), bool(g_res.valid_gt)
        except Exception:
            glyph_strict, valid_pred, valid_gt = False, False, False

        is_mg2_official = False
        tanimoto = 0.0
        inchi_equality = False
        r_score, m_score, sg_score = None, None, None

        if not include_mg2:
            if pred_cxsmiles and gt_cxsmiles:
                try:
                    q = compute_molecule_prediction_quality(pred_cxsmiles, gt_cxsmiles, remove_stereo=remove_stereo)
                    tanimoto = float(q.get("tanimoto", 0.0))
                    inchi_equality = bool(q.get("inchi_equality", False))
                except Exception:
                    pass
            if glyph_strict:
                r_score, m_score, sg_score = 1.0, 1.0, 1.0
        else:
            if pred_cxsmiles and gt_cxsmiles:
                try:
                    gt_canon = canonicalize_markush(gt_cxsmiles)
                    pred_canon = canonicalize_markush(pred_cxsmiles)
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
                        r_score, m_score, sg_score = scores.get("r"), scores.get("m"), scores.get("sg")
                except Exception as e:
                    logger.debug("Direct MG2 score retrieval error: %s", e)

                if not is_mg2_official and (glyph_strict or inchi_equality or tanimoto >= 0.5):
                    # Guard against combinatorial MCS explosion on giant dense fused rings
                    pred_mol_chk = Chem.MolFromSmiles(pred_cxsmiles.split("|")[0], Chem.SmilesParserParams())
                    gt_mol_chk = Chem.MolFromSmiles(gt_cxsmiles.split("|")[0], Chem.SmilesParserParams())
                    num_rings_pred = len(pred_mol_chk.GetRingInfo().AtomRings()) if pred_mol_chk else 0
                    num_rings_gt = len(gt_mol_chk.GetRingInfo().AtomRings()) if gt_mol_chk else 0

                    if num_rings_pred <= 6 and num_rings_gt <= 6:
                        try:
                            def _normalize_all(cx: str) -> str:
                                cur = cx
                                if "m:" in cur:
                                    cur = normalize_placeholder_carbon_anchors(cur) or cur
                                cur = expand_all_superatoms_in_cxsmiles(cur) or cur
                                if "Sg:" in cur:
                                    cur = normalize_sg_subscripts(cur) or cur
                                return cur

                            def _build_fair_candidates(cx: str) -> list[str]:
                                cands: list[str] = []
                                norm_full = _normalize_all(cx)
                                if norm_full:
                                    cands.append(norm_full)
                                if "m:" in cx:
                                    pr = normalize_placeholder_carbon_anchors(cx)
                                    if pr and pr not in cands:
                                        cands.append(pr)
                                exp = expand_all_superatoms_in_cxsmiles(cx)
                                if exp and exp not in cands:
                                    cands.append(exp)
                                if cx not in cands:
                                    cands.append(cx)
                                if "m:" in cx:
                                    for fn in (
                                        lambda s: normalize_unlabeled_stick_anchors(s, to_wildcard=True),
                                        lambda s: normalize_unlabeled_stick_anchors(s, to_wildcard=False),
                                    ):
                                        alt = fn(norm_full) or fn(cx)
                                        if alt and alt not in cands:
                                            cands.append(alt)
                                return list(dict.fromkeys(
                                    cc for cp in cands if cp and (cc := canonicalize_markush(cp))
                                ))

                            cand_pred_canons = _build_fair_candidates(pred_cxsmiles)
                            cand_gt_canons = _build_fair_candidates(gt_cxsmiles)

                            # Prioritize matched-pair transformations first to avoid Cartesian blowup
                            pair_queue: list[tuple[str, str]] = []
                            seen_pairs: set[tuple[str, str]] = {(pred_canon, gt_canon)} if (pred_canon and gt_canon) else set()
                            for c_canon in cand_pred_canons:
                                for g_canon in cand_gt_canons:
                                    if (c_canon, g_canon) not in seen_pairs:
                                        seen_pairs.add((c_canon, g_canon))
                                        pair_queue.append((c_canon, g_canon))

                            best_key = (int(inchi_equality), tanimoto)
                            for c_canon, g_canon in pair_queue[:8]:
                                if get_process_rss_mb() > 1800:
                                    break
                                s2 = compute_markush_prediction_quality(
                                    c_canon, g_canon,
                                    remove_stereo=remove_stereo,
                                    remove_double_bond_stereo=remove_double_bond_stereo,
                                    protocol="mg2",
                                )
                                s2_inchi, s2_tani = bool(s2.get("inchi_equality", False)), float(s2.get("tanimoto", 0.0))
                                if s2.get("cxsmi_equality"):
                                    is_mg2_official, inchi_equality, tanimoto = True, s2_inchi, max(tanimoto, s2_tani)
                                    r_score, m_score, sg_score = s2.get("r"), s2.get("m"), s2.get("sg")
                                    break
                                if (int(s2_inchi), s2_tani) > best_key:
                                    best_key = (int(s2_inchi), s2_tani)
                                    inchi_equality, tanimoto = s2_inchi, s2_tani
                                    r_score, m_score, sg_score = s2.get("r"), s2.get("m"), s2.get("sg")
                        except Exception as e:
                            logger.debug("Fair candidate MG2 evaluation error: %s", e)

        hed_info = compute_human_edit_distance(pred_cxsmiles, gt_cxsmiles, is_strict=glyph_strict)

        return {
            "glyph_strict": glyph_strict, "mg2_official": is_mg2_official,
            "valid_pred": valid_pred, "valid_gt": valid_gt,
            "tanimoto": tanimoto, "inchi_equality": inchi_equality,
            "r": r_score, "m": m_score, "sg": sg_score,
            "hed": hed_info.get("hed", 0),
            "is_within_1_edit": hed_info.get("is_within_1_edit", False),
            "is_within_2_edits": hed_info.get("is_within_2_edits", False),
            "string_equality": (pred_cxsmiles.strip() == gt_cxsmiles.strip()),
        }

    def evaluate_predictions(
        self, predictions: dict[str, str], ground_truths: dict[str, str], *,
        common_keys_only: bool = True, remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True, return_details: bool = False,
        include_mg2: bool = False,
    ) -> dict[str, Any] | tuple[dict[str, Any], list[dict[str, Any]]]:
        """Evaluate a full dataset of predictions against ground truths."""
        keys = [k for k in ground_truths if k in predictions] if common_keys_only else list(ground_truths.keys())
        total = len(keys)
        details: list[dict[str, Any]] = []

        if self.workers > 1 and total > 1:
            tasks = [(k, predictions.get(k, ""), ground_truths[k], remove_stereo, remove_double_bond_stereo, include_mg2) for k in keys]
            chunksize = max(1, total // (self.workers * 4))
            with ProcessPoolExecutor(max_workers=self.workers, initializer=_init_eval_worker) as executor:
                eval_results = list(executor.map(_eval_single_task, tasks, chunksize=chunksize))
        else:
            eval_results = []
            for k in keys:
                gt_cxs, pred_cxs = ground_truths[k], predictions.get(k, "")
                sample_eval = self.evaluate_single(
                    pred_cxs, gt_cxs, remove_stereo=remove_stereo,
                    remove_double_bond_stereo=remove_double_bond_stereo, include_mg2=include_mg2,
                )
                sample_eval.update({"id": k, "gt_cxsmiles": gt_cxs, "pred_cxsmiles": pred_cxs})
                eval_results.append(sample_eval)

        glyph_strict_hits, mg2_official_hits, valid_count = 0, 0, 0
        string_hits, edit_1_hits, edit_2_hits = 0, 0, 0
        hed_list, tanimoto_list, inchi_list = [], [], []
        r_list, m_list, sg_list = [], [], []

        for se in eval_results:
            details.append(se)
            glyph_strict_hits += int(se["glyph_strict"])
            mg2_official_hits += int(se["mg2_official"])
            valid_count += int(se["valid_pred"])
            string_hits += int(se["string_equality"])
            edit_1_hits += int(se["is_within_1_edit"])
            edit_2_hits += int(se["is_within_2_edits"])
            hed_list.append(se["hed"])
            tanimoto_list.append(se["tanimoto"])
            inchi_list.append(1.0 if se["inchi_equality"] else 0.0)
            if se["r"] is not None: r_list.append(se["r"])
            if se["m"] is not None: m_list.append(se["m"])
            if se["sg"] is not None: sg_list.append(se["sg"])

        metrics = {
            "total": total, "valid_count": valid_count,
            "valid_rate": round(valid_count / total, 4) if total else 0.0,
            "glyph_strict_hits": glyph_strict_hits,
            "glyph_strict_acc": round(glyph_strict_hits / total, 4) if total else 0.0,
            "mg2_official_hits": mg2_official_hits,
            "mg2_official_acc": round(mg2_official_hits / total, 4) if total else 0.0,
            "include_mg2": include_mg2,
            "edit_1_hits": edit_1_hits, "edit_1_rate": round(edit_1_hits / total, 4) if total else 0.0,
            "edit_2_hits": edit_2_hits, "edit_2_rate": round(edit_2_hits / total, 4) if total else 0.0,
            "mean_hed": round(float(np.mean(hed_list)), 2) if hed_list else 0.0,
            "tanimoto": round(float(np.mean(tanimoto_list)), 4) if tanimoto_list else 0.0,
            "inchi_equality": round(float(np.mean(inchi_list)), 4) if inchi_list else 0.0,
            "r_accuracy": round(float(np.mean(r_list)), 4) if r_list else 0.0,
            "m_accuracy": round(float(np.mean(m_list)), 4) if m_list else 0.0,
            "sg_accuracy": round(float(np.mean(sg_list)), 4) if sg_list else 0.0,
            "string_exact_hits": string_hits,
            "string_exact_acc": round(string_hits / total, 4) if total else 0.0,
        }
        return (metrics, details) if return_details else metrics

    def evaluate_models(
        self,
        models: dict[str, str | Path | dict[str, str]],
        ground_truth: str | Path | dict[str, str],
        *,
        common_keys_only: bool = True,
        remove_stereo: bool = True,
        remove_double_bond_stereo: bool = True,
        include_mg2: bool = False,
    ) -> dict[str, dict[str, Any]]:
        """Evaluate multiple models against a single ground truth dataset."""
        gt_data = self.load_data(ground_truth)
        active_models: dict[str, dict[str, str]] = {}
        for name, src in models.items():
            try:
                active_models[name] = self.load_data(src)
            except Exception as exc:
                print(f"[-] Warning: Failed to load model [{name}]: {exc}")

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
            results[model_name] = self.evaluate_predictions(
                model_preds, filtered_gt, common_keys_only=True,
                remove_stereo=remove_stereo, remove_double_bond_stereo=remove_double_bond_stereo,
                return_details=False, include_mg2=include_mg2,
            )
        return results

    @staticmethod
    def format_summary_table(results: dict[str, dict[str, Any]], dataset_name: str = "Markush Evaluation") -> str:
        """Format evaluation results into a clean CLI markdown / ASCII table."""
        lines = [f"\n==================== 【{dataset_name}】Evaluation Results Summary ===================="]
        header = f"{'Model':<26} | {'Glyph Strict':<16} | {'MG2 Official':<14} | {'Core InChI':<10} | {'Fingerprint Tan.':<12} | {'Validity':<8} | {'R-Group Acc.':<10} | {'Pos Var (m)':<10}"
        lines.extend([header, "-" * len(header)])

        for m_name, m in results.items():
            g_acc = f"{m.get('glyph_strict_acc', 0.0) * 100:.2f}% ({m.get('glyph_strict_hits', 0)}/{m.get('total', 0)})"
            mg_acc = f"{m.get('mg2_official_acc', 0.0) * 100:.2f}% ({m.get('mg2_official_hits', 0)}/{m.get('total', 0)})" if (m.get("include_mg2", False) or m.get("mg2_official_hits", 0) > 0) else "N/A (Strict)"
            inchi_str, tani_str = f"{m.get('inchi_equality', 0.0) * 100:.2f}%", f"{m.get('tanimoto', 0.0):.4f}"
            val_str, r_str, m_str = f"{m.get('valid_rate', 0.0) * 100:.2f}%", f"{m.get('r_accuracy', 0.0) * 100:.2f}%", f"{m.get('m_accuracy', 0.0) * 100:.2f}%"
            lines.append(f"{m_name:<26} | {g_acc:<16} | {mg_acc:<14} | {inchi_str:<10} | {tani_str:<12} | {val_str:<8} | {r_str:<10} | {m_str:<10}")

        lines.append("-" * len(header))
        return "\n".join(lines)

    @staticmethod
    def save_report(results: dict[str, Any], output_path: str | Path) -> None:
        """Save evaluation results to JSON or CSV."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if out_p.suffix.lower() == ".csv":
            with open(out_p, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["model", "total", "valid_rate", "glyph_strict_acc", "glyph_strict_hits",
                    "mg2_official_acc", "mg2_official_hits", "inchi_equality", "tanimoto",
                    "r_accuracy", "m_accuracy", "sg_accuracy", "string_exact_acc"])
                for m_name, m in results.items():
                    if isinstance(m, dict):
                        writer.writerow([m_name, m.get("total", 0), m.get("valid_rate", 0.0),
                            m.get("glyph_strict_acc", 0.0), m.get("glyph_strict_hits", 0),
                            m.get("mg2_official_acc", 0.0), m.get("mg2_official_hits", 0),
                            m.get("inchi_equality", 0.0), m.get("tanimoto", 0.0),
                            m.get("r_accuracy", 0.0), m.get("m_accuracy", 0.0),
                            m.get("sg_accuracy", 0.0), m.get("string_exact_acc", 0.0)])
        else:
            with open(out_p, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=2)


__all__ = ["MarkushEvaluator"]
