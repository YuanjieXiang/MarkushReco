# -*- coding: utf-8 -*-
"""Core runtime component verification and fail-fast startup gatekeeper."""

from __future__ import annotations

import importlib
import importlib.util
import os
import zipfile
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _check_opsin_jar_and_jvm() -> List[Dict[str, Any]]:
    """Inspect OPSIN CLI JAR integrity and JVM availability (reported in doctor)."""
    items: List[Dict[str, Any]] = []
    jar_path = (PROJECT_ROOT / "external" / "opsin" / "opsin-cli.jar").resolve()
    jar_ready = False
    jar_size_mb = 0.0
    jar_issue = ""
    if jar_path.is_file():
        sz = jar_path.stat().st_size
        jar_size_mb = round(sz / (1024 * 1024), 2)
        if sz >= 1024 * 1024 and zipfile.is_zipfile(jar_path):
            jar_ready = True
        else:
            jar_issue = f"Corrupt or truncated JAR ({jar_size_mb} MB)"
    else:
        jar_issue = "Not yet cached (will auto-download on first IUPAC query)"

    items.append({
        "id": "opsin_jar",
        "name_zh": "OPSIN 化学命名解析库 (JAR)",
        "name_en": "OPSIN Nomenclature JAR",
        "tier": "core",
        "required": False,
        "ready": jar_ready,
        "target_display": "external/opsin/opsin-cli.jar",
        "actual_size_mb": jar_size_mb,
        "error": jar_issue,
        "install_hint": "Auto-downloaded on demand or download opsin-cli-2.8.0-jar-with-dependencies.jar to external/opsin/opsin-cli.jar",
    })

    jvm_ready = False
    jvm_path = ""
    jvm_err = ""
    try:
        import jpype
        jvm_path = str(jpype.getDefaultJVMPath() or "")
        jvm_ready = bool(jvm_path and Path(jvm_path).exists())
        if not jvm_ready:
            jvm_err = "JVM library not found (install JDK/JRE or configure JAVA_HOME)"
    except Exception as exc:
        jvm_err = str(exc)

    items.append({
        "id": "jvm_runtime",
        "name_zh": "Java 虚拟机环境 (JVM / OPSIN)",
        "name_en": "Java Runtime (JVM for OPSIN)",
        "tier": "core",
        "required": False,
        "ready": jvm_ready,
        "target_display": jvm_path or os.environ.get("JAVA_HOME", "PATH"),
        "error": jvm_err,
        "install_hint": "Install Java 11+ (JRE/JDK) and ensure JAVA_HOME or PATH includes java",
    })
    return items


def inspect_runtime_components() -> List[Dict[str, Any]]:
    """Inspect bundled/manual external source components required or optional at runtime."""
    components: List[Dict[str, Any]] = []

    # 1. Core bundled MolScribe source + torchtext shim
    molscribe_ready = False
    molscribe_path_display = "external/molscribe"
    molscribe_err = ""
    try:
        from markushreco.core.utils.dependency_resolver import (
            _ensure_legacy_torchtext_shim,
            resolve_molscribe_path,
        )

        _ensure_legacy_torchtext_shim()
        resolved = resolve_molscribe_path()
        if resolved:
            molscribe_path_display = str(resolved)
        spec = importlib.util.find_spec("molscribe")
        if spec is None:
            molscribe_err = "Cannot resolve module 'molscribe' from external/molscribe or Python environment"
        else:
            importlib.import_module("molscribe")
            molscribe_ready = True
    except Exception as exc:
        molscribe_err = f"Failed to load external/molscribe: {exc}"

    components.append({
        "id": "molscribe_source",
        "name_zh": "MolScribe 核心分子识别引擎源码",
        "name_en": "MolScribe Core Recognition Source",
        "tier": "core",
        "required": True,
        "ready": molscribe_ready,
        "target_display": molscribe_path_display,
        "error": molscribe_err,
        "install_hint": "Ensure external/molscribe exists in the repository root and core deps (timm, OpenNMT-py, albumentations) are installed.",
    })

    # 2. OPSIN JAR & JVM runtime status (needed for IUPAC substituent resolution)
    components.extend(_check_opsin_jar_and_jvm())

    # 3. Optional Doc Tier manual OXR layout package (dfine_la)
    oxr_ready = False
    oxr_display = "external/OXR/services/layout_analyze"
    oxr_err = ""
    try:
        from markushreco.core.utils.dependency_resolver import resolve_oxr_path

        resolved_oxr = resolve_oxr_path()
        if resolved_oxr:
            oxr_display = str(resolved_oxr)
        spec = importlib.util.find_spec("dfine_la")
        if spec is not None:
            oxr_ready = True
        else:
            oxr_err = "dfine_la not installed (optional for Mode 3 OXR layout)"
    except Exception as exc:
        oxr_err = str(exc)

    components.append({
        "id": "oxr_dfine_la",
        "name_zh": "OXR 版面分析源码包 (dfine_la, 可选扩展)",
        "name_en": "OXR Layout Source Package (dfine_la, Optional Doc Tier)",
        "tier": "doc",
        "required": False,
        "ready": oxr_ready,
        "target_display": oxr_display,
        "error": oxr_err,
        "install_hint": "Optional (Mode 3): git clone https://github.com/SoMarkAI/OXR external/OXR",
    })
    return components


