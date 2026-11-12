# -*- coding: utf-8 -*-
"""Topological Relation Extraction & Hungarian Coreference Resolver.

Pairs molecular structures with identifier text labels using 50D geometric,
directional, and competitive ranking features solved via Hungarian bipartite matching.
"""

from __future__ import annotations

import logging
import math
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import scipy.optimize

log = logging.getLogger(__name__)

try:
    import sklearn
    import sklearn.ensemble
    import sklearn.preprocessing
except ImportError as e:
    log.debug("sklearn not available for relation extraction: %s", e)
except Exception as e:
    log.debug("Unexpected error loading sklearn: %s", e)

_RESOURCE_DIR = Path(__file__).resolve().parents[2] / "resources" / "weights"
MODEL_PATH = _RESOURCE_DIR / "best_relation_model.pkl"
SCALER_PATH = _RESOURCE_DIR / "feature_scaler.pkl"


@dataclass
class CoreferenceLink:
    """Consolidated entity binding between a molecular structure and an identifier label."""
    mol_idx: int
    label_idx: int
    mol_bbox: List[int]
    label_bbox: List[int]
    label_text: str
    confidence: float
    status: str = "MATCHED"


class ChemicalRelationExtractor:
    """Pre-trained topological relation extraction & global Hungarian matcher."""

    def __init__(
        self,
        model_path: Optional[Union[str, Path]] = None,
        scaler_path: Optional[Union[str, Path]] = None,
        min_match_prob: float = 0.30,
    ):
        self.model_path = Path(model_path) if model_path else MODEL_PATH
        self.scaler_path = Path(scaler_path) if scaler_path else SCALER_PATH
        self.min_match_prob = min_match_prob
        self.model = None
        self.scaler = None
        self.use_scaled = False
        self.feature_names: List[str] = []
        self._load()

    def _load(self):
        try:
            if self.model_path and self.model_path.exists():
                with open(self.model_path, 'rb') as f:
                    data = pickle.load(f)
                self.model = data.get('model')
                self.feature_names = data.get('feature_names', [])
                self.use_scaled = bool(data.get('use_scaled', False))
                log.info("Loaded ChemicalRelationExtractor from %s (use_scaled=%s)", self.model_path, self.use_scaled)
        except Exception as e:
            log.warning("Failed to load relation model from %s: %s", self.model_path, e)
            self.model = None

        try:
            if self.scaler_path and self.scaler_path.exists():
                with open(self.scaler_path, 'rb') as f:
                    self.scaler = pickle.load(f)
                log.info("Loaded feature scaler from %s", self.scaler_path)
        except Exception as e:
            log.warning("Failed to load scaler from %s: %s", self.scaler_path, e)
            self.scaler = None

    def match_structures_and_labels(
        self,
        mol_boxes: List[Dict[str, Any]],
        label_boxes: List[Dict[str, Any]],
        img_shape: Tuple[int, int],
    ) -> List[CoreferenceLink]:
        """Globally pair molecular structures with identifier labels.

        Args:
            mol_boxes: List of dicts, each with 'bbox': [x, y, w, h] or [x1, y1, x2, y2].
            label_boxes: List of dicts with 'bbox' and 'text' (or 'content').
            img_shape: (height, width).

        Returns:
            List of CoreferenceLink objects for matched pairs.
        """
        if not mol_boxes or not label_boxes:
            return []

        h_img, w_img = img_shape[:2]
        w_img = max(float(w_img), 1.0)
        h_img = max(float(h_img), 1.0)

        # Standardize boxes to [x, y, w, h] in normalized coordinates
        def _to_norm(b: Dict[str, Any]) -> Dict[str, float]:
            raw = b.get('bbox', [0, 0, 10, 10])
            if raw[2] > raw[0] and raw[3] > raw[1] and raw[2] <= w_img and raw[3] <= h_img:
                # [x1, y1, x2, y2]
                rx, ry, rw, rh = raw[0], raw[1], raw[2] - raw[0], raw[3] - raw[1]
            else:
                rx, ry, rw, rh = raw[0], raw[1], raw[2], raw[3]

            nx = float(rx) / w_img
            ny = float(ry) / h_img
            nw = max(float(rw) / w_img, 1e-5)
            nh = max(float(rh) / h_img, 1e-5)
            ncx = nx + nw / 2.0
            ncy = ny + nh / 2.0
            return {
                'x': nx, 'y': ny, 'w': nw, 'h': nh,
                'cx': ncx, 'cy': ncy,
                'area': nw * nh,
                'aspect_ratio': nw / (nh + 1e-6),
                'raw_bbox': [int(rx), int(ry), int(rw), int(rh)],
            }

        norm_mols = [_to_norm(mb) for mb in mol_boxes]
        norm_labels = [_to_norm(lb) for lb in label_boxes]

        num_m = len(norm_mols)
        num_l = len(norm_labels)

        # Precompute pairwise distances & competition rankings
        # Distance matrix (mols x labels)
        dist_mat = np.zeros((num_m, num_l), dtype=np.float32)
        gap_mat = np.zeros((num_m, num_l), dtype=np.float32)

        for m_idx, sm in enumerate(norm_mols):
            for l_idx, tl in enumerate(norm_labels):
                d = math.hypot(tl['cx'] - sm['cx'], tl['cy'] - sm['cy'])
                hg = max(0.0, max(sm['x'], tl['x']) - min(sm['x'] + sm['w'], tl['x'] + tl['w']))
                vg = max(0.0, max(sm['y'], tl['y']) - min(sm['y'] + sm['h'], tl['y'] + tl['h']))
                gap_d = math.hypot(hg, vg)
                dist_mat[m_idx, l_idx] = d
                gap_mat[m_idx, l_idx] = gap_d

        # Ranking maps
        # For each mol, rank labels
        s_rank_map = {}
        s_gap_rank_map = {}
        for m_idx in range(num_m):
            dists = [(dist_mat[m_idx, l_idx], l_idx) for l_idx in range(num_l)]
            sorted_d = sorted(dists, key=lambda x: x[0])
            min_d = sorted_d[0][0] if sorted_d else 1.0
            for rank, (d, l_idx) in enumerate(sorted_d):
                s_rank_map[(m_idx, l_idx)] = (rank, d / (min_d + 1e-6))

            gaps = [(gap_mat[m_idx, l_idx], l_idx) for l_idx in range(num_l)]
            sorted_g = sorted(gaps, key=lambda x: x[0])
            for rank, (g, l_idx) in enumerate(sorted_g):
                s_gap_rank_map[(m_idx, l_idx)] = rank

        # For each label, rank mols
        t_rank_map = {}
        t_gap_rank_map = {}
        for l_idx in range(num_l):
            dists = [(dist_mat[m_idx, l_idx], m_idx) for m_idx in range(num_m)]
            sorted_d = sorted(dists, key=lambda x: x[0])
            min_d = sorted_d[0][0] if sorted_d else 1.0
            for rank, (d, m_idx) in enumerate(sorted_d):
                t_rank_map[(m_idx, l_idx)] = (rank, d / (min_d + 1e-6))

            gaps = [(gap_mat[m_idx, l_idx], m_idx) for m_idx in range(num_m)]
            sorted_g = sorted(gaps, key=lambda x: x[0])
            for rank, (g, m_idx) in enumerate(sorted_g):
                t_gap_rank_map[(m_idx, l_idx)] = rank

        all_boxes_count = num_m + num_l
        all_centers = [(sm['cx'], sm['cy']) for sm in norm_mols] + [(tl['cx'], tl['cy']) for tl in norm_labels]

        # Extract features for all pairs
        pair_features = []
        pair_indices = []

        for m_idx, sm in enumerate(norm_mols):
            for l_idx, tl in enumerate(norm_labels):
                cat_A_oh = [1.0, 0.0, 0.0, 0.0]
                cat_B_oh = [0.0, 0.0, 1.0, 0.0]  # Cat 3: identifier
                is_struct_id = 1.0
                is_struct_text = 0.0

                geo_A = [sm['cx'], sm['cy'], sm['w'], sm['h'], sm['area'], sm['aspect_ratio']]
                geo_B = [tl['cx'], tl['cy'], tl['w'], tl['h'], tl['area'], tl['aspect_ratio']]

                dx = tl['cx'] - sm['cx']
                dy = tl['cy'] - sm['cy']
                dist = dist_mat[m_idx, l_idx]
                manhattan = abs(dx) + abs(dy)
                angle = math.atan2(dy, dx)
                sin_ang = math.sin(angle)
                cos_ang = math.cos(angle)

                h_gap = max(0.0, max(sm['x'], tl['x']) - min(sm['x'] + sm['w'], tl['x'] + tl['w']))
                v_gap = max(0.0, max(sm['y'], tl['y']) - min(sm['y'] + sm['h'], tl['y'] + tl['h']))
                gap_dist = gap_mat[m_idx, l_idx]

                log_area_ratio = math.log((sm['area'] + 1e-6) / (tl['area'] + 1e-6))
                log_w_ratio = math.log((sm['w'] + 1e-6) / (tl['w'] + 1e-6))
                log_h_ratio = math.log((sm['h'] + 1e-6) / (tl['h'] + 1e-6))

                ix1 = max(sm['x'], tl['x'])
                iy1 = max(sm['y'], tl['y'])
                ix2 = min(sm['x'] + sm['w'], tl['x'] + tl['w'])
                iy2 = min(sm['y'] + sm['h'], tl['y'] + tl['h'])
                inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                union = sm['area'] + tl['area'] - inter
                iou = inter / (union + 1e-6)
                overlap_A = inter / (sm['area'] + 1e-6)
                overlap_B = inter / (tl['area'] + 1e-6)

                is_below = 1.0 if (dy > 0 and abs(dx) <= (sm['w'] + tl['w']) / 2.0) else 0.0
                is_above = 1.0 if (dy < 0 and abs(dx) <= (sm['w'] + tl['w']) / 2.0) else 0.0
                is_right = 1.0 if (dx > 0 and abs(dy) <= (sm['h'] + tl['h']) / 2.0) else 0.0
                is_left  = 1.0 if (dx < 0 and abs(dy) <= (sm['h'] + tl['h']) / 2.0) else 0.0

                rank_t_in_s, ratio_t_in_s = s_rank_map.get((m_idx, l_idx), (0, 1.0))
                rank_s_in_t, ratio_s_in_t = t_rank_map.get((m_idx, l_idx), (0, 1.0))
                gap_rank_t_in_s = s_gap_rank_map.get((m_idx, l_idx), 0)
                gap_rank_s_in_t = t_gap_rank_map.get((m_idx, l_idx), 0)

                # Occlusion
                enc_x1 = min(sm['x'], tl['x'])
                enc_y1 = min(sm['y'], tl['y'])
                enc_x2 = max(sm['x'] + sm['w'], tl['x'] + tl['w'])
                enc_y2 = max(sm['y'] + sm['h'], tl['y'] + tl['h'])

                occ_count = 0
                for bcx, bcy in all_centers:
                    if (bcx, bcy) != (sm['cx'], sm['cy']) and (bcx, bcy) != (tl['cx'], tl['cy']):
                        if enc_x1 <= bcx <= enc_x2 and enc_y1 <= bcy <= enc_y2:
                            occ_count += 1
                norm_occ = occ_count / float(max(1, all_boxes_count))

                feat_vec = (
                    cat_A_oh + cat_B_oh + [is_struct_id, is_struct_text] +
                    geo_A + geo_B +
                    [
                        dx, dy, dist, manhattan, angle, sin_ang, cos_ang,
                        h_gap, v_gap, gap_dist,
                        log_area_ratio, log_w_ratio, log_h_ratio,
                        iou, overlap_A, overlap_B,
                        is_below, is_above, is_right, is_left,
                        float(rank_t_in_s), ratio_t_in_s,
                        float(rank_s_in_t), ratio_s_in_t,
                        float(gap_rank_t_in_s), float(gap_rank_s_in_t),
                        float(occ_count), norm_occ
                    ]
                )
                pair_features.append(feat_vec)
                pair_indices.append((m_idx, l_idx))

        # Predict match probabilities
        prob_mat = np.zeros((num_m, num_l), dtype=np.float32)
        if self.model is not None and pair_features:
            X = np.array(pair_features, dtype=np.float32)
            if self.use_scaled and self.scaler is not None:
                X_scaled = self.scaler.transform(X)
            else:
                X_scaled = X

            probs = self.model.predict_proba(X_scaled)[:, 1] if hasattr(self.model, "predict_proba") else self.model.predict(X_scaled)
            for (m_idx, l_idx), p in zip(pair_indices, probs):
                prob_mat[m_idx, l_idx] = float(p)
        else:
            # Fallback: inverse distance
            for m_idx in range(num_m):
                for l_idx in range(num_l):
                    prob_mat[m_idx, l_idx] = 1.0 / (1.0 + 10.0 * dist_mat[m_idx, l_idx])

        # Hungarian Bipartite Matching: minimize cost
        cost_mat = 1.0 - prob_mat
        row_ind, col_ind = scipy.optimize.linear_sum_assignment(cost_mat)

        links = []
        for r, c in zip(row_ind, col_ind):
            match_prob = float(prob_mat[r, c])
            if match_prob >= self.min_match_prob:
                raw_label_text = str(label_boxes[c].get('text', label_boxes[c].get('content', ''))).strip()
                link = CoreferenceLink(
                    mol_idx=r,
                    label_idx=c,
                    mol_bbox=norm_mols[r]['raw_bbox'],
                    label_bbox=norm_labels[c]['raw_bbox'],
                    label_text=raw_label_text,
                    confidence=match_prob,
                    status="MATCHED",
                )
                links.append(link)

        log.debug(
            "Hungarian matching completed: %d matches found from %d molecules and %d labels",
            len(links), num_m, num_l
        )
        return links
