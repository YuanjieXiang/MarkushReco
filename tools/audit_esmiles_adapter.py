#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit MolParser-Mobile V2 E-SMILES -> CXSMILES conversion fidelity against MolParser's official exporter.

Reproduces Supporting Information Table S7 by comparing three deterministic conversion modes
applied to the exact same MolParser-Mobile V2 raw E-SMILES predictions across all 5,637 images:
  1. Official Exporter (Raw)             : unmodified `molparser.utils.postprocess_caption(...)[cxsmiles]`
  2. Official Exporter (Notation-Cleaned): stripping RDKit `atomProp:*` and normalizing `R[1]->R1`, `_AP1->_AP`
  3. Aligned Adapter (This Study)        : `tools/convert_molparser_esmiles.py`

Usage:
    python tools/audit_esmiles_adapter.py \
        --raw-uspto <uspto_raw.csv> --raw-ip5 <ip5_raw.csv> \
        --raw-journal <journal_raw.csv> --raw-mrb <mrb_raw.csv> \
        --out-csv experiments/reproduced_tables/esmiles_adapter_audit_table_s7.csv
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd
from rdkit import rdBase

rdBase.DisableLog("rdApp.*")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
logging.getLogger("markushreco").setLevel(logging.WARNING)

from markushreco.eval.evaluator import MarkushEvaluator
from tools.convert_molparser_esmiles import (
    _ensure_molparser_importable,
    convert_esmiles_to_cxsmiles,
    strip_atomprop_and_normalize,
)


def r_pct(num: int, den: int, places: int = 2) -> float:
    if den <= 0:
        return 0.0
    return float((Decimal(num) * Decimal(100) / Decimal(den)).quantize(Decimal("10") ** (-places), rounding=ROUND_HALF_UP))


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce SI Table S7 E-SMILES-to-CXSMILES adapter audit.")
    parser.add_argument("--raw-uspto", type=Path, required=True)
    parser.add_argument("--raw-ip5", type=Path, required=True)
    parser.add_argument("--raw-journal", type=Path, required=True)
    parser.add_argument("--raw-mrb", type=Path, required=True)
    parser.add_argument("--molparser-repo", type=Path, default=None)
    parser.add_argument("--out-csv", type=Path, default=REPO_ROOT / "experiments/reproduced_tables/esmiles_adapter_audit_table_s7.csv")
    parser.add_argument("-w", "--workers", type=int, default=2)
    args = parser.parse_args()

    mutils, *_ = _ensure_molparser_importable(args.molparser_repo)

    datasets = [
        ("uspto_74", "USPTO-M", REPO_ROOT / "data/benchmark/uspto_markush/gt.csv", args.raw_uspto),
        ("ip5_878", "IP5-M", REPO_ROOT / "data/benchmark/ip5/gt.csv", args.raw_ip5),
        ("journal_49", "Journal-M", REPO_ROOT / "data/benchmark/journal/gt.csv", args.raw_journal),
        ("mrb_full_4636", "MRB-Wild Full", REPO_ROOT / "data/benchmark/molrecbench_wild_4636/gt.csv", args.raw_mrb),
    ]

    gt_all: dict[str, str] = {}
    off_raw: dict[str, str] = {}
    off_clean: dict[str, str] = {}
    aligned: dict[str, str] = {}

    for sk, _, p_gt, p_raw in datasets:
        df_gt = pd.read_csv(p_gt)
        df_raw = pd.read_csv(p_raw)
        raw_map = dict(zip(df_raw["image_name"], df_raw["raw_caption"].fillna("")))
        for _, r in df_gt.iterrows():
            nm = str(r["image_name"])
            k = f"{sk}__{nm}"
            gt_all[k] = str(r["cxsmiles"])
            rc = str(raw_map.get(nm, "")).strip()
            cx_o = mutils.postprocess_caption(rc).get("cxsmiles", "") if rc else ""
            off_raw[k] = cx_o
            off_clean[k] = strip_atomprop_and_normalize(cx_o)
            aligned[k] = convert_esmiles_to_cxsmiles(rc, molparser_repo=args.molparser_repo)

    meta_df = pd.read_csv(REPO_ROOT / "data/benchmark/molrecbench_wild_4636/split_metadata.csv")
    mrb_m_keys = {f"mrb_full_4636__{r['image_name'].strip()}" for _, r in meta_df.iterrows() if int(r["is_mrb_markush"]) == 1}

    splits = [
        ("uspto_74", "USPTO-M (74)", [k for k in gt_all if k.startswith("uspto_74__")]),
        ("ip5_878", "IP5-M (878)", [k for k in gt_all if k.startswith("ip5_878__")]),
        ("journal_49", "Journal-M (49)", [k for k in gt_all if k.startswith("journal_49__")]),
        ("mrb_markush_1141", "MRB-M (1,141)", [k for k in gt_all if k in mrb_m_keys]),
        ("mrb_full_4636", "MRB-Wild Full (4,636)", [k for k in gt_all if k.startswith("mrb_full_4636__")]),
        ("all_markush_2142", "All-Markush (2,142)", [k for k in gt_all if k.startswith(("uspto_74__", "ip5_878__", "journal_49__")) or k in mrb_m_keys]),
        ("full_5637", "Pooled Full (5,637)", list(gt_all.keys())),
    ]

    ev = MarkushEvaluator(workers=args.workers)
    dets = {}
    for label, preds in [("raw", off_raw), ("clean", off_clean), ("aligned", aligned)]:
        _, det = ev.evaluate_predictions(preds, gt_all, common_keys_only=False, remove_stereo=True, include_mg2=False, return_details=True)
        dets[label] = {d["id"]: d for d in det}

    rows = []
    for sk, disp, ks in splits:
        n = len(ks)
        h_raw = sum(dets["raw"][k]["glyph_strict"] for k in ks)
        h_cln = sum(dets["clean"][k]["glyph_strict"] for k in ks)
        h_aln = sum(dets["aligned"][k]["glyph_strict"] for k in ks)
        empty = sum(1 for k in ks if not aligned[k].strip())
        p_raw, p_cln, p_aln = r_pct(h_raw, n), r_pct(h_cln, n), r_pct(h_aln, n)
        gain = float((Decimal(str(p_aln)) - Decimal(str(p_cln))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        rows.append({
            "split_key": sk,
            "benchmark": disp,
            "n": n,
            "official_raw_pct": f"{p_raw:.2f}",
            "official_cleaned_pct": f"{p_cln:.2f}",
            "aligned_adapter_pct": f"{p_aln:.2f}",
            "gain_vs_cleaned_pp": f"{gain:+.2f}",
            "aligned_hits": h_aln,
            "empty_outputs": empty,
        })
        print(f"{disp:22s} | Raw={p_raw:6.2f}% | Clean={p_cln:6.2f}% | Aligned={p_aln:6.2f}% ({gain:+6.2f} pp) | Empty={empty}")

    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"Saved -> {args.out_csv}")


if __name__ == "__main__":
    main()
