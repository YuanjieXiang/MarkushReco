"""Substituent Variation Unified Facade.

Decoupled into three cohesive submodules:
- substituent_cleaner: Character cleaning, LaTeX stripping, glyph normalization, chemical validity
- substituent_matcher: Spatial projection, polygon containment, OCR inference, endpoint matching
- substituent_resolver: Conflict arbitration, multi-mode repair, topological merge and re-indexing
"""

import logging
from typing import Any, Dict
import cv2
import numpy as np

from markushreco.chemistry.variations.substituent_cleaner import (
    _LATEX_CMD_RE, _LATEX_SPECIAL_RE, _SPACES_RE, _SUPERATOM_ALLOWED_CHARS, _HYPHEN,
    _SAME_GLYPH_LETTERS, _RARE_METALS_CONFUSED_WITH_ORGANIC, _TRAILING_SYMBOLS,
    _BRACKET_GROUP_RE, _BRACKET_GROUP_MISSING_OPEN_RE, _resolve_common_vs_rare,
    _is_meaningful_label, _strip_atom_wrap, _alnum_upper, _parse_bracket_group,
    _canon_bracket_group, _split_trailing_suffix, _try_complete_ocr_label,
    _clean_ocr_text, _filter_superatom_chars, _has_bracket_subscript,
    _is_bare_bracket, _maybe_wrap_brackets,
)
from markushreco.chemistry.variations.substituent_matcher import (
    extract_text_boxes_and_crops, _run_ocr, _atoms_inside_box, _expand_box,
    _compute_atom_degrees, _in_same_component, _ensure_bgr, _put_label,
)
from markushreco.chemistry.variations.substituent_resolver import (
    DECISION_OVERRIDE, DECISION_KEPT_PARSEABLE, DECISION_MULTI_ATOM, DECISION_NO_ATOM,
    DECISION_EMPTY_TEXT, DECISION_NEARBY_ENDPOINT, _DECISION_COLOR_BGR, OCR_REPAIR_MODES,
    _override_allowed, _needs_ocr_override, _should_attempt_ocr,
    _resolve_ocr_ocsr_conflict, apply_substituent_variations,
)

logger = logging.getLogger(__name__)


def visualize_substituent_ocr(image: np.ndarray, mol_pred: Dict[str, Any], debug: Dict[str, Any]) -> np.ndarray:
    """Render debug visualization: draw OCR boxes, text, decisions, and atom coordinates."""
    if image is None: return np.zeros((1, 1, 3), dtype=np.uint8)
    h, w = image.shape[:2]
    atoms = (mol_pred or {}).get('atoms') or []
    text_only = debug.get("text_only_image")
    canvas = _ensure_bgr(text_only).copy() if text_only is not None else _ensure_bgr(image).copy()
    overridden_set = set(debug.get("replaced_atom_indices", []))

    for i, a in enumerate(atoms):
        px, py = int(round(float(a.get('x', 0.0)) * w)), int(round(float(a.get('y', 0.0)) * h))
        cv2.circle(canvas, (px, py), 3, (0, 200, 0) if i in overridden_set else (200, 80, 80), -1)

    for entry in debug.get("ocr_boxes", []):
        bbox = entry["bbox"]
        xmin, ymin, xmax, ymax = [int(round(v)) for v in bbox]
        color = _DECISION_COLOR_BGR.get(entry["decision"], (200, 200, 200))
        cv2.rectangle(canvas, (xmin, ymin), (xmax, ymax), color, 2)
        label_parts = [entry.get("cleaned") or entry.get("raw") or "?"]
        if entry.get("merged"): label_parts.append("(merged)")
        dec, old_sym = entry["decision"], entry.get("old_symbol")
        if dec == DECISION_OVERRIDE and old_sym is not None:
            label_parts.append(f"({old_sym}->{entry['new_symbol']})")
        elif dec == DECISION_NEARBY_ENDPOINT and old_sym is not None:
            label_parts.append(f"(nearby {old_sym}->{entry['new_symbol']})")
        elif dec == DECISION_KEPT_PARSEABLE and old_sym is not None:
            label_parts.append(f"(keep {old_sym})")
        elif dec == DECISION_MULTI_ATOM:
            label_parts.append(f"(multi:{len(entry['atoms_inside'])})")
        elif dec == DECISION_NO_ATOM:
            label_parts.append("(no atom)")
        elif dec == DECISION_EMPTY_TEXT:
            label_parts.append("(empty)")
        _put_label(canvas, " ".join(label_parts), (xmin, ymin), color)
    return canvas


__all__ = [
    "apply_substituent_variations", "visualize_substituent_ocr", "extract_text_boxes_and_crops",
    "DECISION_OVERRIDE", "DECISION_KEPT_PARSEABLE", "DECISION_MULTI_ATOM",
    "DECISION_NO_ATOM", "DECISION_EMPTY_TEXT", "DECISION_NEARBY_ENDPOINT",
    "OCR_REPAIR_MODES", "_DECISION_COLOR_BGR", "_SAME_GLYPH_LETTERS",
    "_LATEX_CMD_RE", "_LATEX_SPECIAL_RE", "_SPACES_RE", "_SUPERATOM_ALLOWED_CHARS", "_HYPHEN",
    "_RARE_METALS_CONFUSED_WITH_ORGANIC", "_TRAILING_SYMBOLS", "_BRACKET_GROUP_RE",
    "_BRACKET_GROUP_MISSING_OPEN_RE", "_resolve_common_vs_rare", "_is_meaningful_label",
    "_strip_atom_wrap", "_alnum_upper", "_parse_bracket_group", "_canon_bracket_group",
    "_split_trailing_suffix", "_try_complete_ocr_label", "_clean_ocr_text",
    "_filter_superatom_chars", "_has_bracket_subscript", "_is_bare_bracket", "_maybe_wrap_brackets",
    "_atoms_inside_box", "_expand_box", "_compute_atom_degrees", "_in_same_component",
    "_run_ocr", "_ensure_bgr", "_put_label", "_override_allowed", "_needs_ocr_override",
    "_should_attempt_ocr", "_resolve_ocr_ocsr_conflict", "logger",
]