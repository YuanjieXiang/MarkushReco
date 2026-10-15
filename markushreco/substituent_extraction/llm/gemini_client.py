# -*- coding: utf-8 -*-
"""Modern Google Gemini LLM client using the ``google.genai`` SDK."""

from __future__ import annotations

import io
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel

from markushreco.substituent_extraction.llm.base import BaseLLMClient, LLMError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_PRIMARY_MODEL = "gemini-3.8-flash"
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"


class GeminiClient(BaseLLMClient):
    """Production Gemini client backed by the ``google-genai`` SDK."""

    def __init__(
        self,
        api_key_env: str = "GEMINI_API_KEY",
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        temperature: float = 0.0,
        max_retries: int = 3,
        timeout: float = 30.0,
        **kwargs,
    ):
        super().__init__(model=model or DEFAULT_PRIMARY_MODEL, **kwargs)
        self.api_key = api_key or os.environ.get(api_key_env, "")
        if not self.api_key:
            log.warning("No Gemini API key resolved (env var: %s).", api_key_env)

        self.fallback_model = fallback_model or DEFAULT_FALLBACK_MODEL
        self.temperature = temperature
        self.max_retries = max_retries
        self.timeout = timeout
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as e:
                raise LLMError("google-genai package not installed. Run: pip install google-genai") from e
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def call(self, prompt: str, images: Optional[List[Any]] = None) -> Dict[str, Any]:
        """Send prompt to Gemini and return parsed JSON dict."""
        return self.generate_json(prompt=prompt, system_instruction=None, images=images)

    def generate_json(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Generate JSON dictionary from Gemini."""
        from google.genai import types

        client = self._get_client()
        contents = self._build_contents(prompt, images)
        config = types.GenerateContentConfig(
            temperature=self.temperature,
            response_mime_type="application/json",
            system_instruction=system_instruction,
        )

        try:
            response = client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )
            raw = getattr(response, "text", "") or "{}"
            cleaned = self._strip_markdown_code_fences(raw)
            parsed = json.loads(cleaned)
            if isinstance(parsed, list):
                return {"items": parsed}
            return parsed
        except Exception as e:
            raise LLMError(f"Gemini generate_json failed: {e}") from e

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> T:
        """Generate structured output validated by a Pydantic schema."""
        from google.genai import types

        client = self._get_client()
        schema_json = json.dumps(response_schema.model_json_schema(), indent=2, ensure_ascii=False)
        instruction_with_schema = (
            f"{system_instruction or 'You are an expert chemical data extraction engine.'}\n\n"
            f"You MUST return ONLY valid JSON conforming to the following JSON Schema:\n"
            f"{schema_json}\n"
            f"Do not include any commentary or explanation. Return pure JSON only."
        )

        contents = self._build_contents(prompt, images)
        config = types.GenerateContentConfig(
            temperature=self.temperature,
            response_mime_type="application/json",
            system_instruction=instruction_with_schema,
        )

        models_to_try = [self.model]
        for fb in (self.fallback_model, "gemini-2.5-flash", "gemini-2.0-flash"):
            if fb and fb not in models_to_try:
                models_to_try.append(fb)

        last_error = None
        for cur_model in models_to_try:
            for attempt in range(1, self.max_retries + 1):
                try:
                    response = client.models.generate_content(
                        model=cur_model,
                        contents=contents,
                        config=config,
                    )
                    raw_text = getattr(response, "text", "") or ""
                    cleaned_text = self._strip_markdown_code_fences(raw_text)
                    if not cleaned_text:
                        raise LLMError("Gemini returned empty response text.")
                    return response_schema.model_validate_json(cleaned_text)
                except Exception as e:
                    last_error = e
                    log.warning(
                        "Attempt %d/%d with %s failed: %s", attempt, self.max_retries, cur_model, e
                    )
                    if attempt < self.max_retries:
                        time.sleep(1.0 * attempt)

        raise LLMError(
            f"Failed to generate structured response from Gemini after retries: {last_error}"
        ) from last_error

    @staticmethod
    def _strip_markdown_code_fences(text: str) -> str:
        s = text.strip()
        if s.startswith("```"):
            lines = s.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            return "\n".join(lines).strip()
        return s

    def _build_contents(self, prompt: str, images: Optional[List[Any]]):
        if not images:
            return prompt

        from google.genai import types

        parts: List[Any] = [prompt]
        for img in images:
            data, mime = self._to_image_bytes(img)
            if data:
                parts.append(
                    types.Part(
                        inline_data=types.Blob(data=data, mime_type=mime)
                    )
                )
        return parts

    @staticmethod
    def _to_image_bytes(image: Any) -> tuple[bytes, str]:
        if isinstance(image, (str, bytes)):
            if isinstance(image, str) and os.path.exists(image):
                with open(image, "rb") as f:
                    data = f.read()
                ext = image.rsplit(".", 1)[-1].lower()
                mime = f"image/{ext}" if ext in ("png", "jpg", "jpeg", "webp") else "image/png"
                return data, mime
            if isinstance(image, bytes):
                return image, "image/png"

        if hasattr(image, "save"):
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            return buf.getvalue(), "image/png"

        return b"", "image/png"
