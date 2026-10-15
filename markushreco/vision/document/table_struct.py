"""Normalize OCR/MinerU table output into StructuredTable."""

import re
from typing import List, Optional

from markushreco.vision.document.schema import StructuredTable


def normalize_paddle_table(table_item: dict) -> Optional[StructuredTable]:
    """Convert an OCR/MinerU table region into a StructuredTable.

    Handles multiple table output formats:
      - HTML table string (MinerU / SLANet)
      - Pre-parsed nested list [[cell, ...], ...]
      - Flat cell list with row/col metadata
    """
    bbox = table_item.get("bbox")
    if not bbox or len(bbox) != 4:
        return None

    rows = _extract_rows(table_item)
    if not rows:
        return None

    header_idx = _detect_header_row(rows)

    return StructuredTable(
        bbox=[int(v) for v in bbox],
        rows=rows,
        header_row_idx=header_idx,
    )


normalize_table = normalize_paddle_table


def _extract_rows(item: dict) -> List[List[str]]:
    content = item.get("content", "")

    if isinstance(content, str) and content.strip().startswith("<"):
        return _parse_html_table(content)

    if isinstance(content, list):
        rows = []
        for row in content:
            if isinstance(row, list):
                rows.append([str(cell) if cell is not None else "" for cell in row])
            else:
                rows.append([str(row) if row is not None else ""])
        return rows

    cells = item.get("cells", [])
    if cells:
        return _cells_to_rows(cells)

    return []


def _parse_html_table(html: str) -> List[List[str]]:
    tr_pattern = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
    td_pattern = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)

    raw_rows = []
    col_counts = []
    for tr_match in tr_pattern.finditer(html):
        cells = []
        for td_match in td_pattern.finditer(tr_match.group(1)):
            text = re.sub(r"<[^>]+>", "", td_match.group(1)).strip()
            cells.append(text)
        raw_rows.append(cells)
        col_counts.append(len(cells))

    if not raw_rows:
        return []

    max_cols = max(col_counts)
    for row in raw_rows:
        while len(row) < max_cols:
            row.append("")

    return raw_rows


def _cells_to_rows(cells: list) -> List[List[str]]:
    if not cells:
        return []

    max_row = max(c.get("row_id", c.get("row", 0)) for c in cells) + 1
    max_col = max(c.get("col_id", c.get("col", 0)) for c in cells) + 1

    grid = [["" for _ in range(max_col)] for _ in range(max_row)]
    for c in cells:
        r = c.get("row_id", c.get("row", 0))
        col = c.get("col_id", c.get("col", 0))
        text = c.get("text", c.get("content", ""))
        if 0 <= r < max_row and 0 <= col < max_col:
            grid[r][col] = str(text)

    return grid


def _detect_header_row(rows: List[List[str]]) -> int:
    return 0
