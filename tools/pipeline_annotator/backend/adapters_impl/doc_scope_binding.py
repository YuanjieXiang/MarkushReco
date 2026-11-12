"""Rule/ML binding of document text regions to molecules (S4).

The document stage used to link labels to molecules with whole-page geometric
guessing (``doc_utils.bind_relations`` + ``bind_preassigned_labels``), which let a
label attach to a scaffold in a *different* layout region whenever it happened to
be the nearest box.  The link decision itself now lives in ``label_linker``:

* a scope that holds exactly one structure links every text of that scope to it;
* a scope that holds several structures (a reaction scheme) is handed to the
  coreference model as one competition set;
* a text whose own scope holds no structure falls back to the structures of its
  layout domain -- never to the whole page.

Tables are owned by ``table_links`` (they follow their own rule).  Every link
carries its provenance (``link_rule``/``link_scope_id``/``link_confidence``) so the
workbench can explain why two items are connected.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from markushreco.vision.document.label_linker import LabelLink, link_labels
from markushreco.vision.document.region_graph import scope_graph_enabled
from markushreco.vision.document.table_links import link_tables_to_scaffolds

log = logging.getLogger(__name__)

__all__ = ["apply_doc_bindings", "bind_doc_regions_by_scope", "scope_graph_enabled"]

DEFAULT_SIZE = (1266, 1669)


def _molecule_entries(mols: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Molecule boxes as the linker wants them (``mol_id``, pixel bbox, scaffold hint)."""
    entries: List[Dict[str, Any]] = []
    for mol in mols or []:
        bbox = mol.get("bbox") or []
        if len(bbox) != 4:
            continue
        mol_id = mol.get("mol_id") or mol.get("label") or mol.get("id")
        if mol_id is None:
            continue
        entries.append(
            {
                "mol_id": str(mol_id),
                "bbox": [float(v) for v in bbox],
                "role": mol.get("role"),
                "is_scaffold": mol.get("is_scaffold"),
                "has_scaffold": mol.get("has_scaffold"),
                "smiles": mol.get("smiles"),
                "cxsmiles": mol.get("cxsmiles"),
            }
        )
    return entries


def _clear_link(region: Dict[str, Any]) -> bool:
    """Drop a stale link and demote the text; returns True when something changed."""
    changed = False
    for key in ("linked_mol_id", "linked_mol_ids", "link_rule", "link_scope_id", "link_confidence"):
        if key in region:
            region.pop(key, None)
            changed = True
    region.pop("is_label", None)
    if region.get("text_type") == "label_text":
        # Whatever the link, the text is not a structure label: the legacy pass types
        # every region it links as ``label_text``, which is how reaction conditions
        # ended up displayed as a label.
        region["text_type"] = "other_text"
    return changed


def _apply_link(region: Dict[str, Any], link: LabelLink) -> None:
    region["linked_mol_id"] = link.mol_id
    region["linked_mol_ids"] = [link.mol_id]
    region["link_rule"] = link.rule
    region["link_scope_id"] = link.scope
    region["link_confidence"] = round(float(link.confidence), 3)
    region["is_label"] = True
    if not region.get("text_type") or region.get("text_type") == "other_text":
        region["text_type"] = "label_text"


def bind_doc_regions_by_scope(
    regions: List[Dict[str, Any]],
    mols: List[Dict[str, Any]],
    size: Optional[Tuple[int, int]] = None,
) -> Dict[str, Any]:
    """Link text regions to molecules (in place) with the label rules."""
    summary: Dict[str, Any] = {"bound": 0, "cleared": 0, "dropped": 0, "unresolved": []}
    molecules = _molecule_entries(mols)
    texts = [region for region in (regions or []) if region.get("category") == "text"]
    if not molecules or not texts:
        return summary

    result = link_labels(texts, molecules, tuple(size) if size else DEFAULT_SIZE)
    linked: Dict[int, LabelLink] = result.by_index()

    for index, region in enumerate(texts):
        link = linked.get(index)
        if link is None:
            if _clear_link(region):
                summary["cleared"] += 1
            region.pop("relation", None)
            continue
        _apply_link(region, link)
        summary["bound"] += 1

    summary["unresolved"] = [("text", index, reason) for index, reason in result.unresolved]
    log.debug(
        "[DocScope] bound %d text(s), cleared %d stale link(s), %d unresolved",
        summary["bound"],
        summary["cleared"],
        len(summary["unresolved"]),
    )
    return summary


def apply_table_links(regions: List[Dict[str, Any]], mols: List[Dict[str, Any]]) -> int:
    """Link each table to the scaffold(s) above it, and drop stale links (in place)."""
    tables = [region for region in regions if region.get("category") == "table"]
    if not tables:
        return 0
    links = {link.table_index: link for link in link_tables_to_scaffolds(tables, mols)}
    for index, region in enumerate(tables):
        link = links.get(index)
        if link is None:
            for key in ("linked_mol_id", "linked_mol_ids", "link_rule", "link_distance", "relation"):
                region.pop(key, None)
            continue
        region["linked_mol_ids"] = list(link.mol_ids)
        region["linked_mol_id"] = link.mol_ids[0]
        region["link_rule"] = link.rule
        region["link_distance"] = round(float(link.distance), 3)
        region["relation"] = "describes"
    return len(links)


def apply_doc_bindings(
    regions: List[Dict[str, Any]], mols: List[Dict[str, Any]], width: int, height: int
) -> Dict[str, Any]:
    """Run the one canonical binding pipeline for document regions (in place).

    The legacy ``bind_relations`` classifier still owns text typing and table/scaffold
    deduplication, but it links by whole-page proximity: it happily points a table at a
    scaffold in another layout region.  Running it alone (which the OCR stage and the
    orchestrator's relation sync used to do) therefore resurrects exactly the links the
    label rules had dropped.  This helper keeps the single entry point honest: classify
    with the legacy pass, let the label linker decide the text links, then let the
    dedicated table rule (``table_links``) decide the table links.
    """
    summary: Dict[str, Any] = {"bound": 0, "cleared": 0, "unresolved": [], "link_mode": "legacy", "tables": 0}
    if not mols or not regions:
        return summary
    from .doc_utils import bind_preassigned_labels, bind_relations

    bind_relations(regions, mols, width, height)
    if not scope_graph_enabled():
        # Full rollback switch: legacy proximity linking for every region, tables included.
        bind_preassigned_labels(regions, mols)
        return summary
    summary = bind_doc_regions_by_scope(regions, mols, (int(width), int(height)))
    summary["tables"] = apply_table_links(regions, mols)
    summary["link_mode"] = "scope"
    return summary
