# -*- coding: utf-8 -*-
"""
Single-Molecule Bracket Dataset Cropper & YOLO Label Synchronizer.
Converts multi-molecule document/figure images into single-molecule crops using MolDet,
synchronizing bracket annotations (left_bracket, right_bracket, bracket_subscript)
with zero pixel drift, arranged in Left (0), Right (1), Subscript (2) order.
"""

from __future__ import annotations
import os
import sys
import json
import random
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from markushreco.api.detection import detect_molecules_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")
log = logging.getLogger(__name__)

# YOLO Class Mapping (0: Left, 1: Right, 2: Subscript)
LABEL_MAP = {
    "left_bracket": 0,
    "right_bracket": 1,
    "bracket_subscript": 2,
}
CLASS_NAMES = ["left_bracket", "right_bracket", "bracket_subscript"]
CLASS_COLORS = {
    0: (0, 230, 0),     # left_bracket: Green
    1: (230, 100, 0),   # right_bracket: Blue
    2: (0, 0, 230),     # bracket_subscript: Red
}


def match_shapes_to_molecules(
    shapes: List[Dict[str, Any]],
    mol_boxes: List[List[int]],
) -> Tuple[Dict[int, List[Dict[str, Any]]], List[Dict[str, Any]]]:
    """Match each target annotation to its enclosing molecule box."""
    mol_shapes: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(mol_boxes))}
    unmatched: List[Dict[str, Any]] = []

    for s in shapes:
        pts = np.array(s["points"], dtype=np.float64)
        ax1, ay1 = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
        ax2, ay2 = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
        acx, acy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
        ann_area = max(1e-6, (ax2 - ax1) * (ay2 - ay1))

        best_idx = -1
        best_score = -1.0

        for m_idx, (mx1, my1, mx2, my2) in enumerate(mol_boxes):
            ix1, iy1 = max(ax1, mx1), max(ay1, my1)
            ix2, iy2 = min(ax2, mx2), min(ay2, my2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            containment = inter / ann_area
            center_inside = 1.0 if (mx1 <= acx <= mx2 and my1 <= acy <= my2) else 0.0

            mcx = (mx1 + mx2) / 2.0
            mcy = (my1 + my2) / 2.0
            diag = max(1.0, np.hypot(mx2 - mx1, my2 - my1))
            norm_dist = np.hypot(acx - mcx, acy - mcy) / diag

            score = containment * 10.0 + center_inside * 5.0 - norm_dist
            if containment > 0.35 and score > best_score:
                best_score = score
                best_idx = m_idx

        if best_idx >= 0:
            mol_shapes[best_idx].append(s)
        else:
            unmatched.append(s)

    return mol_shapes, unmatched


def adjust_crop_bbox(
    mol_box: List[int],
    shapes_in_mol: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
    margin: float = 8.0,
) -> Tuple[int, int, int, int]:
    """Safeguard: adjust crop boundary to strictly contain all annotations with margin."""
    x1, y1, x2, y2 = mol_box
    if shapes_in_mol:
        all_pts = np.vstack([np.array(s["points"], dtype=np.float64) for s in shapes_in_mol])
        min_x, min_y = float(np.min(all_pts[:, 0])), float(np.min(all_pts[:, 1]))
        max_x, max_y = float(np.max(all_pts[:, 0])), float(np.max(all_pts[:, 1]))

        if x1 > min_x - margin:
            x1 = max(0, int(np.floor(min_x - margin)))
        if y1 > min_y - margin:
            y1 = max(0, int(np.floor(min_y - margin)))
        if x2 < max_x + margin:
            x2 = min(img_w, int(np.ceil(max_x + margin)))
        if y2 < max_y + margin:
            y2 = min(img_h, int(np.ceil(max_y + margin)))

    return x1, y1, x2, y2


def synchronize_annotations(
    shapes_in_mol: List[Dict[str, Any]],
    x1: int,
    y1: int,
    crop_w: int,
    crop_h: int,
) -> Tuple[List[str], List[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Synchronize annotations into crop coordinates with float64 precision."""
    # Sort shapes: primary by class (0:left, 1:right, 2:sub), secondary by x position
    sorted_shapes = sorted(
        shapes_in_mol,
        key=lambda s: (
            LABEL_MAP.get(s["label"], 99),
            np.mean([p[0] for p in s["points"]]),
        ),
    )

    obb_lines: List[str] = []
    hbb_lines: List[str] = []
    new_shapes: List[Dict[str, Any]] = []

    for s in sorted_shapes:
        lbl = s["label"]
        if lbl not in LABEL_MAP:
            continue
        cls_id = LABEL_MAP[lbl]
        pts = np.array(s["points"], dtype=np.float64)

        # Exact integer offset subtraction: 0 drift
        rel_pts = pts.copy()
        rel_pts[:, 0] -= x1
        rel_pts[:, 1] -= y1

        clamped = rel_pts.copy()
        clamped[:, 0] = np.clip(clamped[:, 0], 0.0, float(crop_w))
        clamped[:, 1] = np.clip(clamped[:, 1], 0.0, float(crop_h))

        # 1. YOLO-OBB normalized: class x1 y1 x2 y2 x3 y3 x4 y4
        norm_obb = clamped.copy()
        norm_obb[:, 0] /= float(crop_w)
        norm_obb[:, 1] /= float(crop_h)
        obb_str = " ".join([f"{p[0]:.6f} {p[1]:.6f}" for p in norm_obb])
        obb_lines.append(f"{cls_id} {obb_str}\n")

        # 2. YOLO-HBB normalized: class xc yc w h
        hx1, hy1 = float(np.min(clamped[:, 0])), float(np.min(clamped[:, 1]))
        hx2, hy2 = float(np.max(clamped[:, 0])), float(np.max(clamped[:, 1]))
        xc = (hx1 + hx2) / (2.0 * float(crop_w))
        yc = (hy1 + hy2) / (2.0 * float(crop_h))
        bw = (hx2 - hx1) / float(crop_w)
        bh = (hy2 - hy1) / float(crop_h)
        hbb_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}\n")

        # 3. Labelme shape
        updated_s = dict(s)
        updated_s["points"] = rel_pts.tolist()
        new_shapes.append(updated_s)

    return obb_lines, hbb_lines, new_shapes, sorted_shapes


def draw_verification_overlay(
    img: np.ndarray,
    shapes: List[Dict[str, Any]],
) -> np.ndarray:
    """Draw high-contrast colored verification polygons and class labels."""
    vis = img.copy()
    for s in shapes:
        lbl = s.get("label", "")
        if lbl not in LABEL_MAP:
            continue
        cls_id = LABEL_MAP[lbl]
        pts = np.int32(np.round(np.array(s["points"], dtype=np.float64)))
        color = CLASS_COLORS.get(cls_id, (255, 255, 255))
        cv2.polylines(vis, [pts], isClosed=True, color=color, thickness=1, lineType=cv2.LINE_AA)
        tx = int(pts[0][0])
        ty = max(10, int(pts[0][1]) - 2)
        tag = f"{cls_id}:{lbl[:3]}"
        cv2.putText(vis, tag, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 0, 0), 2, cv2.LINE_AA)
        cv2.putText(vis, tag, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1, cv2.LINE_AA)
    return vis


def write_yaml_config(
    yaml_path: Path,
    dataset_root: Path,
    is_obb: bool = True,
) -> None:
    """Generate YOLO training dataset yaml configuration."""
    content = (
        f"# YOLO {'OBB' if is_obb else 'HBB'} Bracket Detection Dataset\n"
        f"path: {dataset_root.resolve().as_posix()}/dataset\n"
        f"train: images/train\n"
        f"val: images/val\n"
        f"nc: 3\n"
        f"names:\n"
        f"  0: left_bracket\n"
        f"  1: right_bracket\n"
        f"  2: bracket_subscript\n"
    )
    with open(yaml_path, "w", encoding="utf-8") as f:
        f.write(content)


def process_dataset(
    input_dir: str | Path,
    output_dir: str | Path,
    val_ratio: float = 0.15,
    seed: int = 42,
    safe_padding: int = 14,
    margin: float = 8.0,
) -> Dict[str, Any]:
    """Execute complete end-to-end dataset cropping and label synchronization."""
    in_p = Path(input_dir).resolve()
    out_p = Path(output_dir).resolve()

    # Subdirectories
    imgs_dir = out_p / "images"
    labels_obb_dir = out_p / "labels"
    labels_hbb_dir = out_p / "labels_hbb"
    jsons_dir = out_p / "jsons"
    vis_dir = out_p / "visual_check"
    dataset_dir = out_p / "dataset"

    for d in [imgs_dir, labels_obb_dir, labels_hbb_dir, jsons_dir, vis_dir]:
        d.mkdir(parents=True, exist_ok=True)

    png_files = sorted([f for f in in_p.iterdir() if f.suffix.lower() == ".png"])
    log.info(f"Loaded {len(png_files)} images from {in_p}")

    # Step 1: Batch MolDet Detection
    log.info("Running batch MolDet inference...")
    batch_results = detect_molecules_batch(
        [str(f) for f in png_files],
        conf_threshold=0.25,
        safe_padding=safe_padding,
    )

    total_crops = 0
    positive_crops = 0
    negative_crops = 0
    ann_counts = {"left_bracket": 0, "right_bracket": 0, "bracket_subscript": 0}
    filtered_ann_count = 0
    max_drift_error = 0.0

    stem_to_crops: Dict[str, List[str]] = {}

    # Step 2: Crop & Synchronize
    for img_idx, img_file in enumerate(png_files):
        stem = img_file.stem
        json_file = in_p / f"{stem}.json"
        if not json_file.exists():
            log.warning(f"Missing json file for {img_file.name}, skipping.")
            continue

        with open(json_file, "r", encoding="utf-8") as jf:
            orig_data = json.load(jf)

        orig_img = cv2.imread(str(img_file))
        if orig_img is None:
            continue
        h, w = orig_img.shape[:2]

        all_shapes = orig_data.get("shapes", [])
        target_shapes = [s for s in all_shapes if s.get("label") in LABEL_MAP]
        filtered_ann_count += len(all_shapes) - len(target_shapes)

        mol_detections = batch_results[img_idx]
        mol_boxes = [m["bbox"] for m in mol_detections]

        mol_shapes, unmatched = match_shapes_to_molecules(target_shapes, mol_boxes)
        if unmatched:
            log.warning(f"Image {img_file.name} had {len(unmatched)} unmatched annotations!")

        stem_to_crops[stem] = []

        for m_idx, box in enumerate(mol_boxes):
            shapes_in_mol = mol_shapes[m_idx]
            x1, y1, x2, y2 = adjust_crop_bbox(box, shapes_in_mol, w, h, margin=margin)

            crop_w = x2 - x1
            crop_h = y2 - y1
            if crop_w <= 0 or crop_h <= 0:
                continue

            crop_name = f"{stem}_mol{m_idx:02d}"
            stem_to_crops[stem].append(crop_name)
            total_crops += 1

            if shapes_in_mol:
                positive_crops += 1
                for s in shapes_in_mol:
                    ann_counts[s["label"]] += 1
            else:
                negative_crops += 1

            # Crop image losslessly (PNG)
            crop_img = orig_img[y1:y2, x1:x2].copy()

            # Synchronize coordinates
            obb_lines, hbb_lines, new_shapes, sorted_shapes = synchronize_annotations(
                shapes_in_mol, x1, y1, crop_w, crop_h
            )

            # Verification of coordinate drift
            for s, ns in zip(sorted_shapes, new_shapes):
                pts_orig = np.array(s["points"], dtype=np.float64)
                pts_rec = np.array(ns["points"], dtype=np.float64) + [x1, y1]
                drift = float(np.max(np.abs(pts_orig - pts_rec)))
                if drift > max_drift_error:
                    max_drift_error = drift

            # Save files
            cv2.imwrite(str(imgs_dir / f"{crop_name}.png"), crop_img)

            with open(labels_obb_dir / f"{crop_name}.txt", "w", encoding="utf-8") as f:
                f.writelines(obb_lines)

            with open(labels_hbb_dir / f"{crop_name}.txt", "w", encoding="utf-8") as f:
                f.writelines(hbb_lines)

            labelme_dict = {
                "version": orig_data.get("version", "5.2.1"),
                "flags": {},
                "shapes": new_shapes,
                "imagePath": f"{crop_name}.png",
                "imageData": None,
                "imageHeight": crop_h,
                "imageWidth": crop_w,
                "crop_bbox": [x1, y1, x2, y2],
                "source_image": img_file.name,
            }
            with open(jsons_dir / f"{crop_name}.json", "w", encoding="utf-8") as f:
                json.dump(labelme_dict, f, indent=2, ensure_ascii=False)

            # Verification overlay
            vis_img = draw_verification_overlay(crop_img, new_shapes)
            cv2.imwrite(str(vis_dir / f"{crop_name}_vis.png"), vis_img)

    # Step 3: Train / Val Split (Grouped by original document stem to prevent data leakage)
    log.info("Partitioning train / val splits (grouped by document)...")
    rnd = random.Random(seed)
    stems = sorted(list(stem_to_crops.keys()))
    rnd.shuffle(stems)

    val_stems = set(stems[: max(1, int(len(stems) * val_ratio))])
    train_stems = set(stems) - val_stems

    split_counts = {"train": 0, "val": 0}

    for split_name, split_stems in [("train", train_stems), ("val", val_stems)]:
        s_img_dir = dataset_dir / "images" / split_name
        s_lbl_dir = dataset_dir / "labels" / split_name
        s_img_dir.mkdir(parents=True, exist_ok=True)
        s_lbl_dir.mkdir(parents=True, exist_ok=True)

        for s in split_stems:
            for crop_name in stem_to_crops[s]:
                split_counts[split_name] += 1
                # Copy or symlink image and label
                src_img = imgs_dir / f"{crop_name}.png"
                src_lbl = labels_obb_dir / f"{crop_name}.txt"
                dst_img = s_img_dir / f"{crop_name}.png"
                dst_lbl = s_lbl_dir / f"{crop_name}.txt"
                if not dst_img.exists():
                    cv2.imwrite(str(dst_img), cv2.imread(str(src_img)))
                with open(src_lbl, "r", encoding="utf-8") as f_in, open(dst_lbl, "w", encoding="utf-8") as f_out:
                    f_out.write(f_in.read())

    # Step 4: Write YAML configs
    write_yaml_config(out_p / "data.yaml", out_p, is_obb=True)
    write_yaml_config(out_p / "data_hbb.yaml", out_p, is_obb=False)

    summary = {
        "source_dataset": str(in_p),
        "output_dataset": str(out_p),
        "total_source_images": len(png_files),
        "total_crops_generated": total_crops,
        "positive_crops": positive_crops,
        "negative_crops": negative_crops,
        "annotation_counts": ann_counts,
        "filtered_other_shapes_count": filtered_ann_count,
        "split_counts": split_counts,
        "max_coordinate_drift_pixels": max_drift_error,
        "class_mapping": LABEL_MAP,
    }

    with open(out_p / "dataset_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    log.info(f"Done! Summary: {json.dumps(summary, indent=2)}")
    return summary


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Crop brackets dataset to single molecules for YOLO")
    parser.add_argument("--input", "-i", type=str, default=r"E:\Desktop\brackets", help="Input dataset directory")
    parser.add_argument("--output", "-o", type=str, default=r"E:\Desktop\brackets_single_mol", help="Output directory")
    parser.add_argument("--val_ratio", type=float, default=0.15, help="Validation ratio")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for splitting")
    args = parser.parse_args()

    process_dataset(args.input, args.output, val_ratio=args.val_ratio, seed=args.seed)
