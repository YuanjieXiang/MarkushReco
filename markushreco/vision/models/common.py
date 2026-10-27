# -*- coding: utf-8 -*-
"""Model abstract base classes and common contract definitions.

Preserves core model abstract interfaces (BaseModel, BaseDetectionModel, BaseRecognitionModel, etc.),
visualizations and data structures delegated to core.utils.visualize and .obb_utils.
"""

import gc
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, TypeVar, Union

import numpy as np
import logging
logger = logging.getLogger(__name__)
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
    """Unified model configuration class, frozen=True ensures immutability."""
    model_path: str
    device: str = "cpu"
    model_name: Optional[str] = None
    use_fp16: bool = False
    extra_params: Dict[str, Any] = field(default_factory=dict)


class BaseModel(ABC):
    """Model abstract base class, supporting context management protocol and resource release."""

    def __init__(self, config: ModelConfig):
        self.config = config
        self.is_ready = False

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Any]:
        """Image prediction interface."""
        if not self.is_ready:
            raise RuntimeError(f"Model {self.config.model_name} is not loaded. Call load_model() first.")

    @classmethod
    @abstractmethod
    def load_model(cls: Type[T], config: ModelConfig) -> T:
        """Model loading factory method."""
        pass

    @staticmethod
    @abstractmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
        """Model output visualization interface."""
        pass

    def release(self):
        """Unified release of model resources and CUDA VRAM."""
        if hasattr(self, 'model') and self.model is not None:
            del self.model
            self.model = None
        self.is_ready = False
        gc.collect()
        try:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
        except (ImportError, RuntimeError, OSError) as e:
            logger.debug("PyTorch CUDA cleanup skipped: %s", e)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

    def _preprocess(self, image: Union[Image.Image, np.ndarray]) -> np.ndarray:
        return np.array(image) if isinstance(image, Image.Image) else image


class BaseDetectionModel(BaseModel):
    """Target detection and region extraction abstract base class. Cropping delegated to geometry, rendering to visualize."""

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
    """Chemical structure and topology recognition abstract base class (OCSR)."""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    @staticmethod
    def clean_isolated_fragments(output: Dict[str, Any]) -> Dict[str, Any]:
        """Clean misidentified orphan bracket fragment atoms ('(' or ')') and reindex bonds."""
        atoms, bonds = output.get('atoms', []), output.get('bonds', [])
        if not atoms:
            return output
        bonded: set = set()
        for b in bonds:
            u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
            try:
                bonded.update([int(u), int(v)])
            except (TypeError, ValueError) as e:
                logger.debug("Bond endpoint parsing skipped for (%s, %s): %s", u, v, e)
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
    """Text line and character recognition abstract base class."""

    @abstractmethod
    def predict(self, images: List[Union[Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        pass

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return visualize_text_results(image, prediction, **kwargs)


class BaseDocParsingModel(BaseModel):
    """Full-page document and layout analysis abstract base class."""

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