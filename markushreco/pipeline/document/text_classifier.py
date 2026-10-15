# -*- coding: utf-8 -*-
"""Text Entity Semantic Classifier for Chemical Literature.

Distinguishes compound identifier labels (e.g., '1a', '2', 'Compound 3') from
reaction conditions, reagents, solvent details, and table supplements.
"""

from __future__ import annotations

import logging
import math
import os
import pickle
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

log = logging.getLogger(__name__)

CHEM_KEYWORDS = [
    '%', '°c', 'deg', 'h', 'equiv', 'mol', 'rt', 'cat', 'solv', 'aq', 'min',
    'reflux', 'yield', 'step', 'i)', 'ii)', 'iii)', 'iv)', 't-bu', 'ph', 'me',
    'et', 'ac', 'dmf', 'thf', 'dcm', 'ea', 'naoh', 'hcl', 'k2co3', 'pd', 'fe',
    'zn', 'mg', 'cu', 'al', 'boc', 'ot', 'm', 'n', 'w/w', 'v/v', 'g', 'mg', 'ml'
]

TABLE_KEYWORDS = [
    'table', 'scheme', 'entry', 'condition', 'isolated', 'footnote', 'note',
    'reaction', 'a)', 'b)', 'c)', 'yields', 'ref.', 'page'
]

RE_SIMPLE_ID = re.compile(r'^\(?[0-9]+[a-zA-Z]?\)?$')
RE_COMPOUND_ID = re.compile(r'^(compound|compd|entry|structure|mol)?\s*\(?[0-9IVXivx]+[a-zA-Z]?\)?$', re.I)
RE_R_GROUP_ID = re.compile(r'^[0-9]+[a-zA-Z]?\s*[:=]\s*R', re.I)

DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "resources" / "weights" / "best_text_classifier.pkl"


