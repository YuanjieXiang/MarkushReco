#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Markush evaluation module for MarkushReco.

Integrates the Glyph standard Markush graph evaluation algorithms, including:
- Glyph strict parsed-graph isomorphism equality (protocol="ours")
- MarkushGrapher-2 official compatibility scoring (protocol="mg2")
- Position-variation (m:) index-preserving canonicalization
- High-level multi-model dataset benchmarking (MarkushEvaluator)
"""

from __future__ import annotations

from markushreco.eval.canonicalize import (
    canonical_markush_equal,
    canonical_markush_signature,
    canonicalize_markush,
    rdkit_canonical_markush_equal,
    rdkit_canonical_markush_signature,
)
from markushreco.eval.data_loader import load_data
from markushreco.eval.evaluator import MarkushEvaluator
from markushreco.eval.markush_graph import (
    MarkushCanonicalResult,
    MarkushEqualityResult,
    ParsedMarkushGraph,
    markush_graph_equal,
    parse_markush_graph,
)
from markushreco.eval.metrics import (
    compute_markush_prediction_quality,
    evaluate_markush_both_protocols,
    evaluate_markush_mcs,
    grade,
    grade_both,
    grade_rows,
)
from markushreco.eval.superatom_helper import (
    expand_all_superatoms_in_cxsmiles,
    markush_equal_with_superatom_fairness,
)
from markushreco.eval.entity_counter import (
    count_single_sample_entities,
    evaluate_dataset_entities,
    format_entity_summary_table,
)
from markushreco.eval.human_edit_distance import (
    compute_human_edit_distance,
    evaluate_dataset_hed,
    format_hed_summary_table,
)


def __getattr__(name: str):
    if name in ("evaluate_models", "plot_metrics_comparison"):
        from markushreco.eval import eval_plots

        return getattr(eval_plots, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    # Graph equality & canonical signatures
    "markush_graph_equal",
    "markush_equal_with_superatom_fairness",
    "expand_all_superatoms_in_cxsmiles",
    "parse_markush_graph",
    "ParsedMarkushGraph",
    "MarkushEqualityResult",
    "MarkushCanonicalResult",
    "canonicalize_markush",
    "canonical_markush_signature",
    "canonical_markush_equal",
    "rdkit_canonical_markush_signature",
    "rdkit_canonical_markush_equal",
    # Metrics & grading
    "grade",
    "grade_both",
    "grade_rows",
    "compute_markush_prediction_quality",
    "evaluate_markush_mcs",
    "evaluate_markush_both_protocols",
    "plot_metrics_comparison",
    "evaluate_models",
    # High-level evaluator
    "MarkushEvaluator",
    "load_data",
    # Dimension 1: Entity Diagnostic Counter (P/R/F1)
    "count_single_sample_entities",
    "evaluate_dataset_entities",
    "format_entity_summary_table",
    # Dimension 2: Human Edit Distance (HED)
    "compute_human_edit_distance",
    "evaluate_dataset_hed",
    "format_hed_summary_table",
]
