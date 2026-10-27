import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.api import cleanup_memory, detect_molecules, detect_molecules_batch
from markushreco.vision.document.text_protection import TextProtectionEngine
from markushreco.vision.models import model_loader
from markushreco.vision.models.MolExtraction import MolExtraction
from markushreco.core.utils.image_loader import ImageLoader
from .common import PROJECT_ROOT, _MOLSCRIBE_PARENT

try:
    from tools.pipeline_annotator.backend.pdf_utils import ensure_page_image_ready
except ImportError:
    try:
        from ..pdf_utils import ensure_page_image_ready
    except ImportError:
        def ensure_page_image_ready(p, timeout=15.0): return True

log = logging.getLogger(__name__)


def _extract_molecule_candidates(img: np.ndarray, doc_parsing_model=None) -> List[Dict[str, Any]]:
    """Strictly return empty list for pages without molecules, avoiding synthetic boxes."""
    return []


class SeparatorAdapter:
    """Molecule segmentation and layout content separation adapter"""

    def __init__(self):
        self.image_loader = ImageLoader()
        self._doc_parsing = None
        self._text_det = None
        self._text_rec = None
        self.text_protection = TextProtectionEngine(default_safe_padding=3)

    def _get_doc_parsing(self):
        if self._doc_parsing is None:
            try:
                self._doc_parsing = model_loader.get_doc_parsing()
            except Exception as e:
                log.debug(f"DocParsing not available for separator: {e}")
        return self._doc_parsing

    def _get_text_det(self):
        if self._text_det is None:
            try:
                self._text_det = model_loader.get_text_det()
            except Exception as e:
                log.debug(f"TextDetection not available for separator: {e}")
        return self._text_det

    def _get_text_rec(self):
        if self._text_rec is None:
            try:
                self._text_rec = model_loader.get_text_rec()
            except Exception as e:
                log.debug(f"TextRecognition not available for separator: {e}")
        return self._text_rec

    def run_batch(self, items: List[Any]) -> List[Dict[str, Any]]:
        """Batch process molecule segmentation and document placeholder synthesis."""
        if not items:
            return []

        try:
            loaded = []
            for item in items:
                img_path = None
                task_dir = None
                if isinstance(item, dict):
                    img_path = item.get("image_path")
                    td = item.get("task_dir")
                    task_dir = Path(td) if td is not None else None
                elif isinstance(item, (tuple, list)) and len(item) >= 2:
                    p1, p2 = item[0], item[1]
                    if isinstance(p1, Path) and not isinstance(p2, Path):
                        task_dir, img_path = p1, str(p2)
                    elif isinstance(p2, Path) and not isinstance(p1, Path):
                        img_path, task_dir = str(p1), p2
                    elif Path(str(p1)).is_dir() and not Path(str(p2)).is_dir():
                        task_dir, img_path = Path(p1), str(p2)
                    else:
                        img_path, task_dir = str(p1), Path(p2)
                else:
                    log.warning(f"SeparatorAdapter: Invalid batch item: {item}")
                    continue

                if not img_path or task_dir is None:
                    log.warning(f"SeparatorAdapter: Missing img_path or task_dir in item: {item}")
                    continue

                if not Path(img_path).exists() or Path(img_path).stat().st_size == 0:
                    ensure_page_image_ready(img_path, timeout=5.0)
                img = self.image_loader.load_cv_img(img_path)

                if img is None:
                    log.warning(f"SeparatorAdapter: Cannot load image {img_path}")
                loaded.append((str(img_path), Path(task_dir), img))

            if not loaded:
                return []

            valid_entries = [(p, d, img) for p, d, img in loaded if img is not None]

            batch_detections = None
            if valid_entries:
                try:
                    valid_imgs = [img for _, _, img in valid_entries]
                    batch_detections = detect_molecules_batch(
                        valid_imgs,
                        conf_threshold=0.25,
                        safe_padding=4,
                        allow_full_image_fallback=False,
                    )
                except Exception as e:
                    log.warning(f"Batch molecule detection failed ({e}): falling back to per-image detector.")

            results = []
            valid_idx = 0
            for image_path, task_dir, img in loaded:
                if img is None:
                    results.append({
                        "image_path": image_path,
                        "image_size": [1000, 1000],
                        "doc_image_path": image_path,
                        "boxes": [],
                        "count": 0,
                        "is_confirmed": False,
                    })
                    continue

                h, w = img.shape[:2]
                detected_structs = batch_detections[valid_idx] if (batch_detections and valid_idx < len(batch_detections)) else None
                valid_idx += 1
                if detected_structs is None:
                    try:
                        detected_structs = detect_molecules(
                            img,
                            conf_threshold=0.25,
                            safe_padding=4,
                            allow_full_image_fallback=False,
                        )
                    except Exception as e_det:
                        log.warning(f"detect_molecules per-image failed ({e_det}).")
                        detected_structs = []

                if detected_structs:
                    detected_structs = [s for s in detected_structs if s.get("source") != "full_image"]

                crop_dir = task_dir / "mol_crops"
                crop_dir.mkdir(parents=True, exist_ok=True)
                mask_dir = task_dir / "masks"
                mask_dir.mkdir(parents=True, exist_ok=True)
                boxes = []

                target_structs = detected_structs or []
                doc_img = img.copy()

                for idx, s in enumerate(target_structs):
                    pid = s.get("label") or f"MOL_{idx:02d}"
                    bbox = s.get("bbox")
                    if not bbox or len(bbox) != 4:
                        continue
                    x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
                    x1, y1 = max(0, min(w, x1)), max(0, min(h, y1))
                    x2, y2 = max(0, min(w, x2)), max(0, min(h, y2))
                    if x2 <= x1 or y2 <= y1:
                        continue

                    poly = s.get("polygon")
                    if not poly or len(poly) < 3:
                        poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]

                    crop = MolExtraction.crop_region(img, polygon=poly, bbox=[x1, y1, x2, y2])
                    crop_name = f"mol_{idx:02d}.png"
                    crop_path = crop_dir / crop_name
                    if crop.size > 0:
                        cv2.imwrite(str(crop_path), crop)

                    mask_name = f"mask_{idx:02d}.png"
                    mask_path = mask_dir / mask_name
                    mask_mat = np.zeros((h, w), dtype=np.uint8)
                    pts_arr = np.array(poly, dtype=np.int32)
                    cv2.fillPoly(mask_mat, [pts_arr], 255)
                    cv2.imwrite(str(mask_path), mask_mat)

                    boxes.append({
                        "id": idx,
                        "bbox": [x1, y1, x2, y2],
                        "polygon": poly,
                        "label": pid,
                        "score": float(s.get("score", 1.0)),
                        "crop_path": str(crop_path.resolve()) if crop.size > 0 else None,
                        "mask_path": str(mask_path.resolve()),
                    })

                doc_img_path = task_dir / "doc_image.png"
                cv2.imwrite(str(doc_img_path), doc_img)

                results.append({
                    "image_path": image_path,
                    "image_size": [w, h],
                    "doc_image_path": str(doc_img_path.resolve()),
                    "boxes": boxes,
                    "count": len(boxes),
                    "is_confirmed": False,
                })

            return results
        finally:
            cleanup_memory()

    def run(self, image_path: str, task_dir: Path) -> Dict[str, Any]:
        batch_res = self.run_batch([(image_path, task_dir)])
        if batch_res:
            return batch_res[0]
        raise ValueError(f"Failed to process image: {image_path}")

    def regenerate_from_confirmed(self, image_path: str, task_dir: Path, confirmed_boxes: List[Dict[str, Any]]) -> Dict[str, Any]:
        """当用户在前端增删改分子框/多边形后，重新切图并重新合成文档占位图"""
        img = self.image_loader.load_cv_img(image_path)
        if img is None:
            raise ValueError(f"Cannot load image: {image_path}")
        h, w = img.shape[:2]
        crop_dir, mask_dir = task_dir / "mol_crops", task_dir / "masks"
        crop_dir.mkdir(parents=True, exist_ok=True)
        mask_dir.mkdir(parents=True, exist_ok=True)
        doc_img = img.copy()

        updated_boxes = []
        for idx, b in enumerate(confirmed_boxes):
            poly = b.get("polygon")
            if poly and len(poly) >= 3:
                bx, by, bw, bh = cv2.boundingRect(np.array(poly, dtype=np.int32))
                x1, y1, x2, y2 = max(0, min(w, bx)), max(0, min(h, by)), max(0, min(w, bx + bw)), max(0, min(h, by + bh))
            else:
                bx1, by1, bx2, by2 = [int(round(float(v))) for v in b.get("bbox", [0, 0, w, h])]
                x1, x2 = sorted([max(0, min(w, bx1)), max(0, min(w, bx2))])
                y1, y2 = sorted([max(0, min(h, by1)), max(0, min(h, by2))])
                poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]

            crop = img[y1:y2, x1:x2]
            crop_path = crop_dir / f"mol_{idx:02d}.png"
            if crop.size > 0:
                cv2.imwrite(str(crop_path), crop)

            mask_path = mask_dir / f"mask_{idx:02d}.png"
            mask_mat = np.zeros((h, w), dtype=np.uint8)
            cv2.fillPoly(mask_mat, [np.array(poly, dtype=np.int32)], 255)
            cv2.imwrite(str(mask_path), mask_mat)

            updated_boxes.append({
                "id": idx, "bbox": [x1, y1, x2, y2], "polygon": poly,
                "label": b.get("label", f"MOL_{idx:02d}"), "score": float(b.get("score", 1.0)),
                "crop_path": str(crop_path.resolve()) if crop.size > 0 else None,
                "mask_path": str(mask_path.resolve()),
            })

        doc_img_path = task_dir / "doc_image.png"
        cv2.imwrite(str(doc_img_path), doc_img)
        return {
            "image_path": image_path, "image_size": [w, h], "doc_image_path": str(doc_img_path.resolve()),
            "boxes": updated_boxes, "count": len(updated_boxes), "is_confirmed": True,
        }

    def regenerate_crops(
        self, task_dir_or_image_path: Any = None, confirmed_data_or_task_dir: Any = None,
        boxes: Optional[List[Dict[str, Any]]] = None, **kwargs,
    ) -> Dict[str, Any]:
        """统一兼容接口/别名，委托给 regenerate_from_confirmed。"""
        if boxes is not None:
            return self.regenerate_from_confirmed(str(task_dir_or_image_path), Path(confirmed_data_or_task_dir), boxes)
        first, second = task_dir_or_image_path, confirmed_data_or_task_dir
        if isinstance(second, dict):
            return self.regenerate_from_confirmed(second.get("image_path", ""), Path(first), second.get("boxes", []))
        if isinstance(second, list):
            return self.regenerate_from_confirmed(str(first), Path(kwargs.get("task_dir", ".")), second)
        image_path = kwargs.get("image_path", str(first) if first else "")
        task_dir = Path(kwargs.get("task_dir", second if second else "."))
        return self.regenerate_from_confirmed(image_path, task_dir, kwargs.get("confirmed_boxes", kwargs.get("boxes", [])))