def extract_box_features(
    record: Dict[str, Any],
    img_w: int = 1000,
    img_h: int = 1000,
) -> Dict[str, float]:
    """Extract a 36-dimensional feature vector for a text bounding box."""
    bbox = record.get('bbox', [0, 0, 10, 10])
    if len(bbox) == 4:
        if bbox[2] > bbox[0] and bbox[3] > bbox[1] and bbox[2] <= img_w and bbox[3] <= img_h and (bbox[2] - bbox[0]) < img_w:
            x, y, w, h = bbox[0], bbox[1], bbox[2] - bbox[0], bbox[3] - bbox[1]
        else:
            x, y, w, h = bbox
    else:
        x, y, w, h = 0, 0, 10, 10

    img_w = max(1, img_w)
    img_h = max(1, img_h)
    diag = math.sqrt(img_w**2 + img_h**2)

    ocr_text = str(record.get('text', record.get('content', record.get('ocr_text', '')))).strip()
    ocr_score = float(record.get('score', record.get('ocr_score', 0.9)))
    text_lower = ocr_text.lower()
    text_len = len(ocr_text)

    # 1. Geometric Features
    w_norm = w / img_w
    h_norm = h / img_h
    area = w * h
    area_norm = area / (img_w * img_h)
    aspect_ratio = w / (h + 1e-4)
    log_aspect_ratio = math.log(max(1e-4, aspect_ratio))
    cx_norm = (x + w / 2.0) / img_w
    cy_norm = (y + h / 2.0) / img_h

    # Spatial context to nearest structure
    nearest_dist = float(record.get('nearest_struct_dist', 9999.0))
    nearest_dist_norm = min(2.0, nearest_dist / diag)
    nearest_dx = float(record.get('nearest_struct_dx', 0.0))
    nearest_dy = float(record.get('nearest_struct_dy', 0.0))
    nearest_dx_norm = nearest_dx / img_w
    nearest_dy_norm = nearest_dy / img_h
    is_below_mol = 1.0 if (nearest_dy > 0 and abs(nearest_dx) < (w + 50)) else 0.0

    # 2. Text Statistics Features
    words = [w for w in re.split(r'[\s,;:|]+', ocr_text) if w]
    word_count = len(words)

    digit_count = sum(1 for c in ocr_text if c.isdigit())
    digit_ratio = digit_count / max(1, text_len)

    alpha_count = sum(1 for c in ocr_text if c.isalpha())
    alpha_ratio = alpha_count / max(1, text_len)

    is_empty_text = 1.0 if text_len == 0 else 0.0
    is_pure_digit = 1.0 if (text_len > 0 and ocr_text.isdigit()) else 0.0
    is_short_text = 1.0 if (0 < text_len <= 5) else 0.0
    is_very_long = 1.0 if (text_len > 30) else 0.0

    starts_with_digit = 1.0 if (text_len > 0 and ocr_text[0].isdigit()) else 0.0
    has_digit = 1.0 if digit_count > 0 else 0.0

    # 3. Domain Pattern & Regex Features
    has_chem_keyword = 1.0 if any(kw in text_lower for kw in CHEM_KEYWORDS) else 0.0
    has_table_keyword = 1.0 if any(kw in text_lower for kw in TABLE_KEYWORDS) else 0.0

    has_comma = 1.0 if ',' in ocr_text else 0.0
    has_semicolon = 1.0 if ';' in ocr_text else 0.0
    has_arrow = 1.0 if ('->' in ocr_text or '→' in ocr_text or '—>' in ocr_text) else 0.0
    has_percent = 1.0 if '%' in ocr_text else 0.0
    has_degree = 1.0 if ('°' in ocr_text or '℃' in ocr_text) else 0.0
    has_parenthesis = 1.0 if ('(' in ocr_text or ')' in ocr_text) else 0.0

    is_simple_id = 1.0 if RE_SIMPLE_ID.match(ocr_text) else 0.0
    is_compound_id = 1.0 if RE_COMPOUND_ID.match(ocr_text) else 0.0
    is_r_group = 1.0 if RE_R_GROUP_ID.match(ocr_text) else 0.0
    is_any_id_regex = 1.0 if (is_simple_id or is_compound_id or is_r_group) else 0.0

    return {
        'w_norm': w_norm,
        'h_norm': h_norm,
        'area_norm': area_norm,
        'aspect_ratio': aspect_ratio,
        'log_aspect_ratio': log_aspect_ratio,
        'cx_norm': cx_norm,
        'cy_norm': cy_norm,
        'nearest_dist_norm': nearest_dist_norm,
        'nearest_dx_norm': nearest_dx_norm,
        'nearest_dy_norm': nearest_dy_norm,
        'is_below_mol': is_below_mol,
        'text_len': float(text_len),
        'word_count': float(word_count),
        'digit_count': float(digit_count),
        'digit_ratio': digit_ratio,
        'alpha_count': float(alpha_count),
        'alpha_ratio': alpha_ratio,
        'is_empty_text': is_empty_text,
        'is_pure_digit': is_pure_digit,
        'is_short_text': is_short_text,
        'is_very_long': is_very_long,
        'starts_with_digit': starts_with_digit,
        'has_digit': has_digit,
        'ocr_score': ocr_score,
        'has_chem_keyword': has_chem_keyword,
        'has_table_keyword': has_table_keyword,
        'has_comma': has_comma,
        'has_semicolon': has_semicolon,
        'has_arrow': has_arrow,
        'has_percent': has_percent,
        'has_degree': has_degree,
        'has_parenthesis': has_parenthesis,
        'is_simple_id': is_simple_id,
        'is_compound_id': is_compound_id,
        'is_r_group': is_r_group,
        'is_any_id_regex': is_any_id_regex,
    }


