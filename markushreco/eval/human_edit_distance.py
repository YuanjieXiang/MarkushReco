# -*- coding: utf-8 -*-
"""Human-Centric Graph Edit Distance (HED) for Markush Molecular Structures.

Calculates the exact number of mouse clicks / manual editing operations a human chemist
or annotator would need to perform in a chemical drawing tool (e.g. ChemDraw, Ketcher)
to transform the predicted structure into the ground truth.

Operation Costs:
- Base Atoms:
    - Atom Insertion / Deletion: 1 edit (drawing a new atom and its incident tree bond).
    - Element / R-Label Substitution: 1 edit (clicking atom to change type).
    - Formal Charge / Isotope adjustment: 1 edit (clicking +/- tool or typing isotope).
- Chemical Bonds:
    - Bond Type Change: 1 edit (clicking bond to change single/double/triple/aromatic).
    - Extra / Missing Ring-Closing Cycle Bond: 1 edit.
- Position Variations (M-sections):
    - Floating bond reconnect / add / remove: 1 edit each.
- Repeat Variations (Sg-sections):
    - Subscript text error only: 1 edit (typing / editing subscript).
    - Bracket boundary / scope adjustment only: 1 edit (adjusting bracket scope).
    - Completely missing or extra repeat unit: 2 edits (1 bracket scope + 1 subscript label).
"""

from __future__ import annotations

import statistics
from typing import Any
from rdkit import Chem
import logging
logger = logging.getLogger(__name__)

from markushreco.eval.degenerate_guard import is_degenerate_cxsmiles
from markushreco.eval.graph_aligner import align_markush_graphs
from markushreco.eval.markush_graph import parse_markush_graph, ParsedMarkushGraph
from markushreco.eval.superatom_helper import (
    markush_equal_with_superatom_fairness,
    expand_all_superatoms_in_cxsmiles,
)


def _normalize_label(label: str) -> str:
    """Normalize label string for robust comparison."""
    return (label or "").strip().lower()


