import logging
import sys
import threading
from dataclasses import replace
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Union, cast

from .DocParsing import (
    DocParsing,
    MinerUDocParsingEngine,
    OnnxTextRecEngine,
)
from .MolRecognition import (
    MolRecognition,
    MolScribeMarkushEngine,
    MolScribeMarkush,
)
from .MolExtraction import MolExtraction
from .TextDetection import TextDetectionModel
from .UnifiedOBBDetection import UnifiedOBBDetection, BracketTextOBBDetection
from .oxr_layout import OXRLayoutModel
from .common import (
    BaseModel,
    BaseDetectionModel,
    BaseRecognitionModel,
    BaseTextRecognitionModel,
    BaseDocParsingModel,
    ModelConfig,
)
from .registry import (
    register_model,
    register_detection_model,
    register_recognition_model,
    register_text_recognition_model,
    register_doc_parsing_model,
    get_detection_model_cls,
    get_recognition_model_cls,
    get_text_recognition_model_cls,
    get_doc_parsing_model_cls,
    get_model_cls,
    list_registered_models,
)

# Logger for current module
logger = logging.getLogger(__name__)

# State tracking for lazy NVML initialization
_NVML_INITIALIZED = False


class ModelType(str, Enum):
    DOC_PARSING = "doc_parsing"
    TEXT_REC = "text_rec"
    MOL_REC = "mol_rec"
    MOL_EXTRACT = "mol_extract"
    MOL_SEG = "mol_seg"  # Backward-compatible alias
    TEXT_DET = "doc_text_det"
    UNIFIED_OBB_DET = "unified_obb_det"
    # Standardized naming aliases (BracketText-OBB & MolScribe-Markush)
    BRACKET_TEXT_OBB = "bracket_text_obb"
    MOLSCRIBE_MARKUSH = "molscribe_markush"
    OXR_LAYOUT = "oxr_layout"


_LOADER_INSTANCE_LOCK = threading.Lock()


