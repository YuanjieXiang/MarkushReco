# -*- coding: utf-8 -*-
"""
Document Analysis, Topological Pruning & Tri-Branch Molecular Routing Facades.

Decouples document domain operations from pipeline stages and annotator adapters:
- `prune_layout_boxes`: Topological layout filtering and container decomposition ("去大留小").
- `discriminate_atom_labels`: Pure geometric discrimination between internal atoms and external labels.
- `filter_candidate_label_boxes`: "Filter-first, recognize-second" text candidate box filtering.
- `merge_adjacent_text_boxes`: Directional horizontal and vertical multi-line text box merging.
- `bind_directional_proximity`: Directional proximity binding with 1-to-N scaffold support.
- `route_document_molecules`: Adaptive tri-branch molecular execution and text routing.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from markushreco.pipeline.document.tri_branch_router import (
    TriBranchMolecularRouter,
    TriBranchRoutingResult,
)
from markushreco.vision.document.directional_coref import bind_directional_proximity
from markushreco.vision.document.directional_merger import merge_adjacent_text_boxes
from markushreco.vision.document.label_filter import filter_candidate_label_boxes
from markushreco.vision.document.topo_pruner import topo_prune_layout_boxes

logger = logging.getLogger(__name__)


def prune_layout_boxes(
    boxes: List[Dict[str, Any]],
    image_width: int,
    image_height: int,
    conf_threshold: float = 0.25,
    nms_iou_threshold: float = 0.85,
    min_box_size: int = 4,
    include_text: bool = False,
    keep_containers: bool = False,
) -> List[Dict[str, Any]]:
    """Execute Positive Retention and Container Decomposition ("去大留小") on raw layout detections.

    ``include_text=True`` keeps body text blocks (Text/Title/Caption/Footnote) alive.
    The document-reading pipeline must pass it, otherwise the page is reduced to
    chemical structures and tables before OCR and every paragraph disappears.

    ``keep_containers=True`` also returns the outer container boxes (marked
    ``is_container``), so a router can attribute nested text/tables to the scope they
    belong to instead of seeing orphan children whose ``container_id`` points nowhere.
    """
    if not boxes:
        return []
    return topo_prune_layout_boxes(
        boxes=boxes,
        image_width=image_width,
        image_height=image_height,
        conf_threshold=conf_threshold,
        nms_iou_threshold=nms_iou_threshold,
        min_box_size=min_box_size,
        include_text=include_text,
        keep_containers=keep_containers,
    )


def discriminate_atom_labels(
    text_boxes: List[Dict[str, Any]],
    atom_coords: List[Tuple[float, float]],
    pad: int = 5,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Geometrically discriminate text boxes into external molecule labels vs internal atom labels."""
    if not text_boxes:
        return [], []
    if not atom_coords:
        return list(text_boxes), []

    external_labels: List[Dict[str, Any]] = []
    internal_atoms: List[Dict[str, Any]] = []

    for tb in text_boxes:
        bx = tb.get("bbox", [0, 0, 0, 0])
        tx1, ty1, tx2, ty2 = float(bx[0]), float(bx[1]), float(bx[2]), float(bx[3])

        is_atom = False
        for ax, ay in atom_coords:
            if (tx1 - pad) <= ax <= (tx2 + pad) and (ty1 - pad) <= ay <= (ty2 + pad):
                is_atom = True
                break

        if is_atom:
            internal_atoms.append(tb)
        else:
            external_labels.append(tb)

    return external_labels, internal_atoms


def route_document_molecules(
    image: np.ndarray,
    retained_boxes: List[Dict[str, Any]],
    mol_det_model: Optional[Any] = None,
    unified_obb_model: Optional[Any] = None,
    mol_rec_model: Optional[Any] = None,
    text_rec_model: Optional[Any] = None,
    text_det_model: Optional[Any] = None,
    router: Optional[TriBranchMolecularRouter] = None,
    molecules: Optional[List[Dict[str, Any]]] = None,
    graph_boxes: Optional[List[Dict[str, Any]]] = None,
) -> TriBranchRoutingResult:
    """Execute adaptive three-branch molecular execution and text coreference routing.

    ``molecules`` are the already-recognised molecules of this page (Stage 2 output).
    Supplying them makes the router consume them instead of running MolDetV2 and
    MolScribe again, which keeps molecule identity consistent across stages.

    ``graph_boxes`` are the layout boxes used to build the region graph; callers that
    pruned the layout should pass the *raw* boxes so duplicate descriptions of the same
    pixels (a Table and a Picture on identical coordinates) can be reconciled.
    """
    if router is None:
        router = TriBranchMolecularRouter()

    # Gracefully resolve missing models if model_loader is available. Molecule models
    # are only resolved when the caller did not supply upstream molecules.
    need_mol_models = molecules is None
    if (need_mol_models and (mol_det_model is None or mol_rec_model is None)) or unified_obb_model is None or text_det_model is None:
        try:
            from markushreco.vision.models import model_loader

            if need_mol_models and mol_det_model is None:
                mol_det_model = model_loader.get_mol_extract()
            if unified_obb_model is None:
                unified_obb_model = model_loader.get_unified_obb_det()
            if need_mol_models and mol_rec_model is None:
                mol_rec_model = model_loader.get_mol_rec()
            if text_rec_model is None:
                text_rec_model = model_loader.get_text_rec()
            if text_det_model is None and hasattr(model_loader, "get_text_det"):
                text_det_model = model_loader.get_text_det()
        except Exception as e_loader:
            logger.debug("[route_document_molecules] model_loader auto-fetch notice: %s", e_loader)

    return router.route(
        image=image,
        retained_boxes=retained_boxes,
        mol_det_model=mol_det_model,
        unified_obb_model=unified_obb_model,
        mol_rec_model=mol_rec_model,
        text_rec_model=text_rec_model,
        text_det_model=text_det_model,
        molecules=molecules,
        graph_boxes=graph_boxes,
    )


__all__ = [
    "prune_layout_boxes",
    "discriminate_atom_labels",
    "filter_candidate_label_boxes",
    "merge_adjacent_text_boxes",
    "bind_directional_proximity",
    "route_document_molecules",
    "TriBranchMolecularRouter",
    "TriBranchRoutingResult",
]