class TextEntityClassifier:
    """Pre-trained Gradient Boosting Classifier for text entity recognition."""

    def __init__(self, model_path: Optional[str] = None):
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
        self.model = None
        self.feature_names: List[str] = []
        self._load()

    def _load(self):
        if self.model_path.exists():
            try:
                with open(self.model_path, 'rb') as f:
                    data = pickle.load(f)
                self.model = data.get('model')
                self.feature_names = data.get('feature_names', [])
                log.info("Loaded TextEntityClassifier from %s", self.model_path)
            except Exception as e:
                log.warning("Failed to load TextEntityClassifier from %s: %s", self.model_path, e)
                self.model = None
        else:
            log.warning("Text classifier model not found at %s. Using heuristic fallback.", self.model_path)

    def classify_boxes(
        self,
        text_boxes: List[Dict[str, Any]],
        img_shape: Tuple[int, int],
        mol_boxes: Optional[List[List[int]]] = None,
    ) -> List[Dict[str, Any]]:
        """Classify a list of text boxes.

        Each input box in text_boxes should have:
          - 'bbox': [x, y, w, h] or [x1, y1, x2, y2]
          - 'text' or 'content': str
          - optional 'score': float

        Returns a list of dicts with added keys:
          - 'is_identifier': bool
          - 'label_category': 'identifier' | 'other'
          - 'confidence': float
        """
        if not text_boxes:
            return []

        h_img, w_img = img_shape[:2]

        # Standardize bboxes: convert [x1, y1, x2, y2] -> [x, y, w, h] if needed
        standardized_boxes = []
        for b in text_boxes:
            b_copy = dict(b)
            raw_box = b_copy.get('bbox', [0, 0, 10, 10])
            if len(raw_box) == 4:
                # If x2 > x1 and y2 > y1 but look like coordinates
                # Check whether format is [x1, y1, x2, y2]
                if b_copy.get('is_xyxy', False) or (raw_box[2] > raw_box[0] and raw_box[3] > raw_box[1] and (raw_box[2] - raw_box[0]) > 0 and raw_box[2] <= w_img and raw_box[3] <= h_img):
                    # convert [x1, y1, x2, y2] to [x, y, w, h]
                    x1, y1, x2, y2 = raw_box
                    b_copy['bbox_xywh'] = [x1, y1, x2 - x1, y2 - y1]
                else:
                    b_copy['bbox_xywh'] = list(raw_box)
            else:
                b_copy['bbox_xywh'] = [0, 0, 10, 10]
            standardized_boxes.append(b_copy)

        # Compute nearest molecule context for each text box
        if mol_boxes:
            for tb in standardized_boxes:
                tx, ty, tw, th = tb['bbox_xywh']
                tcx, tcy = tx + tw / 2.0, ty + th / 2.0
                min_d = float('inf')
                best_dx, best_dy = 0.0, 0.0

                for mb in mol_boxes:
                    if len(mb) == 4:
                        # Assuming mb is [x1, y1, x2, y2] or [x, y, w, h]
                        mx, my = mb[0], mb[1]
                        mw = mb[2] - mb[0] if mb[2] > mb[0] else mb[2]
                        mh = mb[3] - mb[1] if mb[3] > mb[1] else mb[3]
                        mcx, mcy = mx + mw / 2.0, my + mh / 2.0
                        d = math.hypot(tcx - mcx, tcy - mcy)
                        if d < min_d:
                            min_d = d
                            best_dx = tcx - mcx
                            best_dy = tcy - mcy

                tb['nearest_struct_dist'] = min_d
                tb['nearest_struct_dx'] = best_dx
                tb['nearest_struct_dy'] = best_dy

        # Extract features
        feat_rows = []
        for tb in standardized_boxes:
            rec = dict(tb)
            rec['bbox'] = tb['bbox_xywh']
            feats = extract_box_features(
                record=rec,
                img_w=w_img,
                img_h=h_img,
            )
            feat_rows.append(feats)

        # Predict using model or heuristic
        results = []
        if self.model is not None and self.feature_names:
            import pandas as pd
            df_feat = pd.DataFrame(feat_rows)[self.feature_names]
            preds = self.model.predict(df_feat)
            probs = self.model.predict_proba(df_feat)[:, 1] if hasattr(self.model, "predict_proba") else preds

            for tb, pred, prob in zip(standardized_boxes, preds, probs):
                res = dict(tb)
                res['is_identifier'] = bool(pred == 1)
                res['label_category'] = 'identifier' if pred == 1 else 'other'
                res['confidence'] = float(prob)
                results.append(res)
        else:
            # Fallback heuristic
            for tb in standardized_boxes:
                txt = str(tb.get('text', tb.get('content', ''))).strip()
                is_id = bool(
                    (len(txt) <= 8 and (RE_SIMPLE_ID.match(txt) or RE_COMPOUND_ID.match(txt)))
                    or (len(txt) <= 4 and any(c.isdigit() for c in txt))
                )
                res = dict(tb)
                res['is_identifier'] = is_id
                res['label_category'] = 'identifier' if is_id else 'other'
                res['confidence'] = 0.85 if is_id else 0.15
                results.append(res)

        return results