def _score_mapping_edits(
    g_graph: ParsedMarkushGraph,
    p_graph: ParsedMarkushGraph,
    g_to_p: dict[int, int],
) -> dict[str, int]:
    """Calculate editing operations under a specific GT-to-Pred atom mapping."""
    g_mol: Chem.Mol = g_graph.mol
    p_mol: Chem.Mol = p_graph.mol
    p_to_g = {v: k for k, v in g_to_p.items()}

    # 1. Base Atom Edits
    ins_atoms = g_mol.GetNumAtoms() - len(g_to_p)
    del_atoms = p_mol.GetNumAtoms() - len(p_to_g)
    sub_atoms = 0
    sub_r_labels = 0
    charge_edits = 0
    isotope_edits = 0
    h_edits = 0

    for g_idx, p_idx in g_to_p.items():
        ag = g_mol.GetAtomWithIdx(g_idx)
        ap = p_mol.GetAtomWithIdx(p_idx)
        if ag.GetSymbol() != ap.GetSymbol():
            sub_atoms += 1
        lg = _normalize_label(g_graph.atom_labels.get(g_idx, ""))
        lp = _normalize_label(p_graph.atom_labels.get(p_idx, ""))
        if lg != lp:
            sub_r_labels += 1
        if ag.GetFormalCharge() != ap.GetFormalCharge():
            charge_edits += 1
        if ag.GetIsotope() != ap.GetIsotope():
            isotope_edits += 1
        if ag.GetNumExplicitHs() != ap.GetNumExplicitHs():
            h_edits += 1

    atom_edits = (
        ins_atoms + del_atoms + sub_atoms + sub_r_labels + charge_edits + isotope_edits + h_edits
    )

    # 2. Chemical Bond Edits
    ins_bonds = 0
    sub_bonds = 0
    matched_p_bonds = set()

    for b_gt in g_mol.GetBonds():
        u_g, v_g = b_gt.GetBeginAtomIdx(), b_gt.GetEndAtomIdx()
        if u_g in g_to_p and v_g in g_to_p:
            u_p, v_p = g_to_p[u_g], g_to_p[v_g]
            b_pred = p_mol.GetBondBetweenAtoms(u_p, v_p)
            if b_pred is None:
                ins_bonds += 1
            else:
                matched_p_bonds.add((min(u_p, v_p), max(u_p, v_p)))
                if b_gt.GetBondType() != b_pred.GetBondType():
                    sub_bonds += 1
        else:
            ins_bonds += 1

    del_bonds = 0
    for b_pred in p_mol.GetBonds():
        u_p, v_p = b_pred.GetBeginAtomIdx(), b_pred.GetEndAtomIdx()
        pair = (min(u_p, v_p), max(u_p, v_p))
        if pair not in matched_p_bonds:
            if u_p in p_to_g and v_p in p_to_g:
                u_g, v_g = p_to_g[u_p], p_to_g[v_p]
                if g_mol.GetBondBetweenAtoms(u_g, v_g) is None:
                    del_bonds += 1
            else:
                del_bonds += 1

    bond_edits = ins_bonds + del_bonds + sub_bonds

    # 3. Position Variation Edits (m-sections)
    matched_p_m = set()
    matched_g_m = set()
    for g_idx, m_gt in enumerate(g_graph.m_sections):
        conn_p = g_to_p.get(m_gt.connector)
        ring_p = {g_to_p[a] for a in m_gt.atoms if a in g_to_p}
        for p_idx, m_pred in enumerate(p_graph.m_sections):
            if p_idx in matched_p_m:
                continue
            if m_pred.connector == conn_p and m_pred.atoms == ring_p:
                matched_g_m.add(g_idx)
                matched_p_m.add(p_idx)
                break

    unmatched_g_m = len(g_graph.m_sections) - len(matched_g_m)
    unmatched_p_m = len(p_graph.m_sections) - len(matched_p_m)
    m_edits = max(unmatched_g_m, unmatched_p_m)

    # 4. Repeat Variation Edits (Sg-sections)
    matched_p_sg = set()
    matched_g_sg = set()
    sg_edits = 0

    for g_idx, sg_gt in enumerate(g_graph.sg_sections):
        atoms_p = {g_to_p[a] for a in sg_gt.atoms if a in g_to_p}
        for p_idx, sg_pred in enumerate(p_graph.sg_sections):
            if p_idx in matched_p_sg:
                continue
            scope_ok = (sg_pred.atoms == atoms_p)
            label_ok = (sg_pred.kind == sg_gt.kind and sg_pred.fields == sg_gt.fields)
            if scope_ok and label_ok:
                matched_g_sg.add(g_idx)
                matched_p_sg.add(p_idx)
                break
            elif scope_ok and not label_ok:
                matched_g_sg.add(g_idx)
                matched_p_sg.add(p_idx)
                sg_edits += 1
                break
            elif not scope_ok and label_ok and len(atoms_p.intersection(sg_pred.atoms)) > 0:
                matched_g_sg.add(g_idx)
                matched_p_sg.add(p_idx)
                sg_edits += 1  # Bracket boundary/scope adjustment: 1 edit
                break

    rem_g_sg = len(g_graph.sg_sections) - len(matched_g_sg)
    rem_p_sg = len(p_graph.sg_sections) - len(matched_p_sg)
    sg_edits += 2 * max(rem_g_sg, rem_p_sg)  # 2 edits: 1 for scope + 1 for subscript

    total_hed = atom_edits + bond_edits + m_edits + sg_edits
    return {
        "hed": total_hed,
        "atom_edits": atom_edits,
        "bond_edits": bond_edits,
        "m_edits": m_edits,
        "sg_edits": sg_edits,
    }


