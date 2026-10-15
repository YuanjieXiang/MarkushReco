"""
MarkushReco 端到端命令行推理工具 (End-to-End CLI)
==============================================
基于马库什专用拓扑模型 MolScribe-Markush 与分子文本/括号定向检测器 BracketText-OBB 的高精度 Markush 结构识别流水线。

使用示例:
    # 1. 识别单张图片
    python pipeline_run.py -i data/test.png -o output.csv

    # 2. 批量处理图片目录
    python pipeline_run.py -i data/journal_images/ -o experiments/results.csv --batch_size 4

    # 3. 指定输出可视化叠加图
    python pipeline_run.py -i data/samples/ -o results.csv --save_vis --vis_dir experiments/vis_output
"""

import os
import sys
import time
import argparse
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

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("MarkushRecoCLI")


SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}


def load_pipeline_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """加载 Pipeline 配置文件，优先使用 markushreco.core.config 统一配置中心，支持外部 yaml 覆盖。"""
    if config_path:
        target_path = Path(config_path)
        if target_path.exists():
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                    return data.get("pipeline", data)
            except Exception as e:
                logger.warning(f"加载自定义配置文件 {target_path} 失败: {e}，将回退到系统配置。")

    # 统一通过 markushreco.core.config 模块加载生产级配置
    try:
        from markushreco.core.config import cfg
        return cfg.pipeline.model_dump()
    except Exception as e:
        logger.warning(f"从统一配置管理器加载配置失败: {e}，将使用内置安全默认配置。")

    # 内置 V3 最佳默认配置
    return {
        "device": "cuda",
        "batch_size": 4,
        "ocr_repair_mode": "competitive",
        "dedup_coincident_atoms": True,
        "dedup_thr_px": 2.0,
        "normalize_explicit_hydrogen": True,
        "expand_superatoms": False,
        "expand_position_variations": True,
        "filter_noise_fragments": True,
        "b_as_element": False,
        "cache_dir": "experiments/pred_cache",
        "cache_enabled": True,
    }


def collect_images(input_path_str: str) -> List[Path]:
    """解析输入路径，收集待处理的全部合法图像文件。"""
    input_path = Path(input_path_str)
    if not input_path.exists():
        raise FileNotFoundError(f"输入路径不存在: {input_path}")

    if input_path.is_file():
        if input_path.suffix.lower() in SUPPORTED_IMAGE_EXTS:
            return [input_path]
        else:
            raise ValueError(f"不支持的图像文件格式: {input_path.suffix}")

    # 目录模式：遍历目录下所有支持的图片格式
    images = []
    for ext in SUPPORTED_IMAGE_EXTS:
        images.extend(input_path.glob(f"*{ext}"))
        images.extend(input_path.glob(f"*{ext.upper()}"))

    # 按文件名自然排序
    images = sorted(list(set(images)))
    if not images:
        raise ValueError(f"指定目录下未找到支持的图像文件: {input_path}")
    return images


