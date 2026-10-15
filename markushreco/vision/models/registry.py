"""Model Registry for MarkushReco.

Allows decoupling tasks from concrete engine implementations.
New algorithms can register themselves without modifying existing core classes.
"""
from typing import Dict, Type, Optional, Any, List
import logging

from .common import (
    BaseModel,
    BaseDetectionModel,
    BaseRecognitionModel,
    BaseTextRecognitionModel,
    BaseDocParsingModel,
    ModelConfig,
)

logger = logging.getLogger(__name__)

# Registry dictionaries
_DETECTION_REGISTRY: Dict[str, Type[BaseDetectionModel]] = {}
_RECOGNITION_REGISTRY: Dict[str, Type[BaseRecognitionModel]] = {}
_TEXT_RECOGNITION_REGISTRY: Dict[str, Type[BaseTextRecognitionModel]] = {}
_DOC_PARSING_REGISTRY: Dict[str, Type[BaseDocParsingModel]] = {}
_GENERAL_REGISTRY: Dict[str, Type[BaseModel]] = {}


def register_detection_model(*names: str):
    """Decorator to register a BaseDetectionModel implementation."""
    def decorator(cls: Type[BaseDetectionModel]):
        for name in names:
            key = name.strip().lower()
            _DETECTION_REGISTRY[key] = cls
            _GENERAL_REGISTRY[key] = cls
            logger.debug("Registered detection model '%s' -> %s", key, cls.__name__)
        return cls
    return decorator


def register_recognition_model(*names: str):
    """Decorator to register a BaseRecognitionModel (chemical structure) implementation."""
    def decorator(cls: Type[BaseRecognitionModel]):
        for name in names:
            key = name.strip().lower()
            _RECOGNITION_REGISTRY[key] = cls
            _GENERAL_REGISTRY[key] = cls
            logger.debug("Registered recognition model '%s' -> %s", key, cls.__name__)
        return cls
    return decorator


def register_text_recognition_model(*names: str):
    """Decorator to register a BaseTextRecognitionModel implementation."""
    def decorator(cls: Type[BaseTextRecognitionModel]):
        for name in names:
            key = name.strip().lower()
            _TEXT_RECOGNITION_REGISTRY[key] = cls
            _GENERAL_REGISTRY[key] = cls
            logger.debug("Registered text recognition model '%s' -> %s", key, cls.__name__)
        return cls
    return decorator


def register_doc_parsing_model(*names: str):
    """Decorator to register a BaseDocParsingModel implementation."""
    def decorator(cls: Type[BaseDocParsingModel]):
        for name in names:
            key = name.strip().lower()
            _DOC_PARSING_REGISTRY[key] = cls
            _GENERAL_REGISTRY[key] = cls
            logger.debug("Registered doc parsing model '%s' -> %s", key, cls.__name__)
        return cls
    return decorator


def register_model(*names: str):
    """Decorator to register any BaseModel implementation."""
    def decorator(cls: Type[BaseModel]):
        for name in names:
            key = name.strip().lower()
            _GENERAL_REGISTRY[key] = cls
            logger.debug("Registered general model '%s' -> %s", key, cls.__name__)
        return cls
    return decorator


def get_detection_model_cls(name: str) -> Optional[Type[BaseDetectionModel]]:
    return _DETECTION_REGISTRY.get(name.strip().lower())


def get_recognition_model_cls(name: str) -> Optional[Type[BaseRecognitionModel]]:
    return _RECOGNITION_REGISTRY.get(name.strip().lower())


def get_text_recognition_model_cls(name: str) -> Optional[Type[BaseTextRecognitionModel]]:
    return _TEXT_RECOGNITION_REGISTRY.get(name.strip().lower())


def get_doc_parsing_model_cls(name: str) -> Optional[Type[BaseDocParsingModel]]:
    return _DOC_PARSING_REGISTRY.get(name.strip().lower())


def get_model_cls(name: str) -> Optional[Type[BaseModel]]:
    return _GENERAL_REGISTRY.get(name.strip().lower())


def list_registered_models() -> Dict[str, List[str]]:
    return {
        "detection": sorted(list(_DETECTION_REGISTRY.keys())),
        "recognition": sorted(list(_RECOGNITION_REGISTRY.keys())),
        "text_recognition": sorted(list(_TEXT_RECOGNITION_REGISTRY.keys())),
        "doc_parsing": sorted(list(_DOC_PARSING_REGISTRY.keys())),
        "general": sorted(list(_GENERAL_REGISTRY.keys())),
    }
