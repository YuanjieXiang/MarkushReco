"""Substituent Recognition, OCSR Conflict Arbitration, Topological Repair, and Main Pipeline."""

import logging
import re
from typing import Any, Dict, List, Tuple, Optional, Set
import numpy as np

from markushreco.chemistry.substituents.constant import VALENCES
from markushreco.core.constants import (
    SAME_GLYPH_LETTER_SET as _SAME_GLYPH_LETTERS,
    COMMON_ORGANIC_ELEMENTS,
    DEFAULT_VALENCE_LIMITS,
    get_max_heavy_degree,
)
from markushreco.core.constants.abbreviations import (
    is_markush_rgroup_label,
    MARKUSH_VARIABLE_LETTERS,
    MARKUSH_MULTI_CHAR_BASES,
)


def _is_common_atom_valence_compliant(symbol: str, degree: int) -> bool:
    """Validate organic atom valence compliance using chemical constants (VALENCES / DEFAULT_VALENCE_LIMITS).

    For fully valence-compliant organic atoms (ether divalent oxygen, neutral nitrogen, carbon, halogen),
    grant direct exemption protection without entering OCR error correction.
    """
    s = str(symbol or "").strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1]
    if any(c in s for c in "+-123456789*"):
        return False
    if s not in COMMON_ORGANIC_ELEMENTS:
        return False
    if s == "C":
        return 1 <= degree <= DEFAULT_VALENCE_LIMITS.get("C", 4)
    if degree in VALENCES.get(s, []):
        return True
    if s == "N" and degree == get_max_heavy_degree("N"):
        return True
    return False

from markushreco.chemistry.serialization.convert2cxsmiles import (
    is_unresolvable_or_rgroup, _contains_rgroup, auto_fix_brackets,
)
from markushreco.chemistry.variations.substituent_cleaner import (
    _resolve_common_vs_rare, _is_meaningful_label, _try_complete_ocr_label, _clean_ocr_text,
    _filter_superatom_chars, _has_bracket_subscript, _is_bare_bracket, _maybe_wrap_brackets,
)
from markushreco.chemistry.variations.substituent_matcher import (
    _atoms_inside_box, _compute_atom_degrees, _in_same_component, _find_endpoint_candidate, _run_ocr,
)

logger = logging.getLogger(__name__)

_RE_SINGLE_OR_NUM_ATOM = re.compile(r'^[A-Z][a-z]?\d*$')
_RE_ELEMENT_LIKE_LABEL = re.compile(r'^[A-Z][A-Za-z]?\d*$')

DECISION_OVERRIDE, DECISION_KEPT_PARSEABLE, DECISION_MULTI_ATOM = "override", "kept_parseable", "multi_atom"
DECISION_NO_ATOM, DECISION_EMPTY_TEXT, DECISION_NEARBY_ENDPOINT = "no_atom", "empty_text", "nearby_endpoint"
_DECISION_COLOR_BGR = {
    DECISION_OVERRIDE: (0, 200, 0), DECISION_KEPT_PARSEABLE: (0, 200, 255), DECISION_MULTI_ATOM: (0, 0, 255),
    DECISION_NO_ATOM: (160, 160, 160), DECISION_EMPTY_TEXT: (128, 0, 128), DECISION_NEARBY_ENDPOINT: (255, 165, 0),
}
OCR_REPAIR_MODES = ("full", "no_override", "competitive", "off")


def _extract_rgroup_parts(symbol: str) -> Optional[Tuple[str, str]]:
    """Dissect Markush variable prefix and suffix (e.g. X9 -> ('X', '9'), Ar1 -> ('Ar', '1'))."""
    s = str(symbol or "").strip().strip("[]").replace("'", "").replace("*", "")
    if not is_markush_rgroup_label(s):
        return None
    for multi in sorted(MARKUSH_MULTI_CHAR_BASES, key=len, reverse=True):
        if s.startswith(multi):
            return multi, s[len(multi):]
    if s and s[0].upper() in MARKUSH_VARIABLE_LETTERS:
        return s[0].upper(), s[1:]
    return None


