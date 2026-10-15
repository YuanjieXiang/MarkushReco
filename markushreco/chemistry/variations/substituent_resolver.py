"""取代基识别与 OCSR 冲突仲裁决策、拓扑修补及主流水线。"""

import logging
import re
from typing import Any, Dict, List, Tuple, Optional, Set
import numpy as np

from markushreco.chemistry.serialization.convert2cxsmiles import (
    is_unresolvable_or_rgroup, _is_markush_rgroup_label, _contains_rgroup, auto_fix_brackets,
)
from markushreco.chemistry.variations.substituent_cleaner import (
    _resolve_common_vs_rare, _is_meaningful_label, _try_complete_ocr_label, _clean_ocr_text,
    _filter_superatom_chars, _has_bracket_subscript, _is_bare_bracket, _maybe_wrap_brackets, _SAME_GLYPH_LETTERS,
)
from markushreco.chemistry.variations.substituent_matcher import (
    _atoms_inside_box, _compute_atom_degrees, _in_same_component, _find_endpoint_candidate, _run_ocr,
)

logger = logging.getLogger(__name__)

DECISION_OVERRIDE, DECISION_KEPT_PARSEABLE, DECISION_MULTI_ATOM = "override", "kept_parseable", "multi_atom"
DECISION_NO_ATOM, DECISION_EMPTY_TEXT, DECISION_NEARBY_ENDPOINT = "no_atom", "empty_text", "nearby_endpoint"
_DECISION_COLOR_BGR = {
    DECISION_OVERRIDE: (0, 200, 0), DECISION_KEPT_PARSEABLE: (0, 200, 255), DECISION_MULTI_ATOM: (0, 0, 255),
    DECISION_NO_ATOM: (160, 160, 160), DECISION_EMPTY_TEXT: (128, 0, 128), DECISION_NEARBY_ENDPOINT: (255, 165, 0),
}
OCR_REPAIR_MODES = ("full", "no_override", "competitive", "off")


def _override_allowed(current_symbol: str, resolved_text: str, repair_mode: str) -> bool:
    if repair_mode == "full": return True
    if repair_mode == "competitive":
        completed, _ = _try_complete_ocr_label(resolved_text, current_symbol)
        if completed is not None: return True
    cur = str(current_symbol or "").strip()
    if cur.startswith('[') and cur.endswith(']'): cur = cur[1:-1]
    return cur in ("", "*") or bool(_is_markush_rgroup_label(str(resolved_text or "").strip()))


