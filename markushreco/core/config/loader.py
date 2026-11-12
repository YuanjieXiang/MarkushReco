# -*- coding: utf-8 -*-
"""Config loader and manager for MarkushReco."""

from __future__ import annotations

import copy
import csv
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from markushreco.vision.models.common import ModelConfig
from markushreco.core.config.schemas import (
    AppMetadata,
    AppPaths,
    ExternalToolsSettings,
    LLMSettings,
    PipelineConfig,
    SubstituentSettings,
)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from markushreco.core.constants.abbreviations import (
    COMMON_CHEM_ABBREVIATIONS,
    CSV_ABBREVIATIONS_MAP,
)


@dataclass
class LegacyBaseConfig:
    """Backward-compatible container for settings.base."""
    app_name: str
    env: str
    debug: bool
    log_level: str
    model_config_file: str
    output_dir: Path
    log_dir: Path
    default_device: str
    abbr_dict_file: Path
    use_opsin_web_api: bool
    abbr_dict: Dict[str, str] = field(default_factory=dict)


_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)(?::([^}]*))?\}")


def _interpolate_env_vars(raw_text: str) -> str:
    """Expand ${VAR} and ${VAR:default} in string using os.environ."""
    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        default_val = match.group(2)
        env_val = os.environ.get(var_name)
        if env_val is not None:
            return env_val
        if default_val is not None:
            return default_val
        return ""
    return _ENV_VAR_PATTERN.sub(_replace, raw_text)


def _find_repo_root() -> Path:
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        if (parent / "configs").is_dir() and (parent / "markushreco").is_dir():
            return parent
    return Path(__file__).resolve().parent.parent.parent.parent


class ConfigManager:
    """Unified, strongly-typed configuration manager for MarkushReco.

    Maintains 100% backward compatibility with legacy Settings API.
    """

    _ALIASES: Dict[str, str] = {
        "bracket_text_obb": "unified_obb_det",
        "brackettext_obb": "unified_obb_det",
        "molscribe_markush": "mol_rec",
        "mol_extract": "mol_extract",
        "mol_seg": "mol_extract",
        "mol_extractor": "mol_extract",
        "mol_extraction": "mol_extract",
    }

    def __init__(self, config_dir: Optional[Path] = None):
        self.base_dir = _find_repo_root()
        self.configs_dir = config_dir or (self.base_dir / "configs")

        # 1. Base / App configuration
        self.base_config_path = self.configs_dir / "base.yaml"
        self._raw_base = self._load_yaml(self.base_config_path)

        # 2. Parse structured config sections
        app_dict = self._raw_base.get("app", {}) or {}
        self.app = AppMetadata(**app_dict)

        paths_dict = self._raw_base.get("paths", {}) or {}
        self.paths = AppPaths(**paths_dict)

        ext_dict = self._raw_base.get("external_tools", {}) or {}
        self.external_tools = ExternalToolsSettings(**ext_dict)

        subst_dict = self._raw_base.get("substituent", {}) or {}
        self.substituent = SubstituentSettings(**subst_dict)

        # 3. Pipeline configuration (loaded from pipeline.yaml)
        pipeline_cfg_name = paths_dict.get("pipeline_config_file", "pipeline.yaml")
        self.pipeline_config_path = self.configs_dir / pipeline_cfg_name
        self._raw_pipeline = self._load_yaml(self.pipeline_config_path)
        pipe_dict = self._raw_pipeline.get("pipeline", {}) or {}
        self.pipeline = PipelineConfig(**pipe_dict)

        # 4. Backward-compatible settings.base dataclass
        abbr_path = self._resolve_path(self.substituent.abbr_dict_file)
        self.base = LegacyBaseConfig(
            app_name=self.app.name,
            env=self.app.env,
            debug=self.app.debug,
            log_level=self.app.log_level,
            model_config_file=self.paths.model_config_file,
            output_dir=self._resolve_path(self.paths.output_dir),
            log_dir=self._resolve_path(self.paths.log_dir),
            default_device=self.pipeline.device,
            abbr_dict_file=abbr_path,
            use_opsin_web_api=self.substituent.use_opsin_web_api,
            abbr_dict=CSV_ABBREVIATIONS_MAP,
        )

        # 5. Model configuration (loaded from models.yaml)
        model_cfg_name = self.paths.model_config_file
        self.model_config_path = self.configs_dir / model_cfg_name
        self._raw_model_configs: Dict[str, Any] = self._load_yaml(self.model_config_path)

        # 6. LLM configuration (consolidated in models.yaml)
        llm_dict = dict(self._raw_model_configs.get("llm", {}) or self._raw_base.get("llm", {}) or {})
        api_key_env = llm_dict.get("api_key_env", "GEMINI_API_KEY")
        if not llm_dict.get("api_key"):
            llm_dict["api_key"] = os.environ.get(api_key_env, "") or os.environ.get("GEMINI_API_KEY", "")
        self.llm = LLMSettings(**llm_dict)

        # 6. Global logging
        self._setup_logging()

    def _load_yaml(self, path: Path) -> dict:
        if not path.exists():
            return {}
        with open(path, "r", encoding="utf-8") as f:
            raw_text = f.read()
        interpolated = _interpolate_env_vars(raw_text)
        return yaml.safe_load(interpolated) or {}

    def resolve_path(self, raw_path: Path | str) -> Path:
        """Resolve path against repo root if relative."""
        if raw_path is None or str(raw_path).strip() == "":
            return Path("")
        p = Path(raw_path)
        return p if p.is_absolute() else (self.base_dir / p).resolve()

    _resolve_path = resolve_path

    def _setup_logging(self):
        numeric_level = getattr(logging, self.app.log_level.upper(), logging.INFO)
        logging.basicConfig(
            level=numeric_level,
            format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            handlers=[logging.StreamHandler()],
            force=False,
        )

    def get_model_config(self, model_key: str) -> ModelConfig:
        """Fetch and return an immutable ModelConfig instance."""
        resolved_key = self._ALIASES.get(model_key, model_key)
        config_dict = copy.deepcopy(
            self._raw_model_configs.get(resolved_key) or self._raw_model_configs.get(model_key)
        )
        if not config_dict:
            raise KeyError(f"Model config for '{model_key}' not found in {self.model_config_path.name}")

        if "device" not in config_dict or not config_dict["device"]:
            config_dict["device"] = self.base.default_device

        if "use_fp16" not in config_dict:
            config_dict["use_fp16"] = getattr(self.pipeline, "use_fp16", False)

        if "model_path" in config_dict:
            raw_path = config_dict["model_path"]
            if raw_path is None:
                config_dict["model_path"] = None
            elif isinstance(raw_path, str) and raw_path.strip() == "":
                config_dict["model_path"] = ""
            else:
                model_path_obj = Path(raw_path)
                if not model_path_obj.is_absolute():
                    absolute_path = self.base_dir / model_path_obj
                    config_dict["model_path"] = str(absolute_path.resolve())

        return ModelConfig(**config_dict)

    def reload(self):
        """Reload configuration from disk."""
        self.__init__(self.configs_dir)