def _override_allowed(current_symbol: str, resolved_text: str, repair_mode: str) -> bool:
    if repair_mode == "full": return True
    if repair_mode == "competitive":
        completed, _ = _try_complete_ocr_label(resolved_text, current_symbol)
        if completed is not None: return True
    cur = str(current_symbol or "").strip()
    if cur.startswith('[') and cur.endswith(']'): cur = cur[1:-1]
    return cur in ("", "*") or bool(is_markush_rgroup_label(str(resolved_text or "").strip()))


def _needs_ocr_override(current_symbol: str, ocr_text: str) -> bool:
    if is_unresolvable_or_rgroup(current_symbol): return True
    ocsr_c = str(current_symbol).strip()
    if ocsr_c.startswith('[') and ocsr_c.endswith(']'): ocsr_c = ocsr_c[1:-1]
    ocr_c = str(ocr_text).strip()
    if ocsr_c in ('*', '_AP') or _resolve_common_vs_rare(ocsr_c, ocr_c) is not None: return True
    return bool(_RE_SINGLE_OR_NUM_ATOM.match(ocsr_c) and is_markush_rgroup_label(ocr_c))


def _should_attempt_ocr(current_symbol: str, ocr_text: str, repair_mode: str) -> bool:
    if _needs_ocr_override(current_symbol, ocr_text): return True
    if repair_mode == "competitive":
        completed, _ = _try_complete_ocr_label(ocr_text, current_symbol)
        return completed is not None
    return False


