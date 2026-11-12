# -*- coding: utf-8 -*-
"""Evaluation CXSMILES superatom and abbreviation fallback expansion tool."""

from __future__ import annotations

from functools import lru_cache
import re
from rdkit import Chem
from markushreco.eval.markush_graph import split_cxsmiles
from markushreco.core.constants.abbreviations import CSV_ABBREVIATIONS_MAP

_M_SEC_RE = re.compile(r"m:(\d+):([0-9.]+)")
_M_PART_RE = re.compile(r"m:(\d+):([0-9.]+)")
_DOLLAR_SEC_RE = re.compile(r"\$([^$]*)\$")
_DUMMY_PATTERN_RE = re.compile(r"\[\d*\*\]|\[\*\]|\*")
_SG_PREFIX_RE = re.compile(r"(^|[,|])Sg:n:([0-9,]+):")
_SG_SUBSCRIPT_RE = re.compile(r"(Sg:n:[0-9,]+:)([^:|,]+)(:)")
_SG_PART_RE = re.compile(r"(Sg:[^:]+:)([0-9,]+)(.*)")
_SG_PART_COLON_RE = re.compile(r"(Sg:[^:]+:)([0-9,]+)(:.*)")
_SG_NORM_HT_RE = re.compile(r'(Sg:[^:|]+:[0-9,]+(?::[^:|]+)?):+ht(?::+)?')
_SG_NORM_N_HT_RE = re.compile(r'(Sg:[^:|]+:[0-9,]+):n:ht')

_CURATED_ORIENTATIONS: dict[str, tuple[str, str, int]] = {
    # label: (left_attach_smi, right_attach_smi, atom_delta)
    "NO2": ("[N+](=O)[O-]", "O=[N+]([O-])", 2),
    "O2N": ("[N+](=O)[O-]", "O=[N+]([O-])", 2),
    "COOH": ("C(=O)O", "OC(=O)", 2),
    "HOOC": ("C(=O)O", "OC(=O)", 2),
    "CO2H": ("C(=O)O", "OC(=O)", 2),
    "OMe": ("OC", "CO", 1),
    "OCH3": ("OC", "CO", 1),
    "H3CO": ("OC", "CO", 1),
    "MeO": ("OC", "CO", 1),
    "OEt": ("OCC", "CCO", 2),
    "EtO": ("OCC", "CCO", 2),
    "MeO2C": ("C(=O)OC", "COC(=O)", 3),
    "COOMe": ("C(=O)OC", "COC(=O)", 3),
    "CO2Me": ("C(=O)OC", "COC(=O)", 3),
    "EtO2C": ("C(=O)OCC", "CCOC(=O)", 4),
    "COOEt": ("C(=O)OCC", "CCOC(=O)", 4),
    "CO2Et": ("C(=O)OCC", "CCOC(=O)", 4),
    "Ac": ("C(=O)C", "CC(=O)", 2),
    "OBn": ("OCc1ccccc1", "c1ccccc1CO", 7),
    "Bn": ("Cc1ccccc1", "c1ccccc1C", 6),
    "Ph": ("c1ccccc1", "c1ccccc1", 5),
    "SO3H": ("S(=O)(=O)O", "OS(=O)(=O)", 3),
    "CF3": ("C(F)(F)F", "C(F)(F)F", 3),
    "CN": ("C#N", "N#C", 1),
    "NC": ("C#N", "N#C", 1),
    "SO2Me": ("S(=O)(=O)C", "CS(=O)(=O)", 3),
    "Ms": ("S(=O)(=O)C", "CS(=O)(=O)", 3),
    "CH2": ("C", "C", 0),
    "[CH2]": ("C", "C", 0),
}

_DYNAMIC_EXPAND_CACHE: dict[str, tuple[str, str, int]] = {}


