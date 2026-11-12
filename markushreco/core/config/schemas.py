# -*- coding: utf-8 -*-
"""Strongly-typed configuration schemas for MarkushReco using Pydantic V2."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class AppMetadata(BaseModel):
    """Core application metadata."""
    model_config = ConfigDict(extra="ignore")

    name: str = "MarkushReco"
    env: str = "development"
    debug: bool = False
    log_level: str = "INFO"


class AppPaths(BaseModel):
    """File system paths for configs and logs."""
    model_config = ConfigDict(extra="ignore")

    model_config_file: str = "models.yaml"
    pipeline_config_file: str = "pipeline.yaml"
    output_dir: Path = Path("./experiments/run")
    log_dir: Path = Path("./logs")
    cache_dir: Path = Path("experiments/pred_cache")


class ExternalToolsSettings(BaseModel):
    """External third-party tools and jars."""
    model_config = ConfigDict(extra="ignore")

    opsin_jar_path: Path = Path("external/opsin/opsin-cli.jar")
    molscribe_path: Optional[Path] = Path("external/molscribe")
    oxr_repo_path: Optional[Path] = Path("external/OXR/services/layout_analyze")


class SubstituentSettings(BaseModel):
    """Substituent dictionary and resolver settings."""
    model_config = ConfigDict(extra="ignore")

    abbr_dict_file: Path = Path("data/abbreviations.csv")
    use_opsin_web_api: bool = False


class LLMSettings(BaseModel):
    """LLM extractor settings for chemical information extraction."""
    model_config = ConfigDict(extra="ignore")

    provider: str = "gemini"
    model: str = "gemini-3.5-flash-lite"
    api_key_env: str = "GEMINI_API_KEY"
    api_key: Optional[str] = None
    prompt_template: str = "llm/prompts/compound_extraction.txt"
    temperature: float = 0.0
    timeout: float = 30.0
    extra_params: Dict[str, Any] = Field(default_factory=dict)


class PipelineConfig(BaseModel):
    """End-to-end Markush recognition pipeline settings."""
    model_config = ConfigDict(extra="ignore")

    device: str = "cuda"
    batch_size: int = 4
    ocr_repair_mode: str = "competitive"

    # Atom deduplication & normalization
    dedup_coincident_atoms: bool = True
    dedup_thr_px: float = 2.0
    normalize_explicit_hydrogen: bool = True

    # Markush chemical variations
    expand_superatoms: bool = True
    expand_position_variations: bool = True
    connect_position_variations: bool = True
    prune_placeholders: bool = True
    include_occupied_ring_atoms: bool = False
    filter_noise_fragments: bool = True
    b_as_element: bool = False

    # Cache
    cache_dir: str = "experiments/pred_cache"
    cache_enabled: bool = True

    # Acceleration
    use_fp16: bool = False

    # Document stage (Stage 3) pipeline: "tri" (OXR D-FINE + TriBranch) or "legacy" (MinerU).
    # Selected explicitly here; it must never be inferred from runtime model/VRAM state.
    doc_pipeline: str = "tri"


class ModelConfigEntry(BaseModel):
    """Per-model configuration entry."""
    model_config = ConfigDict(extra="allow")

    model_path: Optional[str] = None
    device: str = "cuda"
    model_name: Optional[str] = None
    use_fp16: bool = False
    extra_params: Dict[str, Any] = Field(default_factory=dict)
