"""Routing units derived from layout regions.

A routing unit is ``(crop box, molecules inside it)`` -- exactly what Branch 1 /
Branch 2 need. Two builders exist:

* :func:`build_scope_units` uses the region graph: the unit is the *innermost*
  layout scope that owns each molecule. A nested Chemical Structure container
  therefore becomes one scope instead of swallowing its children, and a ``Table``
  box spanning a structure column stays a table.
* :func:`build_chem_units` is the legacy fallback: walk the pruned Chemical
  Structure boxes and assign molecules by containment ratio. It is kept for the
  ``MARKUSHRECO_SCOPE_GRAPH=0`` rollback path and for callers without upstream
  molecules.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from markushreco.vision.document.region_graph import ROLE_DOMAIN, ROLE_TABLE, SCOPE_ROLES, RegionGraph
from markushreco.vision.document.topo_pruner import box_containment_ratio

RoutingUnit = Tuple[Dict[str, Any], List[int]]
TABLE_LABELS = frozenset({"Table", "table"})


def graph_tables(graph: RegionGraph) -> List[Dict[str, Any]]:
    """Real tables from the region graph, in reading order.

    Only nodes whose final role is ``table`` qualify. A ``Table`` box that holds
    structures is upgraded to ``domain`` by the graph, so it never becomes a table
    that could swallow a scheme; duplicate descriptions of the same pixels have
    already been folded into one node.
    """
    tables: List[Dict[str, Any]] = []
    for node in graph.nodes.values():
        if node.role != ROLE_TABLE or not (set(node.labels or ()) & TABLE_LABELS):
            continue
        # A table nested inside another table is a sub-block of the parent (a rule
        # strip, a header band...), not a separate table: the outer one owns it.
        if any(graph.node(a) is not None and graph.node(a).role == ROLE_TABLE for a in graph.ancestors(node.id)):
            continue
        tables.append(
            {
                "id": node.id,
                "bbox": [int(round(float(v))) for v in node.bbox],
                "label": "Table",
                "category": "table",
                "score": float(node.score or 0.95),
            }
        )
    tables.sort(key=lambda t: (t["bbox"][1], t["bbox"][0]))
    return tables


def _mol_key(struct: Dict[str, Any]) -> str:
    """Molecule identity as used by the region graph (``id`` upstream, ``mol_id`` elsewhere)."""
    return str(struct.get("id") or struct.get("mol_id") or "")


def molecule_inside_table(graph: RegionGraph, mol_key: str) -> bool:
    """True when the molecule sits inside a data table (a cell drawing, not a scheme)."""
    node_id = graph.molecule_scopes.get(mol_key)
    while node_id:
        node = graph.node(node_id)
        if node is None:
            return False
        if node.role == ROLE_TABLE:
            return True
        node_id = node.parent
    return False


def _domain_bbox(graph: RegionGraph, node: Any) -> Optional[List[int]]:
    """Bounding box of the layout domain that owns ``node`` (itself when a domain).

    A text whose own scope holds no molecule falls back to the structures of this
    domain -- never to the whole page, whose ordering says nothing about layout.
    """
    current = node
    while current is not None:
        if current.role == ROLE_DOMAIN:
            return [int(round(float(v))) for v in current.bbox]
        current = graph.node(current.parent) if current.parent else None
    return None


def domain_for_box(graph: RegionGraph, box: Any) -> Optional[List[int]]:
    """Bounding box of the innermost layout domain that contains ``box``'s centre.

    Texts that are extracted *before* scope routing (container captions, body text)
    never meet a unit, so they carry no domain of their own. The graph can still
    name the region that owns them, which keeps the label fallback local instead of
    letting an orphan caption look for a molecule on the whole page.
    """
    if not box or len(box) != 4:
        return None
    cx = (float(box[0]) + float(box[2])) / 2.0
    cy = (float(box[1]) + float(box[3])) / 2.0
    best: Any = None
    best_area: Optional[float] = None
    for node in graph.nodes.values():
        if node.role != ROLE_DOMAIN:
            continue
        bx = node.bbox
        if not (bx[0] <= cx <= bx[2] and bx[1] <= cy <= bx[3]):
            continue
        area = max(1.0, float((bx[2] - bx[0]) * (bx[3] - bx[1])))
        if best_area is None or area < best_area:
            best, best_area = node, area
    if best is None:
        return None
    return [int(round(float(v))) for v in best.bbox]


def build_scope_units(graph: RegionGraph, structs: Sequence[Dict[str, Any]]) -> List[RoutingUnit]:
    """One unit per layout scope that owns at least one molecule, in reading order."""
    by_scope: Dict[str, List[int]] = {}
    for idx, struct in enumerate(structs):
        key = _mol_key(struct)
        if molecule_inside_table(graph, key):
            # Structures drawn inside table cells belong to the table: routing them as
            # their own scheme would let the table's cell text leak into the doc stage.
            continue
        scope_id = graph.molecule_scopes.get(key)
        if scope_id:
            by_scope.setdefault(scope_id, []).append(idx)

    units: List[RoutingUnit] = []
    for scope_id, indices in by_scope.items():
        node = graph.nodes.get(scope_id)
        if node is None or node.role not in SCOPE_ROLES:
            continue
        units.append(
            (
                {
                    "id": scope_id,
                    "bbox": [int(round(float(v))) for v in node.bbox],
                    "score": float(node.score or 0.95),
                    "is_container": node.role == ROLE_DOMAIN,
                    "domain_bbox": _domain_bbox(graph, node),
                },
                indices,
            )
        )
    units.sort(key=lambda unit: (unit[0]["bbox"][1], unit[0]["bbox"][0]))
    return units


def build_chem_units(
    chem_regions: Sequence[Dict[str, Any]],
    scope_only: Sequence[str],
    structs: Sequence[Dict[str, Any]],
) -> List[RoutingUnit]:
    """Legacy units: every routed Chemical Structure box plus the molecules it covers."""
    units: List[RoutingUnit] = []
    for chem_b in chem_regions:
        if str(chem_b.get("id")) in set(scope_only):
            continue
        box = [int(round(float(v))) for v in chem_b["bbox"]]
        matching: List[int] = []
        for idx, struct in enumerate(structs):
            s_box = [int(round(float(v))) for v in struct.get("bbox", [0, 0, 0, 0])]
            cov = box_containment_ratio(s_box, box)
            scx, scy = (s_box[0] + s_box[2]) / 2.0, (s_box[1] + s_box[3]) / 2.0
            if cov >= 0.35 or (box[0] <= scx <= box[2] and box[1] <= scy <= box[3]):
                matching.append(idx)
        units.append(
            (
                {
                    "id": chem_b.get("id"),
                    "bbox": box,
                    "score": float(chem_b.get("score", 0.95)),
                    "is_container": bool(chem_b.get("is_container")),
                },
                matching,
            )
        )
    units.sort(key=lambda unit: (unit[0]["bbox"][1], unit[0]["bbox"][0]))
    return units
