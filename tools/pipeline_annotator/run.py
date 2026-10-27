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

    uvicorn.run("tools.pipeline_annotator.backend.app:app", host=host, port=port, reload=args.reload)


if __name__ == "__main__":
    main()
