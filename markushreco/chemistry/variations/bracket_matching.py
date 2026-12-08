"""
Markush Bracket Geometric Pairing and Subscript Association (Bracket Matching)
===================================================
Lightweight geometric pairing algorithm designed for the V3 architecture.
Topologically pairs opening brackets, closing brackets, and subscripts from YOLO-OBB v2 detections,
without relying on molecular bond masks or performing destructive pixel erasing.
"""

from typing import Dict, Any, Tuple, List, Optional
import numpy as np

try:
    from ultralytics.engine.results import Results
except ImportError:
    Results = Any  # type: ignore

LEFT_BRACKET = 0
RIGHT_BRACKET = 1
BRACKET_SUBSCRIPT = 2


def _filter_detections(result: Any, conf_threshold: float = 0.25) -> Any:
    """Filter detection results below confidence threshold; supports Ultralytics Results, dicts, or lists."""
    if result is None:
        return None

    if isinstance(result, list):
        return [
            item for item in result
            if float(item.get("confidence", item.get("conf", item.get("score", 1.0)))) >= conf_threshold
        ]

    if isinstance(result, dict) and "detections" in result:
        res = dict(result)
        res["detections"] = [
            item for item in result["detections"]
            if float(item.get("confidence", item.get("conf", item.get("score", 1.0)))) >= conf_threshold
        ]
        return res

    obb = getattr(result, "obb", None)
    if obb is None or len(obb) == 0:
        return result

    conf = obb.conf.cpu().numpy()
    keep_indices = [i for i, c in enumerate(conf) if c >= conf_threshold]

    if not keep_indices:
        try:
            return result[[]]
        except Exception:
            try:
                from ultralytics.engine.results import Results as _Results
                return _Results(orig_img=getattr(result, 'orig_img', None), path=getattr(result, 'path', None), names=getattr(result, 'names', {}))
            except (ImportError, Exception):
                return None

    return result[keep_indices]


def _separate_by_class(result: Any) -> Tuple[List[Dict], List[Dict], List[Dict]]:
    """Partition OBB detection results into left brackets, right brackets, and subscripts.

    Supports Ultralytics Results, SimpleResults, or generic dict/list input structures.
    """
    if result is None:
        return [], [], []

    left_items, right_items, subscript_items = [], [], []

    # 1. Deep learning framework Results / SimpleResults (containing .obb attribute)
    obb = getattr(result, "obb", None)
    if obb is not None and len(obb) > 0:
        cls_arr = obb.cls.cpu().numpy().astype(int) - 1
        conf_arr = obb.conf.cpu().numpy()
        corners_arr = obb.xyxyxyxy.cpu().numpy()  # (N, 4, 2)

        for i in range(len(cls_arr)):
            c = corners_arr[i]
            center = c.mean(axis=0)
            item = {
                "index": i,
                "center": center,
                "corners": c,
                "confidence": float(conf_arr[i]),
            }
            if cls_arr[i] == LEFT_BRACKET:
                left_items.append(item)
            elif cls_arr[i] == RIGHT_BRACKET:
                right_items.append(item)
            elif cls_arr[i] == BRACKET_SUBSCRIPT:
                subscript_items.append(item)

        return left_items, right_items, subscript_items

    # 2. Decoupled generic list/dict inputs
    raw_items = []
    if isinstance(result, list):
        raw_items = result
    elif isinstance(result, dict):
        raw_items = result.get("detections") or result.get("items") or result.get("brackets") or []

    for i, it in enumerate(raw_items):
        if not isinstance(it, dict):
            continue
        c = it.get("corners", it.get("polygon"))
        if c is not None:
            c = np.asarray(c, dtype=float)
            center = it.get("center", c.mean(axis=0) if len(c) > 0 else np.zeros(2))
        else:
            center = np.asarray(it.get("center", [0.0, 0.0]), dtype=float)
            c = np.zeros((4, 2), dtype=float)

        item = {
            "index": it.get("index", i),
            "center": center,
            "corners": c,
            "confidence": float(it.get("confidence", it.get("conf", it.get("score", 1.0)))),
        }

        cls_val = it.get("class", it.get("cls", it.get("category_id", it.get("type"))))
        if cls_val in (LEFT_BRACKET, "left", "left_bracket", 0):
            left_items.append(item)
        elif cls_val in (RIGHT_BRACKET, "right", "right_bracket", 1):
            right_items.append(item)
        elif cls_val in (BRACKET_SUBSCRIPT, "subscript", "sub", 2):
            subscript_items.append(item)

    return left_items, right_items, subscript_items


