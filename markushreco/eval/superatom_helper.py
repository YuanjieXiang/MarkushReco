# -*- coding: utf-8 -*-
"""Evaluation CXSMILES superatom and abbreviation fallback expansion tool.

Uses RDKit graph-level fragment splicing at explicit `*` attachment points
(backed by CSV_ABBREVIATIONS_MAP and the MolScribe-derived condensed formula
parser) so superatoms expand cleanly regardless of SMILES orientation, ring
closures, or multiplicity, while remapping `$...$`, `m:`, `Sg:`, and `atomProp:`
indices via RDKit's `_smilesAtomOutputOrder`.
"""

from __future__ import annotations

from functools import lru_cache
import re
from rdkit import Chem
from markushreco.eval.markush_graph import split_cxsmiles
from markushreco.core.constants.abbreviations import CSV_ABBREVIATIONS_MAP
from markushreco.eval.anchor_normalizer import (
    normalize_unlabeled_stick_anchors,
    normalize_placeholder_carbon_anchors,
)

_M_PART_RE = re.compile(r"m:(\d+):([0-9.]+)")
_DOLLAR_SEC_RE = re.compile(r"\$([^$]*)\$")
_SG_PART_RE = re.compile(r"(Sg:[^:]+:)([0-9,]+)(.*)")
_SG_NORM_HT_RE = re.compile(r'(Sg:[^:|]+:[0-9,]+(?::[^:|]+)?):+ht(?::+)?')
_SG_NORM_N_HT_RE = re.compile(r'(Sg:[^:|]+:[0-9,]+):n:ht')
_CX_SECTION_SPLIT_RE = re.compile(
    r",(?=(?:\$|m:|Sg:|atomProp:|LN:|c:|t:|C:|H:|r:|lp:|rb:|s:|u:))"
)

# Markush variable letters and special placeholders that must NEVER be expanded as superatoms
_NON_EXPANDABLE_MARKUSH_LABELS: frozenset[str] = frozenset({
    "A", "B", "D", "E", "G", "J", "L", "M", "Q", "R", "T", "U", "V", "W", "X", "Y", "Z",
    "Ar", "Het", "Hal", "Alk", "PG", "LG", "_AP", "*",
})


@lru_cache(maxsize=2048)
def _resolve_superatom_fragment(label: str, degree: int) -> tuple[str, int] | None:
    """Resolve a superatom/abbreviation label to a fragment SMILES with `*` attachment(s).

    Returns ``(frag_smiles_with_star, expected_degree)`` or ``None`` if not expandable.
    """
    if not label or degree not in (1, 2):
        return None
    s = label.strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()
    if not s or s in _NON_EXPANDABLE_MARKUSH_LABELS:
        return None

    # 1. Curated abbreviations dictionary (2,800+ entries with explicit `*` attachments)
    raw_smi = CSV_ABBREVIATIONS_MAP.get(s)
    if raw_smi:
        star_cnt = raw_smi.count("*")
        if star_cnt == degree:
            return (raw_smi, degree)
        if degree == 1 and star_cnt == 0:
            return (f"*{raw_smi}", 1)
        return None

    # 2. Fallback: dynamic condensed formula parser (reuses MolScribe-derived chemistry engine)
    if degree == 1 and len(s) >= 2:
        try:
            from markushreco.chemistry.serialization.cxsmiles_helpers import (
                _is_markush_rgroup_label,
                _try_expand_formula,
            )
            if _is_markush_rgroup_label(s):
                return None
            exp_smi = _try_expand_formula(s)
            if exp_smi and "*" not in exp_smi:
                # _try_expand_formula guarantees atom 0 is the attachment atom
                return (f"*{exp_smi}", 1)
        except Exception:
            return None
    return None


def get_superatom_expansion(label: str) -> tuple[str, str, int] | None:
    """Backward-compatible helper returning (frag_smi, frag_smi, atom_delta) if expandable."""
    spec = _resolve_superatom_fragment(label, 1)
    if spec is None:
        return None
    frag_smi = spec[0].replace("*", "").strip()
    frag = Chem.MolFromSmiles(frag_smi) if frag_smi else None
    if frag is None:
        return None
    return (frag_smi, frag_smi, frag.GetNumAtoms() - 1)


