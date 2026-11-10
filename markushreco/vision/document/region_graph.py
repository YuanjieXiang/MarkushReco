"""Layout region graph: one node per *physical* page region.

The layout model describes the same page area several times -- at different
scales and under different labels (a big ``Table`` that is really a reaction
scheme, a ``Chemical Structure`` container that also spans two structures...).
Downstream code used to consume those boxes as a flat list of facts, which is
why text/molecule relations were ultimately decided by raw distance.

This module turns the raw boxes into a small tree:

    region nodes (Chemical Structure / Table)  ->  merged by duplicate overlap
                                              ->  linked parent/child by nesting
                                              ->  role decided by evidence:
                                                  domain | chem | table | decoration
    text items                                ->  attached to the deepest node
                                                  that contains them

Roles are evidence driven on purpose: a box labelled ``Table`` whose cells
contain molecular structures is a *domain* (a scope), not a table -- otherwise
it would be emitted as a table region and steal an arbitrary molecule.

The module is pure geometry: it never loads a model and never writes stage data.
"""

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

SCOPE_GRAPH_ENV = "MARKUSHRECO_SCOPE_GRAPH"
_OFF_VALUES = frozenset({"0", "false", "no", "off"})


def scope_graph_enabled() -> bool:
    """Whether layout-scope routing/binding is active (``MARKUSHRECO_SCOPE_GRAPH=0`` opts out)."""
    return os.environ.get(SCOPE_GRAPH_ENV, "").strip().lower() not in _OFF_VALUES


ROLE_DOMAIN = "domain"
ROLE_CHEM = "chem"
ROLE_TABLE = "table"
ROLE_DECORATION = "decoration"
ROLES = (ROLE_DOMAIN, ROLE_CHEM, ROLE_TABLE, ROLE_DECORATION)
SCOPE_ROLES = (ROLE_DOMAIN, ROLE_CHEM)

CHEM_LABELS = frozenset({"Chemical Structure", "chemical structure"})
TABLE_LABELS = frozenset({"Table", "table"})
# A "Picture" label on the same pixels as a "Table" label means the layout model saw
# a figure (reaction scheme) that another head called a table.
FIGURE_LABELS = frozenset({"Picture", "picture", "Figure", "figure", "Image", "image"})
HEADER_FOOTER_LABELS = frozenset({"Page-header", "page-header", "Page-footer", "page-footer"})
REGION_LABELS = CHEM_LABELS | TABLE_LABELS

# Duplicate/nesting thresholds live in region_metrics (imported at the bottom of the
# constants block) so the graph module only contains the graph algorithm itself.

# A text-only region is a table when its text items form a grid.
GRID_MIN_ROWS = 2
GRID_MIN_COLS = 2
GRID_ROW_TOLERANCE = 0.5


@dataclass
class RegionNode:
    """One physical region of the page."""

    id: str
    bbox: List[int]
    score: float
    labels: Set[str] = field(default_factory=set)
    role: str = ROLE_DECORATION
    parent: Optional[str] = None
    children: List[str] = field(default_factory=list)
    molecules: List[str] = field(default_factory=list)
    texts: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "bbox": [int(v) for v in self.bbox],
            "score": round(float(self.score), 4),
            "labels": sorted(self.labels),
            "role": self.role,
            "parent": self.parent,
            "children": list(self.children),
            "molecules": list(self.molecules),
            "texts": len(self.texts),
        }


