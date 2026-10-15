# -*- coding: utf-8 -*-
"""Unified configuration module for MarkushReco."""

from markushreco.core.config.loader import ConfigManager, LegacyBaseConfig as BaseConfig
from markushreco.core.config.schemas import (
    AppMetadata,
    AppPaths,
    ModelConfigEntry,
    PipelineConfig,
    SubstituentSettings,
)
from markushreco.vision.models.common import ModelConfig

# Primary singletons
cfg = ConfigManager()
config = cfg

# Backward compatibility alias
settings = cfg
Settings = ConfigManager

__all__ = [
    "cfg",
    "config",
    "settings",
    "Settings",
    "ConfigManager",
    "BaseConfig",
    "ModelConfig",
    "PipelineConfig",
    "AppMetadata",
    "AppPaths",
    "ModelConfigEntry",
    "SubstituentSettings",
]
