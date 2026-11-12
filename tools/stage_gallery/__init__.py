# -*- coding: utf-8 -*-
"""Markush Stage Gallery generation package.

Encapsulates the four-stage slicing, standard aesthetic comparison,
root-cause triage, and interactive HTML gallery builder.
"""

from tools.stage_gallery.build_stage_gallery import main, run_stage_analysis_gallery
from tools.stage_gallery.processor import process_single_gallery_sample
from tools.stage_gallery.template import render_stage_gallery_html
from tools.stage_gallery.triage import classify_triage, compute_stage_diffs

__all__ = [
    "main",
    "run_stage_analysis_gallery",
    "process_single_gallery_sample",
    "render_stage_gallery_html",
    "classify_triage",
    "compute_stage_diffs",
]
