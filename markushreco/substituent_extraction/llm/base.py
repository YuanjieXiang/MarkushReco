# -*- coding: utf-8 -*-
"""Base class and common exceptions for MarkushReco LLM clients."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Type, TypeVar
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Exception raised when an LLM call or response parsing fails."""
    pass


class BaseLLMClient(ABC):
    """Abstract LLM client.

    Subclasses must implement ``call`` and should support ``generate_structured``
    and ``generate_json`` for typed/dict outputs.
    """

    def __init__(self, model: str = "", **kwargs):
        self.model = model
        self.extra_params = kwargs

    @abstractmethod
    def call(self, prompt: str, images: Optional[List[Any]] = None) -> Dict[str, Any]:
        """Send prompt to LLM and return parsed JSON dict.

        Args:
            prompt: The text prompt.
            images: Optional list of images (paths, PIL images, or bytes).

        Returns:
            Parsed JSON dictionary.

        Raises:
            LLMError: On network, authorization, or unparseable JSON error.
        """
        pass

    def generate_json(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Generate JSON dict from prompt with optional system instruction."""
        full_prompt = prompt
        if system_instruction:
            full_prompt = f"System Instruction:\n{system_instruction}\n\nUser Request:\n{prompt}"
        return self.call(full_prompt, images=images)

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> T:
        """Generate structured output validated by a Pydantic schema."""
        raw_json = self.generate_json(
            prompt=prompt,
            system_instruction=system_instruction,
            images=images,
        )
        try:
            return response_schema.model_validate(raw_json)
        except Exception as e:
            raise LLMError(
                f"Failed to validate response against schema {response_schema.__name__}: {e}"
            ) from e