class ModelLoader:
    _instance = None

    # Model registry mapping
    _TYPE_MAP = {
        ModelType.DOC_PARSING: DocParsing,
        ModelType.TEXT_REC: DocParsing,
        ModelType.MOL_REC: MolRecognition,
        ModelType.MOL_EXTRACT: MolExtraction,
        ModelType.MOL_SEG: MolExtraction,
        ModelType.TEXT_DET: TextDetectionModel,
        ModelType.UNIFIED_OBB_DET: UnifiedOBBDetection,
        ModelType.BRACKET_TEXT_OBB: UnifiedOBBDetection,
        ModelType.MOLSCRIBE_MARKUSH: MolRecognition,
        ModelType.OXR_LAYOUT: OXRLayoutModel,
    }

    def __new__(cls):
        if cls._instance is None:
            with _LOADER_INSTANCE_LOCK:
                if cls._instance is None:
                    cls._instance = super(ModelLoader, cls).__new__(cls)
                    cls._instance._loaded_models = {}
                    cls._instance._load_lock = threading.Lock()
        return cls._instance

    def _get_or_load(self, model_type: ModelType, **kwargs) -> BaseModel:
        """Internal core factory logic: get or load model with double-checked locking"""
        key_enum = model_type if isinstance(model_type, ModelType) else ModelType(model_type)
        key_str = key_enum.value

        # Fast-path check without lock
        if key_str in self._loaded_models:
            return self._loaded_models[key_str]

        with self._load_lock:
            if key_str in self._loaded_models:
                return self._loaded_models[key_str]

            from markushreco.settings import settings  # Lazy import to avoid circular dependency
            config = settings.get_model_config(key_str)

            from markushreco.core.assets import ensure_asset_for_model
            raw_mp = getattr(config, "model_path", None)
            pref_path = Path(raw_mp) if raw_mp and str(raw_mp).strip() else None
            resolved_asset = ensure_asset_for_model(key_str, preferred_path=pref_path)
            if resolved_asset and resolved_asset.is_file():
                try:
                    same_path = bool(pref_path) and pref_path.resolve() == resolved_asset.resolve()
                except OSError:
                    same_path = str(resolved_asset) == str(config.model_path)
                if not same_path:
                    logger.warning(
                        "[ModelLoader] Configured path '%s' for [%s] unavailable; overriding with resolved '%s'.",
                        config.model_path,
                        key_str,
                        resolved_asset,
                    )
                    config = replace(config, model_path=str(resolved_asset))

            model_class = self._TYPE_MAP.get(key_enum)

            logger.info(f"Initializing model: [{key_str}] (Class: {model_class.__name__ if model_class else 'None'}) ...")

            if not model_class:
                logger.error(f"Model class for {key_enum} not found.")
                raise NotImplementedError(f"Model class for {key_enum} is not registered in _TYPE_MAP.")

            instance = model_class.load_model(config)
            self._loaded_models[key_str] = instance
            return instance

    # ---------------------------------------------------------
    # Strongly-typed getters for clean IDE autocompletion
    # ---------------------------------------------------------

    def get_doc_parsing(self) -> DocParsing:
        """Get document parsing model instance"""
        return cast(DocParsing, self._get_or_load(ModelType.DOC_PARSING))

    def get_text_rec(self) -> DocParsing:
        """Get text recognition model instance"""
        return cast(DocParsing, self._get_or_load(ModelType.TEXT_REC))

    def get_text_recognition(self) -> DocParsing:
        """Get text recognition model instance (alias for get_text_rec)"""
        return self.get_text_rec()

    def get_mol_rec(self) -> BaseRecognitionModel:
        """Get molecular recognition model (returns BaseRecognitionModel instance)"""
        return cast(BaseRecognitionModel, self._get_or_load(ModelType.MOL_REC))

    def get_molscribe_markush(self) -> BaseRecognitionModel:
        """Get Markush topology recognition model MolScribe-Markush (formerly get_mol_rec)"""
        return self.get_mol_rec()

    def get_mol_extract(self) -> BaseDetectionModel:
        """Get page-level molecule detection model (returns BaseDetectionModel instance)"""
        return cast(BaseDetectionModel, self._get_or_load(ModelType.MOL_EXTRACT))

    def get_mol_seg(self) -> BaseDetectionModel:
        """Get molecule segmentation/extraction model (alias for get_mol_extract)"""
        return self.get_mol_extract()

    def get_unified_obb_det(self, enable_ensemble: Optional[bool] = None) -> BaseDetectionModel:
        """Get oriented text and bracket detector BracketText-OBB (single-pass unified detection)"""
        return cast(BaseDetectionModel, self._get_or_load(ModelType.UNIFIED_OBB_DET))

    def get_bracket_text_obb(self, enable_ensemble: Optional[bool] = None) -> BaseDetectionModel:
        """Get BracketText-OBB detector (formerly get_unified_obb_det)"""
        return self.get_unified_obb_det(enable_ensemble=enable_ensemble)

    def get_text_det(self) -> TextDetectionModel:
        """Get document text detection model (PP-OCR, for font height estimation)"""
        return cast(TextDetectionModel, self._get_or_load(ModelType.TEXT_DET))

    def get_table_rec(self):
        """Get table structure recognition model (accessed via get_doc_parsing in MinerU architecture)."""
        return self.get_doc_parsing()

    def get_oxr_layout(self) -> OXRLayoutModel:
        """Get OXR D-FINE layout analysis model (Chemical Structure, Table, Picture, etc.)"""
        return cast(OXRLayoutModel, self._get_or_load(ModelType.OXR_LAYOUT))

    # ---------------------------------------------------------

    _CANONICAL_MODEL_ALIASES = {
        "bracket_text_obb": "unified_obb_det",
        "molscribe_markush": "mol_rec",
        "mol_seg": "mol_extract",
    }

    def unload_model(self, model_type: Union[ModelType, str]):
        """Explicitly release specified model resources and VRAM"""
        raw_key = model_type.value if isinstance(model_type, ModelType) else str(model_type)
        key_str = self._CANONICAL_MODEL_ALIASES.get(raw_key, raw_key)
        target_keys = {raw_key, key_str}

        unloaded = False
        with self._load_lock:
            for k in target_keys:
                if k in self._loaded_models:
                    model_inst = self._loaded_models[k]
                    if hasattr(model_inst, "release"):
                        try:
                            model_inst.release()
                        except Exception as e:
                            logger.warning(f"Error calling release on [{k}]: {e}")
                    del self._loaded_models[k]
                    logger.info(f"Model [{k}] has been unloaded and GPU memory released.")
                    unloaded = True

        if unloaded:
            import gc
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                    torch.cuda.ipc_collect()
            except Exception as e:
                logger.debug("Failed to release model resource safely: %s", e)
        else:
            logger.warning(f"Model [{raw_key}] is not currently loaded.")

    def unload_all(self):
        """Unload all loaded models and thoroughly clean GPU VRAM cache"""
        with self._load_lock:
            keys = list(self._loaded_models.keys())
        for key in keys:
            self.unload_model(key)
        logger.info("All loaded models have been unloaded.")


    def get_vram_status(self) -> Dict[str, Any]:
        """Get current system VRAM and memory monitoring status."""
        status: Dict[str, Any] = {
            "cuda_available": False,
            "allocated_mb": 0.0,
            "reserved_mb": 0.0,
            "total_mb": 0.0,
            "free_mb": 0.0,
            "used_mb": 0.0,
            "gpu_utilization": None,
            "loaded_models": list(self._loaded_models.keys()),
        }
        try:
            import os
            if "PYTEST_CURRENT_TEST" in os.environ:
                return status
            import torch
            if torch.cuda.is_available() and torch.cuda.device_count() > 0:
                status["cuda_available"] = True
                try:
                    dev_id = 0
                    status["device_name"] = torch.cuda.get_device_name(dev_id)
                    status["allocated_mb"] = round(torch.cuda.memory_allocated(dev_id) / (1024 ** 2), 2)
                    status["reserved_mb"] = round(torch.cuda.memory_reserved(dev_id) / (1024 ** 2), 2)
                    free_b, total_b = torch.cuda.mem_get_info(dev_id)
                    status["free_mb"] = round(free_b / (1024 ** 2), 2)
                    status["total_mb"] = round(total_b / (1024 ** 2), 2)
                    status["used_mb"] = round(max(0.0, status["total_mb"] - status["free_mb"]), 2)
                except Exception as e:
                    logger.debug("Failed to query detailed CUDA memory statistics: %s", e)
                try:
                    global _NVML_INITIALIZED
                    import pynvml
                    if not _NVML_INITIALIZED:
                        pynvml.nvmlInit()
                        _NVML_INITIALIZED = True
                    h = pynvml.nvmlDeviceGetHandleByIndex(0)
                    status["gpu_utilization"] = pynvml.nvmlDeviceGetUtilizationRates(h).gpu
                except Exception as e:
                    logger.debug("Failed to query pynvml GPU utilization: %s", e)
        except Exception as e:
            logger.debug("Failed to query CUDA memory: %s", e)
        return status

    def check_and_manage_vram(self, reserve_mb: int = 1500) -> bool:
        """VRAM watchdog: proactively clear memory and release non-core models when free VRAM < reserve_mb."""
        status = self.get_vram_status()
        if not status.get("cuda_available"):
            return True

        free_mb = status.get("free_mb", 0.0)
        if free_mb < reserve_mb:
            logger.warning(
                f"[VRAM Watchdog] Low VRAM: available VRAM only {free_mb:.1f} MB (safety threshold: {reserve_mb} MB). Initiating memory reclamation..."
            )
            import gc
            gc.collect()
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception as e:
                logger.debug("Failed to empty CUDA cache during watchdog reclamation: %s", e)

            # Recheck and unload non-core models (e.g. doc_parsing) if still insufficient
            status_after = self.get_vram_status()
            if status_after.get("free_mb", 0.0) < reserve_mb:
                logger.info("[VRAM Watchdog] Releasing non-core model caches to ensure molecular recognition stability...")
                for optional_key in [ModelType.DOC_PARSING, ModelType.TEXT_DET]:
                    if optional_key.value in self._loaded_models:
                        self.unload_model(optional_key)
            return False
        return True

    def preload_core_models(self) -> None:
        """Warm up core models in memory to eliminate cold start latency."""
        logger.info("[ModelLoader] Warming up resident core models (MolScribe + BracketText-OBB)...")
        _ = self.get_mol_rec()
        _ = self.get_bracket_text_obb()
        status = self.get_vram_status()
        logger.info(
            f"[ModelLoader] Core models warm: allocated VRAM {status.get('allocated_mb')} MB, free VRAM {status.get('free_mb')} MB"
        )


model_loader = ModelLoader()