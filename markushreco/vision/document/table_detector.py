"""
Adaptive Table Detector .

Addresses scale distortion and wireless table dropouts in chemical documents.
Supports:
1. Multi-scale context preservation (Adaptive context padding)
2. Dual-hypothesis fusion: Full-page macro context + high-res local verification
3. Multi-column table merging (rejoining split two-column tables)
4. Wireless table heuristic refinement (based on aligned text columns)
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np

log = logging.getLogger(__name__)


@dataclass
class TableRegion:
    """Standardized representation of a detected table."""
    bbox: List[int]
    score: float
    is_wireless: bool = False
    source: str = "doc_layout"  # "full_page", "crop", "fused", "wireless_heuristic"
    polygon: Optional[List[List[int]]] = None
    column_bboxes: List[List[int]] = field(default_factory=list)
    html: str = ""
    content: str = ""


from markushreco.core.utils.geometry import box_iou as _compute_iou


def _merge_adjacent_columns(tables: List[TableRegion], h_thresh: float = 0.5) -> List[TableRegion]:
    """Merge adjacent column table boxes that belong to a single wide table (e.g. Case 3)."""
    if len(tables) < 2:
        return tables

    merged: List[TableRegion] = []
    used = set()

    for i in range(len(tables)):
        if i in used:
            continue
        t1 = tables[i]
        curr_box = list(t1.bbox)
        curr_score = t1.score
        curr_source = t1.source
        curr_wireless = t1.is_wireless

        for j in range(i + 1, len(tables)):
            if j in used:
                continue
            t2 = tables[j]
            b1, b2 = curr_box, t2.bbox
            y_overlap = max(0, min(b1[3], b2[3]) - max(b1[1], b2[1]))
            min_h = min(b1[3] - b1[1], b2[3] - b2[1])
            x_dist = max(0, max(b1[0] - b2[2], b2[0] - b1[2]))

            # Horizontally adjacent with high vertical overlap
            if min_h > 0 and (y_overlap / min_h) >= h_thresh and x_dist < 100:
                curr_box = [min(b1[0], b2[0]), min(b1[1], b2[1]), max(b1[2], b2[2]), max(b1[3], b2[3])]
                curr_score = max(curr_score, t2.score)
                curr_source = "merged_columns"
                used.add(j)

        used.add(i)
        merged.append(TableRegion(
            bbox=curr_box,
            score=curr_score,
            is_wireless=curr_wireless,
            source=curr_source,
        ))

    return merged


class AdaptiveTableDetector:
    """Table detector optimizing recall across wireless tables and varying image scales."""

    def __init__(self, layout_model: Optional[Any] = None, conf_threshold: float = 0.40):
        self.layout_model = layout_model
        self.conf_threshold = conf_threshold

    def _ensure_layout_model(self):
        if self.layout_model is None:
            try:
                import paddlex
                self.layout_model = paddlex.create_model("PP-DocLayoutV3")
            except Exception as e:
                log.warning(f"Could not load PP-DocLayoutV3 directly: {e}")

    def _raw_predict_tables(self, image: np.ndarray) -> List[TableRegion]:
        self._ensure_layout_model()
        if self.layout_model is None:
            return []

        tables: List[TableRegion] = []
        try:
            out = list(self.layout_model.predict(image))[0]
            boxes = out.get("boxes", []) if isinstance(out, dict) else getattr(out, "boxes", [])
            for b in boxes:
                lbl = b.get("label", "") if isinstance(b, dict) else getattr(b, "label", "")
                score = float(b.get("score", 1.0) if isinstance(b, dict) else getattr(b, "score", 1.0))
                if lbl == "table" and score >= self.conf_threshold:
                    coord = b.get("coordinate") if isinstance(b, dict) else getattr(b, "coordinate", None)
                    if coord and len(coord) == 4:
                        tables.append(TableRegion(
                            bbox=[int(round(float(v))) for v in coord],
                            score=score,
                            source="doc_layout",
                        ))
        except Exception as e:
            log.warning(f"Layout model prediction error: {e}")
        return tables

    def detect_crop_with_context(
        self,
        full_page_image: np.ndarray,
        crop_box: Sequence[int],
        context_margin: float = 0.15,
    ) -> List[TableRegion]:
        """Run detection on a local crop expanded with adaptive context padding."""
        fh, fw = full_page_image.shape[:2]
        ox1, oy1, ox2, oy2 = crop_box
        cw, ch = ox2 - ox1, oy2 - oy1

        pad_x = int(cw * context_margin)
        pad_y = int(ch * context_margin)
        ax1 = max(0, ox1 - pad_x)
        ay1 = max(0, oy1 - pad_y)
        ax2 = min(fw, ox2 + pad_x)
        ay2 = min(fh, oy2 + pad_y)

        expanded_crop = full_page_image[ay1:ay2, ax1:ax2]
        tables = self._raw_predict_tables(expanded_crop)

        # Map back to crop coordinate system
        off_x = ox1 - ax1
        off_y = oy1 - ay1
        mapped: List[TableRegion] = []
        for t in tables:
            bx = t.bbox
            mx1, my1 = max(0, bx[0] - off_x), max(0, bx[1] - off_y)
            mx2, my2 = min(cw, bx[2] - off_x), min(ch, bx[3] - off_y)
            if mx2 > mx1 and my2 > my1:
                mapped.append(TableRegion(
                    bbox=[mx1, my1, mx2, my2],
                    score=t.score,
                    source="adaptive_crop",
                ))
        return mapped

    def detect_wireless_tables_heuristic(
        self,
        image_shape: Tuple[int, int],
        text_boxes: Sequence[Dict[str, Any]],
        min_rows: int = 3,
        min_cols: int = 3,
    ) -> List[TableRegion]:
        """Heuristic wireless table detector analyzing row and column alignment grids."""
        if len(text_boxes) < min_rows * min_cols:
            return []

        boxes = [b.get("bbox") for b in text_boxes if len(b.get("bbox", [])) == 4]
        if len(boxes) < min_rows * min_cols:
            return []

        # Sort by y-center
        y_centers = np.array([(b[1] + b[3]) / 2.0 for b in boxes])
        box_heights = np.array([b[3] - b[1] for b in boxes])
        med_h = max(8.0, float(np.median(box_heights)))

        # Cluster lines
        lines: List[List[List[float]]] = []
        indices = np.argsort(y_centers)
        current_line: List[List[float]] = []
        current_y = None

        for idx in indices:
            b = boxes[idx]
            yc = y_centers[idx]
            if current_y is None or abs(yc - current_y) <= med_h * 0.7:
                current_line.append(b)
                current_y = yc if current_y is None else (current_y + yc) / 2.0
            else:
                if len(current_line) >= min_cols:
                    lines.append(current_line)
                current_line = [b]
                current_y = yc
        if len(current_line) >= min_cols:
            lines.append(current_line)

        if len(lines) < min_rows:
            return []

        # Check consecutive lines forming a table cluster
        h_img, w_img = image_shape[:2]
        all_x1 = [min(b[0] for b in line) for line in lines]
        all_x2 = [max(b[2] for b in line) for line in lines]
        all_y1 = [min(b[1] for b in line) for line in lines]
        all_y2 = [max(b[3] for b in line) for line in lines]

        tbl_x1 = max(0, int(min(all_x1) - 8))
        tbl_y1 = max(0, int(min(all_y1) - med_h))
        tbl_x2 = min(w_img, int(max(all_x2) + 8))
        tbl_y2 = min(h_img, int(max(all_y2) + 8))

        return [TableRegion(
            bbox=[tbl_x1, tbl_y1, tbl_x2, tbl_y2],
            score=0.75,
            is_wireless=True,
            source="wireless_heuristic",
        )]

    def detect(
        self,
        image: np.ndarray,
        mode: str = "hybrid",
        full_page_image: Optional[np.ndarray] = None,
        crop_offset: Optional[Tuple[int, int]] = None,
        text_boxes: Optional[Sequence[Dict[str, Any]]] = None,
        merge_columns: bool = True,
    ) -> List[TableRegion]:
        """Detect tables using specified mode: 'full_page', 'crop', or 'hybrid'."""
        mode = mode.lower()
        candidates: List[TableRegion] = []

        if mode == "full_page" or (mode == "hybrid" and full_page_image is not None and crop_offset is not None):
            src_img = full_page_image if full_page_image is not None else image
            full_tables = self._raw_predict_tables(src_img)

            if crop_offset is not None:
                ox, oy = crop_offset
                ch, cw = image.shape[:2]
                for t in full_tables:
                    bx = t.bbox
                    mx1, my1 = max(0, bx[0] - ox), max(0, bx[1] - oy)
                    mx2, my2 = min(cw, bx[2] - ox), min(ch, bx[3] - oy)
                    if mx2 > mx1 and my2 > my1 and (mx2 - mx1) > 20 and (my2 - my1) > 20:
                        candidates.append(TableRegion(
                            bbox=[mx1, my1, mx2, my2],
                            score=t.score,
                            source="full_page",
                        ))
            else:
                candidates.extend(full_tables)

        if mode in ("crop", "hybrid"):
            crop_tables = self._raw_predict_tables(image)
            for ct in crop_tables:
                # Avoid duplicate with full_page
                if not any(_compute_iou(ct.bbox, cand.bbox) >= 0.5 for cand in candidates):
                    candidates.append(ct)

        # Fallback to wireless heuristic if no table found
        if not candidates and text_boxes:
            wireless = self.detect_wireless_tables_heuristic(image.shape[:2], text_boxes)
            candidates.extend(wireless)

        if merge_columns:
            candidates = _merge_adjacent_columns(candidates)

        return candidates

    def release(self) -> None:
        """Release PP-DocLayoutV3 layout model and clear GPU VRAM."""
        if hasattr(self, "layout_model") and self.layout_model is not None:
            del self.layout_model
            self.layout_model = None
        import gc
        gc.collect()
        try:
            import paddle
            if paddle.device.is_compiled_with_cuda():
                paddle.device.cuda.empty_cache()
        except (ImportError, RuntimeError, OSError) as e:
            log.debug("Paddle CUDA empty_cache skipped: %s", e)
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
        except (ImportError, RuntimeError, OSError) as e:
            log.debug("PyTorch empty_cache skipped: %s", e)
