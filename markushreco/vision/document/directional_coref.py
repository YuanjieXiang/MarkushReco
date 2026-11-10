# -*- coding: utf-8 -*-
"""Directional Proximity Binding Engine (方位加权就近归属法).

Implements chemical convention directional binding for Branch 1 (Single molecules
and Scaffold series):
- Chemical convention: Molecule on TOP, label on BOTTOM.
- Strict rejection: If text box is above molecule (ly2 <= my1 + 10px or lcy < mcy),
  strictly forbid matching (score = -1e9, hard reject).
- Proximity scoring: heavily rewards labels located directly below the molecule
  and aligned with its vertical centerline; penalizes labels above or far sideways.
- Scaffold 1-to-N Matching: Allows multiple stacked compound definitions (e.g. 9, R = Cl
  and 10, R = Br) to bind to a single Markush scaffold.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from markushreco.vision.document.directional_merger import is_assay_text
from markushreco.vision.document.label_filter import is_standalone_charge_symbol

logger = logging.getLogger(__name__)

_SUBST_OR_ID_RE = re.compile(
    r"(?:\b[RXYZ]\d*\s*=|\\mathsf\{[RXYZ]\}\s*=|^\s*\(?[0-9IVXivx]+[a-zA-Z]?\)?\s*[:;=,–\-])",
    re.IGNORECASE,
)
_SHORT_NUM_ID_RE = re.compile(
    r"^(?:(?:Compound|Cmpd\.?|Compd\.?|No\.?|#)?\s*\d{1,3}[a-z]?(?:\s*[,–\-]\s*\d{1,3}[a-z]?)*)$",
    re.IGNORECASE,
)
_SCAFFOLD_TOKEN_RE = re.compile(r"(?:\*|\[\d*\*\]|\[\*:\d+\]|_R\d*|\bR\d*\b)")


def is_scaffold_molecule(mol: Dict[str, Any]) -> bool:
    """Determine whether a molecule serves as a Markush core / scaffold."""
    if mol.get("is_scaffold") or mol.get("role") == "scaffold":
        return True
    smi = str(mol.get("cxsmiles") or mol.get("smiles") or "")
    if _SCAFFOLD_TOKEN_RE.search(smi):
        return True
    return False


def is_candidate_compound_label(text: str, item: Optional[Dict[str, Any]] = None) -> bool:
    """Determine whether text is a candidate compound identifier or substituent definition."""
    s = (text or "").strip()
    if not s or is_standalone_charge_symbol(s):
        return False

    first_line = s.splitlines()[0].strip()
    primary = str(item.get("primary_label") or "").strip() if item else ""
    target_check = primary or first_line

    has_ident_syntax = bool(
        _SUBST_OR_ID_RE.search(s)
        or _SHORT_NUM_ID_RE.match(s)
        or _SHORT_NUM_ID_RE.match(first_line)
        or (_SHORT_NUM_ID_RE.match(primary) if primary else False)
        or (_SUBST_OR_ID_RE.search(primary) if primary else False)
    )

    # Reject pure bioactivity / assay measurements that lack compound identifiers
    if is_assay_text(s) and not has_ident_syntax:
        return False

    if item and (item.get("is_label") or item.get("is_identifier")):
        return True
    if has_ident_syntax:
        return True
    if item and item.get("preassigned_mol_id") and not (is_assay_text(s) and not has_ident_syntax):
        return True
    return False


def compute_directional_score(
    lbox: List[int],
    mbox: List[int],
    img_w: float = 1000.0,
    img_h: float = 1000.0,
) -> Tuple[float, float]:
    """Calculate directional proximity score between candidate label and molecule.

    Chemical convention: Molecule on TOP, text/label on BOTTOM.
    Strictly forbids matching when text box is above molecule.
    """
    lx1, ly1, lx2, ly2 = [float(v) for v in lbox]
    mx1, my1, mx2, my2 = [float(v) for v in mbox]

    lcx, lcy = (lx1 + lx2) / 2.0, (ly1 + ly2) / 2.0
    mcx, mcy = (mx1 + mx2) / 2.0, (my1 + my2) / 2.0

    mw = max(1.0, mx2 - mx1)
    mh = max(1.0, my2 - my1)
    lw = max(1.0, lx2 - lx1)

    # Strict prior: If text box is above molecule or center is above molecule center, hard reject!
    if ly2 <= my1 + 10.0 or lcy < mcy:
        return -1e9, 1.0

    v_dist = ly1 - my2
    h_dist = abs(lcx - mcx)

    h_ov = max(0.0, min(lx2, mx2) - max(lx1, mx1))
    h_ov_ratio = h_ov / max(1.0, min(lw, mw))

    # Base distance
    dist = math.hypot(lcx - mcx, lcy - mcy)
    diag = max(1.0, math.hypot(img_w, img_h))
    norm_dist = dist / diag

    # 1. Vertical relationship (Molecule on TOP, label on BOTTOM)
    if -15.0 <= v_dist <= max(260.0, mh * 1.8):
        # Heavily reward labels positioned underneath molecule
        v_score = 300.0 - 0.4 * max(0.0, v_dist)
    elif v_dist > max(260.0, mh * 1.8):
        v_score = 80.0 - 1.0 * (v_dist - mh * 1.8)
    else:
        # Inside upper skeleton or invalid upward drift
        v_score = -500.0

    # 2. Horizontal alignment
    h_score = 150.0 * max(0.0, 1.0 - h_dist / mw) + 120.0 * h_ov_ratio
    if h_dist > 1.5 * mw and h_ov <= 0.0:
        h_score -= 300.0 + 2.0 * (h_dist - 1.5 * mw)

    total_score = v_score + h_score
    return total_score, norm_dist


def bind_directional_proximity(
    molecules: List[Dict[str, Any]],
    text_boxes: List[Dict[str, Any]],
    img_shape: Optional[Tuple[int, int]] = None,
    allow_1_to_n_scaffolds: bool = True,
    min_score: float = 80.0,
) -> List[Dict[str, Any]]:
    """Bind text labels to molecules using Directional Proximity and 1-to-N scaffold matching.

    Args:
        molecules: List of candidate molecule structures with 'bbox', 'id'.
        text_boxes: List of candidate text blocks with 'bbox', 'text'.
        img_shape: Optional (height, width) canvas dimensions.
        allow_1_to_n_scaffolds: Whether scaffolds can bind multiple compound definitions.
        min_score: Minimum proximity score required to establish a valid link.

    Returns:
        List of coreference link dictionaries.
    """
    if not molecules or not text_boxes:
        return []

    h = float(img_shape[0]) if img_shape else 1000.0
    w = float(img_shape[1]) if img_shape else 1000.0

    # Map candidate labels (ignoring pure assay data without identifiers)
    candidate_labels: List[Tuple[int, Dict[str, Any]]] = []
    for t_idx, tb in enumerate(text_boxes):
        txt = str(tb.get("text", tb.get("content", ""))).strip()
        if is_candidate_compound_label(txt, tb):
            candidate_labels.append((t_idx, tb))

    matched_links: List[Dict[str, Any]] = []
    best_non_scaf_links: Dict[int, Dict[str, Any]] = {}

    for t_idx, tb in candidate_labels:
        lbox = tb.get("bbox", [0, 0, 10, 10])
        txt = str(tb.get("text", tb.get("content", ""))).strip()
        preassigned_mid = tb.get("preassigned_mol_id")

        best_m_idx: Optional[int] = None
        best_score = -1e9
        best_norm_dist = 1.0

        for m_idx, mol in enumerate(molecules):
            mbox = mol.get("bbox", [0, 0, 10, 10])
            mid = str(mol.get("id", f"mol_{m_idx}"))

            if preassigned_mid and mid == str(preassigned_mid):
                best_m_idx = m_idx
                best_score = 999.0
                best_norm_dist = 0.05
                break

            score, norm_dist = compute_directional_score(lbox, mbox, w, h)
            if score > best_score:
                best_score = score
                best_m_idx = m_idx
                best_norm_dist = norm_dist

        if best_m_idx is not None and best_score >= min_score:
            target_mol = molecules[best_m_idx]
            is_scaf = is_scaffold_molecule(target_mol)

            confidence = max(0.55, min(0.98, 1.0 - best_norm_dist * 1.5))
            link = {
                "mol_idx": best_m_idx,
                "label_idx": t_idx,
                "mol_id": str(target_mol.get("id", f"mol_{best_m_idx}")),
                "label_id": str(tb.get("id", f"text_{t_idx}")),
                "mol_bbox": target_mol.get("bbox", [0, 0, 10, 10]),
                "label_bbox": lbox,
                "label_text": txt,
                "confidence": confidence,
                "status": "MATCHED",
                "score": best_score,
                "is_scaffold": is_scaf,
            }

            if is_scaf or not allow_1_to_n_scaffolds:
                # Scaffolds allow 1-to-N matching
                matched_links.append(link)
            else:
                # Non-scaffolds: retain the single highest scoring candidate label
                if best_m_idx not in best_non_scaf_links or link["score"] > best_non_scaf_links[best_m_idx]["score"]:
                    best_non_scaf_links[best_m_idx] = link

    if best_non_scaf_links:
        matched_links.extend(best_non_scaf_links.values())

    return matched_links
