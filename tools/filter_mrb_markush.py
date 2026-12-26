#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic filter to extract the MRB-Markush subset (N = 1,141) from MolRecBench-Wild (N = 4,636).

Selection criteria (100% deterministic and model-agnostic):
1. Exclude images carrying the official MolRecBench-Wild tag
   ``"R-group Atoms Represented by Patterns"`` (318 graphic/cartoon-icon depictions such as
   colored spheres, capsules, and stars encoded as arbitrary Greek placeholders ``Rα/Rβ`` in
   Carbon and proprietary ``<id>`` tokens in E-SMILES, where all CXSMILES systems score <3.5%).
2. Retain all remaining valid CXSMILES ground-truth entries containing at least one of the three
   core Markush variation classes:
   - Cross-ring position variation (``m:`` multi-center block),
   - Bracketed frequency variation (``Sg:`` repeating-unit block), or
   - Substituent variation / attachment-point placeholder (``R/R1..9/R'``, ``OR/NR/SR/CO2R``,
     ``X/Y/Z``, ``Ar/Het/Hal/Alk``, or ``_AP``/``*`` attachment fragments; strictly excluding
     non-Markush expandable superatom abbreviations such as ``-OMe``, ``-Ph``, ``-Boc``, ``-CF3``).

Usage:
    python tools/filter_mrb_markush.py \\
        --gt data/benchmark/molrecbench_wild_4636/gt.csv \\
        --ann external/MolRecBench-Wild/dataset/annotation.jsonl \\
        --out data/benchmark/molrecbench_wild_4636/mrb_markush_ids.txt
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

PATTERN_R_TAG = "R-group Atoms Represented by Patterns"

MARKUSH_SUBSTITUENT_RE = re.compile(
    r"^(?:"
    r"R\d*['′]*|"
    r"X\d*|Y\d*|Z\d*|"
    r"Ar\d*|Het\d*|Hal|Alk|"
    r"(?:O|N|S|CO|CO2|COO)R\d*|"
    r"_AP\d*|\*"
    r")$"
)


def is_mrb_markush_gt(cxsmiles: str) -> bool:
    """Return True if a MolRecBench-Wild CXSMILES string contains a genuine textual Markush feature."""
    if not cxsmiles:
        return False
    if "|m:" in cxsmiles or ",m:" in cxsmiles or "|Sg:" in cxsmiles or ",Sg:" in cxsmiles:
        return True
    m = re.search(r"\$([^$]*)\$", cxsmiles)
    if not m:
        return False
    for lbl in m.group(1).split(";"):
        s = lbl.strip()
        if s and MARKUSH_SUBSTITUENT_RE.match(s):
            return True
    return False


def filter_mrb_markush(gt_csv: Path, ann_jsonl: Path | None = None) -> tuple[list[str], int]:
    """Return (sorted_image_names, excluded_pattern_icon_count)."""
    pattern_ids: set[str] = set()
    if ann_jsonl and ann_jsonl.exists():
        with ann_jsonl.open("r", encoding="utf-8") as f:
            for line in f:
                obj = json.loads(line)
                tags = obj.get("hardcase_label") or []
                if PATTERN_R_TAG in tags:
                    pattern_ids.add(str(obj["id"]).strip())

    selected: list[str] = []
    excluded_pattern = 0
    with gt_csv.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            img = (row.get("image_name") or "").strip()
            cx = (row.get("cxsmiles") or "").strip()
            if not img:
                continue
            if img in pattern_ids:
                excluded_pattern += 1
                continue
            if is_mrb_markush_gt(cx):
                selected.append(img)
    return selected, excluded_pattern


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract deterministic MRB-Markush subset from MolRecBench-Wild.")
    parser.add_argument("--gt", type=Path, default=Path("data/benchmark/molrecbench_wild_4636/gt.csv"))
    parser.add_argument("--ann", type=Path, default=Path("external/MolRecBench-Wild/dataset/annotation.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("data/benchmark/molrecbench_wild_4636/mrb_markush_ids.txt"))
    args = parser.parse_args()

    selected, excluded = filter_mrb_markush(args.gt, args.ann)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(selected) + "\n", encoding="utf-8")
    print(f"[OK] Selected {len(selected)} MRB-Markush samples (excluded {excluded} '{PATTERN_R_TAG}' pattern-icon samples) -> {args.out}")


if __name__ == "__main__":
    main()
