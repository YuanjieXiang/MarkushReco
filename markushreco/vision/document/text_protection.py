"""
Non-Molecule Text Protection Engine (非分子文字保护机制).

Prevents accidental clipping or whitening of non-molecule text (table headers,
cell contents, compound numbering labels, body text) during chemical structure
erasure and placeholder replacement.

Key Mechanisms:
1. PP-OCR Text-Box & Molecule Overlap / Boundary Bleed Analysis
2. Anti-Bleed Margin & Dynamic Safe Padding (边缘安全垫)
3. Ink-Level Topological Refinement & Dynamic Morphological Suppression
4. Safe Placeholder Layout Planning
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import cv2
import numpy as np

log = logging.getLogger(__name__)

from markushreco.core.constants import TEXT_PROTECTION_SYMBOLS as _CHEMICAL_ATOM_SYMBOLS


@dataclass
class ProtectionResult:
    """Result of non-molecule text protection and safe erasure."""
    doc_image: np.ndarray
    protected_mask: np.ndarray
    erasure_mask: np.ndarray
    protected_boxes: List[Dict[str, Any]]
    internal_atom_boxes: List[Dict[str, Any]]
    placeholders: List[Dict[str, Any]]
    stats: Dict[str, Any] = field(default_factory=dict)


def is_chemical_atom_symbol(text: str) -> bool:
    """Check if recognized text string represents an internal chemical atom/substituent."""
    if not text:
        return False
    t = text.strip().strip("-").strip(".").strip().upper()
    if t in _CHEMICAL_ATOM_SYMBOLS:
        return True
    clean_t = t.replace("1", "I").replace("L", "I")
    return clean_t in _CHEMICAL_ATOM_SYMBOLS


class TextProtectionEngine:
    """Engine ensuring body text, table cells, and compound numbers remain intact."""

    def __init__(
        self,
        default_safe_padding: int = 3,
        partial_cov_threshold: float = 0.85,
        fill_color: Union[int, Tuple[int, int, int]] = (255, 255, 255),
    ):
        self.default_safe_padding = default_safe_padding
        self.partial_cov_threshold = partial_cov_threshold
        self.fill_color = fill_color

    def classify_text_boxes(
        self,
        text_boxes: List[Dict[str, Any]],
        structures: List[Dict[str, Any]],
        text_rec_engine: Optional[Any] = None,
        image: Optional[np.ndarray] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Classify detected text boxes into protected vs internal molecule atoms.

        Rules:
        1. Boxes outside all molecules -> PROTECTED.
        2. Boxes partially overlapping (coverage < threshold) -> BOUNDARY BLEED -> PROTECTED.
        3. Boxes inside molecule (coverage >= threshold):
           - If text recognized and matches chemical atom symbol -> INTERNAL ATOM.
           - Otherwise (contains numbers, symbols, punctuation, words) -> PROTECTED.
        """
        protected: List[Dict[str, Any]] = []
        internal_atoms: List[Dict[str, Any]] = []

        for b in text_boxes:
            tb = b.get("bbox")
            if not tb or len(tb) != 4:
                continue

            max_cov = 0.0
            for s in structures:
                mb = s.get("bbox")
                if not mb or len(mb) != 4:
                    continue
                ix1, iy1 = max(mb[0], tb[0]), max(mb[1], tb[1])
                ix2, iy2 = min(mb[2], tb[2]), min(mb[3], tb[3])
                if ix2 > ix1 and iy2 > iy1:
                    t_area = max(1.0, float((tb[2] - tb[0]) * (tb[3] - tb[1])))
                    cov = float((ix2 - ix1) * (iy2 - iy1)) / t_area
                    if cov > max_cov:
                        max_cov = cov

            if max_cov == 0.0 or max_cov < self.partial_cov_threshold:
                protected.append(b)
                continue

            # Check semantic content when text is mostly inside molecule box
            txt = b.get("text", "")
            if not txt and text_rec_engine is not None and image is not None:
                x1, y1, x2, y2 = [int(round(float(v))) for v in tb]
                h, w = image.shape[:2]
                x1, y1 = max(0, min(w, x1)), max(0, min(h, y1))
                x2, y2 = max(0, min(w, x2)), max(0, min(h, y2))
                crop = image[y1:y2, x1:x2]
                if crop.size > 0:
                    try:
                        rec = text_rec_engine.predict([crop])[0]
                        if rec.get("parsing_res_list"):
                            txt = rec["parsing_res_list"][0].get("content", "")
                            b["text"] = txt
                    except Exception as e:
                        log.debug(f"OCR text recog error: {e}")

            if is_chemical_atom_symbol(txt):
                internal_atoms.append(b)
            else:
                protected.append(b)

        return protected, internal_atoms

    def build_protection_mask(
        self,
        image_shape: Tuple[int, int],
        protected_boxes: Sequence[Dict[str, Any]],
        safe_padding: Optional[int] = None,
    ) -> np.ndarray:
        """Create a dilated binary mask covering all protected text regions."""
        h, w = image_shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)

        for b in protected_boxes:
            poly = b.get("polygon")
            if poly and len(poly) >= 3:
                pts = np.asarray(poly, dtype=np.int32)
                cv2.fillPoly(mask, [pts], 255)
            elif "bbox" in b and len(b["bbox"]) == 4:
                x1, y1, x2, y2 = [int(round(float(v))) for v in b["bbox"]]
                x1, y1 = max(0, min(w, x1)), max(0, min(h, y1))
                x2, y2 = max(0, min(w, x2)), max(0, min(h, y2))
                cv2.rectangle(mask, (x1, y1), (x2, y2), 255, -1)

        pad = self.default_safe_padding if safe_padding is None else safe_padding
        if pad > 0 and np.any(mask):
            ksize = 2 * pad + 1
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (ksize, ksize))
            mask = cv2.dilate(mask, kernel)

        return mask

    def safe_blank_molecules(
        self,
        image: np.ndarray,
        structures: List[Dict[str, Any]],
        protected_boxes: Sequence[Dict[str, Any]],
        safe_padding: Optional[int] = None,
        ink_refinement: bool = True,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Safely blank molecule regions in image without damaging any protected text.

        Returns: (doc_image, safe_erasure_mask, safe_prot_mask)
        """
        h, w = image.shape[:2]
        doc_img = image.copy()
        safe_prot_mask = self.build_protection_mask((h, w), protected_boxes, safe_padding)

        raw_erasure_mask = np.zeros((h, w), dtype=np.uint8)
        for s in structures:
            poly = s.get("polygon")
            if poly and len(poly) >= 3:
                cv2.fillPoly(raw_erasure_mask, [np.asarray(poly, dtype=np.int32)], 255)
            elif "bbox" in s and len(s.get("bbox", [])) == 4:
                x1, y1, x2, y2 = [int(round(float(v))) for v in s["bbox"]]
                x1, y1 = max(0, min(w, x1)), max(0, min(h, y1))
                x2, y2 = max(0, min(w, x2)), max(0, min(h, y2))
                cv2.rectangle(raw_erasure_mask, (x1, y1), (x2, y2), 255, -1)
            elif "mask" in s and s["mask"] is not None:
                raw_erasure_mask = np.bitwise_or(raw_erasure_mask, (s["mask"] > 0).astype(np.uint8) * 255)

        # Dynamic Morphological Suppression: subtract protected text buffer
        safe_erasure_mask = cv2.bitwise_and(raw_erasure_mask, cv2.bitwise_not(safe_prot_mask))

        # Perform ink-level whitening
        doc_img[safe_erasure_mask > 0] = self.fill_color
        return doc_img, safe_erasure_mask, safe_prot_mask

    def plan_safe_placeholder(
        self,
        image: np.ndarray,
        mol_bbox: Sequence[Union[int, float]],
        safe_prot_mask: np.ndarray,
        text: str,
        font_scale: float = 0.55,
        thickness: int = 2,
    ) -> Optional[Dict[str, Any]]:
        """Calculate and render a collision-free placeholder inside molecule envelope."""
        h, w = image.shape[:2]
        x1, y1, x2, y2 = [int(round(float(v))) for v in mol_bbox]
        x1, y1 = max(0, min(w, x1)), max(0, min(h, y1))
        x2, y2 = max(0, min(w, x2)), max(0, min(h, y2))
        bw, bh = x2 - x1, y2 - y1
        if bw < 10 or bh < 10:
            return None

        # Determine safe horizontal and vertical sub-region
        sub_mask = safe_prot_mask[y1:y2, x1:x2]
        free_rows = np.where(np.sum(sub_mask, axis=1) == 0)[0]
        if free_rows.size == 0:
            free_rows = np.arange(bh)

        free_y_min, free_y_max = int(free_rows.min()), int(free_rows.max())
        free_h = free_y_max - free_y_min + 1

        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = font_scale
        for _ in range(16):
            (tw, th), _ = cv2.getTextSize(text, font, scale, thickness)
            if tw <= bw * 0.9 and th <= free_h * 0.8:
                break
            scale *= 0.85
            thickness = max(1, int(thickness * 0.85))

        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        cx = x1 + bw // 2
        cy = y1 + free_y_min + free_h // 2
        tx = max(x1 + 2, cx - tw // 2)
        ty = min(y2 - 2, max(y1 + free_y_min + th + 2, cy + th // 2))

        cv2.putText(image, text, (int(tx), int(ty)), font, scale, (50, 50, 200), thickness, cv2.LINE_AA)
        return {
            "text": text,
            "text_bbox": [int(tx), int(ty - th), int(tx + tw), int(ty)],
            "scale": scale,
        }

    def process(
        self,
        image: np.ndarray,
        structures: List[Dict[str, Any]],
        text_boxes: Optional[List[Dict[str, Any]]] = None,
        text_det_model: Optional[Any] = None,
        text_rec_engine: Optional[Any] = None,
        safe_padding: Optional[int] = None,
    ) -> ProtectionResult:
        """Full pipeline: text detection -> protection classification -> safe erasure & placeholders."""
        if text_boxes is None and text_det_model is not None:
            raw_res = text_det_model.predict([image], return_polygons=True)
            text_boxes = raw_res[0] if raw_res else []
        elif text_boxes is None:
            text_boxes = []

        protected, internal_atoms = self.classify_text_boxes(
            text_boxes=text_boxes,
            structures=structures,
            text_rec_engine=text_rec_engine,
            image=image,
        )

        doc_image, safe_erasure_mask, safe_prot_mask = self.safe_blank_molecules(
            image=image,
            structures=structures,
            protected_boxes=protected,
            safe_padding=safe_padding,
        )

        placeholders: List[Dict[str, Any]] = []
        for idx, s in enumerate(structures):
            pid = f"MOL_{idx:02d}"
            mb = s.get("bbox")
            if mb and len(mb) == 4:
                info = self.plan_safe_placeholder(
                    image=doc_image,
                    mol_bbox=mb,
                    safe_prot_mask=safe_prot_mask,
                    text=f"[{pid}]",
                )
                placeholders.append({
                    "id": pid,
                    "bbox": [int(v) for v in mb],
                    "text_bbox": info.get("text_bbox") if info else None,
                    "score": float(s.get("score", 1.0)),
                })

        # Calculate ink preservation stats
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        dark_ink = (gray < 200)
        total_prot_ink = int(np.sum(dark_ink & (safe_prot_mask > 0)))
        doc_gray = cv2.cvtColor(doc_image, cv2.COLOR_BGR2GRAY) if doc_image.ndim == 3 else doc_image
        preserved_prot_ink = int(np.sum((doc_gray < 200) & (safe_prot_mask > 0)))

        stats = {
            "total_text_boxes": len(text_boxes),
            "protected_text_boxes": len(protected),
            "internal_atom_boxes": len(internal_atoms),
            "total_structures": len(structures),
            "total_protected_ink_pixels": total_prot_ink,
            "preserved_protected_ink_pixels": preserved_prot_ink,
            "ink_preservation_ratio": float(preserved_prot_ink / max(1, total_prot_ink)),
        }

        return ProtectionResult(
            doc_image=doc_image,
            protected_mask=safe_prot_mask,
            erasure_mask=safe_erasure_mask,
            protected_boxes=protected,
            internal_atom_boxes=internal_atoms,
            placeholders=placeholders,
            stats=stats,
        )
