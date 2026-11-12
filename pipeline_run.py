# -*- coding: utf-8 -*-
"""
MarkushReco End-to-End Command Line Inference CLI
==============================================
High-accuracy Markush recognition pipeline based on MolScribe-Markush and BracketText-OBB.

Usage Examples:
    # 1. Recognize single image
    python pipeline_run.py -i data/test.png -o output.csv

    # 2. Batch process image directory
    python pipeline_run.py -i data/journal_images/ -o experiments/results.csv --batch_size 4

    # 3. Specify output visualization overlay
    python pipeline_run.py -i data/samples/ -o results.csv --save_vis --vis_dir experiments/vis_output
"""

import os
import sys
import time
import logging
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional

import cv2
import pandas as pd
import yaml
from tqdm import tqdm

# Ensure repository root and external dependencies are resolved
_REPO_ROOT = Path(__file__).resolve().parent

if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=True)

from markushreco.pipeline.markush_pipeline import process_markush_images_to_cxsmiles
from markushreco.pipeline.batch_prefetcher import StreamingBatchLoader
from markushreco.pipeline.cli_utils import (
    SUPPORTED_IMAGE_EXTS,
    collect_images,
    parse_pipeline_args,
    print_cli_summary,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("MarkushRecoCLI")


def load_pipeline_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load pipeline config, prioritizing markushreco.core.config with optional yaml override."""
    if config_path:
        target_path = Path(config_path)
        if target_path.exists():
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                    return data.get("pipeline", data)
            except Exception as e:
                logger.warning(f"Failed to load custom config {target_path}: {e}, falling back to system configuration.")

    # Load production config via markushreco.core.config module
    try:
        from markushreco.core.config import cfg
        return cfg.pipeline.model_dump()
    except Exception as e:
        logger.warning(f"Failed to load config from centralized manager: {e}, using safe defaults.")

    # Single source of truth default configuration via Pydantic schema
    from markushreco.core.config.schemas import PipelineConfig
    return PipelineConfig().model_dump()


def run_pipeline(
    input_images: List[Path],
    output_csv_path: str,
    config: Dict[str, Any],
    batch_size: int = 4,
    vis_dir: Optional[str] = None,
    save_vis: bool = False,
    cache_enabled: bool = True,
):
    """Execute batch end-to-end recognition and save CSV results and visualizations."""
    total_count = len(input_images)
    logger.info(f"==> Starting Markush recognition pipeline, total images to process: {total_count}")
    logger.info(f"==> Model configuration: MolScribe V3 | Repair mode: {config.get('ocr_repair_mode', 'competitive')}")

    if save_vis and vis_dir:
        os.makedirs(vis_dir, exist_ok=True)
        logger.info(f"==> Visualization output directory: {vis_dir}")

    records = []
    success_count = 0
    start_total_time = time.time()

    cache_dir = config.get("cache_dir", "experiments/pred_cache") if cache_enabled else None

    # Asynchronous double-buffered batch prefetch and inference
    loader = StreamingBatchLoader(
        image_sources=input_images,
        image_names=[p.name for p in input_images],
        batch_size=batch_size,
    )
    pbar = tqdm(total=total_count, desc="MarkushReco Progress")
    for batch_start, batch_end, batch_imgs, batch_subnames in loader:
        batch_paths = input_images[batch_start:batch_end]
        valid_pairs = [(img, p) for img, p in zip(batch_imgs, batch_paths) if img is not None]

        for img, p in zip(batch_imgs, batch_paths):
            if img is None:
                logger.warning(f"Failed to read image, skipping: {p}")
                records.append({
                    "image_name": p.name,
                    "image_path": str(p),
                    "cxsmiles": "",
                    "success": False,
                    "error_msg": "Failed to read image file (corrupted or invalid format)",
                    "elapsed_seconds": 0.0
                })

        pbar.update(len(batch_paths))
        if not valid_pairs:
            continue

        batch_imgs_valid = [pair[0] for pair in valid_pairs]
        valid_paths = [pair[1] for pair in valid_pairs]
        batch_t0 = time.time()
        image_names = [p.name for p in valid_paths]

        try:
            cxsmiles_list = process_markush_images_to_cxsmiles(
                original_images=batch_imgs_valid,
                image_names=image_names,
                vis_save_dir=vis_dir if save_vis else None,
                batch_size=len(batch_imgs),
                expand_superatoms=config.get("expand_superatoms"),
                expand_position_variations=config.get("expand_position_variations"),
                connect_position_variations=config.get("connect_position_variations"),
                prune_placeholders=config.get("prune_placeholders"),
                include_occupied_ring_atoms=config.get("include_occupied_ring_atoms"),
                filter_noise_fragments=config.get("filter_noise_fragments"),
                ocr_repair_mode=config.get("ocr_repair_mode"),
                dedup_coincident_atoms=config.get("dedup_coincident_atoms"),
                normalize_explicit_hydrogen=config.get("normalize_explicit_hydrogen"),
                dedup_thr_px=config.get("dedup_thr_px"),
                b_as_element=config.get("b_as_element"),
                cache_dir=cache_dir,
                cache_key="cli_run" if cache_enabled else None,
                correction_preset=config.get("correction_preset"),
            )
            batch_elapsed = (time.time() - batch_t0) / len(batch_imgs_valid)

            for p, cxsmi in zip(valid_paths, cxsmiles_list):
                is_ok = bool(cxsmi and str(cxsmi).strip())
                if is_ok:
                    success_count += 1
                records.append({
                    "image_name": p.name,
                    "image_path": str(p),
                    "cxsmiles": cxsmi if cxsmi else "",
                    "success": is_ok,
                    "error_msg": "" if is_ok else "Empty CXSMILES generated",
                    "elapsed_seconds": round(batch_elapsed, 4)
                })

        except Exception as e:
            logger.error(f"Batch inference exception: {e}")
            for p in valid_paths:
                records.append({
                    "image_name": p.name,
                    "image_path": str(p),
                    "cxsmiles": "",
                    "success": False,
                    "error_msg": str(e),
                    "elapsed_seconds": round(time.time() - batch_t0, 4)
                })

    pbar.close()

    # Save final results CSV
    out_dir = Path(output_csv_path).parent
    if out_dir and not out_dir.exists():
        out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(records)
    df.to_csv(output_csv_path, index=False, encoding="utf-8-sig")

    total_time = time.time() - start_total_time
    print_cli_summary(
        total_count=total_count,
        success_count=success_count,
        total_time=total_time,
        output_csv_path=output_csv_path,
        save_vis=save_vis,
        vis_dir=vis_dir,
    )


def main():
    args = parse_pipeline_args()

    # 1. Load configuration
    config = load_pipeline_config(args.config)

    # 2. CLI arguments override config
    if args.eval_mode:
        config["connect_position_variations"] = False
        config["prune_placeholders"] = False
        config["include_occupied_ring_atoms"] = True
        config["expand_superatoms"] = False
        logger.info("==> [Evaluation Mode Activated] Enforcing benchmark evaluation specs (aligned with IP5/USPTO/Journal)")
    if args.batch_size is not None:
        config["batch_size"] = args.batch_size
    if args.device is not None:
        config["device"] = args.device
    if getattr(args, "correction_preset", None) is not None:
        config["correction_preset"] = args.correction_preset
        logger.info(f"==> [Ablation Preset Activated] Multimodal correction preset: {args.correction_preset}")

    # 0. Fail-fast core dependency verification before touching inputs or checkpoints
    try:
        from markushreco.core.dependency_check import ensure_core_dependencies

        ensure_core_dependencies()
    except Exception as dep_err:
        logger.error(f"Startup aborted due to unmet core dependencies:\n{dep_err}")
        sys.exit(1)

    # 3. Collect input images
    try:
        images = collect_images(args.input)
    except Exception as e:
        logger.error(f"Failed to read input: {e}")
        sys.exit(1)

    # 4. Run pipeline
    run_pipeline(
        input_images=images,
        output_csv_path=args.output,
        config=config,
        batch_size=config.get("batch_size", 4),
        vis_dir=args.vis_dir,
        save_vis=args.save_vis,
        cache_enabled=not args.no_cache,
    )


if __name__ == "__main__":
    main()
