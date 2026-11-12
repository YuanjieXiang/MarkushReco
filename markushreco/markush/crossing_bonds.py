# -*- coding: utf-8 -*-
"""Crossing Bonds and Traversing Boundary Integration (Category 2).

Responsibilities:
1. Detect and resolve bonds crossing bracket bounding contours
2. Validate head-to-tail connectivity and polymer cross-linking endpoints
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np

logger = logging.getLogger(__name__)


def detect_crossing_bonds_for_contour(
    atoms: List[Dict[str, Any]],
    bonds: List[Dict[str, Any]],
    contour_polygon: np.ndarray,
    image_shape: Tuple[int, int],
    exclude_bonds: Optional[Sequence[int]] = None,
) -> List[int]:
    """Detect indices of bonds where one endpoint is inside the contour and one is outside."""
    h, w = image_shape[:2]
    crossing: List[int] = []
    excluded = set(exclude_bonds or [])

    for b_idx, bond in enumerate(bonds):
        if b_idx in excluded:
            continue
        ep = bond.get("endpoint_atoms", (bond.get("source"), bond.get("target")))
        if ep is None or len(ep) < 2:
            continue
        try:
            u, v = int(ep[0]), int(ep[1])
        except (TypeError, ValueError, IndexError):
            continue
        if u < 0 or v < 0 or u >= len(atoms) or v >= len(atoms):
            continue

        pt_u = (float(atoms[u].get("x", 0.0)) * w, float(atoms[u].get("y", 0.0)) * h)
        pt_v = (float(atoms[v].get("x", 0.0)) * w, float(atoms[v].get("y", 0.0)) * h)

        u_inside = cv2.pointPolygonTest(contour_polygon, pt_u, False) >= 0
        v_inside = cv2.pointPolygonTest(contour_polygon, pt_v, False) >= 0

        if u_inside != v_inside:
            crossing.append(b_idx)

    return crossing
