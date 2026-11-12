# -*- coding: utf-8 -*-
"""
Assets and Environment Diagnostic CLI subcommand.
"""

from __future__ import annotations

import argparse
from typing import List

from markushreco.core.assets import (
    download_public_asset,
    inspect_all_assets,
    load_assets_manifest,
    resolve_canonical_asset_id,
)


def run_assets_doctor(args: argparse.Namespace) -> int:
    """Run full environment and model asset health check."""
    print("=" * 72)
    print("MarkushReco 模型资产与运行环境健康诊断 (Asset Health Doctor)")
    print("=" * 72)

    info = inspect_all_assets()
    assets = info["assets"]
    packages = info["packages"]

    # 1. 核心专有微调模型 (Core Proprietary)
    print("\n[1/4] 第一档 (Core) - 核心专有微调模型 (必须手动放置):")
    for aid, a in assets.items():
        if a["category"] != "proprietary":
            continue
        status_tag = "[READY]  " if a["ready"] else "[MISSING]"
        size_info = f"({a['actual_size_mb']} MB)" if a["ready"] else f"(期望约 {a['expected_size_mb']} MB)"
        label = a.get("name_zh") or a.get("name", aid)
        print(f"  {status_tag} {label:<40} {size_info}")
        if not a["ready"]:
            print(f"            目标路径: {a['target_display']}")
            print(f"            放置指引: {a['guide']}")

    # 2. 核心开源模型 (Core Public: text_rec_onnx + mol_extract)
    print("\n[2/4] 第一档 (Core) - 轻量核心开源模型 (单图与分子检测必装, ~20MB):")
    for aid, a in assets.items():
        if a["category"] == "proprietary" or a.get("tier") == "doc":
            continue
        status_tag = "[READY]  " if a["ready"] else "[DOWNLOADABLE]"
        size_info = f"({a['actual_size_mb']} MB)" if a["ready"] and a["actual_size_mb"] else ""
        label = a.get("name_zh") or a.get("name", aid)
        print(f"  {status_tag} {label:<40} {size_info}")
        if not a["ready"]:
            print(f"            目标路径: {a['target_display']}")
            print(f"            安装命令: python -m markushreco.cli assets install {aid}")

    # 3. 整页文档扩展模型 (Doc Tier: oxr_layout + mineru_onnx)
    print("\n[3/4] 第二档 (Doc)  - 整页文献与表格解析模型 (可选扩展, 仅 Mode 3 需要):")
    for aid, a in assets.items():
        if a["category"] == "proprietary" or a.get("tier") != "doc":
            continue
        status_tag = "[READY]  " if a["ready"] else "[OPTIONAL]"
        size_info = f"({a['actual_size_mb']} MB)" if a["ready"] and a["actual_size_mb"] else f"(约 {a.get('expected_size_mb', '')} MB)"
        label = a.get("name_zh") or a.get("name", aid)
        print(f"  {status_tag} {label:<40} {size_info}")
        if not a["ready"]:
            print(f"            按需安装: python -m markushreco.cli assets install {aid}")

    # 4. Python 依赖环境与核心运行时组件
    print("\n[4/4] Python 运行环境与源码组件检测:")
    for p in packages:
        is_opt = not p.get("required", True)
        if p["installed"] and p.get("compatible", True):
            status_tag = "[INSTALLED]  "
            ver_info = f"v{p['version']}"
        elif p["installed"]:
            status_tag = "[VERSION ERR]"
            ver_info = f"v{p['version']} ({p.get('version_issue', 'incompatible')})"
        else:
            status_tag = "[OPTIONAL]   " if is_opt else "[MISSING]    "
            ver_info = "(可选未装)" if is_opt else "(未安装)"
        print(f"  {status_tag} {p['package']:<18} {ver_info}")
        if p.get("version_warning"):
            print(f"            提示: {p['version_warning']}")
        if (not p["installed"] or not p.get("compatible", True)) and p.get("install_hint"):
            print(f"            修复提示: {p['install_hint']}")

    for c in info.get("runtime_components", []):
        is_opt = not c.get("required", False)
        status_tag = "[READY]      " if c["ready"] else ("[OPTIONAL]   " if is_opt else "[MISSING]    ")
        label = c.get("name_zh") or c.get("id")
        print(f"  {status_tag} {label:<36} ({c.get('target_display', '')})")
        if not c["ready"] and c.get("error"):
            print(f"            说明: {c['error']}")
        if not c["ready"] and c.get("install_hint"):
            print(f"            修复提示: {c['install_hint']}")

    print("\n" + "-" * 72)
    summary = info["summary"]
    if info["core_ready"] and info["doc_ready"]:
        print("状态摘要: 第一档 (Core) 与第二档 (Doc) 全部模型及依赖已就绪，全套功能可用。")
        return 0
    if info["core_ready"]:
        print("状态摘要: 第一档 (Core) 核心模型与依赖全部就绪！(单分子识别与页面分子提取可正常运作)")
        print("提示: 第二档 (Doc) 整页文献扩展未全部安装；如需运行整页解析 (Mode 3)，可执行:")
        print("      pip install -r requirements-doc.txt && python -m markushreco.cli assets install --tier doc")
        return 0

    incompat_cnt = len(summary.get("incompatible_packages", []))
    comp_cnt = len(summary.get("missing_core_components", []))
    print(f"状态摘要: 核心组件缺失/异常 {len(summary['missing_proprietary'])} 个微调模型, "
          f"{len(summary['missing_core_public'])} 个核心开源组件, "
          f"{len(summary['missing_packages'])} 个缺失依赖包, {incompat_cnt} 个版本不兼容包, "
          f"{comp_cnt} 个核心源码组件。")
    if summary["missing_proprietary"]:
        print("说明: 自研微调模型体积较大且未公开，请手动放置于 experiments/ckpts/。")
    if summary["missing_core_public"]:
        print("说明: 核心开源组件可执行 'python -m markushreco.cli assets install' 一键拉取 (~20MB)。")
    return 1


