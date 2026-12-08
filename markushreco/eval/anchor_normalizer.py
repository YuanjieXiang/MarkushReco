# -*- coding: utf-8 -*-
"""CXSMILES position variation anchor normalization utilities for fair evaluation.

Handles ChemAxon and OCSR representation discrepancies in m: position variation blocks:
1. Unlabeled stick anchors (* vs C dummy atoms)
2. In-ring dummy placeholder carbon pruning (*C. vs *.)
"""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Dict, List, Optional, Set, Tuple
from rdkit import Chem

from markushreco.eval.markush_graph import split_cxsmiles

_M_SEC_RE = re.compile(r" m:(\d+):([0-9.]+)")
_M_PART_RE = re.compile(r"m:(\d+):([0-9.]+)")
_DOLLAR_SEC_RE = re.compile(r"\$([^$]*)\$")
_SG_PART_COLON_RE = re.compile(r"(Sg:[^:]+:)([0-9,]+)(:.*)")


@lru_cache(maxsize=2048)
def normalize_unlabeled_stick_anchors(cxsmiles: str, to_wildcard: bool = True) -> str | None:
    """Normalize degree-1 unlabeled dummy anchors for variable-position groups (m: block).

    In benchmark ground truths, variable-position unlabeled sticks (e.g. methyl)
    are inconsistently represented across ChemAxon versions: some use '*' (atomic_num 0)
    for the ring-side dummy anchor, while others use 'C' (atomic_num 6).
    This function unifies the anchor representation for fair topological graph matching.
    """
    if not cxsmiles or not isinstance(cxsmiles, str) or "|" not in cxsmiles:
        return None
    core, ext = split_cxsmiles(cxsmiles)
    if not ext or "m:" not in ext:
        return None

    m_matches = list(_M_SEC_RE.finditer(ext))
    if not m_matches:
        return None

    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(core, params)
    if mol is None:
        return None

    dollar_match = _DOLLAR_SEC_RE.search(ext)
    labels = dollar_match.group(1).split(";") if dollar_match else []

    target_atomic_num = 0 if to_wildcard else 6
    target_anchors = set()

    for m in m_matches:
        anc_idx = int(m.group(1))
        cands = set(int(x) for x in m.group(2).split(".") if x)
        if anc_idx >= mol.GetNumAtoms():
            continue
        anc_atom = mol.GetAtomWithIdx(anc_idx)
        if len(anc_atom.GetBonds()) == 1:
            other_idx = anc_atom.GetBonds()[0].GetOtherAtomIdx(anc_idx)
            if other_idx not in cands:
                other_atom = mol.GetAtomWithIdx(other_idx)
                other_lbl = labels[other_idx] if other_idx < len(labels) else ""
                anc_lbl = labels[anc_idx] if anc_idx < len(labels) else ""
                # Only when anchor has NO label, and neighbor is an UNLABELED CARBON
                if (not anc_lbl or anc_lbl.upper() in ("*", "[*]", "_AP")) and (not other_lbl) and other_atom.GetSymbol() == "C":
                    if anc_atom.GetAtomicNum() in (0, 6) and anc_atom.GetAtomicNum() != target_atomic_num:
                        target_anchors.add(anc_idx)

    if not target_anchors:
        return None

    rw = Chem.RWMol(mol)
    for idx in target_anchors:
        rw.GetAtomWithIdx(idx).SetAtomicNum(target_atomic_num)

    try:
        canonical_core = Chem.MolToSmiles(rw)
        order_prop = rw.GetProp("_smilesAtomOutputOrder")
        order_ints = [int(x) for x in order_prop.strip("[]").split(",") if x.strip()]
        smi_map = {orig_i: canon_i for canon_i, orig_i in enumerate(order_ints)}
    except Exception:
        return None

    new_ext_parts = []
    for part in ext.split(","):
        if part.startswith("$") and part.endswith("$"):
            lbl_list = part[1:-1].split(";")
            new_labels = [""] * len(order_ints)
            for orig_i, lbl in enumerate(lbl_list):
                if orig_i in smi_map and smi_map[orig_i] < len(new_labels):
                    new_labels[smi_map[orig_i]] = lbl
            new_ext_parts.append("$" + ";".join(new_labels) + "$")
        elif part.startswith("m:"):
            m_m = _M_PART_RE.match(part)
            if m_m:
                a_idx = int(m_m.group(1))
                r_idxs = [int(x) for x in m_m.group(2).split(".") if x]
                if a_idx in smi_map and all(r in smi_map for r in r_idxs):
                    new_a = smi_map[a_idx]
                    new_r = sorted(smi_map[r] for r in r_idxs)
                    new_ext_parts.append(f"m:{new_a}:{'.'.join(map(str, new_r))}")
                else:
                    new_ext_parts.append(part)
            else:
                new_ext_parts.append(part)
        elif part.startswith("Sg:"):
            sg_m = _SG_PART_COLON_RE.match(part)
            if sg_m:
                prefix = sg_m.group(1)
                sg_atoms = [int(x) for x in sg_m.group(2).split(",") if x]
                suffix = sg_m.group(3)
                new_sg_atoms = sorted(smi_map[x] for x in sg_atoms if x in smi_map)
                new_ext_parts.append(f"{prefix}{','.join(map(str, new_sg_atoms))}{suffix}")
            else:
                new_ext_parts.append(part)
        else:
            new_ext_parts.append(part)

    return f"{canonical_core} |{','.join(new_ext_parts)}|"