def _format_package_hint(pkg: Dict[str, Any]) -> str:
    hint = pkg.get("install_hint")
    if hint:
        return str(hint)
    min_v = pkg.get("min_version")
    max_v = pkg.get("max_version_exclusive")
    spec_parts = []
    if min_v:
        spec_parts.append(f">={min_v}")
    if max_v:
        spec_parts.append(f"<{max_v}")
    spec = ",".join(spec_parts)
    if spec:
        return f"pip install \"{pkg['package']}{spec}\""
    return f"pip install {pkg['package']}"


def ensure_core_dependencies() -> Dict[str, Any]:
    """Fail-fast gatekeeper verifying all required Core Python packages & MolScribe runtime.

    Raises MissingDependencyError immediately if any core dependency is missing,
    broken on import, or outside its compatible version range.
    """
    from markushreco.core.assets import MissingDependencyError, inspect_python_dependencies

    packages = inspect_python_dependencies()
    components = inspect_runtime_components()

    missing_packages = [p for p in packages if p.get("required", True) and not p["installed"]]
    incompatible_packages = [
        p for p in packages
        if p.get("required", True) and p["installed"] and not p.get("compatible", True)
    ]
    missing_components = [c for c in components if c.get("required", True) and not c["ready"]]

    if not missing_packages and not incompatible_packages and not missing_components:
        return {"packages": packages, "components": components}

    problems_zh: List[str] = []
    problems_en: List[str] = []
    fix_commands: List[str] = []

    for p in missing_packages:
        err = p.get("error") or "not installed"
        hint = _format_package_hint(p)
        fix_commands.append(hint)
        problems_zh.append(f"缺失必装包 {p['package']} ({err})")
        problems_en.append(f"Missing required package {p['package']} ({err})")

    for p in incompatible_packages:
        hint = _format_package_hint(p)
        fix_commands.append(hint)
        issue = p.get("version_issue") or f"version {p.get('version')} unsupported"
        problems_zh.append(f"版本不兼容 {p['package']}=={p.get('version')}: {issue}")
        problems_en.append(f"Incompatible version {p['package']}=={p.get('version')}: {issue}")

    for c in missing_components:
        if c.get("install_hint"):
            fix_commands.append(c["install_hint"])
        problems_zh.append(f"核心组件异常 {c.get('name_zh', c['id'])}: {c.get('error', 'missing')}")
        problems_en.append(f"Core component error {c.get('name_en', c['id'])}: {c.get('error', 'missing')}")

    unique_cmds = list(dict.fromkeys(fix_commands))
    guide_zh = "请修复核心运行环境后重试: " + " ; ".join(unique_cmds)
    guide_en = "Fix core dependencies before starting: " + " ; ".join(unique_cmds)
    msg = (
        f"[CORE_DEPENDENCY_MISSING] Core runtime dependencies failed verification ({len(problems_en)} issue(s)):\n"
        + "\n".join(f"  - {line}" for line in problems_en)
        + f"\nRecommended fix:\n  "
        + "\n  ".join(unique_cmds)
    )

    raise MissingDependencyError(
        message=msg,
        payload={
            "code": "CORE_DEPENDENCY_MISSING",
            "tier": "core",
            "missing_packages": missing_packages,
            "incompatible_packages": incompatible_packages,
            "missing_components": missing_components,
            "problems_zh": problems_zh,
            "problems_en": problems_en,
            "fix_commands": unique_cmds,
            "guide_zh": guide_zh,
            "guide_en": guide_en,
            "can_auto_download": False,
        },
    )