def _resolve_ocr_ocsr_conflict(ocr_text, ocsr_symbol, repair_mode: str = "full") -> Tuple[str, str]:
    ocr_f = auto_fix_brackets(str(ocr_text).strip()) if ocr_text else ""
    ocsr_c = str(ocsr_symbol).strip()
    if ocsr_c.startswith('[') and ocsr_c.endswith(']'): ocsr_c = ocsr_c[1:-1]
    ocsr_f = auto_fix_brackets(ocsr_c)
    if not ocr_f: return ocsr_f, "ocr_empty"
    if not ocsr_f: return ocr_f, "ocsr_empty"
    if ocr_f == ocsr_f: return ocr_f, "identical"

    # 1. Competitive structural extension (e.g., (CH2)n completing CH2)
    if repair_mode == "competitive":
        completed, reason = _try_complete_ocr_label(ocr_f, ocsr_f)
        if completed is not None: return completed, reason

    # 2. Bracket subscript completeness check (richer subscripts prioritized)
    ocr_sub, ocsr_sub = _has_bracket_subscript(ocr_f)[0], _has_bracket_subscript(ocsr_f)[0]
    ocr_bare, ocsr_bare = _is_bare_bracket(ocr_f)[0], _is_bare_bracket(ocsr_f)[0]
    if ocr_sub and (ocsr_bare or not ocsr_sub): return ocr_f, "ocr_has_subscript_more_complete"
    if ocsr_sub and (ocr_bare or not ocr_sub): return ocsr_f, "ocsr_has_subscript_more_complete"

    # 3. Generic attachment (* / _AP) matched with concrete group
    if ocsr_f in ['*', 'R', '_AP']:
        if ocsr_f == '*' and str(ocr_f).strip().upper() in ('X', '×'):
            return ocsr_f, "ocsr_star_reject_x_confusion"
        return (ocr_f, "ocsr_star_ocr_is_rgroup") if (is_markush_rgroup_label(ocr_f) or _contains_rgroup(ocr_f)) else (ocsr_f, "ocsr_star_reject_non_rgroup")

    # 4. Valid chemical label verification
    ocr_v, ocsr_v = _is_meaningful_label(ocr_f), _is_meaningful_label(ocsr_f)
    if ocsr_v and not ocr_v: return ocsr_f, "ocsr_valid_ocr_invalid"
    if ocr_v and not ocsr_v: return ocr_f, "ocr_valid_ocsr_invalid"

    # 5. Common organic vs rare metal conflict arbitration
    pref = _resolve_common_vs_rare(ocr_f, ocsr_f)
    if pref is not None: return pref, "prefer_common_organic_over_rare_metal"

    # 6. Superset precedence rule: strict superset with longer length is prioritized
    if ocsr_f != ocr_f:
        if ocsr_f in ocr_f and len(ocr_f) > len(ocsr_f) and _is_meaningful_label(ocr_f):
            return ocr_f, "ocr_superset_wins"
        if ocr_f in ocsr_f and len(ocsr_f) > len(ocr_f) and _is_meaningful_label(ocsr_f):
            return ocsr_f, "ocsr_superset_wins"

    # 7. Markush group peer arbitration (digits rank higher than lowercase, longer over shorter)
    ocsr_parts = _extract_rgroup_parts(ocsr_f)
    ocr_parts = _extract_rgroup_parts(ocr_f)
    if ocsr_parts and ocr_parts:
        ocsr_base, ocsr_suf = ocsr_parts
        ocr_base, ocr_suf = ocr_parts
        if ocsr_base.upper() == ocr_base.upper():
            ocsr_has_num = bool(ocsr_suf and ocsr_suf[0].isdigit())
            ocr_has_num = bool(ocr_suf and ocr_suf[0].isdigit())
            ocsr_has_alpha = bool(ocsr_suf and ocsr_suf[0].islower())
            ocr_has_alpha = bool(ocr_suf and ocr_suf[0].islower())

            # Rule 1: Digits rank higher than lowercase letters
            if ocsr_has_num and ocr_has_alpha:
                return ocsr_f, "ocsr_digit_over_ocr_lowercase"
            if ocr_has_num and ocsr_has_alpha:
                return ocr_f, "ocr_digit_over_ocsr_lowercase"

            # Rule 2: Among peers, longer length ranks higher
            if len(ocsr_f) > len(ocr_f):
                return ocsr_f, "ocsr_longer_rgroup"
            if len(ocr_f) > len(ocsr_f):
                return ocr_f, "ocr_longer_rgroup"

            # Rule 3: Identical base with numeric suffix (e.g. R4 vs R6) -> retain native OCSR
            if ocsr_suf.isdigit() and ocr_suf.isdigit() and len(ocsr_f) == len(ocr_f):
                return ocsr_f, "ocsr_same_tier_pure_digits"

    # 8. Canonical Markush variable vs non-Markush text
    ocsr_is_r = is_markush_rgroup_label(ocsr_f)
    ocr_is_r = is_markush_rgroup_label(ocr_f)
    if ocsr_is_r and not ocr_is_r and _is_meaningful_label(ocr_f):
        return ocsr_f, "ocsr_standard_rgroup_wins"
    if ocr_is_r and not ocsr_is_r and _is_meaningful_label(ocsr_f):
        return ocr_f, "ocr_standard_rgroup_wins"

    # 9. Unmatched bracket filter
    if ('(' in ocr_f) != (')' in ocr_f): return ocsr_f, "ocr_mismatched_brackets"
    if ('(' in ocsr_f) != (')' in ocsr_f): return ocr_f, "ocsr_mismatched_brackets"

    # 10. Same letter base with different suffix
    if "".join(c for c in ocr_f if c.isalpha()).upper() == "".join(c for c in ocsr_f if c.isalpha()).upper():
        if (ocr_f and ocr_f[-1].isdigit()) and not (ocsr_f and ocsr_f[-1].isdigit()): return ocr_f, "ocr_has_digit_suffix_same_base"
        if (ocsr_f and ocsr_f[-1].isdigit()) and not (ocr_f and ocr_f[-1].isdigit()): return ocsr_f, "ocsr_has_digit_suffix_same_base"

    # 11. Casing and typographic disambiguation
    if ocr_f.upper() == ocsr_f.upper():
        u_ocr, u_ocsr = sum(1 for c in ocr_f if c in _SAME_GLYPH_LETTERS and c.isupper()), sum(1 for c in ocsr_f if c in _SAME_GLYPH_LETTERS and c.isupper())
        if u_ocr != u_ocsr: return (ocr_f, "ocr_more_uppercase_glyph") if u_ocr > u_ocsr else (ocsr_f, "ocsr_more_uppercase_glyph")

    # 12. Fallback rule: OCR fallback for out-of-vocabulary character correction (e.g. R3a -> R3u)
    return ocr_f, "default_ocr"


