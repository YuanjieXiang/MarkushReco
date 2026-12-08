# -*- coding: utf-8 -*-
"""Wavy Cleavage Line and Attachment Snapping Rectification Pass.

Responsibilities:
1. Mode B: Perpendicular cross-cutting snapping for wavy cleavage lines
2. Mode A: Parallel/overlapping snapping for dashed attachment bonds
3. Mode C: Nearest terminal carbon fallback snapping
4. Attachment label standardization and prefix digit stripping (1R1 -> R1)
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from markushreco.core.constants import is_markush_rgroup_label
from markushreco.corrections.config import CorrectionConfig, CorrectionStats

logger = logging.getLogger(__name__)

_RE_PREFIX_DIGITS = re.compile(r"^(\d+)(.+)$")


class NormalizedAttachmentResult(tuple):
    """Backward-compatible result tuple supporting 2-element unpacking and normalized_count."""

    def __new__(cls, mol_pred: Dict[str, Any], valid_aps: List[Dict[str, Any]], normalized_count: int = 0):
        obj = super().__new__(cls, (mol_pred, valid_aps))
        obj.normalized_count = normalized_count
        return obj


def normalize_atom_labels_and_attachments(
    mol_pred: Dict[str, Any],
    attachment_points: List[Dict[str, Any]],
    normalize_r_labels: bool = True,
) -> NormalizedAttachmentResult:
    """Standardize atom symbols and attachment labels.

    1. Strip leading digits (e.g. 1R1 -> R1, 1* -> *, 1R -> R) if enabled;
    2. Set atom_symbol of true attachment atoms to '*' and label to normalized string;
    3. Degree guard: if atom is marked _AP/AP but degree != 1, fall back to carbon 'C';
    4. Filter attachment_points list, pruning invalid points with degree != 1 or OCR-overridden atoms.

    :return: NormalizedAttachmentResult (mol_pred, valid_attachment_points) with .normalized_count
    """
    atoms = mol_pred.get("atoms", [])
    bonds = mol_pred.get("bonds", [])
    if not atoms:
        return NormalizedAttachmentResult(mol_pred, [], 0)

    atom_degrees = [0] * len(atoms)
    for b in bonds:
        ep = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
        try:
            u, v = int(ep[0]), int(ep[1])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= u < len(atoms):
            atom_degrees[u] += 1
        if 0 <= v < len(atoms):
            atom_degrees[v] += 1

    ap_by_idx: Dict[int, str] = {}
    valid_aps: List[Dict[str, Any]] = []
    for ap in attachment_points:
        idx = ap.get("atom_idx")
        if idx is not None and 0 <= idx < len(atoms):
            raw_lbl = str(ap.get("label", "_AP")).strip("[]").strip()
            if atoms[idx].get("ocr_overridden") and raw_lbl in ("_AP", "AP", "*"):
                cur_sym = str(atoms[idx].get("atom_symbol", "")).strip("[]").strip()
                if cur_sym not in ("", "*", "_AP", "AP"):
                    continue
            if atom_degrees[idx] == 1 or raw_lbl not in ("_AP", "AP"):
                ap_by_idx[idx] = raw_lbl
                valid_aps.append({"atom_idx": idx, "label": raw_lbl})

    normalized_count = 0
    for i, a in enumerate(atoms):
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip()
        raw_lbl = str(a.get("label", "")).strip()

        inner_sym = raw_sym[1:-1] if raw_sym.startswith("[") and raw_sym.endswith("]") else raw_sym
        inner_lbl = raw_lbl[1:-1] if raw_lbl.startswith("[") and raw_lbl.endswith("]") else raw_lbl

        if normalize_r_labels:
            orig_inner_sym, orig_inner_lbl = inner_sym, inner_lbl
            if inner_sym.endswith("*") and inner_sym[:-1].isdigit():
                inner_sym = "R" + inner_sym[:-1]
            if inner_lbl.endswith("*") and inner_lbl[:-1].isdigit():
                inner_lbl = "R" + inner_lbl[:-1]

            m_sym = _RE_PREFIX_DIGITS.match(inner_sym)
            if m_sym and is_markush_rgroup_label(m_sym.group(2)):
                inner_sym = m_sym.group(2)
            m_lbl = _RE_PREFIX_DIGITS.match(inner_lbl)
            if m_lbl and is_markush_rgroup_label(m_lbl.group(2)):
                inner_lbl = m_lbl.group(2)

            if inner_sym != orig_inner_sym or inner_lbl != orig_inner_lbl:
                normalized_count += 1

        if i in ap_by_idx:
            ap_lbl = ap_by_idx[i]
            cand_r = inner_lbl or (inner_sym if is_markush_rgroup_label(inner_sym) else "")
            a["atom_symbol"] = "*"
            if ap_lbl not in ("*", "_AP"):
                a["label"] = ap_lbl
            elif cand_r and is_markush_rgroup_label(cand_r):
                a["label"] = cand_r
                for vap in valid_aps:
                    if vap.get("atom_idx") == i:
                        vap["label"] = cand_r
            else:
                a["label"] = "_AP"
            a["attachment_point"] = True
            continue

        if (inner_lbl in ("_AP", "AP") or inner_sym == "_AP") and atom_degrees[i] != 1:
            a["atom_symbol"] = "C"
            if "symbol" in a:
                a["symbol"] = "C"
            a["label"] = ""
            a["attachment_point"] = False
            continue

        effective_lbl = inner_lbl or (inner_sym if is_markush_rgroup_label(inner_sym) else "")
        if effective_lbl == "B" and atom_degrees[i] >= 3:
            a["atom_symbol"] = "B"
            a["label"] = ""
            a["attachment_point"] = False
            continue

        if effective_lbl and is_markush_rgroup_label(effective_lbl):
            a["atom_symbol"] = "*"
            a["label"] = effective_lbl
            a["attachment_point"] = True
        elif inner_sym == "*":
            a["atom_symbol"] = "*"
            a["label"] = effective_lbl or "_AP"
            a["attachment_point"] = True
        else:
            if inner_lbl:
                a["label"] = inner_lbl

    return NormalizedAttachmentResult(mol_pred, valid_aps, normalized_count)


class WavyRectifier:
    """Wavy cleavage line and attachment polygon snapping rectifier."""

    def __init__(self, config: CorrectionConfig):
        self.config = config

    def apply(
        self,
        mol_pred: Dict[str, Any],
        attach_polys: Optional[Sequence[Any]] = None,
        image_shape: Optional[Tuple[int, int]] = None,
        stats: Optional[CorrectionStats] = None,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], CorrectionStats]:
        """Snap attachment polygons to molecule and normalize labels."""
        if stats is None:
            stats = CorrectionStats()

        raw_aps = []
        if (
            (self.config.enable_wavy_snapping or self.config.enable_dashed_snapping)
            and attach_polys
        ):
            from markushreco.pipeline.attach_matcher import match_attach_polygons_to_terminal_atoms
            shape = image_shape or (1000, 1000)
            raw_aps = match_attach_polygons_to_terminal_atoms(
                polygons=attach_polys,
                mol_pred=mol_pred,
                image_shape=shape,
            )
            stats.wavy_lines_snapped += len(raw_aps)

        res = normalize_atom_labels_and_attachments(
            mol_pred, raw_aps, normalize_r_labels=self.config.normalize_r_labels
        )
        mol_pred, valid_aps = res
        stats.r_labels_normalized += getattr(res, "normalized_count", 0)

        return mol_pred, valid_aps, stats
