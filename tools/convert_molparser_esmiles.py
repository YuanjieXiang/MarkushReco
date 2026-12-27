#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single-pass Markush-aware E-SMILES -> CXSMILES adapter for MolParser-Mobile V2.

Extends MolParser's official post-processing (`molparser.utils.postprocess_caption`)
with a single-pass CXSMILES serializer that aligns E-SMILES 2.0 Markush annotations
to standard benchmark CXSMILES conventions without re-canonicalization index drift:
  - Cross-ring position variations `<r>ring_idxs:label[?count]</r>` -> disconnected `*C`
    fragments with full ring-atom `m:` attachment lists (and `Sg:n:` when `?count` is present);
  - Local multi-atom repeating units `<g>[in:out]:...:|Sg:label|</g>` -> full bounded
    component `Sg:n:a1,a2,...:label:ht` via MolParser's official `_sgroup_repeat_atoms`;
  - Inline atom multiplicity `<a>idx:CH2?n</a>` and `<a>idx:R[k]?n</a>` -> `Sg:n:idx:n:ht`;
  - Whole-molecule repeating units `|Sg:label|` -> `Sg:n:...:label:ht` excluding `<d>` ports;
  - Explicit-hydrogen-safe (`removeHs=False`) dummy-atom attachment point defaults (`_AP`)
    and bracket-stripped atom labels (`R[1]` -> `R1`).

Usage:
    python tools/convert_molparser_esmiles.py --input raw_captions.csv --output pred_cxsmiles.csv
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from rdkit import Chem, rdBase

rdBase.DisableLog("rdApp.*")


def _ensure_molparser_importable(molparser_repo: Path | None = None) -> tuple[Any, Any, Any, Any]:
    candidates: list[Path] = []
    if molparser_repo:
        candidates.append(molparser_repo)
    env_repo = os.environ.get("MOLPARSER_REPO")
    if env_repo:
        candidates.append(Path(env_repo))
    for cand in candidates:
        if cand.is_dir() and str(cand) not in sys.path:
            sys.path.insert(0, str(cand))
    import molparser.utils as mutils
    from molparser.utils.drawer import (
        _sgroup_records,
        _sgroup_repeat_atoms,
        _whole_sru_endpoints,
    )
    return mutils, _sgroup_records, _sgroup_repeat_atoms, _whole_sru_endpoints


def clean_label(label: Any) -> str:
    return re.sub(r"\[([^\]]+)\]", r"\1", str(label)).strip()


def _smi_atom_spans(smi: str) -> list[tuple[int, int]]:
    tokens: list[tuple[int, int]] = []
    i = 0
    n = len(smi)
    while i < n:
        c = smi[i]
        if c == "[":
            j = smi.index("]", i)
            tokens.append((i, j + 1))
            i = j + 1
        elif c == "*":
            tokens.append((i, i + 1))
            i += 1
        elif c.isalpha():
            if i + 1 < n and smi[i : i + 2] in {"Cl", "Br", "se", "as", "te"}:
                tokens.append((i, i + 2))
                i += 2
            else:
                tokens.append((i, i + 1))
                i += 1
        else:
            i += 1
    return tokens


def strip_atomprop_and_normalize(cxsmiles: str) -> str:
    """Minimal notation-only cleanup for MolParser's built-in CXSMILES output.

    Removes RDKit's redundant `atomProp:*` extension fields and aligns `R[1]` -> `R1`
    and `_AP1` -> `_AP` without altering any semantic conversion rules.
    """
    cxsmiles = str(cxsmiles or "").strip()
    if " |" not in cxsmiles:
        return cxsmiles
    core, ext_raw = cxsmiles.split(" |", 1)
    ext = ext_raw.rstrip("|")
    parts = [p for p in ext.split(",") if p.strip() and not p.strip().startswith("atomProp:")]
    cleaned: list[str] = []
    for part in parts:
        if part.startswith("$") and part.endswith("$"):
            labels = [
                re.sub(r"^_AP\d+$", "_AP", clean_label(lbl))
                for lbl in part[1:-1].split(";")
            ]
            cleaned.append("$" + ";".join(labels) + "$")
        else:
            cleaned.append(part)
    return f"{core} |{','.join(cleaned)}|" if cleaned else core


