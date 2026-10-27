# -*- coding: utf-8 -*-
"""OpenAI and DeepSeek compatible LLM client."""

from __future__ import annotations

import base64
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


class OpenAIClient(BaseLLMClient):
    """OpenAI / DeepSeek / compatible endpoint client."""

    def __init__(
        self,
        model: str = "deepseek-chat",
        api_key_env: str = "DEEPSEEK_API_KEY",
        api_key: Optional[str] = None,
        api_base: Optional[str] = None,
        temperature: float = 0.1,
        max_retries: int = 3,
        timeout: float = 60.0,
        **kwargs,
    ):
        super().__init__(model=model, **kwargs)
        self.api_key = api_key or os.environ.get(api_key_env, "")
        self.api_base = api_base
        self.temperature = temperature
        self.max_retries = max_retries
        self.timeout = timeout
        self._client = None

        if not self.api_key:
            log.warning("No API key resolved for OpenAIClient (env var: %s)", api_key_env)

    def _get_client(self):
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as e:
                raise LLMError("openai package not installed. Run: pip install openai") from e
            client_kwargs = {
                "api_key": self.api_key or "EMPTY",
                "timeout": self.timeout,
            }
            if self.api_base:
                client_kwargs["base_url"] = self.api_base
            self._client = OpenAI(**client_kwargs)
        return self._client

    def call(self, prompt: str, images: Optional[List[Any]] = None) -> Dict[str, Any]:
        """Send prompt to LLM and return parsed JSON dict."""
        return self.generate_json(prompt=prompt, system_instruction=None, images=images)

    def generate_json(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Generate JSON response using chat completions."""
        client = self._get_client()

        messages: List[Dict[str, Any]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})

        user_content: Any
        if images:
            user_content = [{"type": "text", "text": prompt}]
            for img in images:
                encoded = _encode_image(img)
                if encoded:
                    user_content.append({"type": "image_url", "image_url": {"url": encoded}})
        else:
            user_content = prompt

        messages.append({"role": "user", "content": user_content})

        params = dict(self.extra_params)
        rf = params.pop("response_format", None)
        if isinstance(rf, str):
            rf = {"type": rf}
        elif rf is None:
            rf = {"type": "json_object"}

        # Ensure at least one message contains 'json' when response_format is json_object
        if rf and rf.get("type") == "json_object":
            has_json_kw = any(
                "json" in str(m.get("content", "")).lower()
                for m in messages
            )
            if not has_json_kw:
                if messages and messages[0].get("role") == "system":
                    messages[0]["content"] = f"{messages[0]['content']}\nYou MUST output valid JSON."
                else:
                    messages.insert(0, {"role": "system", "content": "You are an AI assistant that responds in valid JSON format."})

        last_error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=self.temperature,
                    response_format=rf,
                    **params,
                )
                raw_text = response.choices[0].message.content or ""
                return _parse_json_response(raw_text)
            except Exception as e:
                last_error = e
                log.warning("OpenAIClient attempt %d/%d failed: %s", attempt, self.max_retries, e)
                if attempt < self.max_retries:
                    time.sleep(1.0 * attempt)

        raise LLMError(f"OpenAIClient call failed after {self.max_retries} attempts: {last_error}") from last_error

    def generate_structured(
        self,
        prompt: str,
        response_schema: Type[T],
        system_instruction: Optional[str] = None,
        images: Optional[List[Any]] = None,
    ) -> T:
        """Generate structured response validated against Pydantic model."""
        schema_json = json.dumps(response_schema.model_json_schema(), indent=2, ensure_ascii=False)
        sys_inst = (
            f"{system_instruction or 'You are an expert chemical structured data extraction AI.'}\n\n"
            f"You MUST format your response as pure JSON conforming to this JSON schema:\n"
            f"{schema_json}\n"
            f"Return ONLY valid JSON. Do not include markdown code fences or conversational text."
        )

        raw_json = self.generate_json(
            prompt=prompt,
            system_instruction=sys_inst,
            images=images,
        )
        try:
            return response_schema.model_validate(raw_json)
        except Exception as e:
            raise LLMError(
                f"Failed to validate response against schema {response_schema.__name__}: {e}\nResponse: {raw_json}"
            ) from e


def _parse_json_response(raw: str) -> Dict[str, Any]:
    """Extract JSON dict from LLM response text, stripping any markdown fences."""
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()

    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return {"items": parsed}
        return parsed
    except json.JSONDecodeError as e:
        # Fallback regex search for JSON object {...}
        import re
        m = re.search(r"(\{.*\})", s, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except (json.JSONDecodeError, ValueError) as json_err:
                log.debug("Candidate JSON block decode failed: %s", json_err)
        raise LLMError(f"Failed to parse LLM response as JSON: {raw[:300]}") from e


def _encode_image(image: Any) -> str:
    """Encode image path, PIL Image, or bytes to data URL."""
    if isinstance(image, str) and os.path.exists(image):
        with open(image, "rb") as f:
            data = base64.b64encode(f.read()).decode("utf-8")
        ext = image.rsplit(".", 1)[-1].lower()
        mime = f"image/{ext}" if ext in ("png", "jpg", "jpeg", "webp") else "image/png"
        return f"data:{mime};base64,{data}"

    if hasattr(image, "save"):
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        data = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{data}"

    if isinstance(image, (bytes, bytearray)):
        data = base64.b64encode(image).decode("utf-8")
        return f"data:image/png;base64,{data}"

    return ""
