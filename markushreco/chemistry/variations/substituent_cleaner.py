"""取代基文本清洗、LaTeX剥离、大小写与化学标签校验模块。"""

import re
from typing import Tuple, Optional

from markushreco.chemistry.serialization.convert2cxsmiles import (
    is_unresolvable_or_rgroup,
    _is_markush_rgroup_label,
    _contains_rgroup,
    auto_fix_brackets,
)

_LATEX_CMD_RE = re.compile(r"\\[A-Za-z]*")
_LATEX_SPECIAL_RE = re.compile(r"[\${}_^]")
_SPACES_RE = re.compile(r"\s+")

from markushreco.core.constants import (
    SAME_GLYPH_LETTER_SET as _SAME_GLYPH_LETTERS,
    SUPERATOM_ALLOWED_CHARS as _SUPERATOM_ALLOWED_CHARS,
    TRAILING_SYMBOLS as _TRAILING_SYMBOLS,
    HYPHEN as _HYPHEN,
    RARE_METALS_CONFUSED_WITH_ORGANIC as _RARE_METALS_CONFUSED_WITH_ORGANIC,
    SUPERSCRIPTS as _SUPERSCRIPTS,
    SUBSCRIPTS as _SUBSCRIPTS,
    QUOTES as _QUOTES,
)

_BRACKET_GROUP_RE = re.compile(r'^[\(\[]([^\)\]]+)[\)\]]\s*([A-Za-z0-9]*)$')
_BRACKET_GROUP_MISSING_OPEN_RE = re.compile(r'^([^\(\)\[\]]+)[\)\]]([A-Za-z0-9]*)$')


def _resolve_common_vs_rare(s1: str, s2: str) -> Optional[str]:
    """判断两个符号是否存在 '常见有机元素' 与 '相似稀有金属' 的冲突。"""
    common_targets = {'C', 'N', 'O', 'P', 'S', 'F', 'I', 'B'}
    if s1 in common_targets and s2 in _RARE_METALS_CONFUSED_WITH_ORGANIC and s2.startswith(s1):
        return s1
    if s2 in common_targets and s1 in _RARE_METALS_CONFUSED_WITH_ORGANIC and s1.startswith(s2):
        return s2
    return None


def _is_meaningful_label(text: str) -> bool:
    """检查文本是否是具有化学意义的标签。"""
    if not text:
        return False
    if text == "*":
        return True
    if not any(c.isalpha() for c in text):
        return False
    clean_text = text.strip()
    if clean_text.startswith('[') and clean_text.endswith(']'):
        clean_text = clean_text[1:-1]
    if _is_markush_rgroup_label(clean_text) or _contains_rgroup(clean_text):
        return True
    return not is_unresolvable_or_rgroup(clean_text)


def _strip_atom_wrap(s: str) -> str:
    """去掉 OCSR 原子符号最外层的方括号 (如 [NH] -> NH)。"""
    t = str(s or "").strip()
    if len(t) >= 2 and t.startswith('[') and t.endswith(']'):
        return t[1:-1].strip()
    return t


def _alnum_upper(s: str) -> str:
    return "".join(ch for ch in str(s or "").upper() if ch.isalnum())


def _parse_bracket_group(t: str) -> Optional[dict]:
    """解析 (CH2)x / [R4]r / CH2)x / R4]r 形式的分组。"""
    t = str(t or "").strip()
    if not t:
        return None
    m = _BRACKET_GROUP_RE.match(t)
    if m:
        return {"inside": m.group(1), "sub": m.group(2) or "", "style": t[0], "missing_open": False}
    m = _BRACKET_GROUP_MISSING_OPEN_RE.match(t)
    if m:
        return {"inside": m.group(1), "sub": m.group(2) or "", "style": "(", "missing_open": True}
    return None


def _canon_bracket_group(inside: str, sub: str, style: str) -> str:
    op = "[" if style == "[" else "("
    cl = "]" if op == "[" else ")"
    return f"{op}{inside}{cl}{sub}"


def _split_trailing_suffix(s: str) -> Tuple[str, str]:
    """拆分 R 基团变量末尾的后缀 (* / ' / 数字), 返回 (base, suffix)。"""
    t = str(s or "").strip()
    suf = ""
    while t and (t[-1] in _TRAILING_SYMBOLS or t[-1].isdigit()):
        suf = t[-1] + suf
        t = t[:-1]
    return t, suf


