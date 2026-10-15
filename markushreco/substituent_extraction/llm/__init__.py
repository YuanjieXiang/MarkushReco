# -*- coding: utf-8 -*-
"""LLM fallback package for chemical substituent extraction."""

from markushreco.substituent_extraction.llm.base import BaseLLMClient, LLMError
from markushreco.substituent_extraction.llm.factory import create_llm_client
from markushreco.substituent_extraction.llm.gemini_client import GeminiClient
from markushreco.substituent_extraction.llm.openai_client import OpenAIClient
from markushreco.substituent_extraction.llm.ocr_parser import OcrLLMParser

__all__ = [
    "BaseLLMClient",
    "LLMError",
    "create_llm_client",
    "GeminiClient",
    "OpenAIClient",
    "OcrLLMParser",
]
