import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from tools.pipeline_annotator.backend.pdf_utils import (
        IMAGE_EXTENSIONS,
        PDF_EXTENSIONS,
        find_supported_media,
        get_pdf_info,
        is_pdf_file,
    )
except ImportError:
    from pdf_utils import (
        IMAGE_EXTENSIONS,
        PDF_EXTENSIONS,
        find_supported_media,
        get_pdf_info,
        is_pdf_file,
    )


def get_project_root() -> Path:
    """Get MarkushReco project root directory"""
    # Path resolution: tools/pipeline_annotator/backend/path_utils.py -> 4 levels up to root
    try:
        root = Path(__file__).resolve().parents[3]
        if (root / "markushreco").exists() or (root / "data").exists():
            return root
    except Exception:
        pass

    cwd = Path.cwd().resolve()
    if (cwd / "markushreco").exists() or (cwd / "data").exists():
        return cwd

    default_root = Path("e:/Desktop/MarkushReco").resolve()
    if default_root.exists():
        return default_root

    return cwd


def clean_path_string(raw: Optional[str]) -> str:
    """Sanitize user-provided path string: strip whitespace, quotes, and control characters"""
    if not raw:
        return ""
    p = str(raw).strip()
    # 去除各种首尾单双引号 (包括中文双引号“”、单引号‘’)
    quote_chars = "'\"“”‘’`"
    p = p.strip(quote_chars).strip()
    # 替换多个连续斜杠 (但保留 Windows 盘符如 E:\)
    # 统一将 \ 替换或标准化
    return p


def resolve_system_path(raw_path: Optional[str], must_exist: bool = False) -> Optional[Path]:
    """智能解析路径：支持绝对路径、相对路径、快捷数据集名称以及模糊定位

    解析优先级：
    1. 绝对路径且存在
    2. CWD 相对路径且存在
    3. 项目根目录 (ROOT) 相对路径且存在
    4. ROOT / data 相对路径且存在
    5. ROOT / data / benchmark 相对路径且存在
    6. ROOT / data / journal 相对路径且存在
    7. 如果仅提供文件夹名 (如 jmc_annotated 或 journal)，在 data 目录下智能查找匹配目录
    8. 若 must_exist=False，默认回退到 ROOT / clean_path
    """
    clean = clean_path_string(raw_path)
    if not clean:
        return None

    root = get_project_root()
    p = Path(clean)

    # 1. 尝试直接绝对路径
    try:
        if p.is_absolute():
            resolved = p.resolve()
            if resolved.exists():
                return resolved
            if not must_exist:
                return resolved
    except Exception:
        pass

    # 2. 候选基准目录
    candidate_bases = [
        Path.cwd().resolve(),
        root,
        root / "tools" / "pipeline_annotator",
        root / "data",
        root / "data" / "benchmark",
        root / "data" / "journal",
        root / "data" / "uspto_hf",
        root / "work",
        root / "work" / "pipeline_cache",
        root / "work" / "pipeline_cache" / "uploads",
    ]

    for base in candidate_bases:
        if not base.exists():
            continue
        try:
            cand = (base / clean).resolve()
            if cand.exists():
                return cand
        except Exception:
            continue

    # 3. 如果 clean 不含路径分隔符 (仅单一目录名如 'jmc_annotated', 'journal', 'uspto_hf')
    if "/" not in clean and "\\" not in clean:
        data_dir = root / "data"
        if data_dir.exists():
            try:
                for match in data_dir.rglob(clean):
                    if match.exists():
                        return match.resolve()
            except Exception:
                pass

    if not must_exist:
        try:
            return (root / clean).resolve()
        except Exception:
            return p

    return None


def find_images_in_path(path: Path) -> List[Path]:
    """从目标文件或目录中提取有效图像文件列表 (保留向后兼容)"""
    return find_supported_media(path, allow_pdf=False)


def find_media_in_path(path: Path, allow_pdf: bool = True) -> List[Path]:
    """从目标文件或目录中提取有效文件列表 (支持图像与 PDF)"""
    return find_supported_media(path, allow_pdf=allow_pdf)