def convert_esmiles_to_cxsmiles(
    raw_caption: str,
    *,
    molparser_repo: Path | None = None,
) -> str:
    """Convert one raw MolParser E-SMILES caption into benchmark-aligned CXSMILES."""
    raw_caption = str(raw_caption).strip()
    if not raw_caption or raw_caption == "nan":
        return ""

    mutils, _sgroup_records, _sgroup_repeat_atoms, _whole_sru_endpoints = _ensure_molparser_importable(molparser_repo)
    post_res = mutils.postprocess_caption(raw_caption)
    smi = post_res.get("smi", "")
    groups = post_res.get("groups", "")
    esmi = post_res.get("esmi", "")

    esmi_ext_full = esmi.split("<sep>", 1)[1] if "<sep>" in esmi else ""
    no_gs = re.sub(r"<s>.*?</s>|<g>.*?</g>", "", esmi_ext_full, flags=re.DOTALL)
    whole_sru_m = re.search(r"\|Sg:([^|]+)\|", no_gs)

    base_mol = mutils.chem_utils.parse_smiles(smi)
    if base_mol is None:
        return post_res.get("cxsmiles", "") or smi

    n_base = base_mol.GetNumAtoms()
    ring_info = base_mol.GetRingInfo().AtomRings()

    # 1. Cross-ring position variations `<r>ring_idxs:label[?repeat]</r>`
    r_matches = list(re.finditer(r"<r>(\d+(?:,\d+)*):(.+?)</r>", groups))
    atom_offset = 2 * len(r_matches)

    prefix_smi_list: list[str] = []
    prefix_labels: list[str] = []
    m_fields: list[str] = []
    sg_fields: list[str] = []

    for i, match in enumerate(r_matches):
        r_idxs = [int(x) for x in match.group(1).split(",")]
        raw_r_label = match.group(2).strip()
        repeat_val = None
        if "?" in raw_r_label:
            label_core, repeat_val = raw_r_label.split("?", 1)
            label_core, repeat_val = label_core.strip(), repeat_val.strip()
        else:
            label_core = raw_r_label
        label = clean_label(label_core)

        target_ring_atoms = set()
        for ri in r_idxs:
            if ri < len(ring_info):
                for a_idx in ring_info[ri]:
                    target_ring_atoms.add(a_idx + atom_offset)

        prefix_smi_list.append("*C")
        prefix_labels.append(label)
        if target_ring_atoms:
            m_fields.append(f"m:{2 * i + 1}:{'.'.join(str(x) for x in sorted(target_ring_atoms))}")
        if repeat_val:
            sg_fields.append(f"Sg:n:{2 * i}:{clean_label(repeat_val)}:ht")

    # 2. Local repeating S-groups `<g>[in:out]:...:|Sg:count|</g>`
    for _body, ports, count in _sgroup_records(groups):
        comp = _sgroup_repeat_atoms(base_mol, ports)
        if comp:
            sg_fields.append(f"Sg:n:{','.join(str(a + atom_offset) for a in comp)}:{clean_label(count)}:ht")
        else:
            inners = sorted({p[0] for p in ports if 0 <= p[0] < n_base})
            if inners:
                sg_fields.append(f"Sg:n:{','.join(str(a + atom_offset) for a in inners)}:{clean_label(count)}:ht")

    # 3. Atom labels (`<a>`, `<d>`, `<c>`) indexed directly on `smi` (single pass, zero index drift)
    full_dollar_labels = [""] * (n_base + atom_offset)
    for i, lbl in enumerate(prefix_labels):
        full_dollar_labels[2 * i] = lbl

    outer_groups = re.sub(r"<s>.*?</s>|<g>.*?</g>|<v>.*?</v>|<r>.*?</r>", "", groups, flags=re.DOTALL)
    ch2_replacements: set[int] = set()

    for match in re.finditer(r"<a>(\d+):(.+?)</a>", outer_groups):
        idx = int(match.group(1))
        raw_lbl = match.group(2).strip()
        if not (0 <= idx < n_base):
            continue
        if raw_lbl in ("<dum>", "*"):
            full_dollar_labels[idx + atom_offset] = "_AP"
            continue
        if "?" in raw_lbl:
            core_lbl, rep_cnt = raw_lbl.split("?", 1)
            core_lbl, rep_cnt = clean_label(core_lbl), clean_label(rep_cnt)
            atom = base_mol.GetAtomWithIdx(idx)
            if core_lbl == "CH2" and atom.GetSymbol() == "*" and atom.GetDegree() == 2:
                ch2_replacements.add(idx)
                sg_fields.append(f"Sg:n:{idx + atom_offset}:{rep_cnt}:ht")
            else:
                if core_lbl:
                    full_dollar_labels[idx + atom_offset] = core_lbl
                if rep_cnt:
                    sg_fields.append(f"Sg:n:{idx + atom_offset}:{rep_cnt}:ht")
        else:
            full_dollar_labels[idx + atom_offset] = clean_label(raw_lbl)

    for match in re.finditer(r"<d>(\d+):<dum></d>", outer_groups):
        idx = int(match.group(1))
        if 0 <= idx < n_base and not full_dollar_labels[idx + atom_offset]:
            full_dollar_labels[idx + atom_offset] = "_AP"

    for match in re.finditer(r"<c>(\d+):(.+?)</c>", outer_groups):
        idx = int(match.group(1))
        if 0 <= idx < n_base and not full_dollar_labels[idx + atom_offset]:
            full_dollar_labels[idx + atom_offset] = clean_label(match.group(2))

    # 4. Whole-molecule structural repeat units `|Sg:label|`
    if whole_sru_m:
        sru_lbl = clean_label(whole_sru_m.group(1)) or "n"
        eps = _whole_sru_endpoints(base_mol, groups)
        if eps and len(eps) == 2:
            ep_set = set(eps)
            rep_atoms = [i + atom_offset for i in range(n_base) if i not in ep_set]
        else:
            rep_atoms = [i + atom_offset for i in range(n_base)]
        if rep_atoms:
            sg_fields.append(f"Sg:n:{','.join(str(x) for x in rep_atoms)}:{sru_lbl}:ht")

    out_smi = smi
    if ch2_replacements:
        tokens = _smi_atom_spans(smi)
        if len(tokens) == n_base:
            chars = list(smi)
            for idx in sorted(ch2_replacements, reverse=True):
                s0, s1 = tokens[idx]
                chars[s0:s1] = ["C"]
            out_smi = "".join(chars)

    combined_core = (".".join(prefix_smi_list) + "." + out_smi) if prefix_smi_list else out_smi

    # Keep explicit [H] atoms when assigning default `_AP` labels to unlabeled dummies
    params = Chem.SmilesParserParams()
    params.removeHs = False
    params.sanitize = False
    comb_mol = Chem.MolFromSmiles(combined_core, params)
    if comb_mol:
        for atom in comb_mol.GetAtoms():
            ai = atom.GetIdx()
            if atom.GetSymbol() == "*" and ai < len(full_dollar_labels) and not full_dollar_labels[ai]:
                full_dollar_labels[ai] = "_AP"

    while full_dollar_labels and not full_dollar_labels[-1]:
        full_dollar_labels.pop()

    parts: list[str] = []
    if any(full_dollar_labels):
        parts.append("$" + ";".join(full_dollar_labels) + "$")
    parts.extend(sg_fields)
    parts.extend(m_fields)
    return f"{combined_core} |{','.join(parts)}|" if parts else combined_core


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert raw MolParser E-SMILES CSV to benchmark-aligned CXSMILES CSV.")
    parser.add_argument("--input", type=Path, required=True, help="Input CSV with image_name and raw_caption columns.")
    parser.add_argument("--output", type=Path, required=True, help="Output CSV path (image_name,cxsmiles).")
    parser.add_argument("--raw-col", default="raw_caption", help="Column name containing raw E-SMILES captions.")
    parser.add_argument("--molparser-repo", type=Path, default=None, help="Optional path to local MolParser repository.")
    args = parser.parse_args()

    df = pd.read_csv(args.input)
    rows = [
        {
            "image_name": str(r["image_name"]),
            "cxsmiles": convert_esmiles_to_cxsmiles(
                str(r[args.raw_col]) if pd.notna(r[args.raw_col]) else "",
                molparser_repo=args.molparser_repo,
            ),
        }
        for _, r in df.iterrows()
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.output, index=False)
    print(f"Converted {len(rows)} rows -> {args.output}")


if __name__ == "__main__":
    main()
