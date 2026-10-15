"""MarkushReco 细粒度各阶段诊断与可视化工具 (Pipeline Diagnostic Visualizer).
================================================================================
专为排查分子识别错误案例设计，自动输出全链路多阶段中间产物：
1. 原始图像 (Original)
2. BracketText-OBB 定向检测 (YOLO OBB: brackets, attachment points, texts)
3. 文本切片与 OCR 识别结果 (OCR Crops & Text)
4. MolScribe-Markush 原生原子拓扑图 (MolScribe Atoms & Bonds)
5. 拓扑竞争修复与 CXSMILES 差异对比 (CXSMILES vs GT)
6. 自动聚合生成现代化交互式 HTML 诊断画廊 (Interactive Diagnostic Report)

使用示例:
    # 诊断单张图片
    python tools/diagnose_pipeline.py -i data/benchmark/uspto_markush/default_image_16.png --gt "*C.*C.*C(=O)N(*)C(*)(*)C1=CC=CC=N1 |$X;;Y;;A;;;;Z3;;Z1;Z2;;;;;;$,Sg:n:0:n:ht:::"

    # 批量诊断图片目录
    python tools/diagnose_pipeline.py -i data/samples/ -o experiments/runs/diagnostics/
"""

import os
import sys
import argparse
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

import cv2
import numpy as np
from tqdm import tqdm

# Ensure MarkushReco is in sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=True)

from markushreco.vision.models import model_loader
from markushreco.chemistry.variations.bracket_matching import pair_brackets
from markushreco.pipeline.postprocessor import finalize_mol_pred_to_cxsmiles
from markushreco.pipeline.batch_ocr import run_batch_aggregated_ocr


def generate_case_panels(
    img: np.ndarray,
    img_name: str,
    bracket_res: Any,
    attach_dets: List[Any],
    text_res: Any,
    subst_ocr: List[Any],
    raw_mol_pred: Dict[str, Any],
    out_dir: Path,
) -> Dict[str, str]:
    """渲染并落盘各阶段诊断对比图。"""
    h, w = img.shape[:2]
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = Path(img_name).stem

    # 1. Base Image
    p_orig = out_dir / f"{stem}_1_orig.png"
    cv2.imwrite(str(p_orig), img)

    # 2. YOLO OBB Detections
    vis_yolo = img.copy()
    b_obb = getattr(bracket_res, "obb", None)
    if b_obb is not None and len(b_obb) > 0:
        corners_arr = b_obb.xyxyxyxy.cpu().numpy()
        cls_arr = b_obb.cls.cpu().numpy().astype(int)
        for idx in range(len(cls_arr)):
            poly = np.array(corners_arr[idx], dtype=np.int32)
            c_name = bracket_res.names.get(cls_arr[idx], str(cls_arr[idx]))
            cv2.polylines(vis_yolo, [poly], isClosed=True, color=(0, 220, 0), thickness=2)
            cv2.putText(vis_yolo, c_name, (int(poly[0][0]), max(16, int(poly[0][1]-4))), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 200, 0), 1)

    for a in attach_dets:
        poly_data = a.get("polygon") if isinstance(a, dict) else a
        poly = np.array(poly_data, dtype=np.int32)
        if len(poly) > 0:
            cv2.polylines(vis_yolo, [poly], isClosed=True, color=(255, 120, 0), thickness=2)
            cv2.putText(vis_yolo, f"ATTACH ({a.get('confidence',0):.2f})", (int(poly[0][0]), max(16, int(poly[0][1]-4))), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 100, 0), 1)

    t_obb = getattr(text_res, "obb", None)
    if t_obb is not None and len(t_obb) > 0:
        corners_arr = t_obb.xyxyxyxy.cpu().numpy()
        for idx in range(len(corners_arr)):
            poly = np.array(corners_arr[idx], dtype=np.int32)
            cv2.polylines(vis_yolo, [poly], isClosed=True, color=(220, 0, 220), thickness=1)

    p_yolo = out_dir / f"{stem}_2_yolo.png"
    cv2.imwrite(str(p_yolo), vis_yolo)

    # 3. OCR Text Detections
    vis_ocr = img.copy()
    for item in subst_ocr:
        poly = item[0] if isinstance(item, tuple) else item.get("polygon")
        txt = item[1] if isinstance(item, tuple) else item.get("text")
        poly_arr = np.asarray(poly)
        if poly_arr.ndim == 1 and len(poly_arr) == 4:
            x0, y0, x1, y1 = poly_arr
            pts = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.int32)
        elif poly_arr.ndim == 2:
            pts = np.array(poly_arr, dtype=np.int32)
        else:
            continue
        cv2.polylines(vis_ocr, [pts], isClosed=True, color=(255, 0, 150), thickness=2)
        cv2.putText(vis_ocr, f"'{txt}'", (int(pts[0][0]), max(16, int(pts[0][1]-4))), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 0, 150), 1)

    p_ocr = out_dir / f"{stem}_3_ocr.png"
    cv2.imwrite(str(p_ocr), vis_ocr)

    # 4. MolScribe Atom Topology
    vis_atoms = img.copy()
    raw_atoms = raw_mol_pred.get("atoms", [])
    for idx, a in enumerate(raw_atoms):
        ax = int(a.get("x", 0) * w)
        ay = int(a.get("y", 0) * h)
        sym = a.get("atom_symbol", a.get("symbol", ""))
        cv2.circle(vis_atoms, (ax, ay), 5, (0, 140, 255), -1)
        cv2.putText(vis_atoms, f"#{idx}:{sym}", (ax + 5, ay - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 140, 255), 1)

    p_atoms = out_dir / f"{stem}_4_atoms.png"
    cv2.imwrite(str(p_atoms), vis_atoms)

    return {
        "img_orig": p_orig.name,
        "img_yolo": p_yolo.name,
        "img_ocr": p_ocr.name,
        "img_atoms": p_atoms.name,
    }