def validate_path_target(raw_path: Optional[str], mode: str = "full") -> Dict[str, Any]:
    """全功能路径校验：支持单分子纯图模式、分子提取模式以及全流程模式，支持 PDF 深度感知"""
    clean = clean_path_string(raw_path)
    if not clean:
        return {
            "valid": False,
            "raw_path": "",
            "resolved_path": "",
            "is_dir": False,
            "is_file": False,
            "is_pdf": False,
            "image_count": 0,
            "pdf_count": 0,
            "sample_images": [],
            "error": "Path cannot be empty. Please enter a folder or file path.",
        }

    resolved = resolve_system_path(clean, must_exist=True)
    if not resolved or not resolved.exists():
        return {
            "valid": False,
            "raw_path": clean,
            "resolved_path": "",
            "is_dir": False,
            "is_file": False,
            "is_pdf": False,
            "image_count": 0,
            "pdf_count": 0,
            "sample_images": [],
            "error": f"Path not found, please check if the path is correct: '{clean}'",
        }

    is_mol_only = mode == "mol_only"
    allow_pdf = not is_mol_only

    if resolved.is_file():
        if is_pdf_file(resolved):
            if is_mol_only:
                return {
                    "valid": False,
                    "raw_path": clean,
                    "resolved_path": str(resolved),
                    "is_dir": False,
                    "is_file": True,
                    "is_pdf": True,
                    "image_count": 0,
                    "pdf_count": 1,
                    "sample_images": [],
                    "error": "Mode 1 (Single Molecule Recognition) only supports image files, not PDF files. Please switch to Mode 2 or 3 to process PDFs.",
                }
            pdf_info = get_pdf_info(resolved)
            if not pdf_info.get("valid"):
                return {
                    "valid": False,
                    "raw_path": clean,
                    "resolved_path": str(resolved),
                    "is_dir": False,
                    "is_file": True,
                    "is_pdf": True,
                    "image_count": 0,
                    "pdf_count": 1,
                    "sample_images": [],
                    "error": f"Failed to parse PDF document: {pdf_info.get('error')}",
                }
            p_count = pdf_info.get("page_count", 1)
            return {
                "valid": True,
                "raw_path": clean,
                "resolved_path": str(resolved),
                "is_dir": False,
                "is_file": True,
                "is_pdf": True,
                "image_count": p_count,
                "pdf_count": 1,
                "sample_images": [f"{resolved.name} ({p_count} pages)"],
                "error": None,
            }

        if resolved.suffix.lower() not in IMAGE_EXTENSIONS:
            supported = ", ".join(sorted(IMAGE_EXTENSIONS))
            if allow_pdf:
                supported += ", .pdf"
            return {
                "valid": False,
                "raw_path": clean,
                "resolved_path": str(resolved),
                "is_dir": False,
                "is_file": True,
                "is_pdf": False,
                "image_count": 0,
                "pdf_count": 0,
                "sample_images": [],
                "error": f"Unsupported file format ({resolved.suffix}). Supported formats: {supported}",
            }

        return {
            "valid": True,
            "raw_path": clean,
            "resolved_path": str(resolved),
            "is_dir": False,
            "is_file": True,
            "is_pdf": False,
            "image_count": 1,
            "pdf_count": 0,
            "sample_images": [resolved.name],
            "error": None,
        }

    if resolved.is_dir():
        media_files = find_supported_media(resolved, allow_pdf=allow_pdf)
        if not media_files:
            if is_mol_only:
                pdf_in_dir = find_supported_media(resolved, allow_pdf=True)
                if pdf_in_dir:
                    return {
                        "valid": False,
                        "raw_path": clean,
                        "resolved_path": str(resolved),
                        "is_dir": True,
                        "is_file": False,
                        "is_pdf": True,
                        "image_count": 0,
                        "pdf_count": len(pdf_in_dir),
                        "sample_images": [],
                        "error": "Mode 1 (Single Molecule Recognition) only supports image files. The directory only contains PDF files. Please switch to Mode 2 or 3 to process PDFs.",
                    }
            return {
                "valid": False,
                "raw_path": clean,
                "resolved_path": str(resolved),
                "is_dir": True,
                "is_file": False,
                "is_pdf": False,
                "image_count": 0,
                "pdf_count": 0,
                "sample_images": [],
                "error": f"Directory exists, but no supported files found: {resolved}",
            }

        pdf_count = sum(1 for f in media_files if is_pdf_file(f))
        img_count = len(media_files) - pdf_count
        samples = [f.name for f in media_files[:5]]

        return {
            "valid": True,
            "raw_path": clean,
            "resolved_path": str(resolved),
            "is_dir": True,
            "is_file": False,
            "is_pdf": pdf_count > 0,
            "image_count": img_count if pdf_count == 0 else len(media_files),
            "pdf_count": pdf_count,
            "sample_images": samples,
            "error": None,
        }

    return {
        "valid": False,
        "raw_path": clean,
        "resolved_path": str(resolved),
        "is_dir": False,
        "is_file": False,
        "is_pdf": False,
        "image_count": 0,
        "pdf_count": 0,
        "sample_images": [],
        "error": "Unknown path type",
    }


def safe_imread(path_or_str: Any, flags: int = 1) -> Optional[Any]:
    """
    跨平台安全读取图像 (彻底解决 Windows 下中文路径、空格或特殊字符导致 cv2.imread 返回 None 的硬伤)
    """
    if path_or_str is None:
        return None
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None

    p = Path(path_or_str)
    if not p.exists() or not p.is_file():
        return None

    try:
        # np.fromfile 绕过 OpenCV C++ 底层在 Windows 上的 ANSI 编码陷阱
        raw_data = np.fromfile(str(p.resolve()), dtype=np.uint8)
        if raw_data.size == 0:
            return None
        return cv2.imdecode(raw_data, flags)
    except Exception:
        try:
            return cv2.imread(str(p), flags)
        except Exception:
            return None


def safe_imwrite(path_or_str: Any, img: Any, params: Optional[List[int]] = None) -> bool:
    """
    跨平台安全写入图像 (彻底解决 Windows 下目标目录/文件名含中文导致 cv2.imwrite 失败的硬伤)
    """
    if path_or_str is None or img is None:
        return False
    try:
        import cv2
    except ImportError:
        return False

    p = Path(path_or_str)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        ext = p.suffix if p.suffix else ".png"
        ok, buf = cv2.imencode(ext, img, params or [])
        if ok and buf is not None:
            buf.tofile(str(p.resolve()))
            return True
        return False
    except Exception:
        try:
            return bool(cv2.imwrite(str(p), img, params or []))
        except Exception:
            return False