@dataclass
class RegionGraph:
    """Tree of region nodes plus molecule/text assignments."""

    nodes: Dict[str, RegionNode] = field(default_factory=dict)
    roots: List[str] = field(default_factory=list)
    molecule_scopes: Dict[str, str] = field(default_factory=dict)
    text_scopes: List[Optional[str]] = field(default_factory=list)
    text_fallbacks: List[bool] = field(default_factory=list)

    # -- queries ---------------------------------------------------------
    def node(self, node_id: Optional[str]) -> Optional[RegionNode]:
        return self.nodes.get(node_id) if node_id else None

    def scopes(self) -> List[RegionNode]:
        return [n for n in self.nodes.values() if n.role in SCOPE_ROLES]

    def tables(self) -> List[RegionNode]:
        return [n for n in self.nodes.values() if n.role == ROLE_TABLE]

    def molecules_in(self, node_id: str) -> List[str]:
        node = self.nodes.get(node_id)
        return list(node.molecules) if node else []

    def scope_for_molecule(self, mol_id: str) -> Optional[str]:
        return self.molecule_scopes.get(mol_id)

    def ancestors(self, node_id: str) -> List[str]:
        chain: List[str] = []
        cur = self.nodes.get(node_id)
        while cur is not None and cur.parent:
            cur = self.nodes.get(cur.parent)
            if cur is None:
                break
            chain.append(cur.id)
        return chain

    def node_for_box(self, bbox: Any) -> Optional[RegionNode]:
        """Deepest node that contains ``bbox`` (no fallback)."""
        box = _norm(bbox)
        if box is None:
            return None
        return _deepest_node(list(self.nodes.values()), box)

    def scope_for_box(self, bbox: Any) -> Optional[str]:
        """Deepest node containing ``bbox``, else its reading-order predecessor."""
        box = _norm(bbox)
        if box is None:
            return None
        nodes = list(self.nodes.values())
        node = _deepest_node(nodes, box) or _nearest_above(nodes, box)
        return node.id if node is not None else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": [n.to_dict() for n in sorted(self.nodes.values(), key=lambda n: (n.bbox[1], n.bbox[0]))],
            "roots": list(self.roots),
            "molecule_scopes": dict(self.molecule_scopes),
            "text_scopes": list(self.text_scopes),
            "text_fallbacks": [i for i, flag in enumerate(self.text_fallbacks) if flag],
        }

    def summary(self) -> Dict[str, int]:
        counts = {role: 0 for role in ROLES}
        for node in self.nodes.values():
            counts[node.role] = counts.get(node.role, 0) + 1
        return counts


# ----------------------------------------------------------------------
# geometry helpers live in region_metrics (re-exported for callers)
# ----------------------------------------------------------------------
from markushreco.vision.document.region_metrics import (  # noqa: E402
    MOLECULE_CONTAINMENT,
    PARENT_AREA_RATIO,
    PARENT_CONTAINMENT,
    SAME_REGION_IOU,
    SAME_REGION_MUTUAL,
    SAME_REGION_PADDING,
    SAME_REGION_PADDING_RATIO,
    _area,
    _containment,
    _inter,
    _iou,
    _norm,
    _x_overlap_ratio,
    same_region,
)


def _label_of(box: Dict[str, Any]) -> str:
    return str(box.get("label") or box.get("type") or box.get("category") or "")


