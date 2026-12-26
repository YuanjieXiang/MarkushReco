#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-click authoritative reproduction of all MarkushReco manuscript & SI tables.

Reads ONLY repository-tracked ground-truth CSVs, metadata, and model predictions:
  - data/benchmark/{uspto_markush,ip5,journal,molrecbench_wild_4636}/gt.csv
  - data/benchmark/molrecbench_wild_4636/split_metadata.csv
  - experiments/eval/{uspto_markush,ip5,journal,molrecbench}_{markushgrapher,markushglyph,molparser,markushreco}.csv
  - experiments/ablation/{uspto_markush,ip5,journal,molrecbench_wild}__{a_raw_graph,...,d_ft_full}.csv

Applies a single unified protocol (include_mg2=True for bidirectional-expanded Scaffold InChI
and Subgraph Score) and strict Decimal ROUND_HALF_UP rounding throughout:
  - 2 decimals: Strict Match, Subgraph Score, Scaffold InChI, RDKit Validity, Stereo Strict, Wilson 95% CI, Mean HED
  - 1 decimal : Entity P/R/F1, HED interval percentages, composition percentages
  - 4 decimals: RDKit topological fingerprint Tanimoto similarity (2048-bit)

Usage:
    python tools/reproduce_paper_tables.py --out-dir experiments/reproduced_tables --workers 4
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Suppress repetitive worker info logs during bulk reproduction
logging.getLogger("markushreco").setLevel(logging.WARNING)

from rdkit import Chem, DataStructs
from rdkit.Chem import AllChem
from scipy.stats import binomtest

from markushreco.eval.entity_counter import count_single_sample_entities, evaluate_dataset_entities
from markushreco.eval.evaluator import MarkushEvaluator
from markushreco.eval.human_edit_distance import evaluate_dataset_hed
from markushreco.eval.superatom_helper import expand_all_superatoms_in_cxsmiles

DATASETS = [
    ("uspto_74", "USPTO-M", "uspto_markush", "data/benchmark/uspto_markush/gt.csv", "uspto_markush"),
    ("ip5_878", "IP5-M", "ip5", "data/benchmark/ip5/gt.csv", "ip5"),
    ("journal_49", "Journal-M", "journal", "data/benchmark/journal/gt.csv", "journal"),
    ("mrb_full_4636", "MRB-Wild Full", "molrecbench_wild", "data/benchmark/molrecbench_wild_4636/gt.csv", "molrecbench"),
]

MODELS = [
    ("MarkushGrapher-2", "markushgrapher"),
    ("MarkushGlyph", "markushglyph"),
    ("MolParser-Mobile V2", "molparser"),
    ("MarkushReco (Ours)", "markushreco"),
]

ABLATION_VARIANTS = [
    ("(a)", "a_raw_graph", "Raw MolScribe (Graph Only)"),
    ("(b)", "b_raw_full", "Raw MolScribe (+ Full Post-Processing)"),
    ("(c)", "c_ft_graph", "MolScribe-Markush (Graph Only)"),
    ("(c1)", "c1_ft_mod1", "+ Module 1 (Substituent & Attachment Repair)"),
    ("(c2)", "c2_ft_mod12", "+ Module 2 (Position Variation Reconstruction)"),
    ("(d)", "d_ft_full", "+ Module 3 (Frequency Variation Extraction / Full)"),
]


def r_half_up(val: float | Decimal, places: int = 2) -> float:
    d = val if isinstance(val, Decimal) else Decimal(str(val))
    q = Decimal("10") ** (-places)
    return float(d.quantize(q, rounding=ROUND_HALF_UP))


def r_pct(num: int, den: int, places: int = 2) -> float:
    if den <= 0:
        return 0.0
    return r_half_up(Decimal(num) * Decimal(100) / Decimal(den), places=places)