def _needs_ocr_override(current_symbol: str, ocr_text: str) -> bool:
    if is_unresolvable_or_rgroup(current_symbol): return True
    ocsr_c = str(current_symbol).strip()
    if ocsr_c.startswith('[') and ocsr_c.endswith(']'): ocsr_c = ocsr_c[1:-1]
    ocr_c = str(ocr_text).strip()
    if ocsr_c in ('*', '_AP') or _resolve_common_vs_rare(ocsr_c, ocr_c) is not None: return True
    return bool(re.match(r'^[A-Z][a-z]?\d*$', ocsr_c) and re.match(r'^R\d*$', ocr_c.upper()))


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
    if repair_mode == "competitive":
        completed, reason = _try_complete_ocr_label(ocr_f, ocsr_f)
        if completed is not None: return completed, reason
    ocr_sub, ocsr_sub = _has_bracket_subscript(ocr_f)[0], _has_bracket_subscript(ocsr_f)[0]
    ocr_bare, ocsr_bare = _is_bare_bracket(ocr_f)[0], _is_bare_bracket(ocsr_f)[0]
    if ocr_sub and (ocsr_bare or not ocsr_sub): return ocr_f, "ocr_has_subscript_more_complete"
    if ocsr_sub and (ocr_bare or not ocr_sub): return ocsr_f, "ocsr_has_subscript_more_complete"
    if ocsr_f in ['*', 'R', '_AP']:
        return (ocr_f, "ocsr_star_ocr_is_rgroup") if (_is_markush_rgroup_label(ocr_f) or _contains_rgroup(ocr_f)) else (ocsr_f, "ocsr_star_reject_non_rgroup")
    ocr_v, ocsr_v = _is_meaningful_label(ocr_f), _is_meaningful_label(ocsr_f)
    if ocsr_v and not ocr_v: return ocsr_f, "ocsr_valid_ocr_invalid"
    if ocr_v and not ocsr_v: return ocr_f, "ocr_valid_ocsr_invalid"
    pref = _resolve_common_vs_rare(ocr_f, ocsr_f)
    if pref is not None: return pref, "prefer_common_organic_over_rare_metal"
    ocsr_std, ocr_std = bool(re.match(r'^R\d*$', ocsr_f.upper())), bool(re.match(r'^R\d*$', str(ocr_f).upper()))
    is_r_cand = lambda s: len(s) == 1 or re.match(r'^[A-Z][A-Za-z]?\d*$', s) or _is_markush_rgroup_label(s)
    if ocsr_std and not ocr_std and is_r_cand(ocr_f): return ocsr_f, "ocsr_standard_rgroup_wins"
    if ocr_std and not ocsr_std and is_r_cand(ocsr_f): return ocr_f, "ocr_standard_rgroup_wins"
    if ('(' in ocr_f) != (')' in ocr_f): return ocsr_f, "ocr_mismatched_brackets"
    if ('(' in ocsr_f) != (')' in ocsr_f): return ocr_f, "ocsr_mismatched_brackets"
    if "".join(c for c in ocr_f if c.isalpha()).upper() == "".join(c for c in ocsr_f if c.isalpha()).upper():
        if (ocr_f and ocr_f[-1].isdigit()) and not (ocsr_f and ocsr_f[-1].isdigit()): return ocr_f, "ocr_has_digit_suffix_same_base"
        if (ocsr_f and ocsr_f[-1].isdigit()) and not (ocr_f and ocr_f[-1].isdigit()): return ocsr_f, "ocsr_has_digit_suffix_same_base"
    if ocr_f.upper() == ocsr_f.upper():
        u_ocr, u_ocsr = sum(1 for c in ocr_f if c in _SAME_GLYPH_LETTERS and c.isupper()), sum(1 for c in ocsr_f if c in _SAME_GLYPH_LETTERS and c.isupper())
        if u_ocr != u_ocsr: return (ocr_f, "ocr_more_uppercase_glyph") if u_ocr > u_ocsr else (ocsr_f, "ocsr_more_uppercase_glyph")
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
) -> None:
    curr_sym = atoms[atom_idx].get('atom_symbol', '')
    entry["target_atom"], entry["old_symbol"] = atom_idx, curr_sym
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
    """用 OCR 结果修正 mol_pred 中无法解析或属于 R 基团的 atom_symbol。"""
    if repair_mode not in OCR_REPAIR_MODES: raise ValueError(f"未知 repair_mode: {repair_mode!r}, 可选 {OCR_REPAIR_MODES}")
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

    for bbox, raw_text in raw_ocr_boxes:
        cleaned = _clean_ocr_text(raw_text)
        filtered, text_valid = _filter_superatom_chars(cleaned)
        inside_indices = _atoms_inside_box(atom_pixels, bbox)
        entry = {"bbox": bbox, "raw": raw_text, "cleaned": filtered, "atoms_inside": inside_indices,
                 "decision": None, "target_atom": None, "old_symbol": None, "new_symbol": None}

        if not filtered or not text_valid:
            entry["decision"] = DECISION_EMPTY_TEXT; debug["ocr_boxes"].append(entry); continue

        if len(inside_indices) == 0:
            nearest_idx = _find_endpoint_candidate(bbox, atom_pixels, atoms, atom_degrees, filtered, w, h)
            if nearest_idx is not None:
                is_term_c = (filtered == "*" and atoms[nearest_idx].get('atom_symbol', '').strip('[]').strip() == 'C' and atom_degrees[nearest_idx] == 1)
                _try_override_atom(nearest_idx, filtered, atoms, repair_mode, entry, DECISION_NEARBY_ENDPOINT, debug, is_term_c)
            else: entry["decision"] = DECISION_NO_ATOM
            debug["ocr_boxes"].append(entry); continue

        if len(inside_indices) >= 2:
            merged_idx = _merge_multi_atoms(inside_indices[0], inside_indices[1], atoms, bonds, adj, atom_pixels, w, h, to_delete, entry) if (len(inside_indices) == 2 and repair_mode == "full") else None
            if merged_idx is not None: inside_indices = [merged_idx]
            else:
                entry["decision"] = DECISION_MULTI_ATOM; debug["ocr_boxes"].append(entry); continue

        _try_override_atom(inside_indices[0], filtered, atoms, repair_mode, entry, DECISION_OVERRIDE, debug)
        debug["ocr_boxes"].append(entry)

    _reindex_mol_pred(mol_pred, to_delete, repeat_units, position_variations, debug)
    if debug["replaced_atom_indices"]:
        logger.debug("apply_substituent_variations: %d atom symbol(s) overridden by OCR.", len(debug["replaced_atom_indices"]))
    return (mol_pred, debug) if return_debug else mol_pred
