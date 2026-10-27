"""Markush Diagnostic Visualization and Asynchronous Disk Writer Module.

Assembles intermediate pipeline results into 6-panel diagnostic figures:
1. Original Input Image
2. Bracket Detection
3. Attachment Point Detection
4. Molecular Topology Recognition
5. Substituent OCR Debug
6. Combined: Molecule + Repeat Units + Position Variations Overlay
"""

import concurrent.futures
import os
from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.chemistry.variations.substituent_variation import visualize_substituent_ocr

# Background thread pool for async visualization saves (non-blocking GPU loop)
_vis_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="markush_vis")


def _add_label_to_image(img: np.ndarray, label: str, bar_height: int = 40,
                        bg: Tuple[int, int, int] = (40, 40, 40),
                        fg: Tuple[int, int, int] = (255, 255, 255)) -> Optional[np.ndarray]:
    """Add header color bar with text title to distinguish panels in grid."""
    if img is None:
        return None
    h, w = img.shape[:2]
    bar = np.full((bar_height, w, 3), bg, dtype=np.uint8)
    cv2.putText(
        bar, label, (10, int(bar_height * 0.7)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.7, fg, 2, cv2.LINE_AA,
    )
    return np.vstack([bar, img])


def _make_visualization_grid(panels: List[Tuple[str, np.ndarray]], cols: int = 2,
                             pad: int = 10, bg: Tuple[int, int, int] = (255, 255, 255)) -> Optional[np.ndarray]:
    """Assemble [(label, image), ...] into uniform grid with padded margins."""
    labeled = [_add_label_to_image(img, label) for label, img in panels if img is not None]
    if not labeled:
        return None

    rows = []
    for r in range(0, len(labeled), cols):
        row_panels = labeled[r:r + cols]
        row_h = max(p.shape[0] for p in row_panels)
        col_w = max(p.shape[1] for p in row_panels)

        normalized = []
        for p in row_panels:
            h, w = p.shape[:2]
            top, left = (row_h - h) // 2, (col_w - w) // 2
            normalized.append(cv2.copyMakeBorder(
                p, top, row_h - h - top, left, col_w - w - left,
                cv2.BORDER_CONSTANT, value=bg,
            ))
        # Avoid padding trailing row to keep single final rows unpadded

        row_img = normalized[0]
        for cell in normalized[1:]:
            sep = np.full((row_h, pad, 3), bg, dtype=np.uint8)
            row_img = np.hstack([row_img, sep, cell])
        rows.append(row_img)

    grid_w = max(r.shape[1] for r in rows)
    aligned = []
    for r in rows:
        if r.shape[1] < grid_w:
            diff = grid_w - r.shape[1]
            left = diff // 2
            right = diff - left
            r = cv2.copyMakeBorder(
                r, 0, 0, left, right,
                cv2.BORDER_CONSTANT, value=bg,
            )
        aligned.append(r)

    grid = aligned[0]
    for r in aligned[1:]:
        sep = np.full((pad, grid_w, 3), bg, dtype=np.uint8)
        grid = np.vstack([grid, sep, r])
    return grid


# Aliases
make_visualization_grid = _make_visualization_grid


def render_diagnostic_grid(orig_img: np.ndarray,
                           unified_detector: Any,
                           molecule_recognizer: Any,
                           bracket_det_result: Any,
                           attach_det_result: Any,
                           mol_pred: Dict[str, Any],
                           subst_debug: Dict[str, Any],
                           repeat_units: Optional[List[Dict[str, Any]]],
                           pos_variations: Optional[List[Dict[str, Any]]]) -> Optional[np.ndarray]:
    """Render 6-panel comprehensive diagnostic figure."""
    # Stage 1 visualization: Bracket detection + attachment points
    bracket_det_vis = unified_detector.visualize_brackets(
        image=orig_img,
        prediction=bracket_det_result,
        draw_label=True,
    )
    attach_det_vis = unified_detector.visualize_attach(
        image=orig_img,
        prediction=attach_det_result,
    )

    # Stage 2 visualization: Molecule recognition
    mol_rec_vis = molecule_recognizer.visualize(
        image=orig_img,
        prediction=mol_pred,
    )

    # Stage 3 visualization: Text detection / substituent OCR debug + combined overlay
    text_det_result = subst_debug.get("text_det_result")
    text_det_vis = (
        unified_detector.visualize_text(
            orig_img, text_det_result, draw_label=False)
        if text_det_result is not None else None
    )

    mol_overlay = molecule_recognizer.visualize(
        image=orig_img,
        prediction=mol_pred,
        repeat_units=repeat_units,
        position_variations=pos_variations,
    )
    ocr_vis_img = visualize_substituent_ocr(orig_img, mol_pred, subst_debug)

    panels = [
        ("1. Original", orig_img),
        ("2. Bracket Detection", bracket_det_vis),
        ("3. Attachment Point Detection", attach_det_vis),
        ("4. Molecule Recognition", mol_rec_vis),
        ("5. Substituent OCR Debug", ocr_vis_img),
        ("6. Combined: Mol+Repeat+PosVar", mol_overlay),
    ]
    return _make_visualization_grid(panels, cols=3)


class PipelineVisualizer:
    """Manage rendering and asynchronous disk writer for pipeline visualizations."""

    def __init__(self, vis_save_dir: Optional[str] = None, executor: Optional[concurrent.futures.ThreadPoolExecutor] = None):
        self.vis_save_dir = vis_save_dir
        self.executor = executor or _vis_executor
        self.futures: List[concurrent.futures.Future] = []
        if self.vis_save_dir:
            os.makedirs(self.vis_save_dir, exist_ok=True)

    def is_enabled(self) -> bool:
        return bool(self.vis_save_dir)

    def submit(self, image_name: str,
               orig_img: np.ndarray,
               unified_detector: Any,
               molecule_recognizer: Any,
               bracket_det_result: Any,
               attach_det_result: Any,
               mol_pred: Dict[str, Any],
               subst_debug: Dict[str, Any],
               repeat_units: Optional[List[Dict[str, Any]]],
               pos_variations: Optional[List[Dict[str, Any]]]):
        """Submit visualization save task asynchronously in background thread."""
        if not self.vis_save_dir or orig_img is None:
            return

        try:
            img_stem = os.path.splitext(image_name)[0]
            save_path = os.path.join(self.vis_save_dir, f"{img_stem}.png")

            if os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except OSError:
                    print(f"[WARNING] Unable to delete existing file {save_path}, may be locked by another process.")

            final_vis_img = render_diagnostic_grid(
                orig_img=orig_img,
                unified_detector=unified_detector,
                molecule_recognizer=molecule_recognizer,
                bracket_det_result=bracket_det_result,
                attach_det_result=attach_det_result,
                mol_pred=mol_pred,
                subst_debug=subst_debug,
                repeat_units=repeat_units,
                pos_variations=pos_variations,
            )

            if final_vis_img is not None:
                fut = self.executor.submit(cv2.imwrite, save_path, final_vis_img)
                self.futures.append(fut)
        except Exception as vis_e:
            print(f"\n[WARNING] Image {image_name} visualization error: {vis_e}")

    def wait_all(self):
        """Wait for all submitted visualization tasks to complete."""
        if self.futures:
            concurrent.futures.wait(self.futures)
            self.futures.clear()