def _pair_brackets_and_subscripts(
    left_items: List[Dict],
    right_items: List[Dict],
    subscript_items: List[Dict],
) -> Dict[str, Any]:
    """Greedy distance pairing: match each left bracket with nearest unpaired right bracket, then associate adjacent subscripts."""
    pairs_dict: Dict[str, Any] = {}

    if not left_items or not right_items:
        return pairs_dict

    # --- Bracket Pairing ---
    used_rights: set = set()
    pair_list: List[Tuple[Dict, Dict]] = []

    for l_item in left_items:
        best_r: Optional[Dict] = None
        min_dist = float("inf")

        for r_item in right_items:
            if r_item["index"] in used_rights:
                continue
            # Left bracket must be strictly to the left of right bracket (x-coordinate constraint)
            if r_item["center"][0] <= l_item["center"][0]:
                continue
            dist = float(np.linalg.norm(l_item["center"] - r_item["center"]))
            if dist < min_dist:
                min_dist = dist
                best_r = r_item

        if best_r is not None:
            pair_list.append((l_item, best_r))
            used_rights.add(best_r["index"])

    # --- Subscript Association: assign each subscript to nearest bracket pair ---
    pair_meta = []
    for l_item, r_item in pair_list:
        r_corners = r_item["corners"]
        r_w = float(np.linalg.norm(r_corners[0] - r_corners[1]))
        r_h = float(np.linalg.norm(r_corners[1] - r_corners[2]))
        short_side = min(r_w, r_h)
        max_dist = short_side * 3.5
        all_corners = np.vstack([l_item["corners"], r_item["corners"]])
        pair_meta.append({
            "max_dist": max_dist,
            "all_corners": all_corners,
            "l_cx": float(l_item["center"][0]),
            "r_cx": float(r_item["center"][0]),
        })

    pair_subs: Dict[int, List[Dict]] = {i: [] for i in range(len(pair_list))}

    for s_item in subscript_items:
        s_center = s_item["center"]
        best_pair = -1
        best_dist = float("inf")

        for p_idx, pm in enumerate(pair_meta):
            if pm["l_cx"] < s_center[0] < pm["r_cx"]:
                continue

            dist = float(np.min(np.linalg.norm(pm["all_corners"] - s_center, axis=1)))
            if dist < pm["max_dist"] and dist < best_dist:
                best_dist = dist
                best_pair = p_idx

        if best_pair >= 0:
            pair_subs[best_pair].append(s_item)

    # --- Construct Output Structures ---
    for i, (l_item, r_item) in enumerate(pair_list):
        associated = pair_subs[i]
        subscript_box = None
        if associated:
            sub_corners_list = [s["corners"] for s in associated]
            all_sub = np.vstack(sub_corners_list)
            subscript_box = {
                "x_min": float(all_sub[:, 0].min()),
                "y_min": float(all_sub[:, 1].min()),
                "x_max": float(all_sub[:, 0].max()),
                "y_max": float(all_sub[:, 1].max()),
            }

        pair_name = f"pair_{i}"
        pairs_dict[pair_name] = {
            "name": pair_name,
            "left": l_item,
            "right": r_item,
            "subscripts": associated,
            "subscript_box": subscript_box,
        }

    return pairs_dict


def pair_brackets(
    detection_result: Any,
    conf_threshold: float = 0.25,
    **kwargs
) -> Tuple[Dict[str, Any], Any]:
    """Execute bracket and subscript filtering and pairing; returns (pairs_dict, filtered_result)."""
    filtered_result = _filter_detections(detection_result, conf_threshold)
    left_items, right_items, subscript_items = _separate_by_class(filtered_result)
    pairs_dict = _pair_brackets_and_subscripts(left_items, right_items, subscript_items)
    return pairs_dict, filtered_result


