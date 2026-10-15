# -*- coding: utf-8 -*-
"""Chemical OCR Hallucination Corrector.

Combines rule-based normalization, chemical token correction, element/abbreviation
whitelists, and lightweight distance correction to repair common OCR errors
in chemical tables, footnotes, and R-group definitions.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Set

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
from markushreco.core.constants import (
    SUBSCRIPTS,
    SUPERSCRIPTS,
    DASHES,
    QUOTES,
    FULLWIDTH_TO_ASCII,
    COMMON_CHEM_ABBREVIATIONS,
)

# Backward-compatible alias
COMMON_CHEM_ABBRS: Set[str] = COMMON_CHEM_ABBREVIATIONS


def _levenshtein_distance(s1: str, s2: str) -> int:
    """Compute standard Levenshtein distance between two strings."""
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev[j + 1] + 1
            deletions = curr[j] + 1
            substitutions = prev[j] + (c1 != c2)
            curr.append(min(insertions, deletions, substitutions))
        prev = curr
    return prev[-1]


class ChemOcrCorrector:
    """Chemical OCR Post-Processing and Hallucination Corrector."""

    def __init__(self, custom_abbrs: Optional[Set[str]] = None):
        self.abbr_whitelist = set(COMMON_CHEM_ABBRS)
        if custom_abbrs:
            self.abbr_whitelist.update(custom_abbrs)
        self._build_compiled_regex()

    def _build_compiled_regex(self) -> None:
        """Precompile regex patterns for high-throughput cleaning."""
        # 1. Zero vs Letter O confusion in common functional groups
        self.re_c_double_zero = re.compile(r'\bC=0\b', re.IGNORECASE)
        self.re_zero_h = re.compile(r'\b0H\b')
        self.re_zero_alkoxy = re.compile(
            r'\b0(Me|Et|Pr|iPr|Bu|tBu|Bn|Bz|Ph|Ac|Ms|Tf)\b'
        )
        self.re_s_zero_two = re.compile(r'\bS02(NH2|Me)?\b')
        self.re_c_zero_zero_h = re.compile(r'\bC00H\b')
        self.re_c_zero_two = re.compile(r'\bC02([A-Za-z0-9]+)\b')
        self.re_n_zero_two = re.compile(r'\bN02\b')

        # 2. Chlorine confusion (C1 / CL -> Cl)
        self.re_pos_c1 = re.compile(r'\b(\d+(?:,\d+)*)-C1\b')
        self.re_pos_cl_upper = re.compile(r'\b(\d+(?:,\d+)*)-CL\b')
        self.re_di_c1 = re.compile(r'\b(di|tri|tetra)C1\b')
        self.re_di_cl_upper = re.compile(r'\b(di|tri|tetra)CL\b')
        self.re_comma_c1 = re.compile(r',\s*C1\b')

        # 3. R-Group and variable symbols
        self.re_r_l = re.compile(r'\b([Rr])[lI]\b|(?<=\b[Rr])[|!]')
        self.re_r_hyphen = re.compile(r'\b([RrXxYy])[-_](\d+)\b')
        self.re_var_case = re.compile(r'\b([rxy])(\d+)\b')
        self.re_ar_case = re.compile(r'\bar\b', re.IGNORECASE)

        # 4. Stray CJK noise: symbols common in OCR hallucination around borders
        self.re_cjk_noise = re.compile(r'[\u4e00-\u9fff\u3000-\u303f]')

    def normalize_unicode(self, text: str) -> str:
        """Normalize subscripts, superscripts, dashes, and fullwidth chars."""
        if not text:
            return ""

        chars: List[str] = []
        for ch in text:
            if ch in SUBSCRIPTS:
                chars.append(SUBSCRIPTS[ch])
            elif ch in SUPERSCRIPTS:
                chars.append(SUPERSCRIPTS[ch])
            elif ch in DASHES:
                chars.append('-')
            elif ch in QUOTES:
                chars.append(QUOTES[ch])
            elif ch in FULLWIDTH_TO_ASCII:
                chars.append(FULLWIDTH_TO_ASCII[ch])
            elif ch in ('\u00a0', '\u2009', '\u202f'):
                chars.append(' ')
            elif ch in ('\u200b', '\ufeff', '\r'):
                continue
            else:
                chars.append(ch)
        return "".join(chars)

    def clean_hallucinations(self, text: str) -> str:
        """Strip stray OCR hallucination characters (e.g., CJK noise)."""
        if not text:
            return ""
        # Remove stray CJK glyphs (e.g. 口, 丨, 日, 〇, 丁) hallucinated on chemical lines
        cleaned = self.re_cjk_noise.sub('', text)
        # Normalize redundant spaces while preserving tabs
        cleaned = re.sub(r' {2,}', ' ', cleaned)
        return cleaned.strip()

    def correct_r_symbols(self, text: str) -> str:
        """Standardize R-group and variable references (e.g., Rl -> R1, r2 -> R2)."""
        if not text:
            return ""
        # Rl, RI, R| -> R1
        text = self.re_r_l.sub(lambda m: f"{m.group(1)}1" if m.group(1) else "1", text)
        # R-1, R_1 -> R1
        text = self.re_r_hyphen.sub(r'\1\2', text)
        # r1 -> R1, x1 -> X1, y1 -> Y1
        text = self.re_var_case.sub(lambda m: f"{m.group(1).upper()}{m.group(2)}", text)
        return text

    def correct_chemical_terms(self, text: str) -> str:
        """Fix high-frequency chemical typos (e.g. C=0 -> C=O, 3-C1 -> 3-Cl)."""
        if not text:
            return ""

        # Carbonyl / Oxygen / Nitrogen / Sulfur typos
        text = self.re_c_double_zero.sub('C=O', text)
        text = self.re_zero_h.sub('OH', text)
        text = self.re_zero_alkoxy.sub(r'O\1', text)
        text = self.re_s_zero_two.sub(
            lambda m: f"SO2{m.group(1)}" if m.group(1) else "SO2", text
        )
        text = self.re_c_zero_zero_h.sub('COOH', text)
        text = self.re_c_zero_two.sub(r'CO2\1', text)
        text = self.re_n_zero_two.sub('NO2', text)

        # Chlorine typos
        text = self.re_pos_c1.sub(r'\1-Cl', text)
        text = self.re_pos_cl_upper.sub(r'\1-Cl', text)
        text = self.re_di_c1.sub(r'\1Cl', text)
        text = self.re_di_cl_upper.sub(r'\1Cl', text)
        text = self.re_comma_c1.sub(', Cl', text)

        # Standalone CL in chemical lists
        text = re.sub(r'(?<=[,\s])CL(?=[,\s]|$)', 'Cl', text)
        return text

    def fuzzy_correct_token(self, token: str) -> str:
        """Fuzzy match unknown token against whitelist if distance == 1."""
        if not token or token in self.abbr_whitelist:
            return token
        # Fast path for zero-O confusion (e.g. 0Me -> OMe, 0Ac -> OAc)
        if token.startswith('0'):
            o_candidate = 'O' + token[1:]
            if o_candidate in self.abbr_whitelist:
                return o_candidate

        # Only attempt fuzzy matching on plausible chemical tokens
        if len(token) < 3 or not token.isalnum():
            return token

        best_cand = None
        min_dist = 999
        for candidate in self.abbr_whitelist:
            if abs(len(candidate) - len(token)) <= 1:
                d = _levenshtein_distance(token, candidate)
                if d == 1:
                    # Prefer candidate sharing first char (case-insensitive)
                    if candidate[0].lower() == token[0].lower():
                        return candidate
                    if d < min_dist:
                        min_dist = d
                        best_cand = candidate
        return best_cand or token

    def clean_latex(self, text: str) -> str:
        """Strip LaTeX math markup and HTML entities commonly produced by MinerU OCR."""
        if not text:
            return ""
        import html
        s = html.unescape(text)
        # Strip \mathbf{...}, \mathrm{...}, \mathit{...}, \tt{...}, \text{...}, \textbf{...}
        s = re.sub(r'\\(?:mathbf|mathrm|mathit|text|textbf|textit|tt|bm)\s*\{([^}]*)\}', r'\1', s)
        s = re.sub(r'\\(?:mathbf|mathrm|mathit|text|textbf|textit|tt|bm)\s*([A-Za-z0-9])', r'\1', s)
        # Convert superscripts and subscripts: ^{1} -> 1, _{1} -> 1, ^1 -> 1, _1 -> 1
        s = re.sub(r'[_^]\{?([0-9a-zA-Z]+)\}?', r'\1', s)
        # Replace common chemical math symbols
        s = re.sub(r'\\mu\b', 'u', s)
        s = re.sub(r'\\pm\b', '±', s)
        # Remove remaining \command, curly braces
        s = re.sub(r'\\[a-zA-Z]+', ' ', s)
        s = re.sub(r'[{}]', '', s)
        # Collapse horizontal whitespace while preserving newlines
        return re.sub(r'[^\S\r\n]+', ' ', s).strip()

    def correct_text(self, text: str) -> str:
        """Run complete correction pipeline on a single text string."""
        if not text:
            return ""
        # 0. LaTeX & HTML entity stripping
        s = self.clean_latex(text)
        # 1. Unicode normalization (subscripts, superscripts, fullwidth)
        s = self.normalize_unicode(s)
        # 2. CJK & noise hallucination removal
        s = self.clean_hallucinations(s)
        # 3. Variable symbols (Rl -> R1, r2 -> R2)
        s = self.correct_r_symbols(s)
        # 4. Common chemical formula / typo corrections
        s = self.correct_chemical_terms(s)
        return s

    def correct_line_by_line(self, text: str) -> str:
        """Correct multi-line text block preserving line breaks."""
        lines = text.splitlines()
        corrected_lines = [self.correct_text(line) for line in lines]
        return "\n".join(corrected_lines)

    def correct_table(self, rows: List[List[str]]) -> List[List[str]]:
        """Clean all cells in a 2D table grid."""
        cleaned_rows: List[List[str]] = []
        for r_idx, row in enumerate(rows):
            cleaned_row: List[str] = []
            for c_idx, cell in enumerate(row):
                cell_clean = self.correct_text(cell)
                # In header row (r_idx == 0), give extra weight to R-symbols
                if r_idx == 0:
                    cell_clean = self.correct_r_symbols(cell_clean)
                cleaned_row.append(cell_clean)
            if any(cell.strip() for cell in cleaned_row):
                cleaned_rows.append(cleaned_row)
        return cleaned_rows
