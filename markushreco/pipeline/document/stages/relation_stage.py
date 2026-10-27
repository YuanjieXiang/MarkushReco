# -*- coding: utf-8 -*-
"""Stage 4: Molecule-Label Coreference & Topological Relation Extraction.

Applies spatial-topological alignment and ChemicalRelationExtractor
to bind compound identifier labels and substituent definitions to specific molecular structures,
supporting multi-scaffold schemes where multiple compound definitions belong to a single skeleton.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from markushreco.pipeline.document.context import CoreferenceEntity, DocumentPipelineContext
from markushreco.pipeline.document.relation_extractor import ChemicalRelationExtractor
from markushreco.pipeline.document.stages.base import BasePipelineStage

log = logging.getLogger(__name__)


def _compute_spatial_affinity(
    lbox: List[int],
    mbox: List[int],
    img_w: float,
    img_h: float,
) -> Tuple[float, float]:
    """Calculate spatial affinity and normalized distance between label and molecule."""
    lx1, ly1, lx2, ly2 = lbox
    mx1, my1, mx2, my2 = mbox
    lcx, lcy = (lx1 + lx2) / 2.0, (ly1 + ly2) / 2.0
    mcx, mcy = (mx1 + mx2) / 2.0, (my1 + my2) / 2.0

    h_ov = max(0, min(lx2, mx2) - max(lx1, mx1))
    h_ov_ratio = h_ov / max(1.0, float(lx2 - lx1))

    v_dist = ly1 - my2
    diag = max(1.0, math.hypot(img_w, img_h))
    dist = math.hypot(lcx - mcx, lcy - mcy)

    score = -dist
    # Strongly favor labels positioned underneath the molecule with horizontal overlap
    if -15 <= v_dist <= max(120, img_h * 0.25):
        score += 250.0 + h_ov_ratio * 150.0
    elif v_dist >= -15:
        score += 100.0 + h_ov_ratio * 100.0

    norm_dist = dist / diag
    return score, norm_dist


_SUBST_REGEX = re.compile(r'(?:\b[RXYZ]\d*\s*=|\\mathsf\{[RXYZ]\}\s*=)', re.IGNORECASE)
_CMPD_PREFIX_REGEX = re.compile(r'^\s*\(?[0-9IVXivx]+[a-zA-Z]?\)?\s*[:;=]', re.IGNORECASE)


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
        mol_boxes: List[Dict[str, Any]] = []
        if ctx.mol_results:
            for idx, m in enumerate(ctx.mol_results):
                mol_boxes.append({
                    "idx": idx,
                    "bbox": m.get("bbox", [0, 0, 10, 10]),
                    "id": m.get("id", f"mol_{idx}"),
                })
        elif ctx.placeholders:
            for idx, p in enumerate(ctx.placeholders):
                mol_boxes.append({
                    "idx": idx,
                    "bbox": p.get("bbox", [0, 0, 10, 10]),
                    "id": p.get("id", f"mol_{idx}"),
                })

        if not mol_boxes:
            log.info("[RelationStage] No molecular structures available for relation pairing.")
            return

        # 2. Filter candidate label and substituent boxes
        candidate_labels: List[Tuple[int, Dict[str, Any], str]] = []
        for tb_idx, tb in enumerate(ctx.text_boxes):
            txt = str(tb.get("text", tb.get("content", ""))).strip()
            if not txt:
                continue

            is_id = bool(tb.get("is_identifier"))
            has_subst = bool(_SUBST_REGEX.search(txt))
            has_cmpd = bool(_CMPD_PREFIX_REGEX.search(txt))

            # Strictly require genuine identifier classification or substituent/compound syntax.
            # Completely drop and ignore atomic symbols, conditions, and context text (e.g. HO, MeO, N, O).
            if not is_id and not has_subst and not has_cmpd:
                continue

            rel_type = "identifier" if (is_id or has_cmpd) else "substituent_def"
            candidate_labels.append((tb_idx, tb, rel_type))

        coref_entities: List[CoreferenceEntity] = []
        mol_assigned_labels: Dict[int, List[str]] = {m["idx"]: [] for m in mol_boxes}

        # 3. Spatial and topological binding (supports multi-label per molecule)
        for tb_idx, tb, rel_type in candidate_labels:
            lbox = tb.get("bbox", [0, 0, 10, 10])
            txt = str(tb.get("text", tb.get("content", ""))).strip()

            best_m_idx = None
            best_score = -1e9
            best_norm_dist = 1.0

            for m in mol_boxes:
                score, norm_dist = _compute_spatial_affinity(lbox, m["bbox"], w, h)
                if score > best_score:
                    best_score = score
                    best_m_idx = m["idx"]
                    best_norm_dist = norm_dist

            if best_m_idx is not None:
                # Confidence proportional to spatial closeness, bounded in [0.55, 0.96]
                confidence = max(0.55, min(0.96, 1.0 - best_norm_dist * 1.5))
                m_bbox = mol_boxes[best_m_idx]["bbox"]

                entity = CoreferenceEntity(
                    mol_idx=best_m_idx,
                    label_idx=tb_idx,
                    mol_bbox=m_bbox,
                    label_bbox=lbox,
                    label_text=txt,
                    confidence=confidence,
                    status="MATCHED",
                    relation_type=rel_type,
                )
                coref_entities.append(entity)
                mol_assigned_labels[best_m_idx].append(txt)

        # 4. Annotate ctx.mol_results with resolved label strings
        for m_idx, labels in mol_assigned_labels.items():
            if m_idx < len(ctx.mol_results) and labels:
                combined_label = " | ".join(labels)
                ctx.mol_results[m_idx]["assigned_label"] = combined_label
                ctx.mol_results[m_idx]["all_labels"] = labels

        ctx.coref_links = coref_entities
        log.info(
            "[RelationStage] Completed: %d relation link(s) bound across %d molecule(s) (%d identifiers, %d substituent defs).",
            len(ctx.coref_links),
            len(mol_boxes),
            sum(1 for e in ctx.coref_links if e.relation_type == "identifier"),
            sum(1 for e in ctx.coref_links if e.relation_type == "substituent_def"),
        )