def run_pipeline(
    input_images: List[Path],
    output_csv_path: str,
    config: Dict[str, Any],
    batch_size: int = 4,
    vis_dir: Optional[str] = None,
    save_vis: bool = False,
    cache_enabled: bool = True,
):
    """驱动批处理端到端识别并保存 CSV 结果与可视化图像。"""
    total_count = len(input_images)
    logger.info(f"==> 开始执行 Markush 结构识别流水线，待处理图像数量: {total_count}")
    logger.info(f"==> 模型配置: MolScribe V3 | 修复模式: {config.get('ocr_repair_mode', 'competitive')}")

    if save_vis and vis_dir:
        os.makedirs(vis_dir, exist_ok=True)
        logger.info(f"==> 可视化图像输出目录: {vis_dir}")

    records = []
    success_count = 0
    start_total_time = time.time()

    cache_dir = config.get("cache_dir", "experiments/pred_cache") if cache_enabled else None

    # 分批加载与推理
    for batch_start in tqdm(range(0, total_count, batch_size), desc="MarkushReco 推理进度"):
        batch_paths = input_images[batch_start : batch_start + batch_size]
        batch_imgs = []
        valid_paths = []

        for p in batch_paths:
            img = cv2.imread(str(p))
            if img is not None:
                batch_imgs.append(img)
                valid_paths.append(p)
            else:
                logger.warning(f"读取图像失败，跳过: {p}")
                records.append({
                    "image_name": p.name,
                    "image_path": str(p),
                    "cxsmiles": "",
                    "success": False,
                    "error_msg": "Failed to read image file (corrupted or invalid format)",
                    "elapsed_seconds": 0.0
                })

        if not batch_imgs:
            continue

        batch_t0 = time.time()
        image_names = [p.stem for p in valid_paths]

        try:
            cxsmiles_list = process_markush_images_to_cxsmiles(
                original_images=batch_imgs,
                image_names=image_names,
                vis_save_dir=vis_dir if save_vis else None,
                batch_size=len(batch_imgs),
                expand_superatoms=config.get("expand_superatoms", False),
                filter_noise_fragments=config.get("filter_noise_fragments", True),
                ocr_repair_mode=config.get("ocr_repair_mode", "competitive"),
                dedup_coincident_atoms=config.get("dedup_coincident_atoms", True),
                normalize_explicit_hydrogen=config.get("normalize_explicit_hydrogen", True),
                dedup_thr_px=config.get("dedup_thr_px", 2.0),
                b_as_element=config.get("b_as_element", False),
                cache_dir=cache_dir,
                cache_key="cli_run"
            )
            batch_elapsed = (time.time() - batch_t0) / len(batch_imgs)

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
            logger.error(f"批次推理异常: {e}")
            for p in valid_paths:
                records.append({
                    "image_name": p.name,
                    "image_path": str(p),
                    "cxsmiles": "",
                    "success": False,
                    "error_msg": str(e),
                    "elapsed_seconds": round(time.time() - batch_t0, 4)
                })

    # 保存最终结果 CSV
    out_dir = Path(output_csv_path).parent
    if out_dir and not out_dir.exists():
        out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(records)
    df.to_csv(output_csv_path, index=False, encoding="utf-8-sig")

    total_time = time.time() - start_total_time
    avg_speed = total_time / max(1, total_count)

    # 打印最终统计摘要
    print("\n" + "=" * 65)
    print("                MarkushReco 推理完成摘要")
    print("=" * 65)
    print(f"  • 总处理图像数:   {total_count}")
    print(f"  • 成功识别数:     {success_count} ({success_count / max(1, total_count) * 100:.1f}%)")
    print(f"  • 失败/空预测数:  {total_count - success_count}")
    print(f"  • 总耗时:         {total_time:.2f} 秒")
    print(f"  • 单图平均耗时:   {avg_speed:.3f} 秒/图")
    print(f"  • 结果输出路径:   {Path(output_csv_path).resolve()}")
    if save_vis and vis_dir:
        print(f"  • 可视化目录:     {Path(vis_dir).resolve()}")
    print("=" * 65 + "\n")


def parse_args():
    parser = argparse.ArgumentParser(
        description="MarkushReco: 端到端 Markush 化学结构识别命令行工具 (V3 引擎)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-i", "--input",
        type=str,
        required=True,
        help="输入图像文件路径或包含待处理图像的目录路径"
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default="experiments/runs/predict/predictions.csv",
        help="识别结果保存的 CSV 文件路径 (默认: experiments/runs/predict/predictions.csv)"
    )
    parser.add_argument(
        "-c", "--config",
        type=str,
        default=None,
        help="配置文件路径 (默认使用 configs/pipeline.yaml)"
    )
    parser.add_argument(
        "--batch_size",
        type=int,
        default=None,
        help="批量推理大小 (默认遵循配置文件，通常为 4)"
    )
    parser.add_argument(
        "--device",
        type=str,
        choices=["cuda", "cpu"],
        default=None,
        help="计算设备 (cuda 或 cpu，默认遵循配置)"
    )
    parser.add_argument(
        "--save_vis",
        action="store_true",
        help="是否保存阶段可视化叠加结果图"
    )
    parser.add_argument(
        "--vis_dir",
        type=str,
        default="experiments/runs/predict/vis",
        help="可视化图像保存目录 (仅当开启 --save_vis 时有效，默认: experiments/runs/predict/vis)"
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="禁用预测结果磁盘缓存 (强制每次重新推理)"
    )

    return parser.parse_args()


def main():
    args = parse_args()

    # 1. 载入配置
    config = load_pipeline_config(args.config)

    # 2. CLI 参数覆写配置
    if args.batch_size is not None:
        config["batch_size"] = args.batch_size
    if args.device is not None:
        config["device"] = args.device

    # 3. 收集图片
    try:
        images = collect_images(args.input)
    except Exception as e:
        logger.error(f"读取输入失败: {e}")
        sys.exit(1)

    # 4. 执行流水线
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
