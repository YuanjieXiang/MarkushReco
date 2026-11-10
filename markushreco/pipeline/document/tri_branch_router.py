# -*- coding: utf-8 -*-
"""Adaptive Tri-Branch Molecular Routing Engine.

Implements the three-way molecular execution and text coreference routing:
- Branch 1 ($N \le 1$, Single Molecule Fast-Track):
  Bypasses full-page text detection. Runs localized PP-OCRv6 text detection on local chem_crop.
  Applies "filter-first, recognize-second" with BracketText-OBB AND-filtering to eliminate skeleton
  atom and bracket noise before OCR. Performs directional merging into unified compound cards.
- Branch 2 ($N > 1$, Reaction Scheme / Multi-Molecule Matrix):
  Segments individual molecular skeletons via MolDetV2. Runs localized text detection with OBB
  filtering, recording scheme-block chem_bbox for local-relative coordinate relation extraction.
- Branch 3 (Long-Tail Uncovered Skeletons):
  Detects skeletons outside D-FINE chemical structure regions (IoU < 0.1). Adopts lazy
  transcription without forcing text detection/binding.
- End-of-routing deduplication and monotonically unique text ID assignment.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np

from markushreco.core.utils.geometry import box_iou
from markushreco.pipeline.document.scope_route import (
    ScopeModels,
    TriBranchRoutingResult,
    route_scope_units,
)
from markushreco.pipeline.document.tri_branch_extractor import (
    deduplicate_text_boxes,
    extract_container_text,
    rec_crop_text,
)
from markushreco.vision.document.region_graph import ROLE_TABLE, build_region_graph, scope_graph_enabled
from markushreco.vision.document.topo_pruner import box_containment_ratio
from markushreco.pipeline.document.scope_units import (
    build_chem_units,
    build_scope_units,
    domain_for_box,
    graph_tables,
    molecule_inside_table,
)

logger = logging.getLogger(__name__)

# Preserve legacy helper symbol for backward compatibility
_rec_crop_text = rec_crop_text

# Layout labels that carry page text (see OXR_ID2LABEL). Headers/footers are excluded:
# they are running noise rather than page content.
_BODY_TEXT_LABELS = ("Text", "text", "Title", "title", "Caption", "caption", "Footnote", "footnote")

__all__ = ["TriBranchMolecularRouter", "TriBranchRoutingResult"]


class TriBranchMolecularRouter:
    """Orchestrates adaptive three-branch document molecular processing."""

    def __init__(
        self,
        safe_padding: int = 4,
        atom_intersect_pad: int = 6,
        min_crop_size: int = 8,
    ) -> None:
        self.safe_padding = safe_padding
        self.atom_intersect_pad = atom_intersect_pad
        self.min_crop_size = min_crop_size

    def route(
        self,
        image: np.ndarray,
        retained_boxes: List[Dict[str, Any]],
        mol_det_model: Optional[Any] = None,
        unified_obb_model: Optional[Any] = None,
        mol_rec_model: Optional[Any] = None,
        text_rec_model: Optional[Any] = None,
        text_det_model: Optional[Any] = None,
        molecules: Optional[List[Dict[str, Any]]] = None,
        graph: Optional[Any] = None,
        graph_boxes: Optional[List[Dict[str, Any]]] = None,
    ) -> TriBranchRoutingResult:
        h, w = image.shape[:2]
        result = TriBranchRoutingResult()

        # 1. Separate retained Chemical Structures, Tables, and container-internal text
        chem_regions: List[Dict[str, Any]] = []
        for b in retained_boxes:
            lbl = b.get("label", "")
            if lbl in ("Chemical Structure", "chemical structure"):
                chem_regions.append(b)
            elif lbl in ("Table", "table"):
                result.tables.append(b)
            elif b.get("enclosed_in_container"):
                bx = b.get("bbox", [0, 0, 0, 0])
                if len(bx) == 4 and (bx[2] > bx[0]) and (bx[3] > bx[1]):
                    extract_container_text(
                        image=image,
                        box_info=b,
                        text_det_model=text_det_model,
                        text_rec_model=text_rec_model,
                        target_list=result.text_boxes,
                    )
            elif lbl in _BODY_TEXT_LABELS:
                # Standalone page text (Title / Text / Caption / Footnote). It is page
                # content, so it is transcribed here; but it is NOT inside a chemistry
                # container, therefore chem_bbox is cleared so downstream relation
                # binding cannot mistake a paragraph for a scheme scope.
                bx = b.get("bbox", [0, 0, 0, 0])
                if len(bx) == 4 and (bx[2] > bx[0]) and (bx[3] > bx[1]):
                    start_idx = len(result.text_boxes)
                    extract_container_text(
                        image=image,
                        box_info=b,
                        text_det_model=text_det_model,
                        text_rec_model=text_rec_model,
                        target_list=result.text_boxes,
                    )
                    for tb in result.text_boxes[start_idx:]:
                        tb["chem_bbox"] = None
                        tb["source"] = "body_text"

        # 2. Build the molecule inventory for this page.
        #    When ``molecules`` is provided (the annotator passes Stage-2 mol results),
        #    they are authoritative: no MolDetV2 / MolScribe call is made here, so the
        #    molecular identity used by text binding is the same identity the rest of
        #    the pipeline sees. Only callers without upstream molecules (standalone
        #    document pipeline) fall back to detection.
        using_upstream_molecules = molecules is not None
        all_det_structs: List[Dict[str, Any]] = []
        if using_upstream_molecules:
            for m in molecules or []:
                if not isinstance(m, dict):
                    continue
                m_bx = m.get("bbox") or m.get("crop_box") or [0, 0, 0, 0]
                if len(m_bx) != 4:
                    continue
                all_det_structs.append({
                    "bbox": [int(round(float(v))) for v in m_bx],
                    "id": str(m.get("mol_id") or m.get("label") or m.get("id") or ""),
                    "atoms": m.get("atoms") or [],
                    "polygon": m.get("polygon"),
                    "score": float(m.get("score", 1.0) or 1.0),
                })
        elif mol_det_model is not None:
            try:
                det_res = mol_det_model.predict([image])
            except Exception as e_det:
                # Without molecule detection every branch assignment is guesswork, so
                # this must fail loudly instead of silently producing branch-1 crops.
                raise RuntimeError(f"[TriBranchRouter] molecule detection failed: {e_det}") from e_det
            all_det_structs = det_res[0].get("structures", []) if det_res else []

        covered_moldet_indices: set[int] = set()

        # A layout container is a *scope*, never a molecule region: the regions to route
        # are its children. Routing the container as well would swallow every child
        # molecule into one N>1 scheme branch and stamp the container's text onto them.
        scope_only: set[str] = {str(b.get("id")) for b in chem_regions if b.get("is_container")}
        routed_chem = [b for b in chem_regions if str(b.get("id")) not in scope_only]

        # 3. Route each layout scope (crop + the molecules that live inside it).
        #    The scope graph is the primary source: a nested Chemical Structure container
        #    is one scope, and a Table box spanning a structure column never swallows the
        #    structures. ``build_chem_units`` keeps the previous behaviour for callers
        #    without upstream molecules or when scope routing is switched off.
        scope_graph = graph
        if scope_graph is None and using_upstream_molecules and scope_graph_enabled():
            # ``graph_boxes`` lets the caller hand over *every* layout description of the
            # page (the raw OXR boxes). Pruning drops figures, and a figure that shares
            # its pixels with a Table is exactly the evidence that the "Table" is a
            # reaction scheme rather than a table of values (p10).
            scope_graph = build_region_graph(
                graph_boxes if graph_boxes is not None else retained_boxes,
                [{"mol_id": str(s.get("id")), "bbox": s.get("bbox", [0, 0, 0, 0])} for s in all_det_structs],
            )
        units = (
            build_scope_units(scope_graph, all_det_structs)
            if scope_graph is not None
            else build_chem_units(chem_regions, scope_only, all_det_structs)
        )
        for _unit_box, _unit_indices in units:
            covered_moldet_indices.update(_unit_indices)

        # 4. Route every scope. Branch 1 and Branch 2 are the same operation with a
        #    different molecule count (see scope_route.py): a wide box holding several
        #    structures is routed exactly like a scheme row, while a single-molecule box
        #    gets the very same label filter and directional binding. Nesting comes from
        #    the scope units themselves, so a scope inside another scope is routed first
        #    and its labels never reach the outer scope's molecules.
        route_scope_units(
            image=image,
            units=units,
            structs=all_det_structs,
            result=result,
            models=ScopeModels(
                text_det=text_det_model,
                text_rec=text_rec_model,
                obb=unified_obb_model,
                mol_rec=mol_rec_model,
            ),
            safe_padding=self.safe_padding,
            min_crop_size=self.min_crop_size,
        )

        # 3b. Tables come from the region graph when one is available. A "Table" box
        #     that holds structures or other regions describes a *domain*; keeping it as
        #     a table made one page-wide box swallow a whole scheme row and claim a
        #     molecule from an unrelated domain. The graph already folds duplicate
        #     descriptions of the same pixels and decides the role by evidence.
        if scope_graph is not None:
            result.tables = graph_tables(scope_graph)
            # Container/body texts are transcribed before routing (step 1) and never
            # meet a scope unit, so they would fall through the doc stage with no
            # scope at all. Give them the domain that owns them: a caption printed
            # just under a structure box is still inside that region's figure.
            for text_box in result.text_boxes:
                if text_box.get("domain_bbox") is None:
                    text_box["domain_bbox"] = domain_for_box(scope_graph, text_box.get("bbox"))

        # -------------------------------------------------------------
        # Branch 3: Long-Tail Uncovered Skeletons (IoU < 0.1 with all D-FINE)
        # When upstream molecules are authoritative nothing is "discovered" here, but a
        # molecule that no retained layout region claimed must still get a scope:
        # silently skipping it made molecules vanish from the document stage (the
        # molecule stage had found them, the reader never saw them).
        # -------------------------------------------------------------
        for s_idx, s in enumerate(all_det_structs):
            if s_idx in covered_moldet_indices:
                continue
            if scope_graph is not None and molecule_inside_table(scope_graph, str(s.get("id") or s.get("mol_id") or "")):
                # A structure drawn inside a table cell belongs to that table; giving it
                # a branch-3 card would put cell text next to a table drawing.
                continue
            s_box = [int(round(float(v))) for v in s.get("bbox", [0, 0, 10, 10])]
            is_covered = any(
                box_iou(s_box, chem_b["bbox"]) >= 0.10 or box_containment_ratio(s_box, chem_b["bbox"]) >= 0.20
                for chem_b in routed_chem
            )
            if is_covered:
                continue
            sx1, sy1, sx2, sy2 = s_box
            mx1, my1 = max(0, sx1 - self.safe_padding), max(0, sy1 - self.safe_padding)
            mx2, my2 = min(w, sx2 + self.safe_padding), min(h, sy2 + self.safe_padding)
            s_crop = image[my1:my2, mx1:mx2].copy()
            if s_crop.shape[0] < self.min_crop_size or s_crop.shape[1] < self.min_crop_size:
                continue
            mol_id = str(s.get("id") or "") or f"mol_{len(result.placeholders)}"
            result.placeholders.append({
                "id": mol_id,
                "bbox": [mx1, my1, mx2, my2],
                "chem_bbox": [mx1, my1, mx2, my2],
                "crop": s_crop,
                "branch": 3,
                "source": "branch3_uncovered",
                "score": float(s.get("score", 0.88)),
            })

        # 4. Deduplicate overlapping caption/container boxes and chemical structure local boxes
        deduped_texts = deduplicate_text_boxes(result.text_boxes, iou_thresh=0.50, containment_thresh=0.70)

        # 5. Assign strictly unique, monotonically increasing IDs ('text_0', 'text_1', ...)
        new_bindings: Dict[str, str] = {}
        for idx, tb in enumerate(deduped_texts):
            old_id = tb.get("id")
            new_id = f"text_{idx}"
            tb["id"] = new_id
            if old_id and old_id in result.preassigned_bindings:
                new_bindings[new_id] = result.preassigned_bindings[old_id]
            elif tb.get("preassigned_mol_id"):
                new_bindings[new_id] = str(tb["preassigned_mol_id"])

        result.text_boxes = deduped_texts
        result.preassigned_bindings = new_bindings

        return result