def run_assets_list(args: argparse.Namespace) -> int:
    """Print registered asset catalog table."""
    info = inspect_all_assets()
    print(f"{'ID':<18} {'档位':<10} {'类型':<12} {'状态':<14} {'大小':<10} {'目标路径'}")
    print("-" * 82)
    for aid, a in info["assets"].items():
        tier_str = "Core(核心)" if a.get("tier") != "doc" else "Doc(可选)"
        cat = "专有微调" if a["category"] == "proprietary" else "开源模型"
        st = "[READY]" if a["ready"] else ("[OPTIONAL]" if a.get("tier") == "doc" else "[MISSING]")
        sz = f"{a['actual_size_mb']} MB" if a["ready"] else "-"
        print(f"{aid:<18} {tier_str:<10} {cat:<12} {st:<14} {sz:<10} {a['target_display']}")
    return 0


def run_assets_install(args: argparse.Namespace) -> int:
    """Install missing open-source models by tier or specified asset IDs."""
    raw_ids = getattr(args, "asset_ids", None) or []
    tier = getattr(args, "tier", "core") or "core"
    if getattr(args, "all", False):
        tier = "all"

    target_ids = list(dict.fromkeys(resolve_canonical_asset_id(aid) for aid in raw_ids))
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})

    if not target_ids:
        info = inspect_all_assets()
        if tier == "core":
            target_ids = [a["id"] for a in info["summary"]["missing_core_public"]]
        elif tier == "doc":
            target_ids = [a["id"] for a in info["summary"]["missing_doc_public"]]
        else:
            target_ids = [a["id"] for a in info["summary"]["missing_public"]]

        if not target_ids:
            print(f"[{tier.upper()} 档位] 所需开源模型资产已全部就绪，无需重复下载。")
            if tier == "core" and info["summary"].get("missing_doc_public"):
                print("提示: 如需额外安装整页文档解析模型 (Mode 3)，请添加参数 '--tier doc' 或 '--all'。")
            return 0

    print(f"正在准备安装以下开源资产 ({tier}): {target_ids}")
    success_count = 0
    for aid in target_ids:
        ainfo = assets.get(aid)
        if not ainfo:
            print(f"[ERROR] 未知资产 ID: {aid}")
            continue
        if ainfo.get("category") == "proprietary":
            print(f"[SKIP] 跳过 '{aid}': 自研微调模型需手动下载放置。")
            continue

        label = ainfo.get("name_zh") or ainfo.get("name", aid)
        print(f"\n正在处理 [{label}] ...")
        try:
            def _cli_progress(data: dict):
                pct = data.get("percent", 0)
                msg = data.get("message", "")
                if pct >= 0:
                    print(f"   [{pct:>3}%] {msg}", flush=True)

            download_public_asset(aid, progress_callback=_cli_progress)
            print(f"[OK] [{aid}] 安装成功。")
            success_count += 1
        except Exception as e:
            print(f"[FAIL] [{aid}] 安装失败: {e}")

    print(f"\n安装完成: 成功 {success_count} / {len(target_ids)}。")
    return 0 if success_count == len(target_ids) else 1


def register_assets_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register 'assets' subcommand parser."""
    p = subparsers.add_parser("assets", help="Manage and inspect MarkushReco model checkpoints and dependencies")
    assets_subs = p.add_subparsers(dest="action")

    p_doc = assets_subs.add_parser("doctor", help="Run full environment and asset health check")
    p_doc.set_defaults(func=run_assets_doctor)

    p_list = assets_subs.add_parser("list", help="List all registered assets and statuses")
    p_list.set_defaults(func=run_assets_list)

    p_inst = assets_subs.add_parser("install", help="Download and install open-source assets (default: core tier)")
    p_inst.add_argument("asset_ids", nargs="*", help="Optional asset IDs to install (default: missing in tier)")
    p_inst.add_argument(
        "--tier",
        choices=["core", "doc", "all"],
        default="core",
        help="Asset tier to install: 'core' (~20MB, default), 'doc' (document models), or 'all'",
    )
    p_inst.add_argument("--all", action="store_true", help="Install all open-source assets across both tiers")
    p_inst.set_defaults(func=run_assets_install)