@lru_cache(maxsize=2048)
def normalize_placeholder_carbon_anchors(cxsmiles: str) -> Optional[str]:
    """Prune in-ring dummy placeholder carbon atoms between variable-position groups and rings.

    In OCSR predictions (such as MolScribe without post-pruning), an attachment line
    from an R-group to a ring center often produces an in-ring dummy carbon coordinate,
    yielding '*C.' with m:1:... instead of '*. ' with m:0:...
    This normalizer eliminates the redundant placeholder carbon and repoints m: directly
    to the real substituent root for fair topological comparison.
    """
    if not cxsmiles or not isinstance(cxsmiles, str) or "|" not in cxsmiles:
        return None
    core, ext = split_cxsmiles(cxsmiles)
    if not ext or "m:" not in ext:
        return None

    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(core, params)
    if mol is None:
        return None

    dollar_match = _DOLLAR_SEC_RE.search(ext)
    labels = dollar_match.group(1).split(";") if dollar_match else []

    m_parts = list(_M_PART_RE.finditer(ext))
    if not m_parts:
        return None

    dead_atoms: Set[int] = set()
    anchor_remap: Dict[int, int] = {}

    for m in m_parts:
        anc_idx = int(m.group(1))
        if anc_idx >= mol.GetNumAtoms():
            continue
        anc_atom = mol.GetAtomWithIdx(anc_idx)
        anc_lbl = labels[anc_idx] if anc_idx < len(labels) else ""

        # Placeholder carbon is an unlabeled carbon with degree 1 in the SMILES scaffold
        if anc_atom.GetSymbol() == "C" and not anc_lbl and anc_atom.GetDegree() == 1:
            neighbors = anc_atom.GetNeighbors()
            if len(neighbors) == 1:
                nb = neighbors[0]
                nb_idx = nb.GetIdx()
                nb_lbl = labels[nb_idx] if nb_idx < len(labels) else ""
                # Real substituent root is a wildcard or labeled group
                if nb.GetSymbol() == "*" or nb_lbl:
                    dead_atoms.add(anc_idx)
                    anchor_remap[anc_idx] = nb_idx

    if not dead_atoms:
        return None

    rw = Chem.RWMol(mol)
    for d_idx in sorted(dead_atoms, reverse=True):
        rw.RemoveAtom(d_idx)

    try:
        new_smi = Chem.MolToSmiles(rw)
        order_prop = rw.GetProp("_smilesAtomOutputOrder")
        order_ints = [int(x) for x in order_prop.strip("[]").split(",") if x.strip()]
    except Exception:
        return None

    surviving_old = [i for i in range(mol.GetNumAtoms()) if i not in dead_atoms]
    surv_to_smi = {orig_i: canon_i for canon_i, orig_i in enumerate(order_ints)}
    old_to_smi = {old_i: surv_to_smi[surv_i] for surv_i, old_i in enumerate(surviving_old)}

    new_ext_parts: List[str] = []
    for part in ext.split(","):
        if part.startswith("$") and part.endswith("$"):
            lbl_list = part[1:-1].split(";")
            reordered_labels = [""] * rw.GetNumAtoms()
            for old_i in surviving_old:
                new_i = old_to_smi.get(old_i)
                if new_i is not None and new_i < len(reordered_labels):
                    lbl = lbl_list[old_i] if old_i < len(lbl_list) else ""
                    reordered_labels[new_i] = lbl
            new_ext_parts.append("$" + ";".join(reordered_labels) + "$")
        elif part.startswith("m:"):
            m_m = _M_PART_RE.match(part)
            if m_m:
                old_anc = int(m_m.group(1))
                real_anc = anchor_remap.get(old_anc, old_anc)
                if real_anc in old_to_smi:
                    new_anc = old_to_smi[real_anc]
                    r_idxs = [int(x) for x in m_m.group(2).split(".") if x]
                    new_r = sorted(old_to_smi[r] for r in r_idxs if r in old_to_smi)
                    new_ext_parts.append(f"m:{new_anc}:{'.'.join(map(str, new_r))}")
                else:
                    new_ext_parts.append(part)
            else:
                new_ext_parts.append(part)
        elif part.startswith("Sg:"):
            sg_m = _SG_PART_COLON_RE.match(part)
            if sg_m:
                prefix = sg_m.group(1)
                sg_atoms = [int(x) for x in sg_m.group(2).split(",") if x]
                suffix = sg_m.group(3)
                new_sg_atoms = sorted(old_to_smi[x] for x in sg_atoms if x in old_to_smi)
                new_ext_parts.append(f"{prefix}{','.join(map(str, new_sg_atoms))}{suffix}")
            else:
                new_ext_parts.append(part)
        else:
            new_ext_parts.append(part)

    return f"{new_smi} |{','.join(new_ext_parts)}|"
