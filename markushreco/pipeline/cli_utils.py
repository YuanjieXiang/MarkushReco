# -*- coding: utf-8 -*-
"""Pipeline CLI Utility Functions Module.

Handles CLI argument parsing, image path collection, and inference summary printing.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


def collect_images(input_path_str: str) -> List[Path]:
    """Resolve input path and collect all valid image files for processing."""
    input_path = Path(input_path_str)
    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")

    if input_path.is_file():
        if input_path.suffix.lower() in SUPPORTED_IMAGE_EXTS:
            return [input_path]
        raise ValueError(f"Unsupported image file format: {input_path.suffix}")

    images = []
    for ext in SUPPORTED_IMAGE_EXTS:
        images.extend(input_path.glob(f"*{ext}"))
        images.extend(input_path.glob(f"*{ext.upper()}"))

    images = sorted(list(set(images)))
    if not images:
        raise ValueError(f"No supported image files found in specified directory: {input_path}")
    return images


def print_cli_summary(
    total_count: int,
    success_count: int,
    total_time: float,
    output_csv_path: str,
    save_vis: bool = False,
    vis_dir: Optional[str] = None,
) -> None:
    """Print execution summary statistics after CLI pipeline completion."""
    avg_speed = total_time / max(1, total_count)
    print("\n" + "=" * 65)
    print("                MarkushReco Execution Summary")
    print("=" * 65)
    print(f"  • Total Images Processed: {total_count}")
    print(f"  • Successful:             {success_count} ({success_count / max(1, total_count) * 100:.1f}%)")
    print(f"  • Failed/Empty:           {total_count - success_count}")
    print(f"  • Total Time:             {total_time:.2f} s")
    print(f"  • Average Speed:          {avg_speed:.3f} s/image")
    print(f"  • Output CSV Path:        {Path(output_csv_path).resolve()}")
    if save_vis and vis_dir:
        print(f"  • Visualization Dir:      {Path(vis_dir).resolve()}")
    print("=" * 65 + "\n")


def parse_pipeline_args() -> argparse.Namespace:
    """Parse command line arguments for pipeline_run.py."""
    parser = argparse.ArgumentParser(
        description="MarkushReco: End-to-End Markush Chemical Structure Recognition CLI (V3 Engine)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-i", "--input",
        type=str,
        required=True,
        help="Input image file path or directory containing target images"
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default="experiments/runs/predict/predictions.csv",
        help="Path to save prediction CSV (default: experiments/runs/predict/predictions.csv)"
    )
    parser.add_argument(
        "-c", "--config",
        type=str,
        default=None,
        help="Path to pipeline configuration YAML (default: configs/pipeline.yaml)"
    )
    parser.add_argument(
        "--batch_size",
        type=int,
        default=None,
        help="Batch size for inference (default per config, typically 4)"
    )
    parser.add_argument(
        "--device",
        type=str,
        choices=["cuda", "cpu"],
        default=None,
        help="Inference compute device ('cuda' or 'cpu', default per config)"
    )
    parser.add_argument(
        "--save_vis",
        action="store_true",
        help="Whether to save diagnostic overlay visualization images"
    )
    parser.add_argument(
        "--vis_dir",
        type=str,
        default="experiments/runs/predict/vis",
        help="Directory for saving visualization outputs (default: experiments/runs/predict/vis)"
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable prediction disk cache (force recomputation on every run)"
    )
    parser.add_argument(
        "--eval_mode", "--benchmark",
        action="store_true",
        help="Enable public benchmark specification (aligned with IP5/USPTO/Journal GT: retain placeholders, full ring mapping, unexpanded abbreviations)"
    )
    parser.add_argument(
        "--correction_preset",
        type=str,
        choices=["baseline", "wavy_only", "ocr_only", "full"],
        default=None,
        help="Ablation experiment preset for multimodal corrections (baseline, wavy_only, ocr_only, full)"
    )
    return parser.parse_args()
