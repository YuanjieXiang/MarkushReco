# -*- coding: utf-8 -*-
"""Quality evaluation and confidence scoring for rule-based substituent extraction."""

from typing import List, Optional, Set, Tuple
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult


def evaluate_extraction_confidence(
    result: SubstituentExtractionResult,
    expected_r_symbols: Optional[List[str]] = None,
    total_input_items: int = 1,
) -> Tuple[float, str]:
    """Score the extraction result quality between 0.0 and 1.0.

    Args:
        result: The extracted structured substituent result.
        expected_r_symbols: Optional list of expected R-group symbols from scaffold.
        total_input_items: Total number of data rows or lines in the input.

    Returns:
        (confidence_score, diagnostic_reason)
    """
    entries = result.entries
    if not entries:
        return 0.0, "Zero entries extracted"

    # 1. Row coverage ratio
    if total_input_items > 0:
        coverage = min(1.0, len(entries) / total_input_items)
    else:
        coverage = 1.0

    # 2. Compound ID validity & uniqueness
    valid_ids = 0
    seen_ids: Set[str] = set()
    for e in entries:
        cid = (e.compound_id or "").strip()
        if cid and len(cid) <= 40 and not cid.lower().startswith("error"):
            valid_ids += 1
            seen_ids.add(cid)

    id_valid_ratio = valid_ids / len(entries) if entries else 0.0
    id_unique_ratio = len(seen_ids) / len(entries) if entries else 0.0

    # 3. Substituent presence ratio
    rows_with_substituents = 0
    total_assigned_values = 0
    for e in entries:
        non_empty = [v for v in e.r_groups.values() if str(v).strip()]
        if non_empty:
            rows_with_substituents += 1
            total_assigned_values += len(non_empty)

    sub_presence_ratio = rows_with_substituents / len(entries) if entries else 0.0

    if sub_presence_ratio == 0.0:
        return 0.1, "All extracted entries have empty substituents"

    # 4. Scaffold R-group alignment
    scaffold_score = 1.0
    if expected_r_symbols:
        exp_set = {s.upper() for s in expected_r_symbols if s}
        det_set = {s.upper() for s in result.r_groups_detected if s}
        if exp_set and det_set:
            overlap = len(exp_set & det_set)
            scaffold_score = max(0.5, overlap / len(exp_set))
        elif exp_set and not det_set:
            scaffold_score = 0.4

    # Weighted confidence aggregation
    score = (
        0.35 * id_valid_ratio
        + 0.25 * sub_presence_ratio
        + 0.20 * id_unique_ratio
        + 0.10 * coverage
        + 0.10 * scaffold_score
    )

    score = round(min(1.0, max(0.0, score)), 3)
    reason = (
        f"Entries={len(entries)}, IDValid={id_valid_ratio:.2f}, "
        f"SubPopulated={sub_presence_ratio:.2f}, ScaffoldAlign={scaffold_score:.2f}"
    )
    return score, reason
