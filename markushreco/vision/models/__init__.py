import logging
import sys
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

# 获取当前模块的 logger
logger = logging.getLogger(__name__)


class ModelType(str, Enum):
    DOC_PARSING = "doc_parsing"
    TEXT_REC = "text_rec"
    MOL_REC = "mol_rec"
    MOL_EXTRACT = "mol_extract"
    MOL_SEG = "mol_seg"  # 向下兼容别名
    TEXT_DET = "doc_text_det"
    UNIFIED_OBB_DET = "unified_obb_det"
    # 标准化命名别名 (BracketText-OBB & MolScribe-Markush)
    BRACKET_TEXT_OBB = "bracket_text_obb"
    MOLSCRIBE_MARKUSH = "molscribe_markush"


class ModelLoader:
    _instance = None

    # 建立映射表，方便统一管理和扩展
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
    }

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ModelLoader, cls).__new__(cls)
            cls._instance._loaded_models = {}
        return cls._instance

    def _get_or_load(self, model_type: ModelType, **kwargs) -> BaseModel:
        """内部核心工厂逻辑：获取或加载模型"""
        key_enum = model_type if isinstance(model_type, ModelType) else ModelType(model_type)
        key_str = key_enum.value

        from markushreco.settings import settings  # 延迟导入，避免循环依赖
        config = settings.get_model_config(key_str)

        model_class = self._TYPE_MAP.get(key_enum)

        # 如果已经加载过且类型匹配，直接返回
        if key_str in self._loaded_models:
            return self._loaded_models[key_str]

        logger.info(f"Initializing model: [{key_str}] (Class: {model_class.__name__}) ...")

        if not model_class:
            logger.error(f"Model class for {key_enum} not found.")
            raise NotImplementedError(f"Model class for {key_enum} is not registered in _TYPE_MAP.")

        instance = model_class.load_model(config)

        self._loaded_models[key_str] = instance
        return instance

    # ---------------------------------------------------------
    # 优雅的对外 API 设计：强类型 Getter (解决 PyCharm 提示问题)
    # ---------------------------------------------------------

    def get_doc_parsing(self) -> DocParsing:
        """获取文档解析模型"""
        return cast(DocParsing, self._get_or_load(ModelType.DOC_PARSING))

    def get_text_rec(self) -> DocParsing:
        """获取文本识别模型"""
        return cast(DocParsing, self._get_or_load(ModelType.TEXT_REC))

    def get_text_recognition(self) -> DocParsing:
        """获取文本识别模型 (get_text_rec 别名)"""
        return self.get_text_rec()

    def get_mol_rec(self) -> BaseRecognitionModel:
        """获取分子识别模型 (返回 BaseRecognitionModel 抽象类实例)"""
        return cast(BaseRecognitionModel, self._get_or_load(ModelType.MOL_REC))

    def get_molscribe_markush(self) -> BaseRecognitionModel:
        """获取马库什专用拓扑结构识别模型 MolScribe-Markush (原 get_mol_rec)"""
        return self.get_mol_rec()

    def get_mol_extract(self) -> BaseDetectionModel:
        """获取页面级分子提取与检测模型 (返回 BaseDetectionModel 抽象类实例)"""
        return cast(BaseDetectionModel, self._get_or_load(ModelType.MOL_EXTRACT))

    def get_mol_seg(self) -> BaseDetectionModel:
        """获取分子分割/提取模型 (向下兼容别名，指向 get_mol_extract)"""
        return self.get_mol_extract()

    def get_unified_obb_det(self, enable_ensemble: Optional[bool] = None) -> BaseDetectionModel:
        """获取分子文本与括号定向检测模型 BracketText-OBB (单模型统一检测)"""
        return cast(BaseDetectionModel, self._get_or_load(ModelType.UNIFIED_OBB_DET))

    def get_bracket_text_obb(self, enable_ensemble: Optional[bool] = None) -> BaseDetectionModel:
        """获取分子文本与括号定向检测模型 BracketText-OBB (原 get_unified_obb_det)"""
        return self.get_unified_obb_det(enable_ensemble=enable_ensemble)

    def get_text_det(self) -> TextDetectionModel:
        """获取文档文本检测模型 (PP-OCR, 用于字体高度估计)"""
        return cast(TextDetectionModel, self._get_or_load(ModelType.TEXT_DET))

    def get_table_rec(self):
        """获取表格结构识别模型。在 MinerU 架构下统一通过 get_doc_parsing 获得高精度表格。"""
        return self.get_doc_parsing()

    # ---------------------------------------------------------

    _CANONICAL_MODEL_ALIASES = {
        "bracket_text_obb": "unified_obb_det",
        "molscribe_markush": "mol_rec",
        "mol_seg": "mol_extract",
    }

    def unload_model(self, model_type: Union[ModelType, str]):
        """显式释放指定模型的显存与资源"""
        raw_key = model_type.value if isinstance(model_type, ModelType) else str(model_type)
        key_str = self._CANONICAL_MODEL_ALIASES.get(raw_key, raw_key)
        target_keys = {raw_key, key_str}

        unloaded = False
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
            except Exception:
                pass
            if sys.platform == "win32":
                try:
                    import ctypes
                    ctypes.windll.psapi.EmptyWorkingSet(ctypes.windll.kernel32.GetCurrentProcess())
                except Exception:
                    pass
        else:
            logger.warning(f"Model [{raw_key}] is not currently loaded.")

    def unload_all(self):
        """卸载当前加载的所有模型并彻底清理 GPU 显存与系统物理工作集"""
        keys = list(self._loaded_models.keys())
        for key in keys:
            self.unload_model(key)
        self._loaded_models.clear()
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.psapi.EmptyWorkingSet(ctypes.windll.kernel32.GetCurrentProcess())
            except Exception:
                pass
        logger.info("All loaded models have been unloaded.")


    def get_vram_status(self) -> Dict[str, Any]:
        """获取当前系统的显存与内存状态监控信息。"""
        status: Dict[str, Any] = {
            "cuda_available": False,
            "allocated_mb": 0.0,
            "reserved_mb": 0.0,
            "total_mb": 0.0,
            "free_mb": 0.0,
            "loaded_models": list(self._loaded_models.keys()),
        }
        try:
            import os
            if "PYTEST_CURRENT_TEST" in os.environ:
                return status
            import torch
            if torch.cuda.is_available() and torch.cuda.is_initialized() and torch.cuda.device_count() > 0:
                status["cuda_available"] = True
                try:
                    dev_id = 0
                    status["device_name"] = torch.cuda.get_device_name(dev_id)
                    status["allocated_mb"] = round(torch.cuda.memory_allocated(dev_id) / (1024 ** 2), 2)
                    status["reserved_mb"] = round(torch.cuda.memory_reserved(dev_id) / (1024 ** 2), 2)
                    free_b, total_b = torch.cuda.mem_get_info(dev_id)
                    status["free_mb"] = round(free_b / (1024 ** 2), 2)
                    status["total_mb"] = round(total_b / (1024 ** 2), 2)
                except Exception:
                    pass
        except Exception as e:
            logger.debug("Failed to query CUDA memory: %s", e)
        return status

    def check_and_manage_vram(self, reserve_mb: int = 1500) -> bool:
        """显存安全看门狗：当剩余可用显存不足 reserve_mb 时，主动清理垃圾并释放非核心模型。"""
        status = self.get_vram_status()
        if not status.get("cuda_available"):
            return True

        free_mb = status.get("free_mb", 0.0)
        if free_mb < reserve_mb:
            logger.warning(
                f"[VRAM Watchdog] 显存吃紧: 可用显存仅剩 {free_mb:.1f} MB (安全阈值: {reserve_mb} MB)。启动显存回收..."
            )
            import gc
            gc.collect()
            try:
                import torch
                torch.cuda.empty_cache()
            except Exception:
                pass

            # 重新检查，若仍然不足，卸载非分子核心模型 (如 doc_parsing 临时占用)
            status_after = self.get_vram_status()
            if status_after.get("free_mb", 0.0) < reserve_mb:
                logger.info("[VRAM Watchdog] 释放非核心模型缓存以保障分子识别稳定性...")
                for optional_key in [ModelType.DOC_PARSING, ModelType.TEXT_DET]:
                    if optional_key.value in self._loaded_models:
                        self.unload_model(optional_key)
            return False
        return True

    def preload_core_models(self) -> None:
        """预热核心模型并常驻显存/内存，消除单张图片预测的冷启动延迟。"""
        logger.info("[ModelLoader] 正在预热常驻核心模型 (MolScribe + BracketText-OBB)...")
        _ = self.get_mol_rec()
        _ = self.get_bracket_text_obb()
        status = self.get_vram_status()
        logger.info(
            f"[ModelLoader] 核心模型预热就绪: 已分配显存 {status.get('allocated_mb')} MB, 剩余可用 {status.get('free_mb')} MB"
        )


model_loader = ModelLoader()