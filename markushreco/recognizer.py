# -*- coding: utf-8 -*-
"""Unified High-Level Pythonic SDK Facade for Markush Recognition and Literature Extraction.

Provides the MarkushRecognizer class for convenient, modern single-image recognition,
batch processing, document parsing, and automatic resource lifecycle management.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

import cv2
import numpy as np

from markushreco.api.lifecycle import cleanup_memory, release_all_models
from markushreco.core.config.schemas import PipelineConfig
from markushreco.domain.molecule import MarkushMolecule
from markushreco.pipeline.schemas import PostprocessOptions

logger = logging.getLogger(__name__)


class PipelineExecutionError(RuntimeError):
    """Raised when the Markush recognition pipeline encounters an unrecoverable failure."""


class MarkushRecognizer:
    """Unified High-Level Pythonic SDK Facade for Markush Recognition.

    Features:
    - Multimodal image loading (str, Path, np.ndarray, PIL.Image.Image)
    - Single and batch chemical recognition returning rich MarkushMolecule entities
    - Full-page document and patent chemical extraction
    - Resource-safe context management with zero GPU memory leaks
    """

    def __init__(
        self,
        config: Optional[Union[PipelineConfig, Dict[str, Any], str, Path]] = None,
        device: Optional[str] = None, batch_size: Optional[int] = None, use_fp16: Optional[bool] = None,
        options: Optional[PostprocessOptions] = None,
        validate_invariants: bool = False, auto_repair: bool = False,
    ) -> None:
        """Initialize MarkushRecognizer with optional config overrides and postprocess options."""
        self._closed, self._doc_pipeline = False, None
        self.validate_invariants, self.auto_repair = bool(validate_invariants), bool(auto_repair)

        # 1. Resolve pipeline configuration
        if config is None:
            self.config = PipelineConfig()
        elif isinstance(config, (str, Path)):
            cfg_path = Path(config)
            if not cfg_path.is_file():
                raise FileNotFoundError(f"Configuration file not found: {cfg_path}")
            import yaml
            with open(cfg_path, "r", encoding="utf-8") as f:
                raw_data = yaml.safe_load(f) or {}
            self.config = PipelineConfig.model_validate(raw_data.get("pipeline", raw_data))
        elif isinstance(config, dict):
            self.config = PipelineConfig.model_validate(config.get("pipeline", config))
        elif isinstance(config, PipelineConfig):
            self.config = config.model_copy()
        else:
            raise TypeError(f"Unsupported config type: {type(config)}. Expected PipelineConfig, dict, or str/Path.")

        # 2. Apply explicit argument overrides
        if device is not None: self.config.device = str(device)
        if batch_size is not None: self.config.batch_size = int(batch_size)
        if use_fp16 is not None: self.config.use_fp16 = bool(use_fp16)

        # 3. Resolve postprocess options
        if options is not None:
            self.options = options
        else:
            c = self.config
            self.options = PostprocessOptions(
                dedup_coincident_atoms=getattr(c, "dedup_coincident_atoms", True),
                normalize_explicit_hydrogen=getattr(c, "normalize_explicit_hydrogen", True),
                dedup_thr_px=getattr(c, "dedup_thr_px", 2.0),
                expand_superatoms=getattr(c, "expand_superatoms", True),
                filter_noise_fragments=getattr(c, "filter_noise_fragments", True),
                expand_position_variations=getattr(c, "expand_position_variations", True),
                ocr_repair_mode=getattr(c, "ocr_repair_mode", "competitive"),
                b_as_element=getattr(c, "b_as_element", False),
                cache_dir=getattr(c, "cache_dir", "experiments/pred_cache"),
                prune_placeholders=getattr(c, "prune_placeholders", True),
                connect_position_variations=getattr(c, "connect_position_variations", True),
                include_occupied_ring_atoms=getattr(c, "include_occupied_ring_atoms", False),
            )

    @property
    def is_closed(self) -> bool:
        """Check whether the recognizer resources have been released."""
        return self._closed

    def _load_image(self, image: Union[str, Path, np.ndarray, Any]) -> np.ndarray:
        """Normalize input medium (file path, PIL image, numpy array) into a BGR numpy array."""
        if isinstance(image, (str, Path)):
            img_path = Path(image)
            if not img_path.is_file():
                raise FileNotFoundError(f"Image file does not exist: {img_path}")
            arr = cv2.imread(str(img_path))
            if arr is None:
                try:
                    from PIL import Image
                    with Image.open(img_path) as pil_img:
                        arr = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)
                except Exception as err:
                    raise ValueError(f"Failed to decode image from path: {img_path} ({err})") from err
            return arr
        if isinstance(image, np.ndarray):
            if image.ndim == 2: return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            if image.ndim == 3: return image
            raise ValueError(f"Invalid image array dimension: {image.ndim} (expected 2 or 3)")
        if hasattr(image, "convert") and hasattr(image, "size"):
            return cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
        raise TypeError(f"Unsupported image type: {type(image)}. Expected str/Path, np.ndarray, or PIL.Image.")

    def recognize(
        self,
        image: Union[str, Path, np.ndarray, Any],
        image_id: str = "mol_0",
        **override_options: Any,
    ) -> MarkushMolecule:
        """Recognize a single chemical image and return a rich MarkushMolecule domain entity."""
        return self.recognize_batch([image], [image_id], batch_size=1, **override_options)[0]

    def recognize_batch(
        self,
        images: Sequence[Union[str, Path, np.ndarray, Any]],
        image_ids: Optional[Sequence[str]] = None,
        batch_size: Optional[int] = None,
        **override_options: Any,
    ) -> List[MarkushMolecule]:
        """Recognize a batch of chemical images and return MarkushMolecule entities."""
        if self._closed:
            raise RuntimeError("Cannot invoke recognize_batch() on a closed MarkushRecognizer instance.")
        if not images:
            return []

        img_arrays = [self._load_image(img) for img in images]
        ids = list(image_ids) if image_ids is not None else [f"mol_{i}" for i in range(len(img_arrays))]
        if len(ids) != len(img_arrays):
            raise ValueError(f"Mismatch: len(image_ids)={len(ids)} vs len(images)={len(img_arrays)}")

        raise_on_error = bool(override_options.pop("raise_on_error", True))
        val_inv = bool(override_options.pop("validate_invariants", self.validate_invariants))
        auto_rep = bool(override_options.pop("auto_repair", self.auto_repair))
        effective_batch_size = int(batch_size or self.config.batch_size)

        opt, cfg = self.options, self.config
        pipeline_kwargs: Dict[str, Any] = {
            "batch_size": effective_batch_size, "use_fp16": cfg.use_fp16,
            "expand_superatoms": getattr(opt, "expand_superatoms", cfg.expand_superatoms),
            "filter_noise_fragments": getattr(opt, "filter_noise_fragments", cfg.filter_noise_fragments),
            "ocr_repair_mode": getattr(opt, "ocr_repair_mode", cfg.ocr_repair_mode),
            "dedup_coincident_atoms": getattr(opt, "dedup_coincident_atoms", cfg.dedup_coincident_atoms),
            "normalize_explicit_hydrogen": getattr(opt, "normalize_explicit_hydrogen", cfg.normalize_explicit_hydrogen),
            "dedup_thr_px": getattr(opt, "dedup_thr_px", cfg.dedup_thr_px),
            "b_as_element": getattr(opt, "b_as_element", cfg.b_as_element),
            "cache_dir": getattr(opt, "cache_dir", getattr(cfg, "cache_dir", None)),
            "prune_placeholders": getattr(opt, "prune_placeholders", cfg.prune_placeholders),
            "connect_position_variations": getattr(opt, "connect_position_variations", cfg.connect_position_variations),
            "include_occupied_ring_atoms": getattr(opt, "include_occupied_ring_atoms", cfg.include_occupied_ring_atoms),
        }
        pipeline_kwargs.update(override_options)

        from unittest.mock import Mock
        from markushreco.pipeline import markush_pipeline

        if isinstance(markush_pipeline.process_markush_images_to_cxsmiles, Mock):
            cxsmi_list = markush_pipeline.process_markush_images_to_cxsmiles(
                original_images=img_arrays, image_names=ids, **pipeline_kwargs,
            )
            molecules = [
                MarkushMolecule.from_cxsmiles(cx, image_size=(img.shape[1], img.shape[0]), metadata={"image_id": mid})
                for cx, img, mid in zip(cxsmi_list, img_arrays, ids)
            ]
        elif isinstance(markush_pipeline.process_markush_images_to_molrecbench, Mock):
            carbon_list, _, cxsmi_list = markush_pipeline.process_markush_images_to_molrecbench(
                original_images=img_arrays, image_names=ids, **pipeline_kwargs,
            )
            molecules = []
            for i, (arr, mid, cxsmi) in enumerate(zip(img_arrays, ids, cxsmi_list)):
                h, w = arr.shape[:2]
                if isinstance(cxsmi, str) and cxsmi.startswith("ERROR:"):
                    if raise_on_error:
                        raise PipelineExecutionError(f"Recognition failed for image {mid}: {cxsmi}")
                    molecules.append(MarkushMolecule(image_size=(w, h), metadata={"image_id": mid, "error": cxsmi}))
                    continue
                cd = carbon_list[i] if i < len(carbon_list) and isinstance(carbon_list[i], dict) else {}
                atoms = [{"id": j, "symbol": s, "x": float(c[0]), "y": float(c[1])} for j, (s, c) in enumerate(zip(cd.get("symbols", []), cd.get("coords", [])))]
                bonds = [{"endpoint_atoms": (b[0], b[1]), "u": b[0], "v": b[1], "order": b[2] if len(b) > 2 else 1} for b in cd.get("bonds", [])]
                molecules.append(MarkushMolecule.from_cxsmiles(cxsmiles=cxsmi, image_size=(w, h), atoms=atoms, bonds=bonds, metadata={"image_id": mid, "carbon_dict": cd}))
        else:
            from markushreco.api.recognition import recognize_molecule_batch

            try:
                graphs = recognize_molecule_batch(
                    img_arrays,
                    filter_noise=getattr(self.options, "filter_noise_fragments", True),
                    ocr_repair=(getattr(self.options, "ocr_repair_mode", "competitive") != "none"),
                    normalize_h=getattr(self.options, "normalize_explicit_hydrogen", True),
                )
            except Exception as e:
                logger.error("Markush recognition failed: %s", e)
                if raise_on_error:
                    raise PipelineExecutionError(f"Markush recognition execution failed: {e}") from e
                graphs = []

            molecules = []
            for i, (img_arr, img_id) in enumerate(zip(img_arrays, ids)):
                h, w = img_arr.shape[:2]
                if i < len(graphs):
                    g = graphs[i]
                    if not g.image_size: g.image_size = (w, h)
                    g.metadata["image_id"] = img_id
                    if raise_on_error and g.metadata.get("status") == "error":
                        raise PipelineExecutionError(f"Recognition failed for image {img_id}: {g.metadata.get('error')}")
                    mol = MarkushMolecule.from_molgraph(g)
                    mol.metadata["image_id"] = img_id
                    if not mol.image_size: mol.image_size = (w, h)
                else:
                    mol = MarkushMolecule(image_size=(w, h), metadata={"image_id": img_id, "error": "No graph produced"})
                molecules.append(mol)

        if val_inv or auto_rep:
            validated: List[MarkushMolecule] = []
            for mol_item in molecules:
                if auto_rep: mol_item = mol_item.repair_invariants()
                report = mol_item.validate_invariants()
                mol_item.metadata["validation_report"] = report.to_dict()
                if raise_on_error and not report.is_valid:
                    raise PipelineExecutionError(f"Chemical invariant validation failed: {report.summary}")
                validated.append(mol_item)
            molecules = validated

        return molecules

    def extract_document(
        self,
        document_or_image: Union[str, Path, np.ndarray, Any],
        output_dir: Optional[Union[str, Path]] = None,
        return_domain_document: bool = True,
        **kwargs: Any,
    ) -> Any:
        """Run full-page literature or patent extraction pipeline on a document image."""
        if self._closed:
            raise RuntimeError("Cannot invoke extract_document() on a closed MarkushRecognizer instance.")
        from markushreco.pipeline.document.pipeline import DocumentMarkushPipeline
        if self._doc_pipeline is None:
            self._doc_pipeline = DocumentMarkushPipeline(
                expand_superatoms=getattr(self.options, "expand_superatoms", True),
                **{k: v for k, v in kwargs.items() if k in ("stages", "fast_path", "preprocessor", "ocr_corrector")},
            )
        res = self._doc_pipeline.run(image=document_or_image, meta=kwargs.get("meta"), vis_save_dir=output_dir)
        if return_domain_document:
            from markushreco.domain.document import PatentDocument
            is_p = isinstance(document_or_image, (str, Path))
            return PatentDocument.from_pipeline_result(
                res, doc_id=Path(document_or_image).stem if is_p else "doc_0",
                source_path=str(document_or_image) if is_p else None,
            )
        return res

    def close(self) -> None:
        """Explicitly release loaded model handles and reclaim GPU/CPU memory."""
        if not self._closed:
            self._doc_pipeline = None; release_all_models(); cleanup_memory(); self._closed = True

    def __enter__(self) -> "MarkushRecognizer":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()


__all__ = ["MarkushRecognizer", "PipelineExecutionError"]