def resolve_brackets_to_repeat_units(
    atoms: List[Any],
    brackets: List[Any],
    image_shape: Optional[Tuple[int, int]] = None,
    bonds: Optional[List[Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Infer atoms enclosed within bracket boundaries (inside_atoms) from detected bracket pairs,
    constructing a list of ChemAxon-compliant repeat_units dictionaries.

    Each left/right pair is paired geometrically inside its group, and the enclosed atoms are
    obtained by cutting the molecular graph at both bracket planes (see
    :mod:`markushreco.chemistry.variations.bracket_region`). Without ``bonds`` the legacy
    bounding-box rule is used, so the function stays usable for coordinates-only callers.

    :param atoms: List of atoms (dicts or AtomNodes)
    :param brackets: List of bracket components (left, right, subscript)
    :param image_shape: Optional image dimensions (height, width)
    :param bonds: Optional bond list (index pairs or dicts) enabling the graph-cut region
    :return: List of repeat_units dictionaries
    """
    if not brackets or not atoms:
        return []

    groups: Dict[int, List[Dict[str, Any]]] = {}
    for b in brackets:
        if isinstance(b, dict):
            gid = int(b.get("group_id", 1))
            b_type = str(b.get("type", "left")).lower()
            poly = b.get("polygon", b.get("corners", []))
            text = b.get("text")
        else:
            gid = int(getattr(b, "group_id", 1))
            b_type = str(getattr(b, "type", "left")).lower()
            poly = getattr(b, "polygon", getattr(b, "corners", []))
            text = getattr(b, "text", None)
        groups.setdefault(gid, []).append({"type": b_type, "polygon": poly, "text": text})

    def _extract_pts(poly: Any) -> List[Tuple[float, float]]:
        pts: List[Tuple[float, float]] = []
        if isinstance(poly, np.ndarray):
            poly = poly.tolist()
        if isinstance(poly, (list, tuple)):
            for p in poly:
                if isinstance(p, (list, tuple)) and len(p) >= 2:
                    pts.append((float(p[0]), float(p[1])))
                elif isinstance(p, dict):
                    pts.append((float(p.get("x", 0)), float(p.get("y", 0))))
        return pts

    atom_coords: List[Tuple[float, float]] = []
    for a in atoms:
        if isinstance(a, dict):
            ax = float(a.get("x", 0.0))
            ay = float(a.get("y", 0.0))
        else:
            ax = float(getattr(a, "x", 0.0))
            ay = float(getattr(a, "y", 0.0))
        atom_coords.append((ax, ay))

    max_atom_x = max([c[0] for c in atom_coords], default=0.0)
    max_atom_y = max([c[1] for c in atom_coords], default=0.0)

    all_bracket_pts: List[Tuple[float, float]] = []
    for g_items in groups.values():
        for item in g_items:
            all_bracket_pts.extend(_extract_pts(item["polygon"]))
    max_bracket_x = max([p[0] for p in all_bracket_pts], default=0.0)
    max_bracket_y = max([p[1] for p in all_bracket_pts], default=0.0)

    scale_x, scale_y = 1.0, 1.0
    if max_atom_x <= 1.0 and max_bracket_x > 1.0:
        scale_x = max_bracket_x * 1.1 if not image_shape else float(image_shape[1])
        scale_y = max_bracket_y * 1.1 if not image_shape else float(image_shape[0])
    elif max_atom_x > 1.0 and max_bracket_x <= 1.0:
        ref_w = max_atom_x * 1.1 if not image_shape else float(image_shape[1])
        ref_h = max_atom_y * 1.1 if not image_shape else float(image_shape[0])
        for g_items in groups.values():
            for item in g_items:
                item["polygon"] = [[p[0] * ref_w, p[1] * ref_h] for p in _extract_pts(item["polygon"])]

    scaled_atom_coords = [(c[0] * scale_x, c[1] * scale_y) for c in atom_coords]

    from .bracket_region import band_inside_atoms, inside_atoms_for_pair, pair_group_brackets

    repeat_units: List[Dict[str, Any]] = []
    for gid, items in groups.items():
        left_items = [it for it in items if "left" in it["type"] or it["type"] == "0"]
        right_items = [it for it in items if "right" in it["type"] or it["type"] == "1"]
        sub_items = [it for it in items if "sub" in it["type"] or it["type"] == "2"]

        pairs = pair_group_brackets(left_items, right_items, _extract_pts)
        for pair in pairs:
            inside = inside_atoms_for_pair(
                scaled_atom_coords, bonds, pair["left_pts"], pair["right_pts"]
            )
            if not inside:
                inside = band_inside_atoms(scaled_atom_coords, pair["left_pts"], pair["right_pts"])
            if not inside:
                continue
            repeat_units.append({
                "group_id": gid,
                "subscript_label": _nearest_subscript_label(sub_items, pair["right_pts"], _extract_pts),
                "inside_atoms": sorted(inside),
            })

    return repeat_units


def _nearest_subscript_label(
    sub_items: List[Dict[str, Any]],
    anchor_pts: List[Tuple[float, float]],
    extract_pts,
) -> str:
    """Label of the subscript bracket closest to the pair (each pair keeps its own label)."""
    if not sub_items or not anchor_pts:
        return ""
    anchor_x = float(np.mean([p[0] for p in anchor_pts]))
    anchor_y = float(np.mean([p[1] for p in anchor_pts]))
    best_label = ""
    best_dist = float("inf")
    for item in sub_items:
        pts = extract_pts(item.get("polygon"))
        if not pts:
            continue
        dx = float(np.mean([p[0] for p in pts])) - anchor_x
        dy = float(np.mean([p[1] for p in pts])) - anchor_y
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < best_dist:
            best_dist = dist
            best_label = str(item.get("text") or "").strip()
    return best_label