def _try_complete_ocr_label(ocr_text: str, ocsr_symbol: str) -> Tuple[Optional[str], str]:
    """竞争性修复核心: OCR 结果是否为 OCSR 符号的语义补全。"""
    ocr = auto_fix_brackets(_strip_atom_wrap(ocr_text))
    ocsr = auto_fix_brackets(_strip_atom_wrap(ocsr_symbol))
    if not ocr or not ocsr or ocr == ocsr:
        return None, ""
    g_ocr = _parse_bracket_group(ocr)
    if g_ocr and g_ocr["sub"]:
        g_ocsr = _parse_bracket_group(ocsr)
        ocsr_base = g_ocsr["inside"] if g_ocsr else ocsr
        ocsr_sub = g_ocsr["sub"] if g_ocsr else ""
        if (_alnum_upper(g_ocr["inside"]) == _alnum_upper(ocsr_base) != "" and not (ocsr_sub and ocsr_sub != g_ocr["sub"])) or (g_ocsr is None and _alnum_upper(g_ocr["inside"] + g_ocr["sub"]) == _alnum_upper(ocsr)):
            canon = _canon_bracket_group(g_ocr["inside"], g_ocr["sub"], g_ocr["style"])
            if canon != ocsr:
                return canon, "complete_bracket_subscript"
    if g_ocr is None:
        b_ocr, s_ocr = _split_trailing_suffix(ocr)
        b_ocsr, s_ocsr = _split_trailing_suffix(ocsr)
        if (b_ocr and b_ocsr and _alnum_upper(b_ocr) == _alnum_upper(b_ocsr) != ""
                and _is_markush_rgroup_label(b_ocsr) and len(s_ocr) > len(s_ocsr) and s_ocr.startswith(s_ocsr)):
            return ocr, "complete_rgroup_suffix"
    return None, ""


def _clean_ocr_text(text: str) -> str:
    if text is None:
        return ""
    text = str(text)
    for q_char, ascii_q in _QUOTES.items():
        text = text.replace(q_char, ascii_q)
    for sup_char, ascii_d in _SUPERSCRIPTS.items():
        text = text.replace(sup_char, ascii_d)
    for sub_char, ascii_d in _SUBSCRIPTS.items():
        text = text.replace(sub_char, ascii_d)
    text = _SPACES_RE.sub("", _LATEX_SPECIAL_RE.sub("", _LATEX_CMD_RE.sub("", text)))
    return auto_fix_brackets(text)


def _filter_superatom_chars(text: str) -> Tuple[str, bool]:
    if not text:
        return "", False
    text = auto_fix_brackets(text)
    valid_chars, hyphen_positions = [], []
    for i, ch in enumerate(text):
        if ch.isalnum() or ch in _SUPERATOM_ALLOWED_CHARS:
            valid_chars.append(ch)
            if ch == _HYPHEN:
                hyphen_positions.append(i)
    filtered = "".join(valid_chars).strip()
    if not filtered:
        return "", False
    if hyphen_positions and len(filtered) > 1 and not filtered.endswith(_HYPHEN):
        return filtered, False
    return filtered, True


def _has_bracket_subscript(s: str) -> Tuple[bool, str, str]:
    if not s:
        return False, "", ""
    s_fixed = auto_fix_brackets(s.strip().strip('[]'))
    m1 = re.match(r'^([a-zA-Z0-9]+)\(([^\)]+)\)$', s_fixed)
    if m1 and not m1.group(1).isdigit():
        return True, m1.group(2), m1.group(1).lower()
    m2 = re.match(r'^\(([^\)]+)\)([a-zA-Z0-9]+)$', s_fixed)
    if m2 and not m2.group(2).isdigit():
        return True, m2.group(1), m2.group(2).lower()
    m3 = re.match(r'^\[([^\]]+)\]([a-zA-Z0-9]+)$', s_fixed)
    if m3 and not m3.group(2).isdigit():
        return True, m3.group(1), m3.group(2).lower()
    return False, "", ""


def _is_bare_bracket(s: str) -> Tuple[bool, str]:
    if not s:
        return False, ""
    s_fixed = auto_fix_brackets(s.strip().strip('[]'))
    m1 = re.match(r'^\(([^\)]+)\)$', s_fixed)
    if m1:
        return True, m1.group(1)
    m2 = re.match(r'^\[([^\]]+)\]$', s_fixed)
    return (True, m2.group(1)) if m2 else (False, "")


def _maybe_wrap_brackets(cleaned_text: str, original_symbol: str) -> str:
    raw = str(original_symbol).strip() if original_symbol else ""
    return f"[{cleaned_text}]" if raw.startswith('[') and raw.endswith(']') else cleaned_text