def _merge_multi_atoms(
    idx0: int, idx1: int, atoms: List[Dict[str, Any]], bonds: List[Dict[str, Any]],
    adj: Dict[int, List[int]], atom_pixels: List[Tuple[float, float]],
    w: int, h: int, to_delete: Set[int], entry: Dict[str, Any],
) -> Optional[int]:
    s0, s1 = str(atoms[idx0].get('atom_symbol', '')).strip('[]').strip(), str(atoms[idx1].get('atom_symbol', '')).strip('[]').strip()
    l0, l1 = len(s0), len(s1)
    if not ((l0 > 3 and l1 == 1) or (l1 > 3 and l0 == 1) or l1 == l0 > 3) or _in_same_component(adj, idx0, idx1):
        return None
    long_i, short_i = (idx0, idx1) if l0 > l1 else (idx1, idx0)
    nx, ny = (float(atoms[long_i].get('x', 0)) + float(atoms[short_i].get('x', 0))) / 2.0, (float(atoms[long_i].get('y', 0)) + float(atoms[short_i].get('y', 0))) / 2.0
    atoms[long_i]['x'], atoms[long_i]['y'], atom_pixels[long_i], atom_pixels[short_i] = nx, ny, (nx * w, ny * h), (-1000.0, -1000.0)
    for b in bonds:
        if b.get('endpoint_atoms') is not None:
            ep = [long_i if int(x) == short_i else int(x) for x in b['endpoint_atoms']]
            b['endpoint_atoms'] = tuple(ep)
        else:
            if int(b.get('source', -1)) == short_i: b['source'] = long_i
            if int(b.get('target', -1)) == short_i: b['target'] = long_i
    to_delete.add(short_i)
    atoms[short_i]['x'], atoms[short_i]['y'], atoms[short_i]['atom_symbol'] = -1000.0, -1000.0, ""
    if short_i in adj:
        for nbr in adj[short_i]:
            if nbr != long_i:
                adj[long_i].append(nbr)
                if short_i in adj[nbr]: adj[nbr].remove(short_i)
                adj[nbr].append(long_i)
        adj[short_i] = []
    entry["merged"] = True
    return long_i


def _reindex_mol_pred(
    mol_pred: Dict[str, Any], to_delete: Set[int],
    repeat_units: Optional[List[Dict[str, Any]]],
    position_variations: Optional[List[Dict[str, Any]]], debug: Dict[str, Any],
) -> None:
    if not to_delete: return
    idx_map, new_atoms, new_idx = {}, [], 0
    for i, a in enumerate(mol_pred.get('atoms', [])):
        if i in to_delete: idx_map[i] = -1
        else: new_atoms.append(a); idx_map[i] = new_idx; new_idx += 1
    mol_pred['atoms'] = new_atoms

    bond_idx_map, new_bonds = {}, []
    for old_b_idx, b in enumerate(mol_pred.get('bonds', [])):
        ep = b.get('endpoint_atoms')
        u, v = (int(ep[0]), int(ep[1])) if ep is not None else (int(b.get('source')), int(b.get('target')))
        if idx_map.get(u, -1) == -1 or idx_map.get(v, -1) == -1:
            bond_idx_map[old_b_idx] = -1; continue
        if ep is not None: b['endpoint_atoms'] = [idx_map[u], idx_map[v]]
        else: b['source'], b['target'] = idx_map[u], idx_map[v]
        bond_idx_map[old_b_idx] = len(new_bonds); new_bonds.append(b)
    mol_pred['bonds'] = new_bonds

    for ru in (repeat_units or []):
        if 'inside_atoms' in ru: ru['inside_atoms'] = [idx_map[i] for i in ru['inside_atoms'] if idx_map.get(i, -1) != -1]
        if 'crossing_bonds' in ru:
            ru['crossing_bonds'] = [{**cb, 'inside_atom': idx_map[cb['inside_atom']],
                                     'outside_atom': idx_map.get(cb['outside_atom'], idx_map[cb['inside_atom']]),
                                     'bond_idx': bond_idx_map[cb['bond_idx']]}
                                    for cb in ru['crossing_bonds']
                                    if idx_map.get(cb['inside_atom'], -1) != -1 and bond_idx_map.get(cb['bond_idx'], -1) != -1]
        if 'internal_bonds' in ru: ru['internal_bonds'] = [bond_idx_map[bi] for bi in ru['internal_bonds'] if bond_idx_map.get(bi, -1) != -1]

    for pv in (position_variations or []):
        if 'anchor_idx' in pv: pv['anchor_idx'] = idx_map.get(pv['anchor_idx'], -1)
        for k in ('branch_nodes', 'ring_atoms'):
            if k in pv: pv[k] = [idx_map[i] for i in pv[k] if idx_map.get(i, -1) != -1]

    debug["replaced_atom_indices"] = [idx_map[i] for i in debug.get("replaced_atom_indices", []) if idx_map.get(i, -1) != -1]
    for e in debug.get("ocr_boxes", []):
        if e.get("target_atom") is not None: e["target_atom"] = idx_map.get(e["target_atom"], -1) if idx_map.get(e["target_atom"], -1) != -1 else None
        if e.get("atoms_inside"): e["atoms_inside"] = [idx_map[i] for i in e["atoms_inside"] if idx_map.get(i, -1) != -1]


