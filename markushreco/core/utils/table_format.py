# -*- coding: utf-8 -*-
"""Unified table formatting utilities (Markdown & HTML conversion).

Centralizes table serialization across OCR, Document Layout, and Annotator modules,
preventing redundant formatting logic and ensuring robust handling of ragged rows.
"""

from __future__ import annotations

import html
from typing import Any, List, Optional


def rows_to_markdown(
    rows: List[List[Any]],
    headers: Optional[List[Any]] = None,
) -> str:
    """Convert a 2D table grid into a clean, normalized Markdown table string.

    Args:
        rows: 2D list of row cell values.
        headers: Optional explicit list of header columns. If provided, prepended to rows.

    Returns:
        Formatted Markdown table string, or empty string if rows are empty.
    """
    if not rows and not headers:
        return ""

    grid: List[List[str]] = []
    if headers:
        grid.append([str(c) if c is not None else "" for c in headers])
    if rows:
        for r in rows:
            grid.append([str(c) if c is not None else "" for c in r])

    if not grid:
        return ""

    max_cols = max((len(r) for r in grid), default=0)
    if max_cols == 0:
        return ""

    # Pad ragged rows to uniform column count
    padded = [r + [""] * (max_cols - len(r)) for r in grid]
    clean_grid = [
        [c.replace("\n", " ").replace("|", "\\|").strip() for c in r]
        for r in padded
    ]

    header = clean_grid[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    for row in clean_grid[1:]:
        lines.append("| " + " | ".join(row) + " |")

    return "\n".join(lines)


def rows_to_html(
    rows: List[List[Any]],
    headers: Optional[List[Any]] = None,
    use_th: bool = True,
) -> str:
    """Convert a 2D table grid into a clean, normalized HTML table string.

    Args:
        rows: 2D list of row cell values.
        headers: Optional explicit list of header columns. If provided, treated as first row.
        use_th: Whether to format the first row using <th> tags instead of <td>.

    Returns:
        Formatted HTML table string, or empty string if rows are empty.
    """
    if not rows and not headers:
        return ""

    grid: List[List[str]] = []
    if headers:
        grid.append([str(c) if c is not None else "" for c in headers])
    if rows:
        for r in rows:
            grid.append([str(c) if c is not None else "" for c in r])

    if not grid:
        return ""

    lines = ["<table>"]
    for idx, row in enumerate(grid):
        tag = "th" if (idx == 0 and use_th) else "td"
        cells_html = "".join(f"<{tag}>{html.escape(str(cell))}</{tag}>" for cell in row)
        lines.append(f"  <tr>{cells_html}</tr>")
    lines.append("</table>")
    return "\n".join(lines)


# Backward-compatible private aliases
_rows_to_markdown = rows_to_markdown
_rows_to_html = rows_to_html

__all__ = [
    "rows_to_markdown",
    "rows_to_html",
    "_rows_to_markdown",
    "_rows_to_html",
]
