# -*- coding: utf-8 -*-
"""LLM client factory — construct an LLM client from models.yaml or config dictionary.

Supports:
  - ``deepseek``: DeepSeek API via OpenAI-compatible endpoint (OpenAIClient)
  - ``openai``  : OpenAI API (OpenAIClient)
  - ``gemini``  : Google Gemini API (GeminiClient)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from markushreco.substituent_extraction.llm.base import BaseLLMClient
from markushreco.substituent_extraction.llm.openai_client import OpenAIClient
from markushreco.substituent_extraction.llm.gemini_client import GeminiClient

log = logging.getLogger(__name__)


def _load_env_file(path: Optional[str | Path] = None) -> None:
    """Load KEY=VALUE lines from project-root .env into os.environ."""
    if path:
        env_path = Path(path)
    else:
        # Search parent directories for .env
        cur = Path(__file__).resolve().parent
        env_path = None
        for p in [cur, cur.parent, cur.parent.parent]:
            candidate = p / ".env"
            if candidate.exists():
                env_path = candidate
                break

    if not env_path or not env_path.exists():
        return

    try:
        content = env_path.read_text(encoding="utf-8")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and not os.environ.get(k):
                os.environ[k] = v
    except Exception as e:
        log.debug("Failed reading .env file %s: %s", env_path, e)


def create_llm_client(config: Optional[Dict[str, Any]] = None) -> Optional[BaseLLMClient]:
    """Construct an LLM client from configuration or settings models.yaml.

    Returns None if configuration is missing or API key is not set.
    """
    _load_env_file()

    cfg = config
    if cfg is None:
        try:
            from markushreco.settings import settings
            cfg = getattr(settings, "_raw_model_configs", {}).get("llm")
        except Exception:
            cfg = None

    if not cfg:
        # Default fallback to DeepSeek if key is present, else Gemini
        if os.environ.get("DEEPSEEK_API_KEY"):
            cfg = {
                "provider": "deepseek",
                "model": "deepseek-chat",
                "api_key_env": "DEEPSEEK_API_KEY",
                "api_base": "https://api.deepseek.com",
            }
        elif os.environ.get("GEMINI_API_KEY"):
            cfg = {
                "provider": "gemini",
                "model": "gemini-3.8-flash",
                "api_key_env": "GEMINI_API_KEY",
            }
        elif os.environ.get("OPENAI_API_KEY"):
            cfg = {
                "provider": "openai",
                "model": "gpt-4o",
                "api_key_env": "OPENAI_API_KEY",
            }
        else:
            log.warning("No LLM configuration or API key detected.")
            return None

    provider = str(cfg.get("provider", "deepseek")).lower()
    api_key_env = cfg.get("api_key_env", f"{provider.upper()}_API_KEY")
    api_key = cfg.get("api_key") or os.environ.get(api_key_env, "")

    if not api_key:
        log.warning("Env var %s not set for provider %s. LLM client cannot call API.", api_key_env, provider)

    extra = cfg.get("extra_params") or {}

    if provider == "gemini":
        model = cfg.get("model", "gemini-3.8-flash")
        return GeminiClient(
            model=model,
            api_key=api_key,
            api_key_env=api_key_env,
            **extra,
        )

    if provider == "deepseek":
        model = cfg.get("model", "deepseek-chat")
        # Ensure deepseek-v4-flash or non-existent model name is translated to deepseek-chat
        if "v4" in model or "flash" in model:
            model = "deepseek-chat"
        api_base = cfg.get("api_base") or "https://api.deepseek.com"
        return OpenAIClient(
            model=model,
            api_key=api_key,
            api_key_env=api_key_env,
            api_base=api_base,
            **extra,
        )

    # General OpenAI compatible provider
    model = cfg.get("model", "gpt-4o")
    api_base = cfg.get("api_base") or None
    return OpenAIClient(
        model=model,
        api_key=api_key,
        api_key_env=api_key_env,
        api_base=api_base,
        **extra,
    )