def wilson_ci_95(hits: int, n: int) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    z = 1.96
    ph = hits / n
    denom = 1.0 + z * z / n
    center = (ph + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(ph * (1.0 - ph) / n + z * z / (4.0 * n * n)) / denom
    return (r_half_up(100.0 * (center - half), 2), r_half_up(100.0 * (center + half), 2))


def r_entity_prf(metric_dict: dict[str, Any]) -> tuple[str, str, str]:
    """Compute P, R, F1 directly from exact integer tp/fp/fn with single ROUND_HALF_UP."""
    tp = int(metric_dict["tp"])
    fp = int(metric_dict["fp"])
    fn = int(metric_dict["fn"])
    p = Decimal(100 * tp) / Decimal(tp + fp) if (tp + fp) > 0 else Decimal(0)
    r = Decimal(100 * tp) / Decimal(tp + fn) if (tp + fn) > 0 else Decimal(0)
    f1 = (Decimal(200 * tp) / Decimal(2 * tp + fp + fn)) if (2 * tp + fp + fn) > 0 else Decimal(0)
    return (
        f"{r_half_up(p, 1):.1f}",
        f"{r_half_up(r, 1):.1f}",
        f"{r_half_up(f1, 1):.1f}",
    )


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce all MarkushReco paper & SI tables from repo CSVs.")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "experiments/reproduced_tables")
    parser.add_argument("-w", "--workers", type=int, default=4)
    parser.add_argument("--skip-ablation", action="store_true")
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    ev = MarkushEvaluator(workers=args.workers)

    # 1. Load GT, metadata, and predictions
    gt_all: dict[str, str] = {}
    pred_all: dict[str, dict[str, str]] = {m: {} for m, _ in MODELS}
    for sk, _, _, gt_rel, eval_prefix in DATASETS:
        gt = ev.load_data(REPO_ROOT / gt_rel)
        for k, v in gt.items():
            gt_all[f"{sk}__{k}"] = v
        for m_disp, suf in MODELS:
            pr = ev.load_data(REPO_ROOT / "experiments/eval" / f"{eval_prefix}_{suf}.csv")
            for k in gt:
                pred_all[m_disp][f"{sk}__{k}"] = pr.get(k, "")

    meta_path = REPO_ROOT / "data/benchmark/molrecbench_wild_4636/split_metadata.csv"
    mrb_m_keys: set[str] = set()
    pat_keys: set[str] = set()
    mrb_tier: dict[str, set[str]] = {"A": set(), "B": set(), "C": set()}
    with meta_path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            kk = f"mrb_full_4636__{r['image_name'].strip()}"
            if kk not in gt_all:
                continue
            t = r["evaluation_subset"].strip()
            if t in mrb_tier:
                mrb_tier[t].add(kk)
            if r["is_mrb_markush"].strip() == "1":
                mrb_m_keys.add(kk)
            if r["is_pattern_r_group"].strip() == "1":
                pat_keys.add(kk)

    split_order = [
        ("all_markush_2142", "All-Markush (2,142)", [k for k in gt_all if k.startswith(("uspto_74__", "ip5_878__", "journal_49__")) or k in mrb_m_keys]),
        ("full_5637", "Pooled Full (5,637)", list(gt_all.keys())),
        ("uspto_74", "USPTO-M (74)", [k for k in gt_all if k.startswith("uspto_74__")]),
        ("ip5_878", "IP5-M (878)", [k for k in gt_all if k.startswith("ip5_878__")]),
        ("journal_49", "Journal-M (49)", [k for k in gt_all if k.startswith("journal_49__")]),
        ("mrb_markush_1141", "MRB-Markush (1,141)", [k for k in gt_all if k in mrb_m_keys]),
        ("mrb_full_4636", "MRB-Wild Full (4,636)", [k for k in gt_all if k.startswith("mrb_full_4636__")]),
        ("mrb_a_1917", "MRB-A (1,917)", [k for k in gt_all if k in mrb_tier["A"]]),
        ("mrb_b_1798", "MRB-B (1,798)", [k for k in gt_all if k in mrb_tier["B"]]),
        ("mrb_c_921", "MRB-C (921)", [k for k in gt_all if k in mrb_tier["C"]]),
    ]

    # 2. Evaluate all 4 models (Planar include_mg2=True + Stereo)
    print("[1/6] Evaluating all 4 models across 5,637 samples (Planar unified include_mg2=True + Stereo)...", flush=True)
    planar_det: dict[str, dict[str, dict[str, Any]]] = {}
    stereo_det: dict[str, dict[str, bool]] = {}

    for m_disp, _ in MODELS:
        _, det = ev.evaluate_predictions(
            pred_all[m_disp], gt_all, common_keys_only=False, remove_stereo=True, include_mg2=True, return_details=True
        )
        planar_det[m_disp] = {d["id"]: d for d in det}
        _, det_st = ev.evaluate_predictions(
            pred_all[m_disp], gt_all, common_keys_only=False, remove_stereo=False, remove_double_bond_stereo=False, include_mg2=False, return_details=True
        )
        stereo_det[m_disp] = {d["id"]: bool(d["glyph_strict"]) for d in det_st}
        sh = sum(d["glyph_strict"] for d in det)
        ih = sum(d["inchi_equality"] for d in det)
        tn = r_half_up(sum(float(d["tanimoto"]) for d in det) / len(det), 4)
        print(f"  {m_disp:20s}: Strict={r_pct(sh,5637):.2f}% ({sh}/5637) | InChI={r_pct(ih,5637):.2f}% | RDK-Tanimoto={tn:.4f}", flush=True)

    # Write macro_benchmark_5637.csv
    macro_rows = []
    for sk, disp, ks in split_order:
        n = len(ks)
        for m_disp, _ in MODELS:
            ds = [planar_det[m_disp][k] for k in ks]
            s_hits = sum(d["glyph_strict"] for d in ds)
            mg_hits = sum(d["mg2_official"] for d in ds)
            in_hits = sum(d["inchi_equality"] for d in ds)
            v_hits = sum(d["valid_pred"] for d in ds)
            st_hits = sum(stereo_det[m_disp][k] for k in ks)
            ci_lo, ci_hi = wilson_ci_95(s_hits, n)
            tani = r_half_up(sum(float(d["tanimoto"]) for d in ds) / n, 4)
            macro_rows.append({
                "split": disp,
                "split_key": sk,
                "n": n,
                "model": m_disp,
                "strict_pct": f"{r_pct(s_hits, n):.2f}",
                "ci_lo": f"{ci_lo:.2f}",
                "ci_hi": f"{ci_hi:.2f}",
                "subgraph_pct": f"{r_pct(mg_hits, n):.2f}",
                "scaffold_inchi_pct": f"{r_pct(in_hits, n):.2f}",
                "validity_pct": f"{r_pct(v_hits, n):.2f}",
                "tanimoto": f"{tani:.4f}",
                "stereo_strict_pct": f"{r_pct(st_hits, n):.2f}",
            })
    write_csv(
        out_dir / "macro_benchmark_5637.csv",
        ["split", "split_key", "n", "model", "strict_pct", "ci_lo", "ci_hi", "subgraph_pct", "scaffold_inchi_pct", "validity_pct", "tanimoto", "stereo_strict_pct"],
        macro_rows,
    )

    # 3. Entity Diagnostics (Table 1, Table S4, All-Markush) & Bypass Zero-Hallucination
    print("[2/6] Computing Entity Diagnostics (Table 1 & Table S4)...", flush=True)
    entity_splits = [
        ("full_5637", list(gt_all.keys())),
        ("patents_952", [k for k in gt_all if k.startswith(("uspto_74__", "ip5_878__"))]),
        ("articles_4685", [k for k in gt_all if k.startswith(("journal_49__", "mrb_full_4636__"))]),
        ("all_markush_2142", [k for k in gt_all if k.startswith(("uspto_74__", "ip5_878__", "journal_49__")) or k in mrb_m_keys]),
    ]
    ent_rows = []
    for sk, ks in entity_splits:
        gt_sub = {k: gt_all[k] for k in ks}
        for m_disp, _ in MODELS:
            pr_sub = {k: pred_all[m_disp][k] for k in ks}
            e = evaluate_dataset_entities(pr_sub, gt_sub)
            s, p, fs, fb, fa = e["substituents"], e["position_variations"], e["repeat_scope"], e["repeat_subscript"], e["repeat_variations"]
            sp, sr, sf = r_entity_prf(s)
            pp, pr, pf = r_entity_prf(p)
            fsp, fsr, fsf = r_entity_prf(fs)
            fbp, fbr, fbf = r_entity_prf(fb)
            fap, far, faf = r_entity_prf(fa)
            ent_rows.append({
                "split": sk, "n": len(ks), "model": m_disp,
                "sub_p": sp, "sub_r": sr, "sub_f1": sf, "sub_gt": s["gt_count"],
                "pos_p": pp, "pos_r": pr, "pos_f1": pf, "pos_gt": p["gt_count"],
                "fsc_p": fsp, "fsc_r": fsr, "fsc_f1": fsf, "fsc_gt": fs["gt_count"],
                "fsub_p": fbp, "fsub_r": fbr, "fsub_f1": fbf, "fsub_gt": fb["gt_count"],
                "fall_p": fap, "fall_r": far, "fall_f1": faf, "fall_gt": fa["gt_count"],
            })
    write_csv(
        out_dir / "entity_diagnostics_5637.csv",
        ["split", "n", "model", "sub_p", "sub_r", "sub_f1", "sub_gt", "pos_p", "pos_r", "pos_f1", "pos_gt", "fsc_p", "fsc_r", "fsc_f1", "fsc_gt", "fsub_p", "fsub_r", "fsub_f1", "fsub_gt", "fall_p", "fall_r", "fall_f1", "fall_gt"],
        ent_rows,
    )

    # 4. HED Distribution (exact integer counts + ROUND_HALF_UP)
    print("[3/6] Computing HED Distribution (Fig 9 & Section 4.4)...", flush=True)
    hed_rows = []
    hed_exact_audit = {}
    for m_disp, _ in MODELS:
        sm = {k: bool(planar_det[m_disp][k]["glyph_strict"]) for k in gt_all}
        h = evaluate_dataset_hed(pred_all[m_disp], gt_all, strict_matches=sm)
        n = h["total_samples"]
        c0 = h["exact_hits"]
        c_le1 = h["edit_1_hits"]
        c_le2 = h["edit_2_hits"]
        c_gt5 = h["severe_failures_hits"]
        c_3to5 = n - c_le2 - c_gt5
        c_1 = c_le1 - c0
        c_2 = c_le2 - c_le1
        hed_rows.append({
            "model": m_disp,
            "mean_hed": f"{r_half_up(h['mean_hed'], 2):.2f}",
            "median_hed": f"{r_half_up(h['median_hed'], 1):.1f}",
            "zero_edits_pct": f"{r_pct(c0, n, 1):.1f}",
            "le_1_edit_pct": f"{r_pct(c_le1, n, 1):.1f}",
            "le_2_edits_pct": f"{r_pct(c_le2, n, 1):.1f}",
            "edits_3_to_5_pct": f"{r_pct(c_3to5, n, 1):.1f}",
            "gt_5_edits_pct": f"{r_pct(c_gt5, n, 1):.1f}",
        })
        hed_exact_audit[m_disp] = {
            "n": n, "c0": c0, "c1": c_1, "c2": c_2, "c_le1": c_le1, "c_le2": c_le2, "c_3to5": c_3to5, "c_gt5": c_gt5,
            "strict_hits": sum(sm.values()), "zero_minus_strict": c0 - sum(sm.values()),
            "pct_1_edit": r_pct(c_1, n, 1), "pct_2_edits": r_pct(c_2, n, 1),
            "pct_1_2_of_imperfect": r_pct(c_1 + c_2, n - c0, 1),
            "pct_1_2_of_strict_imperfect": r_pct(c_1 + c_2, n - sum(sm.values()), 1),
        }
        print(f"  {m_disp:20s}: mean={h['mean_hed']:.2f} | 0={r_pct(c0,n,1):.1f}%({c0}) | 1={r_pct(c_1,n,1):.1f}%({c_1}) | 2={r_pct(c_2,n,1):.1f}%({c_2}) | <=2={r_pct(c_le2,n,1):.1f}%({c_le2}) | 3-5={r_pct(c_3to5,n,1):.1f}%({c_3to5}) | >5={r_pct(c_gt5,n,1):.1f}%({c_gt5}) | 1-2/imp={r_pct(c_1+c_2,n-c0,1):.1f}%", flush=True)
    write_csv(
        out_dir / "hed_distribution_5637.csv",
        ["model", "mean_hed", "median_hed", "zero_edits_pct", "le_1_edit_pct", "le_2_edits_pct", "edits_3_to_5_pct", "gt_5_edits_pct"],
        hed_rows,
    )

    # 5. Progressive Ablation (6 groups, unified include_mg2=True so Group (d) == Table S3!)
    if not args.skip_ablation:
        print("[4/6] Computing Progressive Ablation (Fig 8, unified include_mg2=True)...", flush=True)
        abl_dir = REPO_ROOT / "experiments/ablation"
        allm_ks = [k for k in gt_all if k.startswith(("uspto_74__", "ip5_878__", "journal_49__")) or k in mrb_m_keys]
        gt_allm = {k: gt_all[k] for k in allm_ks}
        abl_rows = []
        for grp, vkey, desc in ABLATION_VARIANTS:
            preds_v: dict[str, str] = {}
            for sk, _, abl_prefix, gt_rel, _ in DATASETS:
                gt = ev.load_data(REPO_ROOT / gt_rel)
                pr = ev.load_data(abl_dir / f"{abl_prefix}__{vkey}.csv")
                for k in gt:
                    preds_v[f"{sk}__{k}"] = pr.get(k, "")
            _, det_v = ev.evaluate_predictions(preds_v, gt_all, common_keys_only=False, remove_stereo=True, include_mg2=True, return_details=True)
            dmap = {d["id"]: d for d in det_v}
            fs = sum(d["glyph_strict"] for d in det_v)
            am = sum(dmap[k]["glyph_strict"] for k in allm_ks)
            fi = sum(d["inchi_equality"] for d in det_v)
            fv = sum(d["valid_pred"] for d in det_v)
            ef = evaluate_dataset_entities(preds_v, gt_all)
            ea = evaluate_dataset_entities({k: preds_v[k] for k in allm_ks}, gt_allm)
            row = {
                "group": grp, "configuration": desc,
                "full_strict_pct": f"{r_pct(fs, 5637):.2f}", "full_strict_hits": fs,
                "all_markush_strict_pct": f"{r_pct(am, 2142):.2f}", "all_markush_strict_hits": am,
                "full_scaffold_inchi_pct": f"{r_pct(fi, 5637):.2f}",
                "full_validity_pct": f"{r_pct(fv, 5637):.2f}",
                "full_substituent_f1": r_entity_prf(ef["substituents"])[2],
                "full_position_f1": r_entity_prf(ef["position_variations"])[2],
                "full_freq_scope_f1": r_entity_prf(ef["repeat_scope"])[2],
                "full_freq_overall_f1": r_entity_prf(ef["repeat_variations"])[2],
                "all_markush_substituent_f1": r_entity_prf(ea["substituents"])[2],
                "all_markush_position_f1": r_entity_prf(ea["position_variations"])[2],
                "all_markush_freq_scope_f1": r_entity_prf(ea["repeat_scope"])[2],
                "all_markush_freq_overall_f1": r_entity_prf(ea["repeat_variations"])[2],
            }
            abl_rows.append(row)
            print(f"  {grp:4s} | Full={row['full_strict_pct']}% | AllM={row['all_markush_strict_pct']}% | InChI(unified)={row['full_scaffold_inchi_pct']}% | Valid={row['full_validity_pct']}%", flush=True)
        write_csv(
            out_dir / "ablation_5637.csv",
            list(abl_rows[0].keys()),
            abl_rows,
        )

    # 6. Auxiliary audits: 318 Pattern-R (unified include_mg2=True), McNemar p-values, Subgraph-only gap, Bypass zero-hallucination
    print("[5/6] Computing Pattern-R (N=318), McNemar p-values, and Subgraph-only gap...", flush=True)
    pat_summary = {}
    for m_disp, _ in MODELS:
        ds = [planar_det[m_disp][k] for k in pat_keys]
        sh = sum(d["glyph_strict"] for d in ds)
        vh = sum(d["valid_pred"] for d in ds)
        ih = sum(d["inchi_equality"] for d in ds)
        pat_summary[m_disp] = {
            "strict_hits": sh, "strict_pct": r_pct(sh, len(pat_keys)),
            "valid_hits": vh, "valid_pct": r_pct(vh, len(pat_keys)),
            "inchi_hits": ih, "inchi_pct": r_pct(ih, len(pat_keys)),
        }
        print(f"  Pattern-R {m_disp:20s}: Strict={sh}/318 ({r_pct(sh,318):.2f}%) | Valid={vh}/318 ({r_pct(vh,318):.2f}%) | InChI(unified)={ih}/318 ({r_pct(ih,318):.2f}%)", flush=True)

    # Subgraph-only gap for MarkushReco
    reco_sub_only = [d for d in planar_det["MarkushReco (Ours)"].values() if d["mg2_official"] and not d["glyph_strict"]]
    reco_sub_only_invalid = sum(1 for d in reco_sub_only if not d["valid_pred"])
    print(f"  MarkushReco subgraph-only gap: {len(reco_sub_only)} cases, valence-invalid={reco_sub_only_invalid}", flush=True)

    mcnemar = {}
    for sk, _, ks in split_order:
        mcnemar[sk] = {}
        for b_disp, _ in MODELS[:3]:
            n10 = sum(1 for k in ks if planar_det["MarkushReco (Ours)"][k]["glyph_strict"] and not planar_det[b_disp][k]["glyph_strict"])
            n01 = sum(1 for k in ks if not planar_det["MarkushReco (Ours)"][k]["glyph_strict"] and planar_det[b_disp][k]["glyph_strict"])
            pv = binomtest(min(n10, n01), n10 + n01, 0.5).pvalue if (n10 + n01) > 0 else 1.0
            mcnemar[sk][b_disp] = {"n10": n10, "n01": n01, "p": pv}

    audit_out = {
        "hed_exact_counts": hed_exact_audit,
        "pattern_r_318": pat_summary,
        "reco_subgraph_only_gap": {"count": len(reco_sub_only), "valence_invalid": reco_sub_only_invalid},
        "mcnemar": mcnemar,
    }
    (out_dir / "repro_audit_summary.json").write_text(json.dumps(audit_out, indent=2), encoding="utf-8")
    print(f"\n[6/6] [OK] All reproduced tables & audit summary written to: {out_dir}", flush=True)


if __name__ == "__main__":
    main()