def compute_human_edit_distance(
    pred_cxsmiles: str,
    gt_cxsmiles: str,
    *,
    is_strict: bool | None = None,
) -> dict[str, Any]:
    """Compute the human editing distance from prediction to ground truth."""
    g_raw = (gt_cxsmiles or "").strip()
    p_raw = (pred_cxsmiles or "").strip()

    g_graph = parse_markush_graph(g_raw)

    if not g_graph.valid or g_graph.mol is None:
        return {
            "hed": 0,
            "atom_edits": 0,
            "bond_edits": 0,
            "m_edits": 0,
            "sg_edits": 0,
            "status": "invalid_gt",
            "is_exact": False,
            "is_within_1_edit": False,
            "is_within_2_edits": False,
            "is_within_3_edits": False,
            "is_severe_failure": False,
            "is_outlier": False,
        }

    if is_degenerate_cxsmiles(p_raw):
        full_cost = g_graph.mol.GetNumAtoms() + len(g_graph.m_sections) + 2 * len(g_graph.sg_sections)
        return {
            "hed": full_cost,
            "atom_edits": g_graph.mol.GetNumAtoms(),
            "bond_edits": 0,
            "m_edits": len(g_graph.m_sections),
            "sg_edits": 2 * len(g_graph.sg_sections),
            "status": "invalid_pred",
            "is_exact": False,
            "is_within_1_edit": False,
            "is_within_2_edits": False,
            "is_within_3_edits": False,
            "is_severe_failure": True,
            "is_outlier": True,
        }

    # Case 1: Identical CXSMILES string
    if p_raw and p_raw == g_raw:
        return {
            "hed": 0,
            "atom_edits": 0,
            "bond_edits": 0,
            "m_edits": 0,
            "sg_edits": 0,
            "status": "exact_match",
            "is_exact": True,
            "is_within_1_edit": True,
            "is_within_2_edits": True,
            "is_within_3_edits": True,
            "is_severe_failure": False,
            "is_outlier": False,
        }

    # Case 2: Strictly Isomorphic with superatom fairness
    if is_strict is None and p_raw and g_raw:
        try:
            eq_res = markush_equal_with_superatom_fairness(g_raw, p_raw, remove_stereo=True)
            if eq_res.equal and eq_res.valid_gt and eq_res.valid_pred:
                is_strict = True
        except Exception as e:
            logger.debug("Superatom equality evaluation failed: %s", e)

    if is_strict:
        return {
            "hed": 0,
            "atom_edits": 0,
            "bond_edits": 0,
            "m_edits": 0,
            "sg_edits": 0,
            "status": "exact_match",
            "is_exact": True,
            "is_within_1_edit": True,
            "is_within_2_edits": True,
            "is_within_3_edits": True,
            "is_severe_failure": False,
            "is_outlier": False,
        }

    g_mol = g_graph.mol
    p_graph = parse_markush_graph(p_raw)

    # Case: completely unparsable or empty prediction -> redraw entire molecule
    if not p_graph.valid or p_graph.mol is None:
        full_cost = (
            g_mol.GetNumAtoms()
            + len(g_graph.m_sections)
            + 2 * len(g_graph.sg_sections)
        )
        return {
            "hed": full_cost,
            "atom_edits": g_mol.GetNumAtoms(),
            "bond_edits": 0,
            "m_edits": len(g_graph.m_sections),
            "sg_edits": 2 * len(g_graph.sg_sections),
            "status": "invalid_pred",
            "is_exact": False,
            "is_within_1_edit": full_cost <= 1,
            "is_within_2_edits": full_cost <= 2,
            "is_within_3_edits": full_cost <= 3,
            "is_severe_failure": full_cost > 5,
            "is_outlier": full_cost > 10,
        }

    # Stage 1: Try raw graph alignment
    g_to_p = align_markush_graphs(g_graph, p_graph)
    best_edits = _score_mapping_edits(g_graph, p_graph, g_to_p)

    # Stage 2: If superatoms exist, also check expanded forms to avoid unfair superatom penalty
    exp_g = expand_all_superatoms_in_cxsmiles(g_raw)
    exp_p = expand_all_superatoms_in_cxsmiles(p_raw)
    if (exp_g != g_raw or exp_p != p_raw) and exp_g and exp_p:
        try:
            exp_g_graph = parse_markush_graph(exp_g)
            exp_p_graph = parse_markush_graph(exp_p)
            if exp_g_graph.valid and exp_p_graph.valid:
                exp_mapping = align_markush_graphs(exp_g_graph, exp_p_graph)
                exp_edits = _score_mapping_edits(exp_g_graph, exp_p_graph, exp_mapping)
                if exp_edits["hed"] < best_edits["hed"]:
                    best_edits = exp_edits
        except Exception as e:
            logger.debug("Expanded HED mapping failed: %s", e)

    total_hed = best_edits["hed"]

    return {
        "hed": total_hed,
        "atom_edits": best_edits["atom_edits"],
        "bond_edits": best_edits["bond_edits"],
        "m_edits": best_edits["m_edits"],
        "sg_edits": best_edits["sg_edits"],
        "status": "ok",
        "is_exact": (total_hed == 0),
        "is_within_1_edit": (total_hed <= 1),
        "is_within_2_edits": (total_hed <= 2),
        "is_within_3_edits": (total_hed <= 3),
        "is_severe_failure": (total_hed > 5),
        "is_outlier": (total_hed > 10),
    }


