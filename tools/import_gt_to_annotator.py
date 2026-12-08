# -*- coding: utf-8 -*-
"""Import Ground Truth (GT) annotations into MarkushReco Pipeline Annotator.

Loads benchmark annotations (e.g., molrecbench_markush mol_structures.json)
along with image dimensions, transforms normalized coordinates into absolute
pixel space, and creates a ready-to-review 'mol_only' session in the annotator.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.storage import StorageManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ImportGTToAnnotator")

BOND_TYPE_MAP: Dict[str, int] = {
    "single": 1,
    "double": 2,
    "triple": 3,
    "aromatic": 4,
    "wedge": 5,
    "dash": 6,
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
}


def extract_or_synthesize_brackets(
    entry: Dict[str, Any],
    detected_boxes: Optional[List[Dict[str, Any]]],
    width: int,
    height: int,
    scaled_atoms: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pair real image physical OBB detections to repeat units or synthesize bounding boxes."""
    repeat_units = entry.get("repeat_units", [])
    norm_repeat_units: List[Dict[str, Any]] = []
    for g_idx, ru in enumerate(repeat_units, 1):
        norm_repeat_units.append({
            "group_id": g_idx,
            "inside_atoms": list(ru.get("inside_atoms", [])),
            "subscript_label": str(ru.get("subscript_label", "n") or "n"),
        })

    # Case 1: Pre-existing brackets in entry
    if entry.get("brackets"):
        scaled_brackets = []
        for br in entry["brackets"]:
            poly = br.get("polygon", [])
            scaled_poly = []
            for pt in poly:
                scaled_poly.append([round(float(pt[0]) * width, 1), round(float(pt[1]) * height, 1)])
            scaled_brackets.append({
                "id": br.get("id", len(scaled_brackets)),
                "group_id": int(br.get("group_id", 1)),
                "type": br.get("type", "left"),
                "polygon": scaled_poly,
                "text": str(br.get("text", "") or ""),
            })
        if scaled_brackets:
            return scaled_brackets, norm_repeat_units

    # Case 2: Pair physical OBB boxes detected directly on the image
    if detected_boxes and norm_repeat_units:
        import numpy as np
        l_boxes = [b for b in detected_boxes if b.get("class_name") in ("l_bracket", 1)]
        r_boxes = [b for b in detected_boxes if b.get("class_name") in ("r_bracket", 2)]
        sub_boxes = [b for b in detected_boxes if b.get("class_name") in ("bracket_sub", 3)]

        def _box_center(corners):
            pts = np.array(corners)
            return float(pts[:, 0].mean()), float(pts[:, 1].mean())

        brackets_out: List[Dict[str, Any]] = []
        used_l, used_r, used_sub = set(), set(), set()
        b_id = 0

        for ru in norm_repeat_units:
            g_idx = ru["group_id"]
            inside_indices = ru.get("inside_atoms", [])
            sub_label = ru.get("subscript_label", "n")
            valid_pts = [(scaled_atoms[i]["x"], scaled_atoms[i]["y"]) for i in inside_indices if i < len(scaled_atoms)]

            if valid_pts:
                ru_cx = float(np.mean([p[0] for p in valid_pts]))
                ru_cy = float(np.mean([p[1] for p in valid_pts]))
                min_x, max_x = float(np.min([p[0] for p in valid_pts])), float(np.max([p[0] for p in valid_pts]))
                min_y, max_y = float(np.min([p[1] for p in valid_pts])), float(np.max([p[1] for p in valid_pts]))
            else:
                ru_cx, ru_cy = width / 2.0, height / 2.0
                min_x, max_x = ru_cx - 20, ru_cx + 20
                min_y, max_y = ru_cy - 30, ru_cy + 30

            best_l_idx, best_l_dist = None, float("inf")
            for i_l, b in enumerate(l_boxes):
                if i_l in used_l:
                    continue
                cx, cy = _box_center(b["corners"])
                dist = np.hypot(cx - ru_cx, cy - ru_cy) * (0.7 if cx <= ru_cx + 10 else 1.0)
                if dist < best_l_dist:
                    best_l_dist, best_l_idx = dist, i_l

            best_r_idx, best_r_dist = None, float("inf")
            for i_r, b in enumerate(r_boxes):
                if i_r in used_r:
                    continue
                cx, cy = _box_center(b["corners"])
                dist = np.hypot(cx - ru_cx, cy - ru_cy) * (0.7 if cx >= ru_cx - 10 else 1.0)
                if dist < best_r_dist:
                    best_r_dist, best_r_idx = dist, i_r

            if best_l_idx is not None and best_l_dist < 220:
                used_l.add(best_l_idx)
                l_poly = [[round(p[0], 1), round(p[1], 1)] for p in l_boxes[best_l_idx]["corners"]]
            else:
                bx = max(10.0, min_x - 14.0)
                l_poly = [[round(bx, 1), round(min_y - 12, 1)], [round(bx + 12, 1), round(min_y - 12, 1)],
                          [round(bx + 12, 1), round(max_y + 12, 1)], [round(bx, 1), round(max_y + 12, 1)]]

            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "left", "polygon": l_poly, "text": ""})
            b_id += 1

            if best_r_idx is not None and best_r_dist < 220:
                used_r.add(best_r_idx)
                r_poly = [[round(p[0], 1), round(p[1], 1)] for p in r_boxes[best_r_idx]["corners"]]
            else:
                bx = min(float(width - 10), max_x + 14.0)
                r_poly = [[round(bx - 12, 1), round(min_y - 12, 1)], [round(bx, 1), round(min_y - 12, 1)],
                          [round(bx, 1), round(max_y + 12, 1)], [round(bx - 12, 1), round(max_y + 12, 1)]]

            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "right", "polygon": r_poly, "text": ""})
            b_id += 1

            r_pts = np.array(r_poly)
            r_max_x, r_max_y = float(r_pts[:, 0].max()), float(r_pts[:, 1].max())
            best_sub_idx, best_sub_dist = None, float("inf")
            for i_sub, b in enumerate(sub_boxes):
                if i_sub in used_sub:
                    continue
                cx, cy = _box_center(b["corners"])
                dist = np.hypot(cx - r_max_x, cy - r_max_y)
                if dist < best_sub_dist:
                    best_sub_dist, best_sub_idx = dist, i_sub

            if best_sub_idx is not None and best_sub_dist < 90:
                used_sub.add(best_sub_idx)
                sub_poly = [[round(p[0], 1), round(p[1], 1)] for p in sub_boxes[best_sub_idx]["corners"]]
            else:
                sub_poly = [[round(r_max_x + 2, 1), round(r_max_y - 16, 1)], [round(r_max_x + 18, 1), round(r_max_y - 16, 1)],
                            [round(r_max_x + 18, 1), round(r_max_y + 4, 1)], [round(r_max_x + 2, 1), round(r_max_y + 4, 1)]]

            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "subscript", "polygon": sub_poly, "text": sub_label})
            b_id += 1

        if brackets_out:
            return brackets_out, norm_repeat_units

    # Case 3: Fallback geometric synthesis bounding inside atoms
    if norm_repeat_units and scaled_atoms:
        brackets_out = []
        b_id = 0
        for ru in norm_repeat_units:
            g_idx = ru["group_id"]
            inside = ru.get("inside_atoms", [])
            inside_pts = [scaled_atoms[i] for i in inside if i < len(scaled_atoms)]
            if not inside_pts:
                continue
            xs, ys = [p["x"] for p in inside_pts], [p["y"] for p in inside_pts]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            pad_x = max(14.0, (max_x - min_x) * 0.15)
            pad_y = max(14.0, (max_y - min_y) * 0.20)
            bw = 10.0
            lx1, lx2 = max(0.0, min_x - pad_x - bw), max(0.0, min_x - pad_x)
            ly1, ly2 = max(0.0, min_y - pad_y), min(float(height), max_y + pad_y)
            rx1, rx2 = min(float(width), max_x + pad_x), min(float(width), max_x + pad_x + bw)
            ry1, ry2 = ly1, ly2

            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "left",
                                 "polygon": [[round(lx1, 1), round(ly1, 1)], [round(lx2, 1), round(ly1, 1)],
                                             [round(lx2, 1), round(ly2, 1)], [round(lx1, 1), round(ly2, 1)]], "text": ""})
            b_id += 1
            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "right",
                                 "polygon": [[round(rx1, 1), round(ry1, 1)], [round(rx2, 1), round(ry1, 1)],
                                             [round(rx2, 1), round(ry2, 1)], [round(rx1, 1), round(ry2, 1)]], "text": ""})
            b_id += 1
            brackets_out.append({"id": b_id, "group_id": g_idx, "type": "subscript",
                                 "polygon": [[round(rx2 + 2, 1), round(ry2 - 16, 1)], [round(rx2 + 18, 1), round(ry2 - 16, 1)],
                                             [round(rx2 + 18, 1), round(ry2 + 4, 1)], [round(rx2 + 2, 1), round(ry2 + 4, 1)]],
                                 "text": ru.get("subscript_label", "n")})
            b_id += 1
        return brackets_out, norm_repeat_units

    return [], norm_repeat_units