def get_superatom_expansion(label: str) -> tuple[str, str, int] | None:
    """Get superatom expansion config (left_smi, right_smi, atom_delta) integrating CSV_ABBREVIATIONS_MAP."""
    if not label:
        return None
    if label in _CURATED_ORIENTATIONS:
        return _CURATED_ORIENTATIONS[label]
    if label in _DYNAMIC_EXPAND_CACHE:
        return _DYNAMIC_EXPAND_CACHE[label]
    if label in CSV_ABBREVIATIONS_MAP:
        raw_smi = CSV_ABBREVIATIONS_MAP[label]
        clean_smi = raw_smi.replace("*", "").strip()
        if clean_smi:
            frag = Chem.MolFromSmiles(clean_smi)
            if frag:
                delta = frag.GetNumAtoms() - 1
                spec = (clean_smi, clean_smi, delta)
                _DYNAMIC_EXPAND_CACHE[label] = spec
                return spec
    return None


def _get_used_ring_numbers(smiles: str) -> set[int]:
    """Extract all ring closure numbers present in a SMILES core."""
    used: set[int] = set()
    in_bracket = False
    i = 0
    n = len(smiles)
    while i < n:
        ch = smiles[i]
        if ch == "[":
            in_bracket = True
            i += 1
        elif ch == "]":
            in_bracket = False
            i += 1
        elif not in_bracket:
            if ch == "%" and i + 2 < n and smiles[i + 1 : i + 3].isdigit():
                used.add(int(smiles[i + 1 : i + 3]))
                i += 3
            elif ch.isdigit():
                used.add(int(ch))
                i += 1
            else:
                i += 1
        else:
            i += 1
    return used