def _try_override_atom(
    atom_idx: int, filtered: str, atoms: List[Dict[str, Any]], repair_mode: str,
    entry: Dict[str, Any], dec_type: str, debug: Dict[str, Any], is_term_c_star: bool = False,
    atom_degrees: Optional[List[int]] = None,
) -> None:
    curr_sym = atoms[atom_idx].get('atom_symbol', '')
    entry["target_atom"], entry["old_symbol"] = atom_idx, curr_sym
    # Exempt valence-compliant common organic atoms from OCR correction
    deg = atom_degrees[atom_idx] if atom_degrees and atom_idx < len(atom_degrees) else 0
    if not is_term_c_star and _is_common_atom_valence_compliant(curr_sym, deg):
        entry["decision"] = DECISION_KEPT_PARSEABLE
        return
    if not (is_term_c_star or _should_attempt_ocr(curr_sym, filtered, repair_mode)):
        entry["decision"] = DECISION_KEPT_PARSEABLE; return
    res_text = "*" if is_term_c_star else _resolve_ocr_ocsr_conflict(filtered, curr_sym, repair_mode)[0]
    ocsr_c = curr_sym.strip()[1:-1] if curr_sym.strip().startswith('[') and curr_sym.strip().endswith(']') else curr_sym.strip()
    if res_text != ocsr_c and _override_allowed(curr_sym, res_text, repair_mode):
        new_sym = _maybe_wrap_brackets(res_text, curr_sym)
        atoms[atom_idx]['atom_symbol'], atoms[atom_idx]['ocr_overridden'] = new_sym, True
        entry["decision"], entry["new_symbol"] = dec_type, new_sym
        debug["replaced_atom_indices"].append(atom_idx)
    else: entry["decision"] = DECISION_KEPT_PARSEABLE


