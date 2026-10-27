"""Substituent Text Cleaning, LaTeX Stripping, Casing, and Chemical Label Validation Module."""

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
    COMMON_ORGANIC_ELEMENTS as _COMMON_ORGANIC_ELEMENTS,
    SUPERSCRIPTS as _SUPERSCRIPTS,
    SUBSCRIPTS as _SUBSCRIPTS,
    QUOTES as _QUOTES,
)

_BRACKET_GROUP_RE = re.compile(r'^[\(\[]([^\)\]]+)[\)\]]\s*([A-Za-z0-9]*)$')
_BRACKET_GROUP_MISSING_OPEN_RE = re.compile(r'^([^\(\)\[\]]+)[\)\]]([A-Za-z0-9]*)$')


def _resolve_common_vs_rare(s1: str, s2: str) -> Optional[str]:
    """Determine whether two symbols conflict between common organic elements and rare metals."""
    if s1 in _COMMON_ORGANIC_ELEMENTS and s2 in _RARE_METALS_CONFUSED_WITH_ORGANIC and s2.startswith(s1):
        return s1
    if s2 in _COMMON_ORGANIC_ELEMENTS and s1 in _RARE_METALS_CONFUSED_WITH_ORGANIC and s1.startswith(s2):
        return s2
    return None


def _is_meaningful_label(text: str) -> bool:
    """Verify whether text represents a chemically meaningful label."""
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
    """Strip outermost brackets from OCSR atom symbol (e.g. [NH] -> NH)."""
    t = str(s or "").strip()
    if len(t) >= 2 and t.startswith('[') and t.endswith(']'):
        return t[1:-1].strip()
    return t


_RE_RANGE = re.compile(r'^\d+-\d+$')
_RE_BRACKET_SUFFIX = re.compile(r'^([\(\[])([^\(\)\[\]]+)([\)\]])\s*([A-Za-z0-9\-]*)$')
_RE_BRACKET_PREFIX = re.compile(r'^([A-Za-z0-9\-]+)\s*([\(\[])([^\(\)\[\]]+)([\)\]])$')
_RE_BRACKET_MISSING_OPEN = re.compile(r'^([^\(\)\[\]]+)([\)\]])\s*([A-Za-z0-9\-]*)$')
_RE_ENCLOSED_PAREN = re.compile(r'^\(([^\)]+)\)$')
_RE_ENCLOSED_BRACKET = re.compile(r'^\[([^\]]+)\]$')


def _alnum_upper(s: str) -> str:
    return "".join(ch for ch in str(s or "").upper() if ch.isalnum())


def _is_valid_subscript_token(s: str) -> bool:
    """Validate subscript/multiplier legality: supports parentheses/brackets with letter, integer m, or range m-n."""
    if not s:
        return True
    if len(s) == 1 and s.isalpha():
        return True
    if s.isdigit() and int(s) > 0:
        return True
    if '-' in s and _RE_RANGE.match(s):
        return True
    return False


def _parse_bracket_group(t: str) -> Optional[dict]:
    """Parse grouped formulas of form (CH2)x, [R4]r, n(R3), CH2)x, R4]r.
    Strict chemical rules: round/square brackets, single letter subscript, or integer/range m-n.
    O(1) short-circuit early exit if no closing bracket is present.
    """
    t = str(t or "").strip()
    if not t or (')' not in t and ']' not in t):
        return None

    # 1. Trailing suffix: (inside)sub or [inside]sub
    m_suf = _RE_BRACKET_SUFFIX.match(t)
    if m_suf:
        style, inside, _, sub = m_suf.groups()
        if _is_valid_subscript_token(sub):
            return {"inside": inside, "sub": sub, "style": style, "missing_open": False}

    # 2. Leading prefix multiplier: sub(inside) or sub[inside]
    m_pre = _RE_BRACKET_PREFIX.match(t)
    if m_pre:
        sub, style, inside, _ = m_pre.groups()
        if _is_valid_subscript_token(sub):
            return {"inside": inside, "sub": sub, "style": style, "missing_open": False}

    # 3. Missing opening bracket: inside)sub or inside]sub
    m_miss = _RE_BRACKET_MISSING_OPEN.match(t)
    if m_miss:
        inside, style_close, sub = m_miss.groups()
        if _is_valid_subscript_token(sub):
            style = "[" if style_close == "]" else "("
            return {"inside": inside, "sub": sub, "style": style, "missing_open": True}

    return None


def _canon_bracket_group(inside: str, sub: str, style: str) -> str:
    op = "[" if style == "[" else "("
    cl = "]" if op == "[" else ")"
    return f"{op}{inside}{cl}{sub}"


def _split_trailing_suffix(s: str) -> Tuple[str, str]:
    """Split trailing suffix (*, ', digits) from R-group variable; returns (base, suffix)."""
    t = str(s or "").strip()
    suf = ""
    while t and (t[-1] in _TRAILING_SYMBOLS or t[-1].isdigit()):
        suf = t[-1] + suf
        t = t[:-1]
    return t, suf


def _try_complete_ocr_label(ocr_text: str, ocsr_symbol: str) -> Tuple[Optional[str], str]:
    """Competitive repair core: whether OCR result represents a semantic completion of OCSR symbol."""
    ocr = auto_fix_brackets(_strip_atom_wrap(ocr_text))
    ocsr = auto_fix_brackets(_strip_atom_wrap(ocsr_symbol))
    if not ocr or not ocsr or ocr == ocsr:
        return None, ""
    g_ocr = _parse_bracket_group(ocr)
    if g_ocr and g_ocr["sub"]:
        g_ocsr = _parse_bracket_group(ocsr)
        ocsr_base = g_ocsr["inside"] if g_ocsr else ocsr
        ocsr_sub = g_ocsr["sub"] if g_ocsr else ""
        norm_inside = _alnum_upper(g_ocr["inside"])
        norm_sub = _alnum_upper(g_ocr["sub"])
        norm_ocsr = _alnum_upper(ocsr)
        is_match = False
        if norm_inside and norm_inside == _alnum_upper(ocsr_base) and not (ocsr_sub and ocsr_sub != g_ocr["sub"]):
            is_match = True
        elif g_ocsr is None and norm_inside:
            # Accommodate unbracketed OCSR forms, such as nR3 (sub+inside) or R3n (inside+sub)
            if norm_ocsr in (norm_inside + norm_sub, norm_sub + norm_inside):
                is_match = True
        if is_match:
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
    g = _parse_bracket_group(s_fixed)
    if g and g.get("sub"):
        return True, g["inside"], g["sub"].lower()
    return False, "", ""


def _is_bare_bracket(s: str) -> Tuple[bool, str]:
    if not s or (')' not in s and ']' not in s):
        return False, ""
    s_fixed = auto_fix_brackets(s.strip().strip('[]'))
    m1 = _RE_ENCLOSED_PAREN.match(s_fixed)
    if m1:
        return True, m1.group(1)
    m2 = _RE_ENCLOSED_BRACKET.match(s_fixed)
    return (True, m2.group(1)) if m2 else (False, "")


def _maybe_wrap_brackets(cleaned_text: str, original_symbol: str) -> str:
    raw = str(original_symbol).strip() if original_symbol else ""
    return f"[{cleaned_text}]" if raw.startswith('[') and raw.endswith(']') else cleaned_text
