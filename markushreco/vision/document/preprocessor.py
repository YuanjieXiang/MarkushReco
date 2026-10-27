"""
Document Image Preprocessor Facade .

Integrates Non-Molecule Text Protection and Adaptive Multi-Scale Table Detection.
High cohesion, low coupling, single entrypoint for preprocessing chemical pages.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np

from markushreco.vision.document.table_detector import AdaptiveTableDetector, TableRegion
from markushreco.vision.document.text_protection import ProtectionResult, TextProtectionEngine

log = logging.getLogger(__name__)


@dataclass
class PreprocessedDocResult:
    """Consolidated document preprocessing output."""
    doc_image: np.ndarray
    tables: List[TableRegion]
    placeholders: List[Dict[str, Any]]
    protected_text_boxes: List[Dict[str, Any]]
    internal_atom_boxes: List[Dict[str, Any]]
    protected_mask: np.ndarray
    erasure_mask: np.ndarray
    stats: Dict[str, Any] = field(default_factory=dict)


class DocImagePreprocessor:
    """Adaptive document visual preprocessor."""

    def __init__(
        self,
        text_det_model: Optional[Any] = None,
        text_rec_engine: Optional[Any] = None,
        mol_extract_model: Optional[Any] = None,
        layout_model: Optional[Any] = None,
        safe_padding: int = 3,
        table_mode: str = "hybrid",
    ):
        self.text_det_model = text_det_model
        self.text_rec_engine = text_rec_engine
        self.mol_extract_model = mol_extract_model
        self.safe_padding = safe_padding
        self.table_mode = table_mode

        self.text_protection = TextProtectionEngine(default_safe_padding=safe_padding)
        self.table_detector = AdaptiveTableDetector(layout_model=layout_model)

    def _ensure_models(self):
        """Lazy load default models from MarkushReco model_loader if not injected."""
        if any(m is None for m in (self.text_det_model, self.mol_extract_model)):
            try:
                from markushreco.vision.models import model_loader
                if self.text_det_model is None:
                    self.text_det_model = model_loader.get_text_det()
                if self.mol_extract_model is None:
                    self.mol_extract_model = getattr(model_loader, "get_mol_extract", model_loader.get_mol_seg)()
                if self.text_rec_engine is None:
                    try:
                        self.text_rec_engine = model_loader.get_text_rec()
                    except Exception as e:
                        log.debug(f"text_rec not available: {e}")
            except Exception as e:
                log.warning(f"DocImagePreprocessor model resolution warning: {e}")

    def preprocess(
        self,
        image: Union[np.ndarray, str, Path],
        structures: Optional[List[Dict[str, Any]]] = None,
        full_page_image: Optional[Union[np.ndarray, str, Path]] = None,
        crop_offset: Optional[Tuple[int, int]] = None,
        table_mode: Optional[str] = None,
        safe_padding: Optional[int] = None,
    ) -> PreprocessedDocResult:
        """Run full preprocessing pipeline on document image."""
        self._ensure_models()

        if isinstance(image, (str, Path)):
            img = cv2.imread(str(image))
            if img is None:
                raise ValueError(f"Cannot load image from {image}")
        else:
            img = image.copy()

        full_img: Optional[np.ndarray] = None
        if full_page_image is not None:
            if isinstance(full_page_image, (str, Path)):
                full_img = cv2.imread(str(full_page_image))
            else:
                full_img = full_page_image

        # 1. Detect molecules if not supplied
        if structures is None:
            if self.mol_extract_model is not None:
                pred = self.mol_extract_model.predict([img])
                structures = pred[0].get("structures", []) if pred else []
            else:
                structures = []

        # 2. Detect text boxes
        text_boxes = []
        if self.text_det_model is not None:
            raw_res = self.text_det_model.predict([img], return_polygons=True)
            text_boxes = raw_res[0] if raw_res else []

        # 3. Apply Non-Molecule Text Protection & Safe Molecule Blanking
        pad = self.safe_padding if safe_padding is None else safe_padding
        prot_res: ProtectionResult = self.text_protection.process(
            image=img,
            structures=structures,
            text_boxes=text_boxes,
            text_rec_engine=self.text_rec_engine,
            safe_padding=pad,
        )

        # 4. Adaptive Table Detection
        t_mode = self.table_mode if table_mode is None else table_mode
        tables = self.table_detector.detect(
            image=img,
            mode=t_mode,
            full_page_image=full_img,
            crop_offset=crop_offset,
            text_boxes=text_boxes,
        )

        stats = dict(prot_res.stats)
        stats.update({
            "detected_tables": len(tables),
            "table_sources": [t.source for t in tables],
            "table_mode": t_mode,
        })

        return PreprocessedDocResult(
            doc_image=prot_res.doc_image,
            tables=tables,
            placeholders=prot_res.placeholders,
            protected_text_boxes=prot_res.protected_boxes,
            internal_atom_boxes=prot_res.internal_atom_boxes,
            protected_mask=prot_res.protected_mask,
            erasure_mask=prot_res.erasure_mask,
            stats=stats,
        )

    def release(self) -> None:
        """Release preprocessor and associated table detector/model resources."""
        if hasattr(self.table_detector, "release"):
            self.table_detector.release()
        self.text_det_model = None
        self.text_rec_engine = None
        self.mol_extract_model = None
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

    def __enter__(self) -> "DocImagePreprocessor":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()
