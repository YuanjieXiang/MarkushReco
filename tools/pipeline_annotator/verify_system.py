#!/usr/bin/env python3
"""
MarkushReco Pipeline Annotator — System Verification & Automated Health Check Suite
Executes both Backend Contract Tests and Playwright Headless Chromium E2E UI Inspections.
Generates an executive ASCII terminal summary and outputs a structured JSON report.
"""

import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

# Ensure utf-8 stdout on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ANNOTATOR_DIR = Path(__file__).resolve().parent
TESTS_DIR = ANNOTATOR_DIR / "tests"
REPORT_PATH = TESTS_DIR / "test_report.json"
SCREENSHOTS_DIR = TESTS_DIR / "e2e_screenshots"

# Add project root to sys.path
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def run_backend_contract_tests() -> Dict[str, Any]:
    """Runs backend contract pytest tests and returns parsed results."""
    contract_test_file = TESTS_DIR / "test_backend_contract.py"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(contract_test_file),
        "-v",
        "--tb=short",
    ]

    start_time = time.time()
    proc = subprocess.run(
        cmd,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    duration = round(time.time() - start_time, 2)

    passed = proc.returncode == 0
    stdout = proc.stdout

    # Parse individual tests from pytest verbose output
    tests: List[Dict[str, Any]] = []
    for line in stdout.splitlines():
        if "::" in line and ("PASSED" in line or "FAILED" in line):
            parts = line.split()
            test_name = parts[0].split("::")[-1]
            status = "PASSED" if "PASSED" in line else "FAILED"
            tests.append({
                "test": test_name,
                "status": status,
            })

    return {
        "success": passed,
        "duration": duration,
        "tests": tests,
        "raw_output": stdout,
        "error": proc.stderr if not passed else None,
    }


def run_e2e_ui_tests() -> Dict[str, Any]:
    """Runs the full Playwright E2E UI test inspection suite."""
    try:
        from tools.pipeline_annotator.tests.test_e2e_ui import run_e2e_inspection
        return run_e2e_inspection(headless=True, screenshots_dir=SCREENSHOTS_DIR)
    except ImportError as e:
        return {
            "success": False,
            "error": f"Playwright not installed in environment: {e}",
            "journeys": [],
            "console_errors": [],
            "page_errors": [str(e)],
            "screenshots": [],
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "journeys": [],
            "console_errors": [],
            "page_errors": [str(e)],
            "screenshots": [],
        }


def print_banner():
    print("\n" + "=" * 78)
    print(" 🧪  MarkushReco Pipeline Annotator — 全自动端到端健康巡检系统")
    print("=" * 78)
    print(f" • 运行时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f" • 操作系统: {platform.system()} {platform.release()} ({platform.machine()})")
    print(f" • Python环境: {sys.executable}")
    print(f" • 检查引擎: Playwright Headless Chromium + Pytest Suite")
    print("-" * 78)


def print_contract_results(contract_res: Dict[str, Any]):
    print("\n[Part 1] 后端契约与数据模型隔离性验证 (Backend Contract Tests):")
    print("┌─────────────────────────────────────────────────────────────┬───────────┐")
    print("│ 测试项                                                      │ 状态      │")
    print("├─────────────────────────────────────────────────────────────┼───────────┤")
    for t in contract_res.get("tests", []):
        name = t["test"][:59].ljust(59)
        status_col = "✅ PASSED " if t["status"] == "PASSED" else "❌ FAILED "
        print(f"│ {name} │ {status_col}│")
    print("└─────────────────────────────────────────────────────────────┴───────────┘")
    status_str = "全部通过 (ALL PASSED)" if contract_res["success"] else "存在失败 (FAILED)"
    print(f" > 耗时: {contract_res['duration']}s | 判定: {status_str}")


def print_e2e_results(e2e_res: Dict[str, Any]):
    print("\n[Part 2] 前端界面核心旅程端到端模拟测试 (Playwright E2E Journeys):")
    print("┌────┬────────────────────────────────────────────────────────┬───────────┬─────────┐")
    print("│ ID │ 用户旅程验证场景 (User Journey Scenario)              │ 状态      │ 耗时    │")
    print("├────┼────────────────────────────────────────────────────────┼───────────┼─────────┤")
    for j in e2e_res.get("journeys", []):
        jid = str(j.get("id", "-")).center(4)
        name = j.get("name", "Unknown Journey")
        # Truncate and pad for table alignment
        name_display = name[:54].ljust(54)
        status = "✅ PASS   " if j.get("status") == "passed" else "❌ FAIL   "
        duration = f"{j.get('duration', 0.0)}s".rjust(7)
        print(f"│{jid}│ {name_display} │ {status}│ {duration} │")
    print("└────┴────────────────────────────────────────────────────────┴───────────┴─────────┘")


def print_quality_gates(e2e_res: Dict[str, Any]):
    page_errors = e2e_res.get("page_errors", [])
    console_errors = [
        err for err in e2e_res.get("console_errors", [])
        if "favicon" not in err.get("text", "").lower()
        and "net::err_" not in err.get("text", "").lower()
        and "failed to load resource" not in err.get("text", "").lower()
        and "404" not in err.get("text", "")
    ]

    print("\n[Part 3] 质量门禁指标审查 (Quality Gates):")
    print(f" • 前端未捕获 JavaScript 崩溃 (Page Errors): {len(page_errors)} 个 {'[合格]' if len(page_errors) == 0 else '[不合格]'}")
    if page_errors:
        for err in page_errors:
            print(f"    ❌ {err}")

    print(f" • 浏览器控制台严重异常 (Fatal Console Errors): {len(console_errors)} 个 {'[合格]' if len(console_errors) == 0 else '[不合格]'}")
    if console_errors:
        for err in console_errors:
            print(f"    ❌ {err.get('text', '')}")

    screenshots = e2e_res.get("screenshots", [])
    print(f"\n[Part 4] 关键里程碑快照采集 (Milestone Screenshots): 共 {len(screenshots)} 张")
    for s in screenshots:
        rel_path = os.path.relpath(s, str(PROJECT_ROOT))
        print(f"  📸 {Path(s).name}: {rel_path}")


def main():
    print_banner()

    # Step 1: Run Backend Contract Tests
    print("⏳ 正在运行后端契约测试...")
    contract_res = run_backend_contract_tests()
    print_contract_results(contract_res)

    # Step 2: Run E2E UI Tests
    print("\n⏳ 正在启动 Playwright Headless Chromium 执行端到端 UI 深度巡检...")
    e2e_res = run_e2e_ui_tests()
    print_e2e_results(e2e_res)
    print_quality_gates(e2e_res)

    overall_success = contract_res["success"] and e2e_res.get("success", False)

    # Step 3: Export Structured JSON Report
    report_data = {
        "timestamp": datetime.now().isoformat(),
        "overall_status": "PASSED" if overall_success else "FAILED",
        "system_info": {
            "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "python_executable": sys.executable,
            "project_root": str(PROJECT_ROOT),
        },
        "backend_contract_tests": {
            "status": "PASSED" if contract_res["success"] else "FAILED",
            "duration": contract_res["duration"],
            "tests": contract_res.get("tests", []),
            "error": contract_res.get("error"),
        },
        "e2e_ui_tests": {
            "status": "PASSED" if e2e_res.get("success", False) else "FAILED",
            "journeys": e2e_res.get("journeys", []),
            "page_errors": e2e_res.get("page_errors", []),
            "fatal_console_errors": [
                err for err in e2e_res.get("console_errors", [])
                if "favicon" not in err.get("text", "").lower()
                and "net::err_" not in err.get("text", "").lower()
                and "failed to load resource" not in err.get("text", "").lower()
                and "404" not in err.get("text", "")
            ],
            "all_console_errors": e2e_res.get("console_errors", []),
            "screenshots": e2e_res.get("screenshots", []),
            "error": e2e_res.get("error"),
        },
    }

    TESTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report_data, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 78)
    if overall_success:
        print(" 🎉  系统全面健康检查 100% 成功通过！(ALL VERIFICATION GATES PASSED)")
    else:
        print(" ❌  系统健康检查发现异常，请审查上述日志！")
    print(f" 📄  结构化测试报告已导出至: {REPORT_PATH}")
    print("=" * 78 + "\n")

    sys.exit(0 if overall_success else 1)


if __name__ == "__main__":
    main()
