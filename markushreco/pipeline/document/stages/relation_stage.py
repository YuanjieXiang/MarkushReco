# -*- coding: utf-8 -*-
"""Stage 4: Molecule-Label Coreference & Topological Relation Extraction.

Applies Differentiated and Block-Scoped Coreference:
- Branch 1 (Single molecules & Scaffold series): Directional Proximity Binding
  with strict top-to-bottom prior and 1-to-N scaffold matching. Never enters
  the global ML relation extractor.
- Branch 2 (Reaction Schemes & Matrix Diagrams): Block-Scoped Physical Isolation.
  Molecules and labels are partitioned strictly by their reaction scheme block (chem_bbox).
  Each scheme runs with local relative coordinates in complete isolation, eliminating
  cross-scheme confusion and downward-matching bugs across literature pages.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from markushreco.pipeline.document.context import CoreferenceEntity, DocumentPipelineContext
from markushreco.pipeline.document.relation_extractor import ChemicalRelationExtractor
from markushreco.pipeline.document.stages.base import BasePipelineStage
from markushreco.vision.document.directional_coref import bind_directional_proximity

log = logging.getLogger(__name__)

_CMPD_PREFIX_REGEX = re.compile(r"^\s*\(?[0-9IVXivx]+[a-zA-Z]?\)?\s*[:;=,–\-]", re.IGNORECASE)
_SUBST_REGEX = re.compile(r"(?:\b[RXYZ]\d*\s*=|\\mathsf\{[RXYZ]\}\s*=)", re.IGNORECASE)


class RelationStage(BasePipelineStage):
    """Stage 4: Coreference binding between molecular diagrams and compound labels."""

    name = "relation"

    def __init__(
        self,
        extractor: Optional[ChemicalRelationExtractor] = None,
        min_match_prob: float = 0.30,
    ) -> None:
        self._extractor = extractor
        self.min_match_prob = min_match_prob

    @property
    def extractor(self) -> ChemicalRelationExtractor:
        if self._extractor is None:
            self._extractor = ChemicalRelationExtractor(min_match_prob=self.min_match_prob)
        return self._extractor

    @extractor.setter
    def extractor(self, val: Optional[ChemicalRelationExtractor]) -> None:
        self._extractor = val

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        has_mols = bool(ctx.mol_results) or bool(ctx.placeholders)
        has_text = bool(ctx.text_boxes)
        return has_mols and has_text

    def run(self, ctx: DocumentPipelineContext) -> None:
        log.info("[RelationStage] Starting molecular structure and label coreference...")

        h = float(ctx.meta.get("height", 1000))
        w = float(ctx.meta.get("width", 1000))
        if ctx.image is not None:
            h, w = float(ctx.image.shape[0]), float(ctx.image.shape[1])

        # 1. Collect molecular candidate boxes
        source_mols = ctx.mol_results if ctx.mol_results else ctx.placeholders
        mol_boxes: List[Dict[str, Any]] = []
        for idx, m in enumerate(source_mols):
            mol_boxes.append({
                "global_idx": idx,
                "idx": idx,
                "bbox": m.get("bbox", [0, 0, 10, 10]),
                "id": m.get("id", f"mol_{idx}"),
                "cxsmiles": m.get("cxsmiles", m.get("smiles", "")),
                "is_scaffold": bool(m.get("is_scaffold") or m.get("role") == "scaffold"),
                "branch": m.get("branch", 1),
                "chem_bbox": m.get("chem_bbox"),
            })

        if not mol_boxes:
            log.info("[RelationStage] No molecular structures available for relation pairing.")
            return

        # 2. Build indexed text candidates
        text_candidates: List[Dict[str, Any]] = []
        for idx, tb in enumerate(ctx.text_boxes):
            txt = str(tb.get("text", tb.get("content", ""))).strip()
            text_candidates.append({
                "global_idx": idx,
                "id": tb.get("id", f"text_{idx}"),
                "bbox": tb.get("bbox", [0, 0, 10, 10]),
                "text": txt,
                "content": txt,
                "chem_bbox": tb.get("chem_bbox"),
                "preassigned_mol_id": tb.get("preassigned_mol_id"),
                "is_preassigned": bool(tb.get("is_preassigned")),
                "source": tb.get("source", ""),
                "primary_label": tb.get("primary_label", txt.splitlines()[0] if txt else ""),
            })

        branch1_mols = [m for m in mol_boxes if m.get("branch", 1) == 1]
        branch2_mols = [m for m in mol_boxes if m.get("branch") == 2]

        coref_entities: List[CoreferenceEntity] = []
        mol_assigned_labels: Dict[int, List[str]] = {m["global_idx"]: [] for m in mol_boxes}

        # -------------------------------------------------------------
        # Branch 1 Execution: Directional Proximity (1-to-N Scaffolds)
        # NEVER enters the global ML ChemicalRelationExtractor!
        # -------------------------------------------------------------
        if branch1_mols:
            b1_mol_ids = {str(m["id"]) for m in branch1_mols}
            b1_text_subset: List[Dict[str, Any]] = []

            for tb in text_candidates:
                if not tb["text"]:
                    continue
                # Direct match via preassignment
                if tb.get("preassigned_mol_id") and str(tb["preassigned_mol_id"]) in b1_mol_ids:
                    b1_text_subset.append(tb)
                elif tb.get("source") == "branch1_local_det":
                    b1_text_subset.append(tb)
                elif not branch2_mols and tb.get("source") != "branch2_local_det":
                    # Single-molecule / scaffold page without reaction schemes
                    b1_text_subset.append(tb)
                elif tb.get("chem_bbox"):
                    cb = tb["chem_bbox"]
                    if any(m.get("chem_bbox") == cb for m in branch1_mols):
                        b1_text_subset.append(tb)

            if b1_text_subset:
                links_b1 = bind_directional_proximity(
                    molecules=branch1_mols,
                    text_boxes=b1_text_subset,
                    img_shape=(int(h), int(w)),
                    allow_1_to_n_scaffolds=True,
                )
                for lk in links_b1:
                    m_global = branch1_mols[lk["mol_idx"]]["global_idx"]
                    lbl_global = b1_text_subset[lk["label_idx"]]["global_idx"]
                    txt = lk["label_text"]
                    has_cmpd = bool(_CMPD_PREFIX_REGEX.search(txt))
                    has_subst = bool(_SUBST_REGEX.search(txt))
                    rel_type = "identifier" if has_cmpd or not has_subst else "substituent_def"

                    entity = CoreferenceEntity(
                        mol_idx=m_global,
                        label_idx=lbl_global,
                        mol_bbox=lk["mol_bbox"],
                        label_bbox=lk["label_bbox"],
                        label_text=txt,
                        confidence=lk["confidence"],
                        status="MATCHED",
                        relation_type=rel_type,
                    )
                    coref_entities.append(entity)
                    mol_assigned_labels[m_global].append(txt)

        # -------------------------------------------------------------
        # Branch 2 Execution: Block-Scoped Physical Isolation
        # Grouped strictly by reaction scheme block (chem_bbox) with local relative coordinates!
        # -------------------------------------------------------------
        if branch2_mols:
            scheme_blocks: Dict[Tuple[int, int, int, int], List[Dict[str, Any]]] = {}
            for m in branch2_mols:
                cb = m.get("chem_bbox")
                if cb and len(cb) == 4:
                    k = (int(round(float(cb[0]))), int(round(float(cb[1]))), int(round(float(cb[2]))), int(round(float(cb[3]))))
                else:
                    b = m["bbox"]
                    k = (int(round(float(b[0]))), int(round(float(b[1]))), int(round(float(b[2]))), int(round(float(b[3]))))
                scheme_blocks.setdefault(k, []).append(m)

            for chem_box, m_block in scheme_blocks.items():
                cx1, cy1, cx2, cy2 = chem_box
                cw = max(1.0, float(cx2 - cx1))
                ch = max(1.0, float(cy2 - cy1))

                # Find candidate text boxes strictly within this reaction scheme block
                t_block: List[Dict[str, Any]] = []
                for tb in text_candidates:
                    if not tb["text"]:
                        continue
                    if tb.get("chem_bbox"):
                        tb_cb = tuple(int(round(float(v))) for v in tb["chem_bbox"])
                        if tb_cb == chem_box:
                            t_block.append(tb)
                            continue
                    tbx = tb["bbox"]
                    tcx, tcy = (tbx[0] + tbx[2]) / 2.0, (tbx[1] + tbx[3]) / 2.0
                    if (cx1 - 12.0 <= tcx <= cx2 + 12.0) and (cy1 - 12.0 <= tcy <= cy2 + 12.0):
                        t_block.append(tb)

                if not m_block or not t_block:
                    continue

                # Convert to local relative coordinates within this reaction scheme block
                m_rel: List[Dict[str, Any]] = []
                for m in m_block:
                    mb = m["bbox"]
                    m_rel.append({
                        "idx": len(m_rel),
                        "bbox": [mb[0] - cx1, mb[1] - cy1, mb[2] - cx1, mb[3] - cy1],
                        "id": m["id"],
                        "category": "Structure",
                    })

                t_rel: List[Dict[str, Any]] = []
                for tb in t_block:
                    tx = tb["bbox"]
                    t_rel.append({
                        "idx": len(t_rel),
                        "bbox": [tx[0] - cx1, tx[1] - cy1, tx[2] - cx1, tx[3] - cy1],
                        "text": tb["text"],
                        "category": "ID",
                    })

                links_b2 = self.extractor.match_structures_and_labels(
                    mol_boxes=m_rel,
                    label_boxes=t_rel,
                    img_shape=(int(ch), int(cw)),
                )

                for link in links_b2:
                    m_global = m_block[link.mol_idx]["global_idx"]
                    lbl_global = t_block[link.label_idx]["global_idx"]
                    txt = link.label_text
                    orig_mol = mol_boxes[m_global]
                    orig_tb = ctx.text_boxes[lbl_global]

                    entity = CoreferenceEntity(
                        mol_idx=m_global,
                        label_idx=lbl_global,
                        mol_bbox=orig_mol["bbox"],
                        label_bbox=orig_tb["bbox"],
                        label_text=txt,
                        confidence=link.confidence,
                        status="MATCHED",
                        relation_type="identifier",
                    )
                    coref_entities.append(entity)
                    mol_assigned_labels[m_global].append(txt)

        # 3. Annotate ctx.mol_results (or placeholders) with resolved label strings
        target_list = ctx.mol_results if ctx.mol_results else ctx.placeholders
        for m_idx, labels in mol_assigned_labels.items():
            if m_idx < len(target_list) and labels:
                combined_label = " | ".join(labels)
                target_list[m_idx]["assigned_label"] = combined_label
                target_list[m_idx]["all_labels"] = labels

        ctx.coref_links = coref_entities
        log.info(
            "[RelationStage] Completed: %d relation link(s) bound across %d molecule(s) (branch1=%d, branch2=%d).",
            len(ctx.coref_links),
            len(mol_boxes),
            len(branch1_mols),
            len(branch2_mols),
        )