def _parse_frag_for_splice(frag_smi: str, degree: int) -> tuple[Chem.Mol, list[int]] | None:
    """Parse a `*`-tagged fragment SMILES into ``(clean_mol_without_dummies, attach_atom_indices)``."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    frag = Chem.MolFromSmiles(frag_smi, params)
    if frag is None:
        return None
    dummy_idxs = [a.GetIdx() for a in frag.GetAtoms() if a.GetAtomicNum() == 0]
    if len(dummy_idxs) != degree:
        return None

    attach_old: list[int] = []
    for d_idx in dummy_idxs:
        nbrs = frag.GetAtomWithIdx(d_idx).GetNeighbors()
        if len(nbrs) != 1:
            return None
        attach_old.append(nbrs[0].GetIdx())

    dummy_set = set(dummy_idxs)
    rw = Chem.RWMol()
    old_to_new: dict[int, int] = {}
    for a in frag.GetAtoms():
        idx = a.GetIdx()
        if idx in dummy_set:
            continue
        na = Chem.Atom(a.GetAtomicNum())
        na.SetFormalCharge(a.GetFormalCharge())
        na.SetIsotope(a.GetIsotope())
        na.SetChiralTag(a.GetChiralTag())
        na.SetNumExplicitHs(a.GetNumExplicitHs())
        na.SetNoImplicit(a.GetNoImplicit())
        na.SetIsAromatic(a.GetIsAromatic())
        old_to_new[idx] = rw.AddAtom(na)

    for b in frag.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if u in dummy_set or v in dummy_set:
            continue
        rw.AddBond(old_to_new[u], old_to_new[v], b.GetBondType())

    clean = rw.GetMol()
    if clean.GetNumAtoms() == 0:
        return None
    return clean, [old_to_new[a] for a in attach_old]


def _parse_atom_output_order(mol: Chem.Mol) -> list[int]:
    """Parse RDKit's _smilesAtomOutputOrder robustly across RDKit 2024-2026 formats."""
    raw = mol.GetProp("_smilesAtomOutputOrder")
    return [int(tok) for tok in raw.strip("[]() \t\r\n").split(",") if tok.strip()]


def _build_expanded_mol(
    mol: Chem.Mol,
    labels: list[str],
    expansions: dict[int, tuple[Chem.Mol, list[int]]],
) -> tuple[Chem.Mol, dict[int, list[int]], dict[int, list[int]], list[str]] | None:
    """Graph-splice all selected superatom expansions into a new RDKit Mol in a single pass."""
    rw = Chem.RWMol()
    old_to_all: dict[int, list[int]] = {}
    old_to_attach: dict[int, list[int]] = {}
    new_labels: list[str] = []

    for a in mol.GetAtoms():
        oid = a.GetIdx()
        if oid in expansions:
            frag, attach_idxs = expansions[oid]
            f_map: dict[int, int] = {}
            added: list[int] = []
            for fa in frag.GetAtoms():
                na = Chem.Atom(fa.GetAtomicNum())
                na.SetFormalCharge(fa.GetFormalCharge())
                na.SetIsotope(fa.GetIsotope())
                na.SetChiralTag(fa.GetChiralTag())
                na.SetNumExplicitHs(fa.GetNumExplicitHs())
                na.SetNoImplicit(fa.GetNoImplicit())
                na.SetIsAromatic(fa.GetIsAromatic())
                nid = rw.AddAtom(na)
                f_map[fa.GetIdx()] = nid
                added.append(nid)
                new_labels.append("")
            for fb in frag.GetBonds():
                rw.AddBond(f_map[fb.GetBeginAtomIdx()], f_map[fb.GetEndAtomIdx()], fb.GetBondType())
            old_to_all[oid] = added
            old_to_attach[oid] = [f_map[ai] for ai in attach_idxs]
        else:
            na = Chem.Atom(a.GetAtomicNum())
            na.SetFormalCharge(a.GetFormalCharge())
            na.SetIsotope(a.GetIsotope())
            na.SetChiralTag(a.GetChiralTag())
            na.SetNumExplicitHs(a.GetNumExplicitHs())
            na.SetNoImplicit(a.GetNoImplicit())
            na.SetIsAromatic(a.GetIsAromatic())
            nid = rw.AddAtom(na)
            old_to_all[oid] = [nid]
            old_to_attach[oid] = [nid]
            new_labels.append(labels[oid] if oid < len(labels) else "")

    attach_cursor: dict[int, int] = {oid: 0 for oid in expansions}
    for b in mol.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if u in expansions:
            nu = old_to_attach[u][attach_cursor[u]]
            attach_cursor[u] += 1
        else:
            nu = old_to_attach[u][0]
        if v in expansions:
            nv = old_to_attach[v][attach_cursor[v]]
            attach_cursor[v] += 1
        else:
            nv = old_to_attach[v][0]
        if nu == nv:
            return None
        rw.AddBond(nu, nv, b.GetBondType())

    new_mol = rw.GetMol()
    try:
        test_copy = Chem.Mol(new_mol)
        Chem.SanitizeMol(test_copy)
    except Exception:
        return None
    return new_mol, old_to_all, old_to_attach, new_labels


