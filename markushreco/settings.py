# -*- coding: utf-8 -*-
"""Backward-compatibility shim for markushreco.settings.

All configuration logic is now managed in `markushreco.core.config`.
This module re-exports the unified singletons and schemas to ensure
100% backward compatibility for all existing scripts and agents.
"""

from markushreco.core.config import (
    BaseConfig,
    ConfigManager as Settings,
    ModelConfig,
    PipelineConfig,
    cfg,
    config,
    settings,
)

__all__ = [
    "BaseConfig",
    "ModelConfig",
    "PipelineConfig",
    "Settings",
    "settings",
    "config",
    "cfg",
]
