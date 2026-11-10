"""Repair already-stored document payloads at startup (links only, no inference).

The document payload lives next to ``mol.json``, so the current linking rules can be
replayed on data written by older code. These heals exist because a stale link is
visible in the workbench long after the rule that produced it has been retired.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)


def _strip_table_links(regions: Iterable[dict]) -> int:
    """Drop legacy table links (proxy links have no ``link_rule`` provenance)."""
    stripped = 0
    for region in regions:
        if not isinstance(region, dict) or region.get("category") != "table":
            continue
        if not region.get("linked_mol_id") or region.get("link_rule"):
            continue
        region.pop("linked_mol_id", None)
        region.pop("linked_mol_ids", None)
        region.pop("relation", None)
        stripped += 1
    return stripped


def _doc_payload_paths(db: Any) -> set[str]:
    """Every document payload path stored by the doc / 3b OCR stages."""
    paths: set[str] = set()
    with db._lock, db.get_conn() as conn:
        rows = conn.execute(
            "SELECT data_path, confirmed_data_path FROM stage_records "
            "WHERE stage_name IN ('doc', 'doc_ocr')"
        ).fetchall()
    for row in rows:
        for key in ("data_path", "confirmed_data_path"):
            try:
                value = row[key]
            except (IndexError, KeyError):
                value = None
            if value:
                paths.add(str(value))
    return paths


def strip_legacy_table_links(db: Any) -> int:
    """Remove table->molecule links that the retired proximity binder wrote.

    Older document data carries table links without ``link_rule`` provenance, which
    the UI renders as a connection between a table and a molecule that may sit in a
    completely different region. Cleaning the stored payloads on startup fixes
    already-reviewed sessions without forcing the document stage to run again; the
    rule-based links are then added back by :func:`relink_stored_doc_tables`.
    """
    return _rewrite_doc_payloads(db, _strip_table_links, "removed %s legacy table->molecule link(s)")


def _strip_retired_text_links(regions: Iterable[dict]) -> int:
    """Drop label links made by the retired "text right of a structure" rule."""
    stripped = 0
    for region in regions:
        if not isinstance(region, dict) or region.get("category") != "text":
            continue
        if region.get("link_rule") != "right":
            continue
        region.pop("linked_mol_id", None)
        region.pop("linked_mol_ids", None)
        region.pop("link_rule", None)
        region.pop("link_scope_id", None)
        region.pop("link_distance", None)
        region.pop("is_label", None)
        if region.get("text_type") == "label_text":
            region["text_type"] = "other_text"
        stripped += 1
    return stripped


def strip_retired_text_links(db: Any) -> int:
    """Clean labels the removed "right of a structure" rule had attached.

    Reaction conditions and bond annotations sit in the gap between two structures,
    so the retired rule made them look like labels of the left-hand structure.
    """
    return _rewrite_doc_payloads(db, _strip_retired_text_links, "dropped %s retired right-rule label link(s)")


def _rewrite_doc_payloads(db: Any, transform: Any, message: str) -> int:
    """Apply ``transform(regions)`` to every stored document payload; return the total."""
    cleaned = 0
    for raw in _doc_payload_paths(db):
        path = Path(raw)
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.debug("TaskReconcile: cannot read %s: %s", path, exc)
            continue
        regions = data.get("regions")
        if not isinstance(regions, list):
            continue
        touched = transform(regions)
        if not touched:
            continue
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            log.warning("TaskReconcile: cannot rewrite %s: %s", path, exc)
            continue
        cleaned += touched
    if cleaned:
        log.info("TaskReconcile: " + message + ".", cleaned)
    return cleaned


def _relink_tables(regions: list, molecules: list) -> int:
    """Apply the table rule to stored regions; returns how many tables changed."""
    from markushreco.vision.document.table_links import link_tables_to_scaffolds

    tables = [region for region in regions if isinstance(region, dict) and region.get("category") == "table"]
    if not tables:
        return 0
    links = {link.table_index: link for link in link_tables_to_scaffolds(tables, molecules)}
    changed = 0
    for index, region in enumerate(tables):
        link = links.get(index)
        if link is None:
            wanted = (None, None, None, None)
        else:
            wanted = (list(link.mol_ids), link.mol_ids[0], link.rule, round(float(link.distance), 3))
        current = (
            region.get("linked_mol_ids"),
            region.get("linked_mol_id"),
            region.get("link_rule"),
            region.get("link_distance"),
        )
        if current == wanted:
            continue
        for key in ("linked_mol_ids", "linked_mol_id", "link_rule", "link_distance", "relation"):
            region.pop(key, None)
        if link is not None:
            region["linked_mol_ids"] = list(link.mol_ids)
            region["linked_mol_id"] = link.mol_ids[0]
            region["link_rule"] = link.rule
            region["link_distance"] = round(float(link.distance), 3)
            region["relation"] = "describes"
        changed += 1
    return changed


def relink_stored_doc_tables(db: Any) -> int:
    """Recompute table->scaffold links for already-stored document payloads.

    Document data written before the table rule existed carries no table link at all.
    The molecules live next to the payload (``mol.json`` in the task directory), so the
    rule can be replayed without running inference again.
    """
    updated = 0
    for raw in _doc_payload_paths(db):
        path = Path(raw)
        if not path.exists():
            continue
        mol_path = path.parent / "mol.json"
        if not mol_path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            mol_data = json.loads(mol_path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.debug("TaskReconcile: cannot read %s / %s: %s", path, mol_path, exc)
            continue
        regions = data.get("regions")
        molecules = mol_data.get("molecules") if isinstance(mol_data, dict) else None
        if not isinstance(regions, list) or not isinstance(molecules, list):
            continue
        changed = _relink_tables(regions, molecules)
        if not changed:
            continue
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            log.warning("TaskReconcile: cannot rewrite %s: %s", path, exc)
            continue
        updated += changed
    if updated:
        log.info("TaskReconcile: refreshed table->scaffold links on %s table region(s).", updated)
    return updated


def _text_link_signature(regions: list) -> dict:
    """Current text->molecule link of every text region, keyed by region id/index."""
    signature = {}
    for index, region in enumerate(regions):
        if not isinstance(region, dict) or region.get("category") != "text":
            continue
        signature[index] = (
            region.get("linked_mol_id"),
            tuple(region.get("linked_mol_ids") or ()) or None,
            region.get("link_rule"),
            region.get("link_scope_id"),
        )
    return signature


def rebind_stored_doc_labels(db: Any) -> int:
    """Replay the label rules on stored document payloads (scope-mode pages only).

    The label rule changed from "nearest text below, guessed by geometry" to "one
    structure links its whole scope, several structures compete in the coreference
    model".  Stored links therefore carry the old provenance (or a link the new rule
    would refuse).  The molecules sit next to the payload, so the rule can be replayed
    without running the document stage again.
    """
    from .adapters_impl.doc_scope_binding import bind_doc_regions_by_scope

    updated = 0
    for raw in _doc_payload_paths(db):
        path = Path(raw)
        if not path.exists():
            continue
        mol_path = path.parent / "mol.json"
        if not mol_path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            mol_data = json.loads(mol_path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.debug("TaskReconcile: cannot read %s / %s: %s", path, mol_path, exc)
            continue
        if data.get("link_mode") != "scope":
            continue  # legacy pages keep legacy links
        regions = data.get("regions")
        molecules = mol_data.get("molecules") if isinstance(mol_data, dict) else None
        if not isinstance(regions, list) or not isinstance(molecules, list):
            continue
        before = _text_link_signature(regions)
        try:
            bind_doc_regions_by_scope(regions, molecules, tuple(data.get("image_size") or ()))
        except Exception as exc:
            log.warning("TaskReconcile: cannot rebind %s: %s", path, exc)
            continue
        if _text_link_signature(regions) == before:
            continue
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            log.warning("TaskReconcile: cannot rewrite %s: %s", path, exc)
            continue
        updated += 1
    if updated:
        log.info("TaskReconcile: rebound text labels on %s stored document payload(s).", updated)
    return updated
