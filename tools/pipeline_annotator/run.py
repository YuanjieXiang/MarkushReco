# -*- coding: utf-8 -*-
"""
Pipeline Annotator Launcher.

Supports LAN accessibility, automatic browser opening for localhost,
and clear console display of LAN IP and operator passcode.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
import uvicorn

# 注入项目根目录到 Python 搜索路径
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 注入外部 MolScribe (dynamic resolver)
from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=False)

from tools.pipeline_annotator.backend.auth import auth_manager, DEFAULT_OPERATOR_PASSWORD


def get_lan_ip() -> str:
    """Detect LAN IPv4 address of the local machine."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        # Connect to a non-routable address to probe outbound interface IP
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def setup_shutdown_handler():
    """
    Register dual-mode graceful & forceful shutdown handlers across platforms:
    - 1st Ctrl+C: Request graceful shutdown, clean memory, cancel active streaming SSE, and release port.
    - 2nd Ctrl+C: Immediate forceful termination without hanging.
    - Watchdog: 3.0s safety timer ensures unhangable exit even on obstinate threads.
    """
    press_count = 0
    lock = threading.Lock()

    def handle_signal(sig_name: str = ""):
        nonlocal press_count
        with lock:
            press_count += 1
            current = press_count

        if current >= 2:
            print("\n🚨 [强制退出] 收到多次退出信号，正在立即强行终止进程！", flush=True)
            os._exit(0)

        print("\n🛑 [退出中] 正在安全停止流水线工作台 (释放显存、终止后台任务并释放端口)...", flush=True)
        print("💡 提示: 再次按下 Ctrl+C 可立即强行退出。", flush=True)

        def _watchdog():
            time.sleep(3.0)
            print("\n⏱️  [超时保护] 平滑关机超时 (3s)，正在执行安全强制终止...", flush=True)
            os._exit(0)

        threading.Thread(target=_watchdog, daemon=True, name="shutdown_watchdog").start()

    import signal
    signal.signal(signal.SIGINT, lambda s, f: handle_signal("SIGINT"))
    signal.signal(signal.SIGTERM, lambda s, f: handle_signal("SIGTERM"))
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, lambda s, f: handle_signal("SIGBREAK"))

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            HandlerRoutine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

            def _win_ctrl_handler(ctrl_type):
                if ctrl_type in (0, 1, 2):  # 0: CTRL_C, 1: CTRL_BREAK, 2: CTRL_CLOSE
                    handle_signal(f"win_ctrl_{ctrl_type}")
                    return False
                return False

            _cb = HandlerRoutine(_win_ctrl_handler)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(_cb, True)
            setup_shutdown_handler._win_cb = _cb
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="Start MarkushReco Pipeline Annotator Workbench")
    parser.add_argument("--host", default="0.0.0.0", help="Binding host (e.g. 0.0.0.0 for LAN, 127.0.0.1 for local only)")
    parser.add_argument("--port", type=int, default=8788, help="Server port (default 8788)")
    parser.add_argument("--password", default=None, help="LAN operator passcode (default env ANNOTATOR_PASSWORD or markush2026)")
    parser.add_argument("--allowed-subnets", default=None, help="Comma-separated lab subnets, wildcards, or IPs (e.g. '10.32.20.*', '192.168.1.0/24')")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically launch default browser")
    parser.add_argument("--clean-cache", action="store_true", help="Wipe all historical session caches and start with clean slate")
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload for development")
    args = parser.parse_args()

    if args.clean_cache:
        from tools.pipeline_annotator.backend.cache_lifecycle import purge_all_cache
        cache_dir = PROJECT_ROOT / "tools" / "pipeline_annotator" / "cache"
        res = purge_all_cache(cache_dir)
        print(f"🧹 已安全清空历史缓存 (释放 {res.get('freed_mb', 0)} MB)，以全新空白工作台启动。")

    port = int(os.environ.get("PORT", args.port))
    host = os.environ.get("ANNOTATOR_HOST", args.host)
    if args.password:
        auth_manager.password = args.password
    if args.allowed_subnets:
        auth_manager.set_allowed_subnets(args.allowed_subnets)

    lan_ip = get_lan_ip()
    local_url = f"http://127.0.0.1:{port}"
    lan_url = f"http://{lan_ip}:{port}" if (host != "127.0.0.1" and lan_ip != "127.0.0.1") else None

    print(f"============================================================")
    print(f"🚀 MarkushReco 交互式自动标注与流水线工作台 (Pipeline Annotator)")
    print(f"💻 本机访问 (免密直接编辑): {local_url}")
    if lan_url:
        print(f"🌐 局域网访问: {lan_url}")
    print(f"🔑 局域网操作者密码: {auth_manager.password}")
    allowed_summary = auth_manager.get_allowed_subnets_summary()
    if allowed_summary:
        print(f"🛡️  实验室白名单网段: {allowed_summary} (非白名单 IP 严禁连接)")
    else:
        print(f"🛡️  网段访问规则: 局域网开放访问 (可通过 --allowed-subnets 设置实验室白名单)")
    print(f"🔒 模式: 本机自动最高权限 | 局域网访客免密只读 | 单人操作者独占")
    
    # 启动前强制校验核心运行依赖 (缺失/不兼容直接阻止启动)
    try:
        from markushreco.core.dependency_check import ensure_core_dependencies

        ensure_core_dependencies()
    except Exception as dep_err:
        print("=" * 72, file=sys.stderr)
        print("[启动阻止] 核心运行依赖未就绪，应用拒绝启动!", file=sys.stderr)
        print(str(dep_err), file=sys.stderr)
        print("=" * 72, file=sys.stderr)
        sys.exit(1)

    # 启动前资产与模型体检
    try:
        from markushreco.core.assets import inspect_all_assets
        d_res = inspect_all_assets()
        d_sum = d_res["summary"]
        if d_res["all_ready"]:
            print("资产就绪状态: 所有自研微调模型、开源组件与 Python 依赖就绪")
        else:
            if d_sum["missing_proprietary"]:
                print(f"资产就绪状态: 缺失 {len(d_sum['missing_proprietary'])} 个自研微调模型:")
                for m in d_sum["missing_proprietary"]:
                    print(f"  [MISSING] {m['name']} -> {m['target_display']}")
                print("  说明: 请将微调权重放置于上述路径，否则分子拓扑识别阶段将无法运行。")
            if d_sum["missing_public"]:
                print(f"资产就绪状态: {len(d_sum['missing_public'])} 个开源组件待安装 (支持前端资源栏一键安装或执行 CLI):")
                for m in d_sum["missing_public"]:
                    print(f"  [DOWNLOADABLE] {m['name']} -> {m['target_display']}")
    except Exception as e:
        print(f"资产就绪状态: 无法完成快速体检 ({e})")
    print(f"============================================================")

    # 待服务端口就绪后再自动打开浏览器，避免首次打开欢迎界面时后端尚未完成绑定导致历史会话列表为空
    if not args.no_browser:
        def _open_browser_when_ready():
            for _ in range(30):
                try:
                    with urllib.request.urlopen(f"{local_url}/api/auth/status", timeout=0.5) as resp:
                        if resp.status == 200:
                            break
                except Exception:
                    time.sleep(0.15)
            try:
                webbrowser.open(local_url)
            except Exception:
                pass

        threading.Thread(target=_open_browser_when_ready, daemon=True).start()

    setup_shutdown_handler()

    uvicorn.run(
        "tools.pipeline_annotator.backend.app:app",
        host=host,
        port=port,
        reload=args.reload,
        timeout_graceful_shutdown=1.5,
        timeout_keep_alive=2,
        log_level="info",
    )


if __name__ == "__main__":
    main()
