# -*- coding: utf-8 -*-
"""Markush 四阶段切片与标准对比画廊构建工具 (tools/build_stage_gallery.py).

Architecture and Layout (Columns 1-3 Comparison, Columns 4-6 Diagnostics):
- Col 1: Original + OBB -> Raw base image overlaid with bracket and attachment OBBs
- Col 2: GT Truth -> Standard 2D aesthetic depiction with ring center dashed lines and brackets
- Col 3: Final Output -> Standard 2D aesthetic depiction side-by-side with Col 2 GT
- Col 4: Stage 1 原生预测 -> 底图半透明融合 (严格保真键型，透明度 0.70)
- Col 5: Stage 2 通用修复 -> RDKit 纯白画布真实坐标保留 (mode="real_coords", 显式氢修复/去噪)
- Col 6: Stage 3 OCR协同 -> RDKit 纯白画布真实坐标保留 (mode="real_coords", 纠偏取代基字符)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True, errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True, errors="replace")
    except Exception:
        pass

WORKSPACE = Path(__file__).resolve().parents[2]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=True)

from markushreco.eval.evaluator import MarkushEvaluator
from markushreco.vision.models import model_loader
from tools.stage_gallery.processor import process_single_gallery_sample
from tools.stage_gallery.template import render_stage_gallery_html

GALLERY_DIR = Path(r"E:\Desktop\planing statistics\周总结\2026.1017_stage_analysis_gallery")
GALLERY_IMG_DIR = GALLERY_DIR / "images"
LOCAL_GALLERY_DIR = WORKSPACE / "work" / "stage_gallery"
LOCAL_IMG_DIR = LOCAL_GALLERY_DIR / "images"

PRIORITY_CASES = [
    "default_image_16.png",
    "default_image_22.png",
    "US20100004188A1.pdf_9_6.png",
    "US20190233411A1_11_3.png",
    "US10544106B2.pdf_49_1.png",
    "1020037013939_7_0.png",
    "EP12730176NWB1_41_1.png",
    "T__2007513944_226_12.png",
    "US10888510B2.pdf_33_0.png",
    "1020150167938_22_4.png",
]


def generate_gallery_html(samples_data: List[Dict[str, Any]], output_path: Path):
    """生成具有自适应多布局、单列显隐、搜索与阶段差异遥测的单页 HTML 画廊。"""
    html = render_stage_gallery_html(samples_data)
    for p in [output_path, GALLERY_DIR / "index.html", LOCAL_GALLERY_DIR / "index.html"]:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(html)
            print(f"[+] 画廊页面已成功生成: {p}", flush=True)
        except Exception:
            pass


def load_benchmark_samples(
    workspace: Path,
    target_dataset: Optional[str] = None,
    gt_filename: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """加载公开基准数据集样本 (Journal 49 + USPTO 74 + IP5 878 = 1001, 或指定自定义数据集)。"""
    raw_samples = []
    datasets = [target_dataset] if target_dataset else ["journal", "uspto_markush", "ip5"]
    for ds in datasets:
        if gt_filename:
            gt_file = workspace / "data" / "benchmark" / ds / gt_filename
        else:
            gt_file = workspace / "data" / "benchmark" / ds / "gt.csv"
            if not gt_file.exists():
                gt_file = workspace / "data" / "benchmark" / ds / "gt_tier1.csv"
        pred_file = workspace / "experiments" / "runs" / "predict" / f"{ds}_pred.csv"
        if not pred_file.exists():
            pred_file = workspace / "experiments" / "eval" / f"{ds}_v3.csv"
        if not pred_file.exists():
            pred_file = workspace / "experiments" / "eval" / f"{ds}_v3_new.csv"
        gt_dict = MarkushEvaluator._load_csv(gt_file) if gt_file.exists() else {}
        pred_dict = MarkushEvaluator._load_csv(pred_file) if pred_file.exists() else {}
        for name, gt_cx in gt_dict.items():
            raw_samples.append({
                "dataset": ds,
                "name": name,
                "gt_cx": gt_cx,
                "golden_pred": pred_dict.get(name, ""),
            })
    return raw_samples


def select_samples(
    raw_samples: List[Dict[str, Any]],
    specific_names: Optional[List[str]] = None,
    target_dataset: Optional[str] = None,
    max_samples: int = 0,
) -> List[Dict[str, Any]]:
    """根据优先级案例、指定文件名及数据集范围进行样本筛选。"""
    if specific_names:
        name_set = set(specific_names)
        selected = [s for s in raw_samples if s.get("name") in name_set]
    else:
        selected, priority_added = [], set()
        for p_name in PRIORITY_CASES:
            for s in raw_samples:
                if s.get("name") == p_name and p_name not in priority_added:
                    selected.append(s)
                    priority_added.add(p_name)
                    break
        for s in raw_samples:
            if s.get("name") in priority_added:
                continue
            if target_dataset and s.get("dataset") != target_dataset:
                continue
            selected.append(s)

    if max_samples > 0 and len(selected) > max_samples:
        selected = selected[:max_samples]
    return selected


def run_stage_analysis_gallery(
    max_samples: int = 0,
    target_dataset: Optional[str] = None,
    specific_names: Optional[List[str]] = None,
    force: bool = False,
    force_model: bool = False,
    gt_filename: Optional[str] = None,
):
    """构建 Markush 四阶段切片与标准对比画廊 (纯内存即时流转，零后处理旧缓存)。"""
    print("=" * 70, flush=True)
    print("  MarkushReco 四阶段切片与标准对比画廊构建工具 (tools/build_stage_gallery.py)", flush=True)
    print("=" * 70, flush=True)

    GALLERY_IMG_DIR.mkdir(parents=True, exist_ok=True)
    LOCAL_IMG_DIR.mkdir(parents=True, exist_ok=True)

    raw_samples = load_benchmark_samples(WORKSPACE, target_dataset=target_dataset, gt_filename=gt_filename)
    print(f"[+] 从 data/benchmark 加载了 {len(raw_samples)} 个全集基准样本", flush=True)

    selected_samples = select_samples(raw_samples, specific_names, target_dataset, max_samples)
    print(f"[*] 准备处理 {len(selected_samples)} 个样本切片生成 (100% 内存动态后处理)...", flush=True)

    # 加载模型单例
    models = (
        model_loader.get_mol_rec(),
        model_loader.get_unified_obb_det(),
        model_loader.get_text_rec(),
        MarkushEvaluator(),
    )

    t_start = time.time()
    records = []
    pass_cnt = 0

    for idx, s in enumerate(selected_samples, 1):
        s_meta = dict(s)
        s_meta["index"] = idx
        name = s_meta.get("name", "")

        record = process_single_gallery_sample(
            sample_meta=s_meta,
            models=models,
            gallery_img_dir=GALLERY_IMG_DIR,
            local_img_dir=LOCAL_IMG_DIR,
            workspace=WORKSPACE,
            force=force,
            force_model=force_model,
        )
        if not record:
            continue

        records.append(record)
        is_pass = bool(record.get("eval", {}).get("glyph_strict"))
        if is_pass:
            pass_cnt += 1

        status_str = "PASS" if is_pass else "FAIL"
        triage_cat = record.get("triage_category", "Unknown")
        ab = record.get("ablation", {})
        ab_str = f"Raw:{'✓' if ab.get('raw') else '✗'}➔Univ:{'✓' if ab.get('universal') else '✗'}➔OCR:{'✓' if ab.get('final') else '✗'}"
        print(f"[{idx}/{len(selected_samples)}] #{idx} {s_meta.get('dataset')}/{name} -> {status_str} | {triage_cat} [{ab_str}]", flush=True)

        if len(records) % 50 == 0:
            generate_gallery_html(records, GALLERY_DIR / "index.html")
            generate_gallery_html(records, LOCAL_GALLERY_DIR / "index.html")

    # 最终保存并刷新画廊页面
    generate_gallery_html(records, GALLERY_DIR / "index.html")
    generate_gallery_html(records, LOCAL_GALLERY_DIR / "index.html")

    # 统计并打印数据集维度的详细评测汇总
    ds_stats: Dict[str, Dict[str, int]] = {}
    csv_rows: Dict[str, List[Tuple[str, str]]] = {ds: [] for ds in ["journal", "uspto_markush", "ip5"]}
    for r in records:
        d = r.get("dataset", "unknown")
        ds_stats.setdefault(d, {"strict": 0, "total": 0})
        ds_stats[d]["total"] += 1
        if r.get("eval", {}).get("glyph_strict"):
            ds_stats[d]["strict"] += 1
        if d in csv_rows:
            csv_rows[d].append((r["name"], r.get("final_cx", "")))

    print("\n" + "=" * 70, flush=True)
    print("【基准评测数据集 Strict 准确率汇总】", flush=True)
    print("=" * 70, flush=True)
    tot_strict, tot_samples = 0, 0
    for d, st in ds_stats.items():
        s, t = st["strict"], st["total"]
        tot_strict += s
        tot_samples += t
        pct = (s / t * 100) if t > 0 else 0
        print(f"  {d:<15}: Strict = {s}/{t} ({pct:.2f}%)", flush=True)
    tot_pct = (tot_strict / tot_samples * 100) if tot_samples > 0 else 0
    print(f"  {'Total':<15}: Strict = {tot_strict}/{tot_samples} ({tot_pct:.2f}%)", flush=True)
    print("=" * 70, flush=True)

    # 仅在全量或非指定子集模式下导出最新预测至 experiments/eval/{ds}_v3.csv
    if not specific_names and not target_dataset:
        eval_dir = WORKSPACE / "experiments" / "eval"
        eval_dir.mkdir(parents=True, exist_ok=True)
        for ds, rows in csv_rows.items():
            if rows:
                out_csv = eval_dir / f"{ds}_v3.csv"
                with open(out_csv, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    for name, cx in rows:
                        writer.writerow([name, cx])
                print(f"[+] 导出最新评测预测: {out_csv} ({len(rows)} 例)", flush=True)

    elapsed = time.time() - t_start
    print("=" * 70, flush=True)
    print(f"[*] 全量切片画廊构建完成! 共包含 {len(records)} 个样本，耗时: {elapsed:.2f}s", flush=True)
    print(f"[*] 外部周总结画廊: file:///{GALLERY_DIR}/index.html", flush=True)
    print("=" * 70, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Build 4-stage slice analysis gallery with unified chemistry depiction")
    parser.add_argument("--max_samples", type=int, default=0, help="Max samples (0 = all)")
    parser.add_argument("--dataset", type=str, default=None, help="Filter by dataset (journal, uspto_markush, ip5, molrecbench_markush)")
    parser.add_argument("--gt_filename", type=str, default=None, help="Specific GT CSV filename (e.g. gt.csv, gt_tier1.csv)")
    parser.add_argument("--specific", type=str, nargs="+", default=None, help="Specific sample name(s) to process")
    parser.add_argument("--force", action="store_true", help="Force regenerate slices even if cached")
    parser.add_argument("--force_model", action="store_true", help="Force rerun deep learning models (ignore raw model cache)")
    args = parser.parse_args()

    run_stage_analysis_gallery(
        max_samples=args.max_samples,
        target_dataset=args.dataset,
        specific_names=args.specific,
        force=args.force,
        force_model=args.force_model,
        gt_filename=args.gt_filename,
    )


if __name__ == "__main__":
    main()