def evaluate_dataset_hed(
    predictions: dict[str, str],
    ground_truths: dict[str, str],
    strict_matches: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Aggregate Human Edit Distance metrics across the full benchmark dataset."""
    keys = [k for k in ground_truths if k in predictions]
    total = len(keys)
    if total == 0:
        return {
            "total_samples": 0,
            "exact_rate": 0.0,
            "edit_1_rate": 0.0,
            "edit_2_rate": 0.0,
            "edit_3_rate": 0.0,
            "mean_hed": 0.0,
            "median_hed": 0.0,
            "severe_failures_rate": 0.0,
            "outliers_rate": 0.0,
        }

    hed_values: list[int] = []
    atom_edits_list: list[int] = []
    bond_edits_list: list[int] = []
    m_edits_list: list[int] = []
    sg_edits_list: list[int] = []

    count_0 = 0
    count_1 = 0
    count_2 = 0
    count_3 = 0
    count_severe = 0
    count_outlier = 0

    for k in keys:
        gt_cxs = ground_truths[k]
        pred_cxs = predictions.get(k, "")
        is_strict = strict_matches.get(k) if strict_matches is not None else None
        res = compute_human_edit_distance(pred_cxs, gt_cxs, is_strict=is_strict)

        h = res["hed"]
        hed_values.append(h)
        atom_edits_list.append(res["atom_edits"])
        bond_edits_list.append(res["bond_edits"])
        m_edits_list.append(res["m_edits"])
        sg_edits_list.append(res["sg_edits"])

        if h == 0:
            count_0 += 1
        if h <= 1:
            count_1 += 1
        if h <= 2:
            count_2 += 1
        if h <= 3:
            count_3 += 1
        if h > 5:
            count_severe += 1
        if h > 10:
            count_outlier += 1

    return {
        "total_samples": total,
        "exact_rate": round(count_0 / total, 4),
        "exact_hits": count_0,
        "edit_1_rate": round(count_1 / total, 4),
        "edit_1_hits": count_1,
        "edit_2_rate": round(count_2 / total, 4),
        "edit_2_hits": count_2,
        "edit_3_rate": round(count_3 / total, 4),
        "edit_3_hits": count_3,
        "mean_hed": round(statistics.mean(hed_values), 2),
        "median_hed": round(statistics.median(hed_values), 2),
        "severe_failures_rate": round(count_severe / total, 4),
        "severe_failures_hits": count_severe,
        "outliers_rate": round(count_outlier / total, 4),
        "outliers_hits": count_outlier,
        "atom_edits_mean": round(statistics.mean(atom_edits_list), 2),
        "bond_edits_mean": round(statistics.mean(bond_edits_list), 2),
        "m_edits_mean": round(statistics.mean(m_edits_list), 2),
        "sg_edits_mean": round(statistics.mean(sg_edits_list), 2),
    }


def format_hed_summary_table(
    model_hed_summaries: dict[str, dict[str, Any]],
) -> str:
    """Format Human Edit Distance metrics into a clean CLI table."""
    lines = []
    lines.append("\n=========================================================================================================")
    lines.append("                         Dimension 2: Repair Cost & Gap Analysis (HED / Human Edit Distance)")
    lines.append("=========================================================================================================")
    header = f"{'Model':<22} | {'Samples':<6} | {'Exact (0-step)':<14} | {'1-step (<=1)':<14} | {'2-step (<=2)':<14} | {'Mean HED':<12} | {'Severe (>5)':<14}"
    lines.append(header)
    lines.append("-" * len(header))

    for m_name, st in model_hed_summaries.items():
        total = st.get("total_samples", 0)
        e0 = f"{st.get('exact_rate', 0.0) * 100:.1f}% ({st.get('exact_hits', 0)})"
        e1 = f"{st.get('edit_1_rate', 0.0) * 100:.1f}% ({st.get('edit_1_hits', 0)})"
        e2 = f"{st.get('edit_2_rate', 0.0) * 100:.1f}% ({st.get('edit_2_hits', 0)})"
        m_hed = f"{st.get('mean_hed', 0.0):.2f} steps"
        sev = f"{st.get('severe_failures_rate', 0.0) * 100:.1f}% ({st.get('severe_failures_hits', 0)})"

        row = f"{m_name:<22} | {total:<6} | {e0:<14} | {e1:<14} | {e2:<14} | {m_hed:<12} | {sev:<14}"
        lines.append(row)

    lines.append("-" * len(header))
    return "\n".join(lines)


__all__ = [
    "compute_human_edit_distance",
    "evaluate_dataset_hed",
    "format_hed_summary_table",
]