def apply_substituent_variations(
    image: np.ndarray, mol_pred: Dict[str, Any], text_detector=None, text_recognizer=None,
    return_debug: bool = False, repeat_units: List[Dict[str, Any]] = None,
    position_variations: List[Dict[str, Any]] = None, repair_mode: str = "full",
    raw_ocr_boxes: Optional[List[Tuple[Tuple[float, float, float, float], str]]] = None,
    text_det_result: Any = None,
):
    """Refine unparsed or R-group atom_symbol entries in mol_pred using OCR results."""
    if repair_mode not in OCR_REPAIR_MODES: raise ValueError(f"Unknown repair_mode: {repair_mode!r}, options are {OCR_REPAIR_MODES}")
    debug: Dict[str, Any] = {"text_only_image": image, "ocr_boxes": [], "replaced_atom_indices": [], "repair_mode": repair_mode}
    if mol_pred is None or not isinstance(mol_pred, dict) or not mol_pred.get('atoms'): return (mol_pred, debug) if return_debug else mol_pred

    atoms, bonds = mol_pred.get('atoms') or [], mol_pred.get('bonds') or []
    atom_degrees = _compute_atom_degrees(atoms, bonds)

    if raw_ocr_boxes is None:
        raw_ocr_boxes = _run_ocr(image, text_detector, text_recognizer, return_det=return_debug)
        if return_debug: raw_ocr_boxes, debug["text_det_result"] = raw_ocr_boxes
    elif return_debug: debug["text_det_result"] = text_det_result

    if not raw_ocr_boxes and not return_debug: return mol_pred

    h, w = image.shape[:2]
    atom_pixels = [(float(a.get('x', 0.0)) * w, float(a.get('y', 0.0)) * h) for a in atoms]
    n_atoms, to_delete = len(atoms), set()
    adj: Dict[int, List[int]] = {i: [] for i in range(n_atoms)}
    for b in bonds:
        ep = b.get('endpoint_atoms')
        u, v = (int(ep[0]), int(ep[1])) if ep is not None else (int(b.get('source', -1)), int(b.get('target', -1)))
        if 0 <= u < n_atoms and 0 <= v < n_atoms: adj[u].append(v); adj[v].append(u)

    claimed_atoms: Set[int] = set()

    for bbox, raw_text in raw_ocr_boxes:
        cleaned = _clean_ocr_text(raw_text)
        filtered, text_valid = _filter_superatom_chars(cleaned)
        inside_indices = _atoms_inside_box(atom_pixels, bbox, margin_px=3.0)
        entry = {"bbox": bbox, "raw": raw_text, "cleaned": filtered, "atoms_inside": inside_indices,
                 "decision": None, "target_atom": None, "old_symbol": None, "new_symbol": None}

        if not filtered or not text_valid:
            entry["decision"] = DECISION_EMPTY_TEXT; debug["ocr_boxes"].append(entry); continue

        if len(inside_indices) == 0:
            nearest_idx = _find_endpoint_candidate(bbox, atom_pixels, atoms, atom_degrees, filtered, w, h)
            if nearest_idx is not None and nearest_idx not in claimed_atoms:
                is_term_c = (filtered == "*" and atoms[nearest_idx].get('atom_symbol', '').strip('[]').strip() == 'C' and atom_degrees[nearest_idx] == 1)
                _try_override_atom(nearest_idx, filtered, atoms, repair_mode, entry, DECISION_NEARBY_ENDPOINT, debug, is_term_c, atom_degrees=atom_degrees)
                if entry["decision"] in (DECISION_OVERRIDE, DECISION_NEARBY_ENDPOINT):
                    claimed_atoms.add(nearest_idx)
            else: entry["decision"] = DECISION_NO_ATOM
            debug["ocr_boxes"].append(entry); continue

        # Exclusivity Rule 1: If box contains multiple OCSR atoms, reject box as reference
        if len(inside_indices) >= 2:
            merged_idx = _merge_multi_atoms(inside_indices[0], inside_indices[1], atoms, bonds, adj, atom_pixels, w, h, to_delete, entry) if (len(inside_indices) == 2 and repair_mode == "full") else None
            if merged_idx is not None: inside_indices = [merged_idx]
            else:
                entry["decision"] = DECISION_MULTI_ATOM; debug["ocr_boxes"].append(entry); continue

        target_idx = inside_indices[0]
        # Exclusivity Rule 2: An atom can only be consumed by at most one box
        if target_idx in claimed_atoms:
            entry["decision"] = DECISION_KEPT_PARSEABLE
            entry["target_atom"] = target_idx
            entry["old_symbol"] = atoms[target_idx].get('atom_symbol', '')
            debug["ocr_boxes"].append(entry)
            continue

        _try_override_atom(target_idx, filtered, atoms, repair_mode, entry, DECISION_OVERRIDE, debug, atom_degrees=atom_degrees)
        if entry["decision"] in (DECISION_OVERRIDE, DECISION_NEARBY_ENDPOINT):
            claimed_atoms.add(target_idx)
        debug["ocr_boxes"].append(entry)

    _reindex_mol_pred(mol_pred, to_delete, repeat_units, position_variations, debug)
    if debug["replaced_atom_indices"]:
        logger.debug("apply_substituent_variations: %d atom symbol(s) overridden by OCR.", len(debug["replaced_atom_indices"]))
    return (mol_pred, debug) if return_debug else mol_pred
