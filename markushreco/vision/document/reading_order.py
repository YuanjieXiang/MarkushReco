"""Text line sorting — cluster by y-coordinate into rows, order left-to-right."""

from typing import Any, List


def sort_text_blocks(
    blocks: List[Any],
    y_threshold: float = 10.0,
    x_threshold: float = 200.0,
) -> List[List]:
    """Sort text blocks into reading-order rows.

    Each block must have a ``bbox`` attribute or key: [xmin, ymin, xmax, ymax].
    Returns rows of blocks, top-to-bottom, left-to-right within each row.

    Args:
        blocks: list of objects with .bbox [xmin, ymin, xmax, ymax].
        y_threshold: max y-difference for blocks in the same row.
        x_threshold: max x-distance for blocks in the same row (prevents
            far-apart text on the same line from merging).
    """
    if not blocks:
        return []

    indexed = []
    for b in blocks:
        bbox = b.bbox if hasattr(b, 'bbox') else b['bbox']
        center_y = (bbox[1] + bbox[3]) / 2.0
        left_x = bbox[0]
        indexed.append((center_y, left_x, b))

    indexed.sort(key=lambda t: t[0])

    rows = []
    current_row = []

    for i, (cy, lx, b) in enumerate(indexed):
        if i == 0:
            current_row.append((lx, b))
        else:
            prev_cy, prev_lx, _ = indexed[i - 1]
            if abs(cy - prev_cy) <= y_threshold and abs(lx - prev_lx) < x_threshold:
                current_row.append((lx, b))
            else:
                if current_row:
                    rows.append(current_row)
                current_row = [(lx, b)]

    if current_row:
        rows.append(current_row)

    return [sorted(row, key=lambda t: t[0]) for row in rows]


def merge_row_texts(rows: List[List]) -> List[str]:
    """Merge each row's text into a single string, joined by space."""
    result = []
    for row in rows:
        texts = []
        for _, b in row:
            text = b.text if hasattr(b, 'text') else b.get('text', '')
            if text:
                texts.append(text)
        line = " ".join(texts).strip()
        if line:
            result.append(line)
    return result
