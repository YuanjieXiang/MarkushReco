# -*- coding: utf-8 -*-
"""模型抽象基类与公共契约定义模块。

只保留核心模型抽象接口 (BaseModel, BaseDetectionModel, BaseRecognitionModel 等)，
可视化与数据结构分别代理至 markushreco.core.utils.visualize 与 .obb_utils。
"""

import gc
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, TypeVar, Union

import numpy as np
import torch
from PIL import Image

from markushreco.core.utils.geometry import blank_image, crop_all, crop_region
from markushreco.core.utils.visualize import (
    _PALETTE,
    PALETTE,
    visualize_boxes,
    visualize_detections,
    visualize_doc_layout,
    visualize_masks,
    visualize_mol_graph,
    visualize_text_results,
)
from .obb_utils import SimpleOBBData, SimpleResults

T = TypeVar("T", bound="BaseModel")


@dataclass(frozen=True)
class ModelConfig:
    """统一模型配置类，使用 frozen=True 确保配置在加载后不可篡改。"""
    model_path: str
    device: str = "cpu"
    model_name: Optional[str] = None
    use_fp16: bool = False
    extra_params: Dict[str, Any] = field(default_factory=dict)


class BaseModel(ABC):
    """模型抽象基类，支持上下文管理协议与显存/内存释放。"""

    def __init__(self, config: ModelConfig):
        self.config = config
        self.is_ready = False

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Any]:
        """图像预测接口。"""
        if not self.is_ready:
            raise RuntimeError(f"Model {self.config.model_name} is not loaded. Call load_model() first.")

    @classmethod
    @abstractmethod
    def load_model(cls: Type[T], config: ModelConfig) -> T:
        """加载模型的工厂方法。"""
        pass

    @staticmethod
    @abstractmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
        """模型输出可视化接口。"""
        pass

    def release(self):
        """统一释放模型资源及 CUDA 显存。"""
        if hasattr(self, 'model') and self.model is not None:
            del self.model
            self.model = None
        self.is_ready = False
        gc.collect()
        try:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

    def _preprocess(self, image: Union[Image.Image, np.ndarray]) -> np.ndarray:
        return np.array(image) if isinstance(image, Image.Image) else image


class BaseDetectionModel(BaseModel):
    """目标检测与区域提取抽象基类。几何裁剪委托至 utils.geometry，绘制委托至 utils.visualize。"""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    crop_region = staticmethod(crop_region)
    crop_all = classmethod(lambda cls, img, structs, **kw: crop_all(img, structs, **kw))
    blank_image = staticmethod(blank_image)

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return visualize_detections(image, prediction, **kwargs)


class BaseRecognitionModel(BaseModel):
    """化学结构与拓扑图识别抽象基类 (OCSR)。"""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    @staticmethod
    def clean_isolated_fragments(output: Dict[str, Any]) -> Dict[str, Any]:
        """清洗误识别的孤立括号碎片原子 ('(' 或 ')') 并重排键索引。"""
        atoms, bonds = output.get('atoms', []), output.get('bonds', [])
        if not atoms:
            return output
        bonded: set = set()
        for b in bonds:
            u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
            try:
                bonded.update([int(u), int(v)])
            except (TypeError, ValueError):
                pass
        skip = {
            i for i, a in enumerate(atoms) if i not in bonded
            and str(a.get('atom_symbol', 'C')).strip('[]') in ('(', ')')
        }
        if not skip:
            return output
        old_to_new = {i: new_i for new_i, i in enumerate(i for i in range(len(atoms)) if i not in skip)}
        new_atoms = [a for i, a in enumerate(atoms) if i not in skip]
        new_bonds = []
        for b in bonds:
            u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
            try:
                u, v = int(u), int(v)
                if u not in skip and v not in skip:
                    new_b = dict(b)
                    new_b['endpoint_atoms'] = (old_to_new[u], old_to_new[v])
                    new_bonds.append(new_b)
            except (TypeError, ValueError):
                new_bonds.append(b)
        output['atoms'], output['bonds'] = new_atoms, new_bonds
        return output

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return visualize_mol_graph(image, prediction, **kwargs)


class BaseTextRecognitionModel(BaseModel):
    """文本行与字符识别抽象基类。"""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return visualize_text_results(image, prediction, **kwargs)


class BaseDocParsingModel(BaseModel):
    """整页文档与版面分析抽象基类。"""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return visualize_doc_layout(image, prediction, **kwargs)


__all__ = [
    "ModelConfig",
    "BaseModel",
    "BaseDetectionModel",
    "BaseRecognitionModel",
    "BaseTextRecognitionModel",
    "BaseDocParsingModel",
    "SimpleOBBData",
    "SimpleResults",
]