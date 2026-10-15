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

__all__ = [
    # Graph equality & canonical signatures
    "markush_graph_equal",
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
    # High-level evaluator
    "MarkushEvaluator",
]
