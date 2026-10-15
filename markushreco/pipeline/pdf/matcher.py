# -*- coding: utf-8 -*-
"""Spatial-Topological Scaffold and Table Matcher.

Implements the user-specified spatial rule: If a table is positioned directly
above a molecular structure, that table points to the molecular structure.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from markushreco.pipeline.pdf.schemas import (
    PDFPageMolecule,
    PDFPageTable,
    PDFScaffoldTablePair,
)

log = logging.getLogger(__name__)

_VAR_TOKEN_REGEX = re.compile(r'\b([RXYZ]\d*|Ar\d*)\b', re.IGNORECASE)


def _extract_header_variables(headers: List[str]) -> List[str]:
    """Find substituent variable identifiers (R1, R2, X, Ar) in table headers."""
    vars_found: List[str] = []
    for h in headers:
        matches = _VAR_TOKEN_REGEX.findall(h)
        for m in matches:
            m_norm = m.upper()
            if m_norm not in vars_found:
                vars_found.append(m_norm)
    return vars_found


def compute_table_scaffold_affinity(
    table: PDFPageTable,
    mol: PDFPageMolecule,
    page_w: float = 600.0,
    page_h: float = 800.0,
) -> Tuple[float, List[str]]:
    """Compute spatial and semantic affinity score between a table and a molecule.

    Core Strategy:
      1. If the table is located directly ABOVE the molecule, assign highest priority.
      2. If horizontal columns overlap significantly, reward spatial proximity.
      3. If table header variables match the scaffold's R-group attachment points, reward semantic match.
    """
    tx0, ty0, tx1, ty1 = table.bbox
    mx0, my0, mx1, my1 = mol.bbox

    # 1. Horizontal overlap check (column alignment)
    h_overlap = max(0.0, min(tx1, mx1) - max(tx0, mx0))
    min_w = max(1.0, min(tx1 - tx0, mx1 - mx0))
    h_ratio = h_overlap / min_w

    is_cross_column = (h_ratio < 0.20 and abs((tx0 + tx1) / 2.0 - (mx0 + mx1) / 2.0) > 150.0)

    # Centers
    tcx, tcy = (tx0 + tx1) / 2.0, (ty0 + ty1) / 2.0
    mcx, mcy = (mx0 + mx1) / 2.0, (my0 + my1) / 2.0
    dist = math.hypot(tcx - mcx, tcy - mcy)

    score = 150.0 - (dist / max(1.0, math.hypot(page_w, page_h))) * 50.0

    # 2. User Core Rule: Table directly ABOVE molecular structure (same column)
    if not is_cross_column:
        # Vertical gap from table bottom (ty1) to molecule top (my0)
        v_gap = my0 - ty1
        if -30.0 <= v_gap <= 220.0:
            # Table is directly above molecule! Highest priority!
            score += 500.0 + h_ratio * 150.0
        elif v_gap > 220.0:
            # Above, but further away
            score += max(50.0, 300.0 - (v_gap - 220.0))
        else:
            # Molecule is above table (v_gap < -30)
            v_gap_rev = ty0 - my1
            if -30.0 <= v_gap_rev <= 150.0:
                # Molecule directly above table
                score += 350.0 + h_ratio * 100.0
            else:
                score += 100.0 + h_ratio * 50.0
    else:
        # Cross-column pair on the same page: still eligible if no same-column competitor
        score += 30.0

    # 3. Variable consistency bonus
    header_vars = _extract_header_variables(table.headers)
    mol_vars = [v.upper() for v in mol.attachment_points]
    matched_vars = [v for v in header_vars if v in mol_vars or any(v in mv for mv in mol_vars)]
    if matched_vars:
        score += 200.0 + len(matched_vars) * 50.0

    # 4. Scaffold prior bonus
    if mol.is_scaffold:
        score += 100.0

    return score, matched_vars


class PDFScaffoldTableMatcher:
    """Matches Markush scaffolds with corresponding tables on PDF pages."""

    def __init__(self, min_affinity: float = 100.0) -> None:
        self.min_affinity = min_affinity

    def match_page(
        self,
        page_idx: int,
        molecules: List[PDFPageMolecule],
        tables: List[PDFPageTable],
        page_w: float = 600.0,
        page_h: float = 800.0,
    ) -> List[PDFScaffoldTablePair]:
        """Pair candidate tables and scaffolds on a single page using affinity optimization."""
        if not molecules or not tables:
            return []

        # Filter out molecules that are identified as inside table cells
        candidate_scaffolds = [m for m in molecules if not m.cell_pos]
        if not candidate_scaffolds:
            candidate_scaffolds = molecules

        pairs: List[PDFScaffoldTablePair] = []
        used_mols: set[int] = set()

        for tbl in tables:
            best_scaff: Optional[PDFPageMolecule] = None
            best_score = -9999.0
            best_vars: List[str] = []

            for idx, mol in enumerate(candidate_scaffolds):
                aff, matched_vars = compute_table_scaffold_affinity(tbl, mol, page_w, page_h)
                if aff > best_score:
                    best_score = aff
                    best_scaff = mol
                    best_vars = matched_vars

            if best_scaff is not None and best_score >= self.min_affinity:
                pairs.append(
                    PDFScaffoldTablePair(
                        page_idx=page_idx,
                        scaffold=best_scaff,
                        table=tbl,
                        affinity_score=best_score,
                        matched_variables=best_vars,
                    )
                )

        return pairs