# ----------------------------------------------------------------------
# step 1: merge duplicate descriptions of the same region
# ----------------------------------------------------------------------
def merge_duplicate_regions(boxes: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Union-find merge of region boxes that describe the same area."""
    items: List[Dict[str, Any]] = []
    for box in boxes:
        label = _label_of(box)
        if label not in REGION_LABELS and label not in FIGURE_LABELS:
            continue
        bbox = _norm(box.get("bbox"))
        if bbox is None:
            continue
        items.append(
            {
                "bbox": [int(round(v)) for v in bbox],
                "score": float(box.get("score", 0.0) or 0.0),
                "label": label,
            }
        )
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if same_region(items[i]["bbox"], items[j]["bbox"]):
                union(i, j)

    groups: Dict[int, List[int]] = {}
    for idx in range(len(items)):
        groups.setdefault(find(idx), []).append(idx)

    merged: List[Dict[str, Any]] = []
    for member_ids in groups.values():
        labels = {items[k]["label"] for k in member_ids}
        if not (labels & REGION_LABELS):
            # A figure on its own stays invisible to routing; it only matters as the
            # second description of a table region (Table + Picture on same pixels).
            continue
        best = max(member_ids, key=lambda k: items[k]["score"])
        merged.append(
            {
                "bbox": list(items[best]["bbox"]),
                "score": items[best]["score"],
                "labels": labels,
                "members": member_ids,
            }
        )
    merged.sort(key=lambda m: -m["score"])
    return merged


# ----------------------------------------------------------------------
# step 2: nesting tree
# ----------------------------------------------------------------------
def _build_parents(regions: List[Dict[str, Any]]) -> List[Optional[int]]:
    parents: List[Optional[int]] = []
    for i, node in enumerate(regions):
        best: Optional[int] = None
        best_area = float("inf")
        for j, other in enumerate(regions):
            if i == j:
                continue
            if _containment(node["bbox"], other["bbox"]) < PARENT_CONTAINMENT:
                continue
            area_ratio = _area(other["bbox"]) / max(1.0, _area(node["bbox"]))
            if area_ratio < PARENT_AREA_RATIO:
                continue
            if _area(other["bbox"]) < best_area:
                best, best_area = j, _area(other["bbox"])
        parents.append(best)
    return parents


# ----------------------------------------------------------------------
# step 3: text grid evidence (for table role)
# ----------------------------------------------------------------------
def _text_grid(texts: Sequence[Dict[str, Any]]) -> Tuple[int, int]:
    boxes = [_norm(t.get("bbox")) for t in texts]
    boxes = [b for b in boxes if b is not None]
    if len(boxes) < GRID_MIN_ROWS * GRID_MIN_COLS:
        return 0, 0
    boxes.sort(key=lambda b: b[1])
    rows: List[float] = []
    for box in boxes:
        height = max(1.0, box[3] - box[1])
        if not rows or abs(box[1] - rows[-1]) > GRID_ROW_TOLERANCE * height:
            rows.append(box[1])
    cols: List[float] = []
    for box in sorted(boxes, key=lambda b: b[0]):
        width = max(1.0, box[2] - box[0])
        if not cols or abs(box[0] - cols[-1]) > GRID_ROW_TOLERANCE * width:
            cols.append(box[0])
    return len(rows), len(cols)


# ----------------------------------------------------------------------
# step 4: assign molecules and texts to the deepest node
# ----------------------------------------------------------------------
def _deepest_node(nodes: List[RegionNode], bbox: Sequence[float]) -> Optional[RegionNode]:
    """Deepest (smallest) node that contains ``bbox``."""
    best: Optional[RegionNode] = None
    for node in nodes:
        if _containment(bbox, node.bbox) < MOLECULE_CONTAINMENT:
            continue
        if best is None or _area(node.bbox) < _area(best.bbox):
            best = node
    return best


def _nearest_above(nodes: List["RegionNode"], bbox: Sequence[float]) -> Optional["RegionNode"]:
    """Node ending closest above ``bbox`` (reading-order predecessor).

    Horizontally overlapping nodes win over merely close ones: a label under a
    structure must not be adopted by a neighbouring column that ends slightly
    higher.
    """
    overlapping: List[Tuple[float, "RegionNode"]] = []
    others: List[Tuple[float, "RegionNode"]] = []
    for node in nodes:
        if node.role == ROLE_DECORATION:
            continue
        gap = bbox[1] - node.bbox[3]
        if gap < 0:
            continue
        entry = (gap, node)
        if _x_overlap_ratio(bbox, node.bbox) >= 0.15:
            overlapping.append(entry)
        else:
            others.append(entry)
    pool = overlapping or others
    if not pool:
        return None
    return min(pool, key=lambda item: item[0])[1]


def _flatten_structure_nesting(nodes: List["RegionNode"], by_id: Dict[str, "RegionNode"]) -> None:
    """A structure region is a leaf scope: it never groups other structure regions.

    Layout detection describes one scheme row several times: p10 has a wide box
    over the first two structures *and* a tight box over the second one.  Reading
    that as "the tight box is a detail of the wide box" would nest one structure
    inside another, although both are peers in the same row.  Molecules are the
    scope of their own structure, so such children are lifted to the nearest
    ancestor that owns no molecule itself -- which keeps every structure in its
    own scope and never lets a wide box swallow a neighbour's molecule.
    """
    for node in nodes:
        if not node.molecules or not node.children:
            continue
        kept: List[str] = []
        for child_id in node.children:
            child = by_id[child_id]
            if not child.molecules:
                kept.append(child_id)
                continue
            target = by_id[node.parent] if node.parent else None
            while target is not None and target.molecules:
                target = by_id[target.parent] if target.parent else None
            child.parent = target.id if target is not None else None
            if target is not None:
                target.children.append(child.id)
        node.children = kept


def _molecule_id(mol: Dict[str, Any]) -> Optional[str]:
    for key in ("mol_id", "id", "label"):
        value = mol.get(key)
        if value:
            return str(value)
    return None


# ----------------------------------------------------------------------
# public entry point
# ----------------------------------------------------------------------
def build_region_graph(
    raw_boxes: Sequence[Dict[str, Any]],
    molecules: Optional[Sequence[Dict[str, Any]]] = None,
    texts: Optional[Sequence[Dict[str, Any]]] = None,
) -> RegionGraph:
    """Build the region tree and assign molecules/texts to its nodes."""
    regions = merge_duplicate_regions(raw_boxes or [])
    parents = _build_parents(regions)

    nodes: List[RegionNode] = []
    for idx, region in enumerate(regions):
        nodes.append(
            RegionNode(
                id=f"region_{idx}",
                bbox=list(region["bbox"]),
                score=float(region["score"]),
                labels=set(region["labels"]),
            )
        )
    for idx, parent_idx in enumerate(parents):
        if parent_idx is None:
            continue
        nodes[idx].parent = nodes[parent_idx].id
        nodes[parent_idx].children.append(nodes[idx].id)

    for mol in molecules or []:
        mol_id = _molecule_id(mol)
        bbox = _norm(mol.get("bbox"))
        if not mol_id or bbox is None:
            continue
        owner = _deepest_node(nodes, bbox)
        if owner is not None:
            owner.molecules.append(mol_id)

    # A structure owns a scope; it must not absorb a neighbouring structure that
    # a second, overlapping detection placed inside it (see p10's wide box).
    _flatten_structure_nesting(nodes, {node.id: node for node in nodes})

    # Texts are attached in two passes: first the ones that sit inside a region
    # (they are evidence for the *table* role), then -- once roles exist -- the
    # orphans are attached to their reading-order predecessor.
    placed: List[Optional[RegionNode]] = []
    for idx, text in enumerate(texts or []):
        bbox = _norm(text.get("bbox"))
        owner = _deepest_node(nodes, bbox) if bbox is not None else None
        if owner is not None:
            owner.texts.append(
                {
                    "index": idx,
                    "bbox": [int(round(v)) for v in bbox],
                    "text": text.get("text", ""),
                }
            )
        placed.append(owner)

    # Children are always smaller than their parent (PARENT_AREA_RATIO > 1), so
    # ascending area order guarantees a parent is decided after all its children.
    scope_child: Dict[str, bool] = {}
    for node in sorted(nodes, key=lambda n: _area(n.bbox)):
        has_scope_child = any(scope_child.get(child, False) for child in node.children)
        is_table_labelled = bool(node.labels & TABLE_LABELS)
        is_figure_labelled = bool(node.labels & FIGURE_LABELS)
        if is_table_labelled and is_figure_labelled:
            # The same pixels were described as a table *and* as a picture: that is
            # a reaction scheme / figure, not a table of values (p10's page-wide
            # scheme band is exactly this case).
            role = ROLE_DOMAIN if (node.molecules or has_scope_child) else ROLE_DECORATION
        elif is_table_labelled:
            # A data table may well hold structure drawings inside its cells (SAR
            # tables do). The label stays authoritative: keep it a table, and let
            # routing treat the structures inside as table contents.
            role = ROLE_TABLE
        elif has_scope_child:
            role = ROLE_DOMAIN
        elif node.molecules:
            role = ROLE_CHEM
        else:
            rows, cols = _text_grid(node.texts)
            role = ROLE_TABLE if rows >= GRID_MIN_ROWS and cols >= GRID_MIN_COLS else ROLE_DECORATION
        node.role = role
        scope_child[node.id] = role in SCOPE_ROLES

    text_scopes: List[Optional[str]] = []
    text_fallbacks: List[bool] = []
    for idx, (text, owner) in enumerate(zip(texts or [], placed)):
        fallback = False
        if owner is None:
            bbox = _norm(text.get("bbox"))
            owner = _nearest_above(nodes, bbox) if bbox is not None else None
            fallback = owner is not None
            if owner is not None:
                owner.texts.append(
                    {
                        "index": idx,
                        "bbox": [int(round(v)) for v in bbox],
                        "text": text.get("text", ""),
                    }
                )
        text_scopes.append(owner.id if owner is not None else None)
        text_fallbacks.append(fallback)

    graph = RegionGraph(nodes={n.id: n for n in nodes}, text_scopes=text_scopes, text_fallbacks=text_fallbacks)
    graph.roots = [n.id for n in nodes if n.parent is None]
    graph.molecule_scopes = {
        mol_id: node.id for node in nodes for mol_id in node.molecules
    }
    return graph