def _expand_cxsmiles_graph(cxsmiles: str) -> str | None:
    """Expand all expandable superatoms/abbreviations in CXSMILES via RDKit graph splicing."""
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
        if mol is None:
            return None

        candidates: dict[int, tuple[Chem.Mol, list[int]]] = {}
        for a in mol.GetAtoms():
            if a.GetAtomicNum() != 0:
                continue
            oid = a.GetIdx()
            if oid >= len(labels) or not labels[oid]:
                continue
            deg = a.GetDegree()
            spec = _resolve_superatom_fragment(labels[oid], deg)
            if spec is None:
                continue
            parsed = _parse_frag_for_splice(spec[0], spec[1])
            if parsed is not None:
                candidates[oid] = parsed

        if not candidates:
            return None

        built = _build_expanded_mol(mol, labels, candidates)
        if built is None and len(candidates) > 1:
            valid_cands: dict[int, tuple[Chem.Mol, list[int]]] = {}
            for oid, frag_info in candidates.items():
                trial = dict(valid_cands)
                trial[oid] = frag_info
                if _build_expanded_mol(mol, labels, trial) is not None:
                    valid_cands[oid] = frag_info
            if valid_cands:
                built = _build_expanded_mol(mol, labels, valid_cands)
                candidates = valid_cands

        if built is None:
            return None

        new_mol, old_to_all, old_to_attach, new_labels = built
        new_core = Chem.MolToSmiles(new_mol, canonical=False, isomericSmiles=True)
        out_order = _parse_atom_output_order(new_mol)
        if len(out_order) != new_mol.GetNumAtoms():
            return None
        out_pos = {new_idx: pos for pos, new_idx in enumerate(out_order)}

        ext_parts = _CX_SECTION_SPLIT_RE.split(ext)
        new_ext_sections: list[str] = []
        for part in ext_parts:
            if not part:
                continue
            if part.startswith("$") and part.endswith("$"):
                remapped_lbls = [new_labels[new_idx] for new_idx in out_order]
                if any(remapped_lbls):
                    new_ext_sections.append("$" + ";".join(remapped_lbls) + "$")
            elif part.startswith("m:"):
                m_match = _M_PART_RE.match(part)
                if m_match:
                    start = int(m_match.group(1))
                    rings = [int(x) for x in m_match.group(2).split(".") if x]
                    if start in old_to_attach:
                        new_start = out_pos[old_to_attach[start][0]]
                        new_rings = [out_pos[ni] for r in rings if r in old_to_all for ni in old_to_all[r]]
                        new_ext_sections.append(f"m:{new_start}:{'.'.join(map(str, new_rings))}")
                    else:
                        new_ext_sections.append(part)
                else:
                    new_ext_sections.append(part)
            elif part.startswith("Sg:"):
                sg_m = _SG_PART_RE.match(part)
                if sg_m:
                    prefix = sg_m.group(1)
                    sg_atoms = [int(x) for x in sg_m.group(2).split(",") if x]
                    suffix = sg_m.group(3)
                    new_sg_atoms = [out_pos[ni] for x in sg_atoms if x in old_to_all for ni in old_to_all[x]]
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
                            if idx in candidates:
                                continue
                            if idx in old_to_attach:
                                new_entries.append(f"{out_pos[old_to_attach[idx][0]]}.{rest}")
                                continue
                    new_entries.append(entry)
                if new_entries:
                    new_ext_sections.append("atomProp:" + ":".join(new_entries))
            else:
                new_ext_sections.append(part)

        new_ext = ",".join(new_ext_sections)
        return f"{new_core} |{new_ext}|" if new_ext else new_core
    except Exception:
        return None


@lru_cache(maxsize=4096)
def expand_all_superatoms_in_cxsmiles(cxsmiles: str, max_rounds: int = 2) -> str:
    """Expand all expandable superatoms/abbreviations in CXSMILES via RDKit graph splicing."""
    if not cxsmiles or not isinstance(cxsmiles, str):
        return ""
    cur = str(cxsmiles).strip()
    for _ in range(max_rounds):
        nxt = _expand_cxsmiles_graph(cur)
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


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

    # 4. Position variation virtual anchor normalization (* and C equivalence, placeholder pruning)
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

    # Check placeholder carbon pruning on pred (*C. -> *.)
    pruned_pred = normalize_placeholder_carbon_anchors(pred_cx)
    if pruned_pred:
        res_pruned = markush_graph_equal(gt_cx, pruned_pred, remove_stereo=remove_stereo)
        if res_pruned.equal and res_pruned.valid_gt and res_pruned.valid_pred:
            return res_pruned
        if exp_gt != gt_cx:
            res_pruned_exp = markush_graph_equal(exp_gt, pruned_pred, remove_stereo=remove_stereo)
            if res_pruned_exp.equal and res_pruned_exp.valid_gt and res_pruned_exp.valid_pred:
                return res_pruned_exp

    # Check placeholder carbon pruning on gt (*C. -> *.)
    pruned_gt = normalize_placeholder_carbon_anchors(gt_cx)
    if pruned_gt:
        res_pruned = markush_graph_equal(pruned_gt, pred_cx, remove_stereo=remove_stereo)
        if res_pruned.equal and res_pruned.valid_gt and res_pruned.valid_pred:
            return res_pruned
        if exp_pred != pred_cx:
            res_pruned_exp = markush_graph_equal(pruned_gt, exp_pred, remove_stereo=remove_stereo)
            if res_pruned_exp.equal and res_pruned_exp.valid_gt and res_pruned_exp.valid_pred:
                return res_pruned_exp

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