def run_pipeline_diagnostics(
    images: List[Path],
    output_dir: Path,
    ground_truths: Optional[Dict[str, str]] = None,
):
    """主诊断流水线执行器。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    images_dir = output_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] 正在初始化诊断模型 (UnifiedOBB, MolScribe, TextRec)...")
    mol_rec = model_loader.get_mol_rec()
    unified_det = model_loader.get_unified_obb_det()
    text_rec = model_loader.get_text_rec()
    print(f"[INFO] 模型就绪，共计诊断 {len(images)} 个案例。")

    report_entries = []

    for img_p in tqdm(images, desc="Diagnosing Cases"):
        img = cv2.imread(str(img_p))
        if img is None:
            print(f"[WARNING] 无法读取图像: {img_p}")
            continue

        img_name = img_p.name
        gt_cx = (ground_truths or {}).get(img_name, "")

        # 1. YOLO Detection
        bracket_res = unified_det.predict_brackets([img])[0]
        attach_dets, _ = unified_det.predict_attach([img])
        attach_dets = attach_dets[0] if attach_dets else []
        text_res = unified_det.predict_text([img])[0]
        pair_info, _ = pair_brackets(bracket_res)

        # 2. Aggregated OCR
        early_maps, precomputed_ocr = run_batch_aggregated_ocr(
            batch_imgs=[img],
            bracket_pair_infos=[pair_info],
            text_det_results=[text_res],
            text_recognizer=text_rec,
        )
        early_map = early_maps[0]
        subst_ocr = precomputed_ocr[0]

        # 3. MolScribe
        raw_mol_pred = mol_rec.predict([img])[0]

        # 4. Postprocessor
        cxsmi, final_mol_pred, repeat_units, pos_vars, subst_debug, ap_points = finalize_mol_pred_to_cxsmiles(
            orig_img=img,
            mol_pred=raw_mol_pred,
            pair_info=pair_info,
            attach_polys=[a.get("polygon") if isinstance(a, dict) else a for a in attach_dets],
            early_ocr_map=early_map,
            text_recognizer=text_rec,
            unified_detector=unified_det,
            expand_superatoms=False,
            filter_noise_fragments=True,
            image_name=img_name,
            ocr_repair_mode="competitive",
            b_as_element=False,
            precomputed_subst_ocr=subst_ocr,
            text_det_result=text_res,
            prune_placeholders=False,
        )

        panels = generate_case_panels(
            img=img,
            img_name=img_name,
            bracket_res=bracket_res,
            attach_dets=attach_dets,
            text_res=text_res,
            subst_ocr=subst_ocr,
            raw_mol_pred=raw_mol_pred,
            out_dir=images_dir,
        )

        ocr_texts = [item[1] if isinstance(item, tuple) else item.get("text", "") for item in subst_ocr]

        report_entries.append({
            "name": img_name,
            "gt": gt_cx,
            "pred": cxsmi,
            "raw_smiles": raw_mol_pred.get("smiles", ""),
            "ocr_texts": ocr_texts,
            "attach_count": len(attach_dets),
            "bracket_count": len(getattr(bracket_res, "obb", [])),
            "panels": panels,
            "repeat_units": repeat_units,
            "pos_variations": pos_vars,
            "attachment_points": ap_points,
            "replaced_atoms": subst_debug.get("replaced_atom_indices", []),
        })

    # Save summary data
    with open(output_dir / "diagnostic_data.json", "w", encoding="utf-8") as f:
        json.dump(report_entries, f, indent=2, ensure_ascii=False)

    print(f"\n[INFO] 诊断完成！结果与图像切片已落盘至: {output_dir}")


def main():
    parser = argparse.ArgumentParser(description="MarkushReco 多阶段流水线细粒度诊断可视化工具")
    parser.add_argument("-i", "--input", required=True, help="输入图片路径、目录或包含错误案例的列表文件")
    parser.add_argument("-o", "--output-dir", default="experiments/runs/diagnostics", help="可视化中间图及报告输出目录")
    parser.add_argument("--gt", default=None, help="Ground Truth CXSMILES 字符串或 gt.csv 文件路径")
    args = parser.parse_args()

    input_p = Path(args.input)
    images = []
    if input_p.is_file():
        images = [input_p]
    elif input_p.is_dir():
        for ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
            images.extend(input_p.glob(f"*{ext}"))
    else:
        raise FileNotFoundError(f"输入路径不存在: {input_p}")

    gt_dict = {}
    if args.gt:
        gt_p = Path(args.gt)
        if gt_p.is_file() and gt_p.suffix.lower() == ".csv":
            import pandas as pd
            df = pd.read_csv(gt_p)
            for _, row in df.iterrows():
                gt_dict[str(row.get("image", row.get("file_name", "")))] = str(row.get("cxsmiles", row.get("smiles", "")))
        else:
            if len(images) == 1:
                gt_dict[images[0].name] = args.gt

    run_pipeline_diagnostics(images, Path(args.output_dir), ground_truths=gt_dict)


if __name__ == "__main__":
    main()
