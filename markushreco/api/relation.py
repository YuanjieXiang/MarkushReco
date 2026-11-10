# -*- coding: utf-8 -*-
"""
Topological Relation and Coreference Resolution API.
Binds molecular Markush scaffolds with corresponding tables, compound identifier labels,
and substituent definitions using 50D geometric features and Hungarian bipartite matching.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple, Union

from markushreco.core.utils.geometry import normalize_bbox
from markushreco.pipeline.document.relation_extractor import ChemicalRelationExtractor, CoreferenceLink
from markushreco.vision.document.schema import StructuredTable, TextBlock

log = logging.getLogger(__name__)

_DEFAULT_EXTRACTOR: Optional[ChemicalRelationExtractor] = None


def _get_relation_extractor(min_match_prob: float = 0.30) -> ChemicalRelationExtractor:
    """Retrieve or lazily create cached ChemicalRelationExtractor singleton."""
    global _DEFAULT_EXTRACTOR
    if _DEFAULT_EXTRACTOR is None or getattr(_DEFAULT_EXTRACTOR, "min_match_prob", None) != min_match_prob:
        _DEFAULT_EXTRACTOR = ChemicalRelationExtractor(min_match_prob=min_match_prob)
    return _DEFAULT_EXTRACTOR


def _normalize_bbox(box: Any, w: float, h: float) -> List[int]:
    """Ensure bbox is [x1, y1, x2, y2] integers (delegated to geometry.normalize_bbox)."""
    res = normalize_bbox(box, bounds=(w, h))
    return res if res is not None else [0, 0, int(w), int(h)]


def resolve_scaffold_relations(
    molecules: List[Dict[str, Any]],
    tables: List[Union[Dict[str, Any], StructuredTable]],
    texts: List[Union[Dict[str, Any], TextBlock, str]],
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Resolve and bind spatial-topological relationships between Markush scaffolds,
    tables, and text blocks.

    Uses 50D geometric feature scoring with Hungarian bipartite optimization
    and spatial affinity heuristics to associate each table and text element
    with its primary Markush scaffold.

    Args:
        molecules: List of candidate molecule structures with 'bbox', 'id', 'cxsmiles'.
        tables: List of candidate tables (dicts or StructuredTable instances).
        texts: List of candidate text blocks (dicts, TextBlock instances, or strings).
        meta: Optional metadata dict containing image 'width', 'height'.

    Returns:
        Dict containing:
          - scaffold_mappings: List of per-scaffold dictionary records with assigned
                               tables, texts, and labels.
          - table_to_scaffold: Mapping from table index -> scaffold index.
          - text_to_scaffold: Mapping from text block index -> scaffold index.
          - coref_links: Structured Hungarian matching links.
    """
    if not molecules:
        return {
            "scaffold_mappings": [],
            "table_to_scaffold": {},
            "text_to_scaffold": {},
            "coref_links": [],
        }

    # 1. Determine canvas dimensions
    meta_dict = meta or {}
    w = float(meta_dict.get("width", 1000.0))
    h = float(meta_dict.get("height", 1000.0))

    # Infer larger dimension if bboxes exceed default
    for m in molecules:
        bbox = m.get("bbox", [])
        if len(bbox) == 4:
            w = max(w, float(bbox[2]))
            h = max(h, float(bbox[3]))

    # 2. Normalize molecule candidate boxes
    norm_mols: List[Dict[str, Any]] = []
    for idx, m in enumerate(molecules):
        m_id = str(m.get("id", f"mol_{idx}"))
        m_box = _normalize_bbox(m.get("bbox"), w, h)
        cxsmiles = str(m.get("cxsmiles", m.get("smiles", "")))
        norm_mols.append({
            "idx": idx,
            "id": m_id,
            "bbox": m_box,
            "cxsmiles": cxsmiles,
            "raw": m,
        })

    # 3. Normalize text candidate blocks
    norm_texts: List[Dict[str, Any]] = []
    for idx, t in enumerate(texts):
        if isinstance(t, str):
            txt = t.strip()
            t_box = [0, 0, int(w), int(h)]
        elif isinstance(t, TextBlock):
            txt = t.text.strip()
            t_box = _normalize_bbox(t.bbox, w, h)
        elif isinstance(t, dict):
            txt = str(t.get("text", t.get("content", ""))).strip()
            t_box = _normalize_bbox(t.get("bbox"), w, h)
        else:
            txt = str(t).strip()
            t_box = [0, 0, int(w), int(h)]

        norm_texts.append({
            "idx": idx,
            "bbox": t_box,
            "text": txt,
            "content": txt,
        })

    # 4. Normalize tables
    norm_tables: List[Dict[str, Any]] = []
    for idx, tbl in enumerate(tables):
        if isinstance(tbl, StructuredTable):
            tbl_box = _normalize_bbox(tbl.bbox, w, h)
            tbl_html = tbl.html
            tbl_content = "\n".join(" | ".join(row) for row in tbl.rows)
        elif isinstance(tbl, dict):
            tbl_box = _normalize_bbox(tbl.get("bbox"), w, h)
            tbl_html = str(tbl.get("html", ""))
            tbl_content = str(tbl.get("content", tbl.get("markdown", "")))
        else:
            tbl_box = [0, 0, int(w), int(h)]
            tbl_html = ""
            tbl_content = str(tbl)

        norm_tables.append({
            "idx": idx,
            "bbox": tbl_box,
            "html": tbl_html,
            "content": tbl_content,
        })

    # 5. Separate candidate molecules (scaffolds & general) from subordinate substituents
    cand_mols = [
        m for m in norm_mols
        if m.get("raw", {}).get("role") != "substituent"
    ]
    if not cand_mols:
        cand_mols = norm_mols

    cand_scaffolds = []
    for m in norm_mols:
        raw_m = m.get("raw", {})
        if raw_m.get("role") == "scaffold" or raw_m.get("is_scaffold"):
            cand_scaffolds.append(m)
        elif raw_m.get("role") is None:
            # When role is not explicitly specified, inspect CXSMILES / smiles for variable points
            smi = m.get("cxsmiles") or str(raw_m.get("smiles", ""))
            if "*" in smi or "[*:" in smi or "_R" in smi or "R" in smi:
                cand_scaffolds.append(m)
    # Note: ordinary molecules never link to tables; if page lacks backbone, tables remain unlinked

    # Coreference Matching for in-figure text labels (Directional Proximity + Hungarian Fallback)
    links: List[CoreferenceLink] = []
    text_to_scaffold: Dict[int, int] = {}

    if cand_mols and norm_texts:
        try:
            from markushreco.vision.document.directional_coref import bind_directional_proximity

            dir_links = bind_directional_proximity(
                molecules=cand_mols,
                text_boxes=norm_texts,
                img_shape=(int(h), int(w)),
                allow_1_to_n_scaffolds=True,
            )
            for dl in dir_links:
                orig_mol_idx = cand_mols[dl["mol_idx"]]["idx"]
                orig_lbl_idx = norm_texts[dl["label_idx"]]["idx"]
                text_to_scaffold[orig_lbl_idx] = orig_mol_idx
                links.append(
                    CoreferenceLink(
                        mol_idx=dl["mol_idx"],
                        label_idx=dl["label_idx"],
                        mol_bbox=dl["mol_bbox"],
                        label_bbox=dl["label_bbox"],
                        label_text=dl["label_text"],
                        confidence=dl["confidence"],
                        status=dl.get("status", "MATCHED"),
                    )
                )

            # Fallback to ML ChemicalRelationExtractor for remaining unlinked text items
            unmatched_texts = [t for t in norm_texts if t["idx"] not in text_to_scaffold]
            if unmatched_texts:
                extractor = _get_relation_extractor(min_match_prob=0.30)
                ml_links = extractor.match_structures_and_labels(
                    mol_boxes=[{"bbox": m["bbox"], "idx": m["idx"]} for m in cand_mols],
                    label_boxes=[{"bbox": t["bbox"], "text": t["text"], "idx": t["idx"]} for t in unmatched_texts],
                    img_shape=(int(h), int(w)),
                )
                for link in ml_links:
                    orig_mol_idx = cand_mols[link.mol_idx]["idx"]
                    orig_lbl_idx = unmatched_texts[link.label_idx]["idx"]
                    if orig_lbl_idx not in text_to_scaffold:
                        text_to_scaffold[orig_lbl_idx] = orig_mol_idx
                        links.append(link)
        except Exception as e_coref:
            log.warning("Coreference matching error: %s", e_coref)

    # 6. Map tables to candidate Markush scaffolds using chemical domain prior (1-to-many supported)
    table_to_scaffold: Dict[int, int] = {}
    table_to_scaffolds: Dict[int, List[int]] = {}
    for tbl in norm_tables:
        tbl_idx = tbl["idx"]
        tx1, ty1, tx2, ty2 = tbl["bbox"]
        scored_scaffolds: List[Tuple[float, int]] = []

        for m in cand_scaffolds:
            mx1, my1, mx2, my2 = m["bbox"]
            h_ov = max(0, min(tx2, mx2) - max(tx1, mx1))
            min_w = max(1.0, float(min(tx2 - tx1, mx2 - mx1)))
            h_ov_ratio = h_ov / min_w

            # Heuristic A: Scaffold inside table or table header
            is_inside = (tx1 - 40 <= mx1 and mx2 <= tx2 + 40 and ty1 - 40 <= my1 and my2 <= ty2 + 60)
            # Heuristic B: Scaffold is adjacent to table (above or below table with horizontal alignment)
            scaffold_adjacent = (my2 <= ty1 + 100 and my1 <= ty1) or (ty2 <= my1 + 100 and ty1 <= my1)

            if is_inside:
                score = 300.0 + h_ov_ratio * 100.0
            elif scaffold_adjacent and h_ov_ratio > 0.15:
                v_dist = min(abs(ty1 - my2), abs(my1 - ty2))
                score = 200.0 + h_ov_ratio * 150.0 - (v_dist / max(1.0, float(h))) * 100.0
            else:
                score = -1.0

            if score > 0:
                scored_scaffolds.append((score, m["idx"]))

        if scored_scaffolds:
            scored_scaffolds.sort(key=lambda item: item[0], reverse=True)
            matched_indices = [idx for _, idx in scored_scaffolds]
            table_to_scaffold[tbl_idx] = matched_indices[0]
            table_to_scaffolds[tbl_idx] = matched_indices

    # 7. Aggregate mappings per scaffold
    scaffold_mappings: List[Dict[str, Any]] = []
    for m in norm_mols:
        m_idx = m["idx"]
        assigned_table_objs = [
            tables[t_idx] for t_idx, s_list in table_to_scaffolds.items() if m_idx in s_list
        ]
        assigned_text_objs = [
            texts[txt_idx] for txt_idx, s_idx in text_to_scaffold.items() if s_idx == m_idx
        ]
        assigned_labels = [
            norm_texts[txt_idx]["text"]
            for txt_idx, s_idx in text_to_scaffold.items()
            if s_idx == m_idx and norm_texts[txt_idx]["text"]
        ]

        scaffold_mappings.append({
            "scaffold_idx": m_idx,
            "scaffold_id": m["id"],
            "bbox": m["bbox"],
            "cxsmiles": m["cxsmiles"],
            "assigned_tables": assigned_table_objs,
            "assigned_texts": assigned_text_objs,
            "assigned_labels": assigned_labels,
        })

    serialized_links = [
        {
            "mol_idx": cand_mols[l.mol_idx]["idx"],
            "label_idx": norm_texts[l.label_idx]["idx"],
            "mol_bbox": l.mol_bbox,
            "label_bbox": l.label_bbox,
            "label_text": l.label_text,
            "confidence": l.confidence,
            "status": l.status,
        }
        for l in links
    ]

    return {
        "scaffold_mappings": scaffold_mappings,
        "table_to_scaffold": table_to_scaffold,
        "table_to_scaffolds": table_to_scaffolds,
        "text_to_scaffold": text_to_scaffold,
        "coref_links": serialized_links,
    }

