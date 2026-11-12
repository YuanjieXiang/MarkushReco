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
    print("=" * 70)
    print("MarkushReco 模型资产与运行环境健康诊断 (Asset Health Doctor)")
    print("=" * 70)

    info = inspect_all_assets()
    assets = info["assets"]
    packages = info["packages"]

    # 1. 核心专有微调模型
    print("\n[1/3] 核心专有微调模型 (必须手动放置):")
    for aid, a in assets.items():
        if a["category"] != "proprietary":
            continue
        status_tag = "[FALLBACK]" if a.get("using_fallback") else ("[READY]  " if a["ready"] else "[MISSING]")
        size_info = f"({a['actual_size_mb']} MB)" if a["ready"] else f"(期望约 {a['expected_size_mb']} MB)"
        label = a.get("name_zh") or a.get("name", aid)
        print(f"  {status_tag} {label:<36} {size_info}")
        if a.get("using_fallback"):
            print(f"            配置路径: {a['target_display']} (未找到)")
            print(f"            实际回退: {a.get('actual_display') or a['actual_path']}")
        elif not a["ready"]:
            print(f"            目标路径: {a['target_display']}")
            print(f"            放置指引: {a['guide']}")

    # 2. 开源公共模型与识别引擎
    print("\n[2/3] 开源公共模型与识别引擎 (支持自动下载):")
    for aid, a in assets.items():
        if a["category"] == "proprietary":
            continue
        status_tag = "[FALLBACK]" if a.get("using_fallback") else ("[READY]  " if a["ready"] else "[DOWNLOADABLE]")
        size_info = f"({a['actual_size_mb']} MB)" if a["ready"] and a["actual_size_mb"] else ""
        label = a.get("name_zh") or a.get("name", aid)
        print(f"  {status_tag} {label:<36} {size_info}")
        if a.get("using_fallback"):
            print(f"            配置路径: {a['target_display']} (未找到)")
            print(f"            实际回退: {a.get('actual_display') or a['actual_path']}")
        elif not a["ready"]:
            print(f"            目标路径: {a['target_display']}")
            print(f"            安装命令: python -m markushreco.cli assets install {aid}")

    # 3. 关键 Python 依赖环境
    print("\n[3/3] 核心 Python 环境依赖检测:")
    for p in packages:
        status_tag = "[INSTALLED]" if p["installed"] else "[MISSING]  "
        ver_info = f"v{p['version']}" if p["installed"] else "(未安装)"
        print(f"  {status_tag} {p['package']:<16} {ver_info:<12}")
        if not p["installed"]:
            print(f"            安装命令: {p['install_hint']}")

    print("\n" + "-" * 70)
    summary = info["summary"]
    fallback_cnt = len(summary.get("fallback_assets", []))
    if info["all_ready"]:
        if fallback_cnt:
            print(f"所有模型权重和 Python 依赖可用 (其中 {fallback_cnt} 项通过备选路径回退加载，建议核对 configs/models.yaml)。")
        else:
            print("所有模型权重和 Python 依赖全部就绪，流水线可正常运作。")
        return 0
    else:
        print(f"状态摘要: 缺失 {len(summary['missing_proprietary'])} 个微调模型, "
              f"{len(summary['missing_public'])} 个开源组件, {len(summary['missing_packages'])} 个环境包。")
        if summary["missing_proprietary"]:
            print("说明: 自研微调模型体积较大且未公开，请手动放置于 experiments/ckpts/。")
        if summary["missing_public"]:
            print("说明: 开源组件可执行 'python -m markushreco.cli assets install' 一键拉取。")
        return 1


def run_assets_list(args: argparse.Namespace) -> int:
    """Print registered asset catalog table."""
    info = inspect_all_assets()
    print(f"{'ID':<18} {'类型':<14} {'状态':<14} {'大小':<10} {'目标路径'}")
    print("-" * 75)
    for aid, a in info["assets"].items():
        cat = "专有微调" if a["category"] == "proprietary" else "开源模型"
        st = "[FALLBACK]" if a.get("using_fallback") else ("[READY]" if a["ready"] else "[MISSING]")
        sz = f"{a['actual_size_mb']} MB" if a["ready"] else "-"
        path_disp = f"{a['target_display']} -> {a.get('actual_display') or a['actual_path']}" if a.get("using_fallback") else a["target_display"]
        print(f"{aid:<18} {cat:<14} {st:<14} {sz:<10} {path_disp}")
    return 0


def run_assets_install(args: argparse.Namespace) -> int:
    """Install missing open-source models or specified assets."""
    raw_ids = args.asset_ids or []
    target_ids = list(dict.fromkeys(resolve_canonical_asset_id(aid) for aid in raw_ids))
    manifest = load_assets_manifest()
    assets = manifest.get("assets", {})

    if not target_ids:
        info = inspect_all_assets()
        target_ids = [a["id"] for a in info["summary"]["missing_public"]]
        if not target_ids:
            print("所有开源模型资产已就绪，无需重复下载。")
            return 0

    print(f"正在准备安装以下开源资产: {target_ids}")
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

    p_inst = assets_subs.add_parser("install", help="Download and install open-source assets")
    p_inst.add_argument("asset_ids", nargs="*", help="Optional asset IDs to install (default: all missing)")
    p_inst.set_defaults(func=run_assets_install)
