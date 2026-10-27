# -*- coding: utf-8 -*-
"""DocumentMarkushPipeline — Modern End-to-End Document-to-Markush Pipeline Orchestrator."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

import numpy as np
from PIL import Image

from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from markushreco.vision.document.preprocessor import DocImagePreprocessor
from markushreco.vision.document.recognizer import DocumentRecognizer
from markushreco.vision.document.schema import Compound, StructuredTable
from markushreco.pipeline.document.context import (
    DocumentPipelineContext,
    DocumentPipelineResult,
)
from markushreco.pipeline.document.stages.base import BasePipelineStage, StageError
from markushreco.pipeline.document.stages.mol_stage import MolStage
from markushreco.pipeline.document.stages.ocr_stage import OcrStage
from markushreco.pipeline.document.stages.preprocess_stage import PreprocessStage
from markushreco.pipeline.document.stages.relation_stage import RelationStage
from markushreco.pipeline.document.stages.substituent_stage import SubstituentStage
from markushreco.substituent_extraction.extractor import SubstituentExtractor

log = logging.getLogger(__name__)


class DocumentMarkushPipeline:
    """Modern stage-based pipeline for End-to-End Document-to-Markush processing.

    Orchestrates the five core stages:
      1. PreprocessStage (DocParsing layout extraction & molecular slicing)
      2. MolStage (Markush OCSR with topology & CXSMILES generation)
      3. OcrStage (Text OCR, error correction & semantic text entity classification)
      4. RelationStage (50D topological feature scoring & Hungarian coreference)
      5. SubstituentStage (LLM/Rule substituent extraction & RDKit compound assembly)
    """

    def __init__(
        self,
        stages: Optional[List[BasePipelineStage]] = None,
        preprocessor: Optional[DocImagePreprocessor] = None,
        mol_recognizer: Optional[Callable[[List[np.ndarray]], List[str]]] = None,
        doc_recognizer: Optional[DocumentRecognizer] = None,
        llm_extractor: Optional[SubstituentExtractor] = None,
        ocr_corrector: Optional[ChemOcrCorrector] = None,
        expand_superatoms: bool = True,
        fast_path: bool = False,
    ) -> None:
        self.preprocessor = preprocessor
        self.mol_recognizer = mol_recognizer
        self.doc_recognizer = doc_recognizer
        self.ocr_corrector = ocr_corrector or ChemOcrCorrector()
        self.llm_extractor = llm_extractor or SubstituentExtractor()
        self.expand_superatoms = expand_superatoms
        self.fast_path = fast_path

        self.stages: List[BasePipelineStage] = stages or self._default_stages()

    def _default_stages(self) -> List[BasePipelineStage]:
        """Construct standard default stage sequence."""
        return [
            PreprocessStage(fast_path=self.fast_path),
            MolStage(
                mol_recognizer=self.mol_recognizer,
                expand_superatoms=self.expand_superatoms,
            ),
            OcrStage(
                recognizer=self.doc_recognizer,
                corrector=self.ocr_corrector,
            ),
            RelationStage(),
            SubstituentStage(extractor=self.llm_extractor),
        ]

    def warmup(self) -> "DocumentMarkushPipeline":
        """Preload and warm up core models in GPU/CPU memory to eliminate first-query cold starts."""
        log.info("[DocumentMarkushPipeline] Preloading and warming up core models...")
        from markushreco.vision.models import model_loader
        model_loader.preload_core_models()
        return self

    def run(
        self,
        image: Union[np.ndarray, str, Path, Image.Image],
        meta: Optional[Dict[str, Any]] = None,
        vis_save_dir: Optional[Union[str, Path]] = None,
    ) -> DocumentPipelineResult:
        """Run the full end-to-end pipeline on an input document image.

        Args:
            image: File path, PIL Image, or numpy array.
            meta: Optional initial metadata dictionary.
            vis_save_dir: Optional directory to output HTML report and stage images.

        Returns:
            DocumentPipelineResult containing candidates, tables, and telemetry.
        """
        ctx = self._prepare_context(image, meta)
        self._execute_stages(ctx)

        if vis_save_dir:
            try:
                from markushreco.pipeline.document.html_visualizer import DocumentHtmlVisualizer
                visualizer = DocumentHtmlVisualizer(output_root=vis_save_dir)
                visualizer.visualize(ctx)
            except Exception as e:
                log.warning("Visualization generation warning: %s", e)

        return ctx.to_result()

    def run_mol_only(
        self,
        image: Union[np.ndarray, str, Path, Image.Image],
    ) -> DocumentPipelineResult:
        """Run molecular diagram recognition stage only."""
        ctx = self._prepare_context(image)
        for stage in self.stages:
            if isinstance(stage, (PreprocessStage, MolStage)):
                self._run_single_stage(stage, ctx)
        return ctx.to_result()

    def run_table_to_compounds(
        self,
        table: Union[List[List[str]], StructuredTable],
        scaffold_cxsmiles: str = "",
    ) -> List[Compound]:
        """Convenience method: directly parse a chemical table into resolved Compound objects."""
        if isinstance(table, StructuredTable):
            rows = table.rows
        else:
            rows = table

        cleaned_rows = self.ocr_corrector.correct_table(rows)
        res = self.llm_extractor.extract_from_table(
            rows=cleaned_rows,
            scaffold_cxsmiles=scaffold_cxsmiles,
        )
        compounds = res.to_compounds(scaffold_smiles=scaffold_cxsmiles)

        from markushreco.pipeline.document.assembler import assemble_compound_smiles

        for cmpd in compounds:
            if scaffold_cxsmiles and cmpd.r_groups:
                assembled_smi, success = assemble_compound_smiles(
                    scaffold_cxsmiles=scaffold_cxsmiles,
                    r_groups=cmpd.r_groups,
                )
                cmpd.smiles = assembled_smi if success else scaffold_cxsmiles
            elif scaffold_cxsmiles:
                cmpd.smiles = scaffold_cxsmiles

        return compounds

    def _prepare_context(
        self,
        image: Union[np.ndarray, str, Path, Image.Image],
        meta: Optional[Dict[str, Any]] = None,
    ) -> DocumentPipelineContext:
        ctx_meta = dict(meta or {})
        img_arr = None

        if isinstance(image, (str, Path)):
            ctx_meta["image_path"] = str(image)
        elif isinstance(image, Image.Image):
            img_arr = np.array(image.convert("RGB"))
        elif isinstance(image, np.ndarray):
            img_arr = image.copy()

        return DocumentPipelineContext(image=img_arr, meta=ctx_meta)

    def _run_single_stage(self, stage: BasePipelineStage, ctx: DocumentPipelineContext) -> None:
        stage_name = getattr(stage, "name", stage.__class__.__name__)
        start_t = time.perf_counter()
        try:
            if stage.should_run(ctx):
                log.info("[%s] running...", stage_name)
                stage.run(ctx)
                ctx.stages_executed.append(stage_name)
            else:
                ctx.stages_skipped.add(stage_name)
                log.info("[%s] skipped", stage_name)
        except StageError as e:
            ctx.errors[stage_name] = str(e)
            log.error("[%s] stage error: %s", stage_name, e)
        except Exception as e:
            ctx.errors[stage_name] = str(e)
            log.exception("[%s] unexpected exception: %s", stage_name, e)
        finally:
            ctx.stage_durations[stage_name] = round(time.perf_counter() - start_t, 4)

    def _execute_stages(self, ctx: DocumentPipelineContext) -> None:
        for stage in self.stages:
            self._run_single_stage(stage, ctx)
        cleanup_gpu_memory()

    def release(self) -> None:
        """Release all underlying pipeline stages and loaded model weights, purging GPU VRAM."""
        for stage in self.stages:
            if hasattr(stage, "release"):
                try:
                    stage.release()
                except Exception as e:
                    log.debug("Error releasing stage %s: %s", stage, e)
        if self.preprocessor is not None and hasattr(self.preprocessor, "release"):
            try:
                self.preprocessor.release()
            except Exception as e:
                log.debug("Failed to release preprocessor safely: %s", e)
        if self.doc_recognizer is not None and hasattr(self.doc_recognizer, "release"):
            try:
                self.doc_recognizer.release()
            except Exception as e:
                log.debug("Failed to release doc_recognizer safely: %s", e)
        try:
            from markushreco.vision.models import model_loader
            model_loader.unload_all()
        except Exception as e:
            log.warning("Pipeline stage model unload failed: %s", e, exc_info=False)
        cleanup_gpu_memory()

    def __enter__(self) -> "DocumentMarkushPipeline":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()


def cleanup_gpu_memory() -> None:
    """Run Python GC and clear PyTorch and Paddle CUDA memory pools and IPC resources."""
    import gc
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("PyTorch GPU memory cleanup skipped or failed: %s", e)
    except Exception as e:
        log.warning("Unexpected error during PyTorch GPU memory cleanup: %s", e)
    try:
        import paddle
        if paddle.device.is_compiled_with_cuda():
            paddle.device.cuda.empty_cache()
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("Paddle GPU memory cleanup skipped or failed: %s", e)
    except Exception as e:
        log.warning("Unexpected error during Paddle GPU memory cleanup: %s", e)

