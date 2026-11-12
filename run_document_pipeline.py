# -*- coding: utf-8 -*-
"""End-to-End Document-to-Markush Pipeline CLI Runner.

Executes the complete multi-stage pipeline:
  1. PreprocessStage (DocParsing layout extraction & molecular slicing)
  2. MolStage (Markush OCSR with topology & CXSMILES generation)
  3. OcrStage (Text OCR, error correction & semantic text entity classification)
  4. RelationStage (50D topological feature scoring & Hungarian coreference)
  5. SubstituentStage (LLM/Rule substituent extraction & RDKit compound assembly)
  6. DocumentHtmlVisualizer (multi-stage visual image exports & interactive HTML dashboard)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import List

# Ensure markushreco is importable
repo_root = Path(__file__).resolve().parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from markushreco.core.utils.system_limits import apply_system_resource_limits
from markushreco.pipeline.document.pipeline import DocumentMarkushPipeline

apply_system_resource_limits()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("run_document_pipeline")


def _json_default(obj):
    if hasattr(obj, "item"):
        return obj.item()
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, (int, float, str, bool)):
        return obj
    return str(obj)


def run_single_image(
    pipeline: DocumentMarkushPipeline,
    image_path: Path,
    vis_dir: Path,
    output_dir: Path,
) -> dict:
    log.info("=" * 70)
    log.info("Processing: %s", image_path.name)
    log.info("=" * 70)

    t0 = time.time()
    result = pipeline.run(
        image=image_path,
        meta={"image_name": image_path.name, "image_path": str(image_path)},
        vis_save_dir=vis_dir,
    )
    total_sec = time.time() - t0

    res_dict = result.to_dict()
    res_dict["image_name"] = image_path.name
    res_dict["total_time_seconds"] = round(total_sec, 3)

    # Save JSON result
    out_json = output_dir / f"{image_path.stem}_result.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res_dict, f, default=_json_default, ensure_ascii=False, indent=2)

    log.info("Results Summary for %s:", image_path.name)
    log.info("  - Success:            %s", res_dict.get("success"))
    log.info("  - Scaffold CXSMILES:  %s", res_dict.get("scaffold_cxsmiles") or "None")
    log.info("  - Molecules Detected: %d", len(res_dict.get("mol_results", [])))
    log.info("  - Text Blocks / IDs:  %d", len(res_dict.get("text_boxes", [])))
    log.info("  - Coreference Links:  %d", len(res_dict.get("coref_links", [])))
    log.info("  - Compounds Assembled:%d", res_dict.get("num_compounds", 0))
    log.info("  - Total Time:         %.3f s", total_sec)
    if result.vis_html_path:
        log.info("  - HTML Report:        %s", result.vis_html_path)

    return res_dict


def main():
    parser = argparse.ArgumentParser(description="Run Document-to-Markush Pipeline")
    parser.add_argument(
        "--image",
        type=str,
        default="data/benchmark/jmc_annotated/JMC_2024_03_1758-1782_05_02.png",
        help="Path to an image file or a directory containing images",
    )
    parser.add_argument(
        "--vis_dir",
        type=str,
        default="outputs/visualizations",
        help="Directory to save visual images and HTML reports",
    )
    parser.add_argument(
        "--output_dir",
        type=str,
        default="outputs/results",
        help="Directory to save JSON extraction results",
    )
    args = parser.parse_args()

    vis_dir = Path(args.vis_dir)
    vis_dir.mkdir(parents=True, exist_ok=True)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    input_path = Path(args.image)
    if input_path.is_file():
        image_files = [input_path]
    elif input_path.is_dir():
        image_files = sorted(
            [p for p in input_path.glob("*.png")] + [p for p in input_path.glob("*.jpg")]
        )
    else:
        log.error("Input path does not exist: %s", input_path)
        sys.exit(1)

    log.info("Found %d image(s) to process.", len(image_files))

    try:
        from markushreco.core.dependency_check import ensure_core_dependencies

        ensure_core_dependencies()
    except Exception as dep_err:
        log.error("Startup aborted due to unmet core dependencies:\n%s", dep_err)
        sys.exit(1)

    all_results = []
    with DocumentMarkushPipeline() as pipeline:
        for img_p in image_files:
            try:
                r = run_single_image(pipeline, img_p, vis_dir, out_dir)
                all_results.append(r)
            except Exception as e:
                log.exception("Error processing image %s: %s", img_p.name, e)

    # Save summary
    summary_path = out_dir / "pipeline_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, default=_json_default, ensure_ascii=False, indent=2)

    log.info("=" * 70)
    log.info("All images completed. Summary written to %s", summary_path)
    log.info("=" * 70)


if __name__ == "__main__":
    main()
