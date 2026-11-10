"""Rule-based linking of tables to the scaffolds they describe.

A table in a medicinal-chemistry page lists substituent data for the structure drawn
above it, so the geometry rule differs from label binding (``label_linker``):

* only scaffolds are candidates -- a table describes the scaffold, never a
  table-cell substituent (``role == "substituent"`` is excluded);
* the scaffold must sit **above** the table. Reading order is strict here: a table
  behaves like a caption for what precedes it, so boxes below or beside the table
  never win;
* one table prefers a single scaffold (1:1). When several unclaimed scaffolds share
  the row directly above the table, the table describes them jointly (1:N);
* when the detector's table box swallowed the scaffold, the scaffold inside the top
  band of the table is attached instead (``header_inside``) -- this is the fallback
  for the "table frame includes the structure" layout;
* a scaffold is claimed by at most one table; tables are processed in reading order.

The module is pure geometry: it returns :class:`TableLink` records and lets the
caller stamp them (``linked_mol_ids`` / ``link_rule`` / ``link_distance``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "ABOVE_TOLERANCE",
    "HEADER_BAND_RATIO",
    "MAX_GAP",
    "MIN_X_OVERLAP_RATIO",
    "ROW_TOLERANCE",
    "RULE_ABOVE_NEAREST",
    "RULE_ABOVE_ROW",
    "RULE_HEADER_INSIDE",
    "TableLink",
    "link_tables_to_scaffolds",
]

ABOVE_TOLERANCE = 12.0     # a scaffold edge may sit this far past the table top
MAX_GAP = 160.0            # a scaffold further above than this is another block
MIN_X_OVERLAP_RATIO = 0.15  # share of the narrower box that must overlap horizontally
HEADER_BAND_RATIO = 0.25   # top band of a table that may hold the scaffold image
ROW_TOLERANCE = 30.0       # bottoms within this distance are treated as one row

RULE_ABOVE_ROW = "above_row"
RULE_ABOVE_NEAREST = "above_nearest"
RULE_HEADER_INSIDE = "header_inside"


@dataclass(frozen=True)
class TableLink:
    """One table -> scaffold(s) link with its provenance."""

    table_index: int
    mol_ids: Tuple[str, ...]
    rule: str
    distance: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "table_index": self.table_index,
            "mol_ids": list(self.mol_ids),
            "rule": self.rule,
            "distance": round(float(self.distance), 3),
        }


def _box(value: Any) -> Optional[Tuple[float, float, float, float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _x_overlap_ratio(box: Sequence[float], other: Sequence[float]) -> float:
    overlap = min(box[2], other[2]) - max(box[0], other[0])
    if overlap <= 0:
        return 0.0
    narrower = min(box[2] - box[0], other[2] - other[0])
    if narrower <= 0:
        return 0.0
    return overlap / narrower


def _scaffolds(molecules: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    scaffolds: List[Dict[str, Any]] = []
    for mol in molecules or []:
        bbox = _box(mol.get("bbox"))
        if bbox is None:
            continue
        if str(mol.get("role") or "").lower() == "substituent":
            continue
        mol_id = mol.get("mol_id") or mol.get("id") or mol.get("label")
        if mol_id is None:
            continue
        scaffolds.append({"mol_id": str(mol_id), "bbox": bbox})
    return scaffolds


def _above_candidates(scaffolds, table, claimed):
    candidates = []
    for scaffold in scaffolds:
        if scaffold["mol_id"] in claimed:
            continue
        box = scaffold["bbox"]
        gap = table[1] - box[3]
        if gap < -ABOVE_TOLERANCE or gap > MAX_GAP:
            continue
        if _x_overlap_ratio(box, table) < MIN_X_OVERLAP_RATIO:
            continue
        candidates.append((gap, scaffold))
    candidates.sort(key=lambda item: item[0])
    return candidates


def _header_candidates(scaffolds, table, claimed):
    height = table[3] - table[1]
    band_bottom = table[1] + HEADER_BAND_RATIO * height
    half_bottom = table[1] + 0.5 * height
    candidates = []
    for scaffold in scaffolds:
        if scaffold["mol_id"] in claimed:
            continue
        box = scaffold["bbox"]
        # Top of the structure inside the table frame, shallow enough to be the header.
        if box[1] < table[1] - ABOVE_TOLERANCE or box[1] > band_bottom:
            continue
        if box[3] > half_bottom:
            continue
        if _x_overlap_ratio(box, table) < MIN_X_OVERLAP_RATIO:
            continue
        candidates.append((abs(box[1] - table[1]), scaffold))
    candidates.sort(key=lambda item: item[0])
    return candidates


def link_tables_to_scaffolds(
    tables: Sequence[Dict[str, Any]], molecules: Sequence[Dict[str, Any]]
) -> List[TableLink]:
    """Return the table -> scaffold links for one page (tables processed in reading order)."""
    scaffolds = _scaffolds(molecules)
    if not scaffolds:
        return []
    order = []
    for index, table in enumerate(tables or []):
        bbox = _box(table.get("bbox"))
        if bbox is None:
            continue
        order.append((bbox[1], bbox[0], index, bbox))
    order.sort()

    claimed: set = set()
    links: List[TableLink] = []
    for _, _, index, bbox in order:
        above = _above_candidates(scaffolds, bbox, claimed)
        if above:
            nearest_gap, nearest = above[0]
            row = [item for item in above if abs(item[1]["bbox"][3] - nearest["bbox"][3]) <= ROW_TOLERANCE]
            if len(row) > 1:
                row.sort(key=lambda item: item[1]["bbox"][0])  # reading order, left to right
                ids = tuple(item[1]["mol_id"] for item in row)
                rule = RULE_ABOVE_ROW
            else:
                ids = (nearest["mol_id"],)
                rule = RULE_ABOVE_NEAREST
            claimed.update(ids)
            links.append(TableLink(index, ids, rule, nearest_gap))
            continue
        header = _header_candidates(scaffolds, bbox, claimed)
        if header:
            _, scaffold = header[0]
            claimed.add(scaffold["mol_id"])
            # How deep the scaffold reaches into the table frame (positive depth).
            distance = scaffold["bbox"][3] - bbox[1]
            links.append(TableLink(index, (scaffold["mol_id"],), RULE_HEADER_INSIDE, distance))
    return links