def _safe_renumber_rings(frag_smi: str, used_rings: set[int]) -> str:
    """Renumber ring closures in fragment SMILES to avoid collisions with used_rings."""
    frag_rings = _get_used_ring_numbers(frag_smi)
    conflicts = frag_rings & used_rings
    if not conflicts:
        return frag_smi

    avail = [r for r in range(99, 9, -1) if r not in used_rings and r not in frag_rings]
    mapping: dict[int, str] = {}
    for r in frag_rings:
        if avail:
            mapping[r] = f"%{avail.pop(0)}"

    out: list[str] = []
    in_bracket = False
    i = 0
    n = len(frag_smi)
    while i < n:
        ch = frag_smi[i]
        if ch == "[":
            in_bracket = True
            out.append(ch)
            i += 1
        elif ch == "]":
            in_bracket = False
            out.append(ch)
            i += 1
        elif not in_bracket:
            if ch == "%" and i + 2 < n and frag_smi[i + 1 : i + 3].isdigit():
                r = int(frag_smi[i + 1 : i + 3])
                out.append(mapping.get(r, frag_smi[i : i + 3]))
                i += 3
            elif ch.isdigit():
                r = int(ch)
                out.append(mapping.get(r, ch))
                i += 1
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _try_expand_superatom_in_cxsmiles(cxsmiles: str) -> str | None:
    """Fallback helper to expand common condensed superatoms (e.g., NO2, COOH, OMe, etc.) in CXSMILES for evaluation."""
    if not cxsmiles:
        return None
    try:
        core, ext = split_cxsmiles(cxsmiles)
        if not ext:
            return None

        dollar_match = _DOLLAR_SEC_RE.search(ext)
        if not dollar_match:
            return None
        labels = dollar_match.group(1).split(";")

        params = Chem.SmilesParserParams()
        params.removeHs = False
        mol = Chem.MolFromSmiles(core, params)
        if not mol:
            return None

        matches = list(_DUMMY_PATTERN_RE.finditer(core))
        if not matches:
            return None

        dummy_atoms_in_mol = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() == 0]
        used_rings = _get_used_ring_numbers(core)

        # Collect candidate superatom expansion targets
        candidates = []
        for idx, lbl in enumerate(labels):
            if not lbl:
                continue
            spec = get_superatom_expansion(lbl)
            if spec is not None and idx in dummy_atoms_in_mol:
                candidates.append((idx, lbl, spec))

        if not candidates:
            return None

        target_idx = -1
        target_label = None
        atom_delta = 0
        core_replaced = None

        for c_idx, c_lbl, (left_smi, right_smi, delta) in candidates:
            dummy_order = dummy_atoms_in_mol.index(c_idx)
            if dummy_order >= len(matches):
                continue
            cand = matches[dummy_order]
            cand_start = cand.start()
            is_right_attach = (cand_start == 0 or (cand_start > 0 and core[cand_start - 1] == "."))
            orientations = [right_smi, left_smi] if is_right_attach else [left_smi, right_smi]

            for exp_smi in orientations:
                exp_smi_clean = _safe_renumber_rings(exp_smi, used_rings)
                cand_core = core[:cand.start()] + exp_smi_clean + core[cand.end():]
                test_mol = Chem.MolFromSmiles(cand_core, Chem.SmilesParserParams())
                if test_mol and test_mol.GetNumAtoms() == mol.GetNumAtoms() + delta:
                    core_replaced = cand_core
                    target_idx = c_idx
                    target_label = c_lbl
                    atom_delta = delta
                    break
            if core_replaced:
                break

        if not core_replaced:
            return None

        new_ext_sections = []
        for part in ext.split(","):
            if part.startswith("$") and part.endswith("$"):
                sub_labels = []
                for i, lbl in enumerate(labels):
                    if i == target_idx:
                        sub_labels.extend([""] * (atom_delta + 1))
                    else:
                        sub_labels.append(lbl)
                if any(sub_labels):
                    new_ext_sections.append("$" + ";".join(sub_labels) + "$")
            elif part.startswith("m:"):
                m_match = _M_PART_RE.match(part)
                if m_match:
                    start = int(m_match.group(1))
                    rings = [int(x) for x in m_match.group(2).split(".")]
                    new_start = start + atom_delta if start > target_idx else start
                    new_rings = [r + atom_delta if r > target_idx else r for r in rings]
                    new_ext_sections.append(f"m:{new_start}:{'.'.join(map(str, new_rings))}")
                else:
                    new_ext_sections.append(part)
            elif part.startswith("Sg:"):
                sg_m = _SG_PART_RE.match(part)
                if sg_m:
                    prefix = sg_m.group(1)
                    sg_atoms = [int(x) for x in sg_m.group(2).split(",") if x]
                    suffix = sg_m.group(3)
                    new_sg_atoms = []
                    for x in sg_atoms:
                        if x == target_idx:
                            new_sg_atoms.extend(range(target_idx, target_idx + atom_delta + 1))
                        elif x > target_idx:
                            new_sg_atoms.append(x + atom_delta)
                        else:
                            new_sg_atoms.append(x)
                    new_ext_sections.append(f"{prefix}{','.join(map(str, new_sg_atoms))}{suffix}")
                else:
                    new_ext_sections.append(part)
            elif part.startswith("atomProp:"):
                entries = part[len("atomProp:"):].split(":")
                new_entries = []
                for entry in entries:
                    if "." in entry:
                        idx_str, rest = entry.split(".", 1)
                        if idx_str.isdigit():
                            idx = int(idx_str)
                            if idx == target_idx:
                                continue
                            new_idx = idx + atom_delta if idx > target_idx else idx
                            new_entries.append(f"{new_idx}.{rest}")
                        else:
                            new_entries.append(entry)
                    else:
                        new_entries.append(entry)
                if new_entries:
                    new_ext_sections.append("atomProp:" + ":".join(new_entries))
            else:
                new_ext_sections.append(part)

        new_ext = ",".join(new_ext_sections)
        return f"{core_replaced} |{new_ext}|" if new_ext else core_replaced
    except Exception:
        return None


@lru_cache(maxsize=2048)
def expand_all_superatoms_in_cxsmiles(cxsmiles: str, max_rounds: int = 5) -> str:
    """Iteratively expand all expandable superatoms/abbreviations in CXSMILES until convergence."""
    if not cxsmiles or not isinstance(cxsmiles, str):
        return ""
    cur = str(cxsmiles).strip()
    for _ in range(max_rounds):
        nxt = _try_expand_superatom_in_cxsmiles(cur)
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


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


