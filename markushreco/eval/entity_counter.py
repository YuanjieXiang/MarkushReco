# -*- coding: utf-8 -*-
"""Coarse-Grained Structural Entity Diagnostic Counter (P/R/F1).

Evaluates the model's recognition capabilities on three fundamental structural entities
via straightforward counting (Precision, Recall, F1):
1. Substituent Text / Superatoms (`*` nodes with labels like R1, Me, Ph, etc.)
2. Position Variations (M-sections / non-localized ring-connection floating bonds)
3. Repeat Variations (Sg-sections / polymer bracket scopes & multiplicities)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Sequence
from rdkit import Chem

from markushreco.eval.degenerate_guard import is_degenerate_cxsmiles
from markushreco.eval.graph_aligner import align_markush_graphs
from markushreco.eval.markush_graph import parse_markush_graph, ParsedMarkushGraph


@dataclass
class EntityStats:
    """Statistics for a single entity category (counts and metrics)."""

    gt_count: int = 0
    pred_count: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0

    def compute_metrics(self) -> None:
        """Compute Precision, Recall, and F1 from TP, FP, FN."""
        self.fp = max(0, self.pred_count - self.tp)
        self.fn = max(0, self.gt_count - self.tp)

        denom_p = self.tp + self.fp
        denom_r = self.tp + self.fn

        if denom_p == 0:
            self.precision = 1.0 if self.fn == 0 else 0.0
        else:
            self.precision = round(self.tp / denom_p, 4)

        if denom_r == 0:
            self.recall = 1.0
        else:
            self.recall = round(self.tp / denom_r, 4)

        if self.precision + self.recall == 0:
            self.f1 = 0.0
        else:
            self.f1 = round(2 * self.precision * self.recall / (self.precision + self.recall), 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gt_count": self.gt_count,
            "pred_count": self.pred_count,
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": self.precision,
            "recall": self.recall,
            "f1": self.f1,
        }


def _normalize_label(label: str) -> str:
    """Normalize label string for robust comparison (case-insensitive, trimmed)."""
    return (label or "").strip().lower()


# Genuine Markush variable placeholders (excluding ordinary expandable superatoms such as OMe, Ph, Boc, CF3)
_MARKUSH_VAR_RE = re.compile(
    r"^(?:"
    r"R\d*['′′`]*|"
    r"R[αβγδε]|GROUP[αβγδε]|"
    r"(?:O|N|S|CO|CO2|COO)R\d*['′]*|"
    r"[ABDEGJLMPQTUVWXYZ]\d*['′]*|"
    r"Ar\d*['′]*|Het\d*['′]*|Hal|Alk|EWG|EDG|LG|PG|FG|DG|"
    r"_AP\d*|\*"
    r")$",
    re.IGNORECASE,
)


def is_markush_variable_label(label: str) -> bool:
    """Return True if label represents a Markush variable placeholder rather than an expandable superatom."""
    s = (label or "").strip()
    if not s:
        return False
    # Exclude exact single chemical element symbols that are not generic Markush variables
    # (Wait: B, P, S, O, N, C, F, I, H are real elements; only keep standard Markush letters + R/Ar/Het/_AP)
    if s in {"C", "H", "N", "O", "F", "P", "S", "I", "K", "B"}:
        return False
    return bool(_MARKUSH_VAR_RE.match(s))


def _filter_markush_labels(atom_labels: dict[int, str]) -> dict[int, str]:
    """Filter CXSMILES $...$ atom_labels to genuine Markush variable placeholders."""
    return {idx: lbl for idx, lbl in atom_labels.items() if is_markush_variable_label(lbl)}


def _get_connector_equiv_label(graph: ParsedMarkushGraph, conn_idx: int) -> str:
    """Normalize cross-ring position-variation connector label across single-atom `*` and two-atom `*C` sticks."""
    if conn_idx in graph.atom_labels:
        return _normalize_label(graph.atom_labels[conn_idx])
    if graph.mol is None or conn_idx < 0 or conn_idx >= graph.mol.GetNumAtoms():
        return ""
    atom = graph.mol.GetAtomWithIdx(conn_idx)
    nbrs = [n.GetIdx() for n in atom.GetNeighbors()]
    # Two-atom stick convention: `*C.` where `C` is the degree-1 connector attached to labeled `*`
    if len(nbrs) == 1:
        nb = nbrs[0]
        if nb in graph.atom_labels:
            return _normalize_label(graph.atom_labels[nb])
        nb_sym = graph.mol.GetAtomWithIdx(nb).GetSymbol()
        if nb_sym == "*":
            return "*"
    sym = atom.GetSymbol()
    return "*" if sym in ("*", "C") and len(nbrs) == 0 else sym.lower()


def count_single_sample_entities(
    pred_cxsmiles: str,
    gt_cxsmiles: str,
) -> dict[str, dict[str, Any]]:
    """Count entity matches (TP, FP, FN) between a prediction and ground truth.

    Fairness normalizations:
    - Substituent variation filters `$...$` labels to genuine Markush variable placeholders
      (excluding expandable chemical superatom abbreviations such as `-OMe`, `-Ph`, `-Boc`).
    - Position variation equates single-atom (`*.`) and two-atom stick (`*C.`) cross-ring
      anchor conventions when candidate ring atom sets and attached substituent labels agree.

    Returns:
        Dict with keys: 'substituents', 'position_variations', 'repeat_scope',
        'repeat_subscript', 'repeat_variations'.
    """
    g_graph = parse_markush_graph(gt_cxsmiles)
    p_graph = parse_markush_graph(pred_cxsmiles) if not is_degenerate_cxsmiles(pred_cxsmiles) else None

    g_markush_labels = _filter_markush_labels(g_graph.atom_labels)
    p_markush_labels = _filter_markush_labels(p_graph.atom_labels) if p_graph else {}

    sub_stats = EntityStats(gt_count=len(g_markush_labels))
    pos_stats = EntityStats(gt_count=len(g_graph.m_sections))
    rep_stats = EntityStats(gt_count=len(g_graph.sg_sections))
    rep_scope_stats = EntityStats(gt_count=len(g_graph.sg_sections))
    rep_sub_stats = EntityStats(gt_count=len(g_graph.sg_sections))

    if pred_cxsmiles.strip() and pred_cxsmiles.strip() == gt_cxsmiles.strip() and g_graph.valid:
        sub_stats.pred_count = sub_stats.gt_count
        sub_stats.tp = sub_stats.gt_count
        pos_stats.pred_count = pos_stats.gt_count
        pos_stats.tp = pos_stats.gt_count
        rep_stats.pred_count = rep_stats.gt_count
        rep_stats.tp = rep_stats.gt_count
        rep_scope_stats.pred_count = rep_scope_stats.gt_count
        rep_scope_stats.tp = rep_scope_stats.gt_count
        rep_sub_stats.pred_count = rep_sub_stats.gt_count
        rep_sub_stats.tp = rep_sub_stats.gt_count

        sub_stats.compute_metrics()
        pos_stats.compute_metrics()
        rep_stats.compute_metrics()
        rep_scope_stats.compute_metrics()
        rep_sub_stats.compute_metrics()
        return {
            "substituents": sub_stats.to_dict(),
            "position_variations": pos_stats.to_dict(),
            "repeat_scope": rep_scope_stats.to_dict(),
            "repeat_subscript": rep_sub_stats.to_dict(),
            "repeat_variations": rep_stats.to_dict(),
        }

    # Ground truth entity counts
    sub_stats.gt_count = len(g_markush_labels)
    pos_stats.gt_count = len(g_graph.m_sections)
    rep_stats.gt_count = len(g_graph.sg_sections)
    rep_scope_stats.gt_count = len(g_graph.sg_sections)
    rep_sub_stats.gt_count = len(g_graph.sg_sections)

    if p_graph is None or not p_graph.valid or p_graph.mol is None or not g_graph.valid or g_graph.mol is None:
        sub_stats.pred_count = len(p_markush_labels)
        pos_stats.pred_count = len(p_graph.m_sections) if p_graph else 0
        rep_stats.pred_count = len(p_graph.sg_sections) if p_graph else 0
        rep_scope_stats.pred_count = len(p_graph.sg_sections) if p_graph else 0
        rep_sub_stats.pred_count = len(p_graph.sg_sections) if p_graph else 0

        sub_stats.compute_metrics()
        pos_stats.compute_metrics()
        rep_stats.compute_metrics()
        rep_scope_stats.compute_metrics()
        rep_sub_stats.compute_metrics()
        return {
            "substituents": sub_stats.to_dict(),
            "position_variations": pos_stats.to_dict(),
            "repeat_scope": rep_scope_stats.to_dict(),
            "repeat_subscript": rep_sub_stats.to_dict(),
            "repeat_variations": rep_stats.to_dict(),
        }

    sub_stats.pred_count = len(p_markush_labels)
    pos_stats.pred_count = len(p_graph.m_sections)
    rep_stats.pred_count = len(p_graph.sg_sections)
    rep_scope_stats.pred_count = len(p_graph.sg_sections)
    rep_sub_stats.pred_count = len(p_graph.sg_sections)

    # Align scaffold atoms
    g_to_p = align_markush_graphs(g_graph, p_graph)

    # 1. Substituent Variation matching (Markush variable placeholders only)
    matched_p_labels = set()
    matched_g_labels = set()
    for g_idx, g_lbl in g_markush_labels.items():
        p_idx = g_to_p.get(g_idx)
        if p_idx is not None and p_idx in p_markush_labels:
            p_lbl = p_markush_labels[p_idx]
            if _normalize_label(g_lbl) == _normalize_label(p_lbl):
                matched_g_labels.add(g_idx)
                matched_p_labels.add(p_idx)

    rem_g = [_normalize_label(lbl) for idx, lbl in g_markush_labels.items() if idx not in matched_g_labels]
    rem_p = [_normalize_label(lbl) for idx, lbl in p_markush_labels.items() if idx not in matched_p_labels]
    rem_tp = 0
    for g_lbl in rem_g:
        if g_lbl in rem_p:
            rem_tp += 1
            rem_p.remove(g_lbl)

    sub_stats.tp = len(matched_g_labels) + rem_tp

    # 2. Position Variations (M-sections) matching with `*` <-> `*C` anchor normalization
    matched_p_m = set()
    for m_gt in g_graph.m_sections:
        conn_p = g_to_p.get(m_gt.connector)
        ring_p = {g_to_p[a] for a in m_gt.atoms if a in g_to_p}
        found = False
        # Pass 1: Direct connector + ring atom alignment match
        for p_idx, m_pred in enumerate(p_graph.m_sections):
            if p_idx in matched_p_m:
                continue
            if m_pred.connector == conn_p and m_pred.atoms == ring_p:
                matched_p_m.add(p_idx)
                found = True
                break
        if found or len(ring_p) != len(m_gt.atoms):
            continue
        # Pass 2: Cross-convention anchor equivalence (`*.` single-atom vs `*C.` two-atom stick)
        gt_lbl = _get_connector_equiv_label(g_graph, m_gt.connector)
        for p_idx, m_pred in enumerate(p_graph.m_sections):
            if p_idx in matched_p_m:
                continue
            if m_pred.atoms == ring_p:
                pr_lbl = _get_connector_equiv_label(p_graph, m_pred.connector)
                if gt_lbl == pr_lbl or (gt_lbl in ("*", "c") and pr_lbl in ("*", "c")):
                    matched_p_m.add(p_idx)
                    break
    pos_stats.tp = len(matched_p_m)

    # 3. Repeat Variations (Sg-sections) matching
    # Fine-grained: (a) Overall (scope + subscript), (b) Scope only, (c) Subscript only
    matched_p_sg = set()
    matched_p_scope = set()
    matched_p_sub = set()

    for sg_gt in g_graph.sg_sections:
        atoms_p = {g_to_p[a] for a in sg_gt.atoms if a in g_to_p}

        # Overall exact match
        for p_idx, sg_pred in enumerate(p_graph.sg_sections):
            if p_idx in matched_p_sg:
                continue
            scope_ok = (sg_pred.atoms == atoms_p)
            label_ok = (sg_pred.kind == sg_gt.kind and sg_pred.fields == sg_gt.fields)
            if scope_ok and label_ok:
                matched_p_sg.add(p_idx)
                break

        # Scope only match
        for p_idx, sg_pred in enumerate(p_graph.sg_sections):
            if p_idx in matched_p_scope:
                continue
            if sg_pred.atoms == atoms_p:
                matched_p_scope.add(p_idx)
                break

        # Subscript only match
        for p_idx, sg_pred in enumerate(p_graph.sg_sections):
            if p_idx in matched_p_sub:
                continue
            if sg_pred.kind == sg_gt.kind and sg_pred.fields == sg_gt.fields:
                matched_p_sub.add(p_idx)
                break

    rep_stats.tp = len(matched_p_sg)
    rep_scope_stats.tp = len(matched_p_scope)
    rep_sub_stats.tp = len(matched_p_sub)

    sub_stats.compute_metrics()
    pos_stats.compute_metrics()
    rep_stats.compute_metrics()
    rep_scope_stats.compute_metrics()
    rep_sub_stats.compute_metrics()

    return {
        "substituents": sub_stats.to_dict(),
        "position_variations": pos_stats.to_dict(),
        "repeat_scope": rep_scope_stats.to_dict(),
        "repeat_subscript": rep_sub_stats.to_dict(),
        "repeat_variations": rep_stats.to_dict(),
    }


def evaluate_dataset_entities(
    predictions: dict[str, str],
    ground_truths: dict[str, str],
) -> dict[str, Any]:
    """Aggregate entity counts and compute Micro/Macro Precision, Recall, and F1.

    Returns aggregated summary dictionary for all three entity categories.
    """
    keys = [k for k in ground_truths if k in predictions]
    total_samples = len(keys)

    cats = ("substituents", "position_variations", "repeat_scope", "repeat_subscript", "repeat_variations")
    agg = {cat: EntityStats() for cat in cats}
    zero_stats = {cat: {"zero_gt": 0, "zero_pred_correct": 0} for cat in cats}

    per_sample_results: list[dict[str, Any]] = []

    for k in keys:
        gt_cxs = ground_truths[k]
        pred_cxs = predictions.get(k, "")
        sample_res = count_single_sample_entities(pred_cxs, gt_cxs)
        sample_res["id"] = k
        per_sample_results.append(sample_res)

        for cat in cats:
            c_res = sample_res[cat]
            agg[cat].gt_count += c_res["gt_count"]
            agg[cat].pred_count += c_res["pred_count"]
            agg[cat].tp += c_res["tp"]

            # Zero-entity sample tracking (hallucination check)
            if c_res["gt_count"] == 0:
                zero_stats[cat]["zero_gt"] += 1
                if c_res["pred_count"] == 0:
                    zero_stats[cat]["zero_pred_correct"] += 1

    summary: dict[str, Any] = {"total_samples": total_samples}
    for cat in cats:
        agg[cat].compute_metrics()
        c_dict = agg[cat].to_dict()
        z_gt = zero_stats[cat]["zero_gt"]
        z_corr = zero_stats[cat]["zero_pred_correct"]
        c_dict["zero_hallucination_rate"] = round(z_corr / z_gt, 4) if z_gt > 0 else 1.0
        c_dict["zero_gt_samples"] = z_gt
        summary[cat] = c_dict

    return summary


def format_entity_summary_table(
    model_summaries: dict[str, dict[str, Any]],
) -> str:
    """Format entity diagnostics into a clean CLI table."""
    lines = []
    lines.append("\n=========================================================================================================")
    lines.append("                                Dimension 1: Structural Entity Diagnostic Report (P / R / F1)")
    lines.append("=========================================================================================================")
    header = f"{'Model':<20} | {'Entity':<22} | {'GT':<6} | {'Pred':<8} | {'TP':<6} | {'Precision':<10} | {'Recall':<8} | {'F1-Score':<8}"
    lines.append(header)
    lines.append("-" * len(header))

    cat_labels = {
        "substituents": "Substituent (*)",
        "position_variations": "Position Var (m)",
        "repeat_scope": "Repeat Scope (Range)",
        "repeat_subscript": "Repeat Subscript (n)",
        "repeat_variations": "Repeat Overall (Sg)",
    }

    for model_name, summary in model_summaries.items():
        first = True
        for cat_key, cat_name in cat_labels.items():
            st = summary.get(cat_key, {})
            m_col = model_name if first else ""
            first = False
            gt_c = st.get("gt_count", 0)
            pr_c = st.get("pred_count", 0)
            tp_c = st.get("tp", 0)
            p_val = f"{st.get('precision', 0.0) * 100:.1f}%"
            r_val = f"{st.get('recall', 0.0) * 100:.1f}%"
            f1_val = f"{st.get('f1', 0.0) * 100:.1f}%"

            row = f"{m_col:<22} | {cat_name:<18} | {gt_c:<8} | {pr_c:<10} | {tp_c:<8} | {p_val:<10} | {r_val:<8} | {f1_val:<8}"
            lines.append(row)
        lines.append("-" * len(header))

    return "\n".join(lines)


__all__ = [
    "EntityStats",
    "count_single_sample_entities",
    "evaluate_dataset_entities",
    "format_entity_summary_table",
]
