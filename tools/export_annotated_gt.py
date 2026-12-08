# -*- coding: utf-8 -*-
"""Export human-verified annotations from Pipeline Annotator back to benchmark Ground Truth.

Extracts confirmed molecular structures, converts pixel coordinates back to normalized space,
creates automated timestamped backups of existing GT assets, and synchronizes updates to:
  1. data/benchmark/{dataset}/mol_structures.json
  2. data/benchmark/{dataset}/gt.csv
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
import logging
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.pipeline_annotator.backend.storage import StorageManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ExportAnnotatedGT")

REV_BOND_TYPE_MAP: Dict[int, str] = {
    1: "single",
    2: "double",
    3: "triple",
    4: "aromatic",
    5: "wedge",
    6: "dash",
}


def backup_benchmark_files(dataset_dir: Path) -> Path:
    """Create timestamped backup directory and copy current GT files."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = dataset_dir / "backups" / f"backup_{timestamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)

    for fn in ("mol_structures.json", "gt.csv", "gt_tier1.csv", "gt_tier2.csv"):
        src = dataset_dir / fn
        if src.exists():
            shutil.copy2(src, backup_dir / fn)

    logger.info(f"[+] Created safety backup in: {backup_dir}")
    return backup_dir


def export_confirmed_session(
    session_id_or_name: str = "sess_molrecbench_gt",
    dataset_name: str = "molrecbench_markush",
    only_confirmed: bool = True,
) -> int:
    """Read confirmed task annotations from annotator cache and update benchmark assets."""
    sm = StorageManager()
    session = sm.get_session(session_id_or_name)
    if not session:
        for s in sm._session_repo.list_sessions():
            if s.name.strip().lower() == session_id_or_name.strip().lower():
                session = s
                break

    if not session:
        raise ValueError(f"Session '{session_id_or_name}' not found in annotator database.")

    sess_id = session.id
    tasks = sm.list_tasks(sess_id)
    if not tasks:
        logger.warning(f"No tasks found in session '{sess_id}'. Nothing to export.")
        return 0

    dataset_dir = REPO_ROOT / "data" / "benchmark" / dataset_name
    structures_json_path = dataset_dir / "mol_structures.json"
    gt_csv_path = dataset_dir / "gt.csv"

    if not structures_json_path.exists():
        raise FileNotFoundError(f"Target structures JSON not found: {structures_json_path}")

    backup_benchmark_files(dataset_dir)

    with open(structures_json_path, "r", encoding="utf-8") as f:
        structures_data = json.load(f)

    gt_rows: Dict[str, Dict[str, str]] = {}
    if gt_csv_path.exists():
        with open(gt_csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or ["image_name", "cxsmiles"]
            for row in reader:
                img_k = row.get("image_name") or row.get("name") or ""
                if img_k:
                    gt_rows[img_k] = row
    else:
        fieldnames = ["image_name", "cxsmiles"]

    confirmed_count = 0
    updated_images: List[str] = []

    for t in tasks:
        task_dir = Path(t.task_dir) if hasattr(t, "task_dir") else (sm.cache_root / sess_id / "tasks" / t.id)
        confirmed_mol_file = task_dir / "mol_confirmed.json"
        active_mol_file = confirmed_mol_file if confirmed_mol_file.exists() else (task_dir / "mol.json")

        if only_confirmed and not confirmed_mol_file.exists():
            continue

        if not active_mol_file.exists():
            continue

        try:
            with open(active_mol_file, "r", encoding="utf-8") as fp:
                mol_data = json.load(fp)
        except Exception as e_load:
            logger.warning(f"Failed to load {active_mol_file}: {e_load}")
            continue

        mols = mol_data.get("molecules", [])
        if not mols:
            continue

        mol = mols[0]
        img_name = t.image_name
        orig_img_path = Path(t.image_path)
        if not orig_img_path.exists():
            orig_img_path = dataset_dir / "images" / img_name

        try:
            with Image.open(orig_img_path) as im:
                w, h = im.size
        except Exception:
            bx = mol.get("bbox") or [0, 0, 400, 300]
            w = max(1, bx[2] - bx[0])
            h = max(1, bx[3] - bx[1])

        # Normalize atom coordinates back to [0, 1]
        norm_atoms: List[Dict[str, Any]] = []
        for a in mol.get("atoms", []):
            px_x = float(a.get("x", 0.0))
            px_y = float(a.get("y", 0.0))
            norm_x = max(0.0, min(1.0, round(px_x / w, 6)))
            norm_y = max(0.0, min(1.0, round(px_y / h, 6)))

            norm_atoms.append({
                "symbol": a.get("symbol", "C") or "C",
                "label": a.get("label") or "",
                "x": norm_x,
                "y": norm_y,
                "charge": int(a.get("charge", 0) or 0),
            })

        # Format bonds
        norm_bonds: List[Dict[str, Any]] = []
        for b in mol.get("bonds", []):
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                u, v = int(b[0]), int(b[1])
                b_type_code = int(b[2]) if len(b) >= 3 else 1
            elif isinstance(b, dict):
                u = int(b.get("atom1", 0))
                v = int(b.get("atom2", 1))
                b_type_code = int(b.get("bond_type", 1))
            else:
                continue
            norm_bonds.append({
                "endpoint_atoms": [u, v],
                "bond_type": REV_BOND_TYPE_MAP.get(b_type_code, "single"),
            })

        norm_pvs: List[Dict[str, Any]] = []
        for pv in mol.get("position_variations", []):
            norm_pvs.append({
                "anchor_idx": int(pv.get("anchor_idx", 0)),
                "ring_atoms": [int(x) for x in pv.get("ring_atoms", [])],
                "candidate_atoms": [int(x) for x in pv.get("candidate_atoms", [])] or [int(x) for x in pv.get("ring_atoms", [])],
                "label": str(pv.get("label", "") or ""),
            })

        norm_brackets: List[Dict[str, Any]] = []
        for br in mol.get("brackets", []):
            poly = br.get("polygon", [])
            norm_poly = []
            for pt in poly:
                norm_poly.append([
                    max(0.0, min(1.0, round(float(pt[0]) / w, 6))),
                    max(0.0, min(1.0, round(float(pt[1]) / h, 6))),
                ])
            norm_brackets.append({
                "id": br.get("id", len(norm_brackets)),
                "group_id": int(br.get("group_id", 1)),
                "type": br.get("type", "left"),
                "polygon": norm_poly,
                "text": str(br.get("text", "") or ""),
            })

        ap_list = [int(x) for x in mol.get("attachment_points", [])]
        confirmed_cx = str(mol.get("cxsmiles") or "").strip()

        # Update structures JSON entry
        structures_data[img_name] = {
            "id": img_name,
            "atoms": norm_atoms,
            "bonds": norm_bonds,
            "position_variations": norm_pvs,
            "repeat_units": mol.get("repeat_units", []),
            "brackets": norm_brackets,
            "attachment_points": ap_list,
        }

        # Update gt.csv record
        if img_name in gt_rows:
            gt_rows[img_name]["cxsmiles"] = confirmed_cx
        else:
            gt_rows[img_name] = {"image_name": img_name, "cxsmiles": confirmed_cx}

        confirmed_count += 1
        updated_images.append(img_name)

    # Save updated mol_structures.json
    with open(structures_json_path, "w", encoding="utf-8") as f:
        json.dump(structures_data, f, indent=2, ensure_ascii=False)

    # Save updated gt.csv
    with open(gt_csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in gt_rows.values():
            writer.writerow(r)

    logger.info(f"[+] Export complete: {confirmed_count}/{len(tasks)} samples synchronized into '{dataset_name}'.")
    return confirmed_count


def main():
    parser = argparse.ArgumentParser(description="Export annotated GT back to benchmark assets.")
    parser.add_argument("--session", type=str, default="sess_molrecbench_gt", help="Session ID or name")
    parser.add_argument("--dataset", type=str, default="molrecbench_markush", help="Benchmark dataset name")
    parser.add_argument("--all", action="store_true", help="Export all tasks even if not explicitly confirmed")
    args = parser.parse_args()

    export_confirmed_session(
        session_id_or_name=args.session,
        dataset_name=args.dataset,
        only_confirmed=not args.all,
    )


if __name__ == "__main__":
    main()