def markush_equal_with_superatom_fairness(gt_cx: str, pred_cx: str, remove_stereo: bool = True):
    """Fair superatom equivalence test: verify isomorphism after bidirectional/unidirectional expansion and anchor normalization."""
    from markushreco.eval.markush_graph import markush_graph_equal
    from markushreco.eval.degenerate_guard import is_degenerate_cxsmiles
    if not gt_cx or not pred_cx or is_degenerate_cxsmiles(pred_cx) or is_degenerate_cxsmiles(gt_cx):
        return markush_graph_equal(gt_cx or "", pred_cx or "", remove_stereo=remove_stereo)

    res = markush_graph_equal(gt_cx, pred_cx, remove_stereo=remove_stereo)
    if res.equal and res.valid_gt and res.valid_pred:
        return res

    exp_gt = expand_all_superatoms_in_cxsmiles(gt_cx)
    exp_pred = expand_all_superatoms_in_cxsmiles(pred_cx)

    # 1. Bidirectional full expansion comparison
    if exp_gt != gt_cx or exp_pred != pred_cx:
        res_both = markush_graph_equal(exp_gt, exp_pred, remove_stereo=remove_stereo)
        if res_both.equal and res_both.valid_gt and res_both.valid_pred:
            return res_both

    # 2. Unidirectional comparison (expanded GT vs raw Pred)
    if exp_gt != gt_cx:
        res_gt = markush_graph_equal(exp_gt, pred_cx, remove_stereo=remove_stereo)
        if res_gt.equal and res_gt.valid_gt and res_gt.valid_pred:
            return res_gt

    # 3. Unidirectional comparison (raw GT vs expanded Pred)
    if exp_pred != pred_cx:
        res_pred = markush_graph_equal(gt_cx, exp_pred, remove_stereo=remove_stereo)
        if res_pred.equal and res_pred.valid_gt and res_pred.valid_pred:
            return res_pred

    # 4. Position variation virtual anchor normalization (* and C equivalence)
    norm_pred_star = normalize_unlabeled_stick_anchors(pred_cx, to_wildcard=True)
    if norm_pred_star:
        res_norm = markush_graph_equal(gt_cx, norm_pred_star, remove_stereo=remove_stereo)
        if res_norm.equal and res_norm.valid_gt and res_norm.valid_pred:
            return res_norm

    norm_gt_c = normalize_unlabeled_stick_anchors(gt_cx, to_wildcard=False)
    if norm_gt_c:
        res_norm = markush_graph_equal(norm_gt_c, pred_cx, remove_stereo=remove_stereo)
        if res_norm.equal and res_norm.valid_gt and res_norm.valid_pred:
            return res_norm

    norm_gt_star = normalize_unlabeled_stick_anchors(gt_cx, to_wildcard=True)
    if norm_pred_star and norm_gt_star:
        res_norm = markush_graph_equal(norm_gt_star, norm_pred_star, remove_stereo=remove_stereo)
        if res_norm.equal and res_norm.valid_gt and res_norm.valid_pred:
            return res_norm

    # 5. Repeat unit default subscript normalization (:ht and :n:ht equivalence)
    if "Sg:" in gt_cx or "Sg:" in pred_cx:
        norm_gt_sg = normalize_sg_subscripts(gt_cx)
        norm_pred_sg = normalize_sg_subscripts(pred_cx)
        if norm_gt_sg != gt_cx or norm_pred_sg != pred_cx:
            res_sg = markush_graph_equal(norm_gt_sg, norm_pred_sg, remove_stereo=remove_stereo)
            if res_sg.equal and res_sg.valid_gt and res_sg.valid_pred:
                return res_sg
        if "Sg:" in exp_gt or "Sg:" in exp_pred:
            norm_exp_gt_sg = normalize_sg_subscripts(exp_gt)
            norm_exp_pred_sg = normalize_sg_subscripts(exp_pred)
            if norm_exp_gt_sg != exp_gt or norm_exp_pred_sg != exp_pred:
                res_exp_sg = markush_graph_equal(norm_exp_gt_sg, norm_exp_pred_sg, remove_stereo=remove_stereo)
                if res_exp_sg.equal and res_exp_sg.valid_gt and res_exp_sg.valid_pred:
                    return res_exp_sg

    return res


@lru_cache(maxsize=2048)
def normalize_sg_subscripts(cx: str) -> str:
    """Normalize CXSMILES Sg fields, omitting default empty subscript annotations (:ht vs :n:ht)."""
    if not cx or "Sg:" not in cx:
        return cx
    cx = _SG_NORM_HT_RE.sub(r'\1:ht', cx)
    cx = _SG_NORM_N_HT_RE.sub(r'\1:ht', cx)
    return cx