def build_molecule_item(
    entry: Dict[str, Any],
    image_path: Path,
    width: int,
    height: int,
    gt_cxsmiles: str = "",
    detected_boxes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Construct MoleculeItem dictionary aligned to canvas pixel coordinates."""
    atoms: List[Dict[str, Any]] = []
    ap_indices = set()
    for item in entry.get("attachment_points", []):
        if isinstance(item, dict):
            if "atom_idx" in item:
                ap_indices.add(int(item["atom_idx"]))
            elif "id" in item:
                ap_indices.add(int(item["id"]))
        elif isinstance(item, (int, str)):
            try:
                ap_indices.add(int(item))
            except ValueError:
                pass

    for idx, a in enumerate(entry.get("atoms", [])):
        norm_x = float(a.get("x", 0.0))
        norm_y = float(a.get("y", 0.0))
        px_x = round(norm_x * width, 2)
        px_y = round(norm_y * height, 2)

        sym = str(a.get("symbol", "C") or "C")
        label = str(a.get("label", "") or "")
        is_ap = bool(sym in ("*", "[*]") or label == "_AP" or idx in ap_indices)
        is_r = bool(label and label != "_AP")

        atoms.append({
            "id": idx,
            "symbol": sym,
            "atom_symbol": sym,
            "label": label if label else None,
            "x": px_x,
            "y": px_y,
            "charge": int(a.get("charge", 0) or 0),
            "is_r_group": is_r,
            "attachment_point": is_ap,
            "is_human": False,
        })

    bonds: List[Dict[str, Any]] = []
    for b in entry.get("bonds", []):
        endpoints = b.get("endpoint_atoms", [])
        if len(endpoints) >= 2:
            raw_t = str(b.get("bond_type", "single")).lower()
            b_type = BOND_TYPE_MAP.get(raw_t, 1)
            bonds.append({
                "atom1": int(endpoints[0]),
                "atom2": int(endpoints[1]),
                "bond_type": b_type,
            })

    position_variations: List[Dict[str, Any]] = []
    for pv in entry.get("position_variations", []):
        ring_atoms = list(pv.get("ring_atoms", []))
        cand_atoms = list(pv.get("candidate_atoms", [])) or ring_atoms
        position_variations.append({
            "anchor_idx": int(pv.get("anchor_idx", 0)),
            "ring_atoms": ring_atoms,
            "candidate_atoms": cand_atoms,
            "label": str(pv.get("label", "") or ""),
        })

    brackets, repeat_units = extract_or_synthesize_brackets(
        entry=entry,
        detected_boxes=detected_boxes,
        width=width,
        height=height,
        scaled_atoms=atoms,
    )

    resolved_cx = gt_cxsmiles or entry.get("cxsmiles", "")
    smiles_core = resolved_cx.split(" |")[0] if resolved_cx else ""

    return {
        "id": 0,
        "mol_id": "MOL_00",
        "crop_path": str(image_path.resolve()),
        "bbox": [0, 0, width, height],
        "crop_box": [0, 0, width, height],
        "atoms": atoms,
        "bonds": bonds,
        "brackets": brackets,
        "position_variations": position_variations,
        "repeat_units": repeat_units,
        "attachment_points": list(ap_indices),
        "cxsmiles": resolved_cx,
        "smiles": smiles_core,
        "score": 1.0,
        "status": "success",
        "role": "scaffold",
        "is_scaffold": True,
        "locked": False,
        "is_confirmed": False,
    }


def import_gt_dataset(
    dataset_name: str = "molrecbench_markush",
    session_name: str = "MolRecBench_GT_Verification",
    session_id: Optional[str] = None,
    limit: int = 0,
    force: bool = False,
) -> str:
    """Import ground truth structures into annotator pipeline database."""
    dataset_dir = REPO_ROOT / "data" / "benchmark" / dataset_name
    img_dir = dataset_dir / "images"
    structures_json = dataset_dir / "mol_structures.json"
    gt_csv = dataset_dir / "gt.csv"

    if not structures_json.exists():
        raise FileNotFoundError(f"Structure definitions not found: {structures_json}")

    with open(structures_json, "r", encoding="utf-8") as f:
        structures_data = json.load(f)

    gt_cx_map: Dict[str, str] = {}
    if gt_csv.exists():
        import csv
        with open(gt_csv, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                name = row.get("image_name") or row.get("name") or ""
                cx = row.get("cxsmiles") or row.get("cx") or ""
                if name:
                    gt_cx_map[name] = cx

    target_sess_id = session_id or "sess_molrecbench_gt"
    sm = StorageManager()

    existing_sess = sm.get_session(target_sess_id)
    if existing_sess:
        if force:
            logger.info(f"Removing existing session '{target_sess_id}' (--force)...")
            sm._session_repo.delete_session(target_sess_id)
        else:
            logger.warning(f"Session '{target_sess_id}' already exists. Use --force to replace it.")
            return target_sess_id

    # Create session record
    now = time.time()
    session_dir = sm.cache_root / target_sess_id
    session_dir.mkdir(parents=True, exist_ok=True)

    with sm.db._lock, sm.db.get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (id, name, input_path, export_path, mode, active_stages, auto_advance, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                target_sess_id,
                session_name,
                str(img_dir.resolve()),
                None,
                "mol_only",
                json.dumps([StageName.MOL.value]),
                1,
                "active",
                now,
            ),
        )

    items = list(structures_data.items())
    if limit > 0:
        items = items[:limit]

    # Batch detect physical brackets via BracketText-OBB for all repeat-unit samples
    ru_boxes_map: Dict[str, List[Dict[str, Any]]] = {}
    ru_items = [(name, ent) for name, ent in items if ent.get("repeat_units")]
    if ru_items:
        try:
            from markushreco.api.detection import detect_brackets_batch
            ru_img_paths = [img_dir / name for name, _ in ru_items if (img_dir / name).exists()]
            if ru_img_paths:
                logger.info(f"Running physical OBB bracket detection for {len(ru_img_paths)} repeat unit samples...")
                batch_boxes = detect_brackets_batch(ru_img_paths)
                for p, bxs in zip(ru_img_paths, batch_boxes):
                    ru_boxes_map[p.name] = bxs
        except Exception as e_det:
            logger.warning(f"Failed to batch detect physical OBB brackets: {e_det}")

    logger.info(f"Starting import of {len(items)} samples into session '{target_sess_id}'...")
    imported_count = 0

    for idx, (img_name, entry) in enumerate(items, 1):
        img_path = img_dir / img_name
        if not img_path.exists():
            continue

        try:
            with Image.open(img_path) as im:
                width, height = im.size
        except Exception as e_im:
            logger.warning(f"Failed to read image dimensions for {img_name}: {e_im}")
            continue

        task_id = f"{target_sess_id}_{img_path.stem}"
        task_dir = session_dir / "tasks" / task_id
        task_dir.mkdir(parents=True, exist_ok=True)

        detected_boxes = ru_boxes_map.get(img_name)
        gt_cx = gt_cx_map.get(img_name) or entry.get("cxsmiles", "")
        mol_item = build_molecule_item(
            entry, img_path, width, height, gt_cxsmiles=gt_cx, detected_boxes=detected_boxes
        )

        mol_payload = {
            "image_name": img_name,
            "molecules": [mol_item],
            "is_confirmed": False,
            "has_scaffold": True,
            "status": "success",
        }

        sep_payload = {
            "image_path": str(img_path.resolve()),
            "image_size": [width, height],
            "is_confirmed": True,
            "boxes": [{
                "id": 0,
                "bbox": [0, 0, width, height],
                "label": "MOL",
                "score": 1.0,
                "crop_path": str(img_path.resolve()),
            }],
        }

        sep_path = task_dir / "separator_confirmed.json"
        with open(sep_path, "w", encoding="utf-8") as fp:
            json.dump(sep_payload, fp, indent=2, ensure_ascii=False)

        mol_path = task_dir / "mol.json"
        with open(mol_path, "w", encoding="utf-8") as fp:
            json.dump(mol_payload, fp, indent=2, ensure_ascii=False)

        with sm.db._lock, sm.db.get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO tasks (id, session_id, image_name, image_path, task_dir, "
                "current_stage, status, is_archived, source_doc, page_index, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id, target_sess_id, img_name, str(img_path.resolve()), str(task_dir),
                    StageName.MOL.value, TaskStatus.AWAITING_REVIEW.value, 0, img_name, idx, now, now,
                ),
            )
            for st in StageName:
                if st == StageName.SEPARATOR:
                    conn.execute(
                        "INSERT OR REPLACE INTO stage_records (task_id, stage_name, status, is_modified, run_version, data_path, confirmed_data_path, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (task_id, st.value, StageStatus.CONFIRMED.value, 0, 0, str(sep_path), str(sep_path), now),
                    )
                elif st == StageName.MOL:
                    conn.execute(
                        "INSERT OR REPLACE INTO stage_records (task_id, stage_name, status, is_modified, run_version, data_path, confirmed_data_path, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (task_id, st.value, StageStatus.AWAITING_REVIEW.value, 0, 0, str(mol_path), None, now),
                    )
                else:
                    conn.execute(
                        "INSERT OR REPLACE INTO stage_records (task_id, stage_name, status, is_modified, run_version, data_path, confirmed_data_path, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (task_id, st.value, StageStatus.SKIPPED.value, 0, 0, None, None, now),
                    )

        imported_count += 1
        if idx % 100 == 0 or idx == len(items):
            logger.info(f"Progress: [{idx}/{len(items)}] imported into '{target_sess_id}'")

    logger.info(f"[+] Successfully imported {imported_count} tasks into session '{target_sess_id}' ({session_name}).")
    return target_sess_id


def main():
    parser = argparse.ArgumentParser(description="Import benchmark GT to Pipeline Annotator.")
    parser.add_argument("--dataset", type=str, default="molrecbench_markush", help="Benchmark dataset name")
    parser.add_argument("--session_name", type=str, default="MolRecBench_GT_Verification", help="Session display name")
    parser.add_argument("--session_id", type=str, default="sess_molrecbench_gt", help="Unique session ID")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of samples (0 = all)")
    parser.add_argument("--force", action="store_true", help="Overwrite session if it exists")
    args = parser.parse_args()

    import_gt_dataset(
        dataset_name=args.dataset,
        session_name=args.session_name,
        session_id=args.session_id,
        limit=args.limit,
        force=args.force,
    )


if __name__ == "__main__":
    main()
