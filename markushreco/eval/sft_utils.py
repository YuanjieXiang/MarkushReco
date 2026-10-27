# -*- coding: utf-8 -*-
"""Evaluation and training SFT dataset field extraction utility module."""

from __future__ import annotations

from typing import Any


def chat_message_content(row: dict[str, Any], role: str) -> str:
    """Return the first non-empty chat message content for ``role``."""
    messages = row.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict) or message.get("role") != role:
                continue
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def sft_user_prompt(row: dict[str, Any]) -> str:
    """Return the SFT user prompt text without image placeholders."""
    user = chat_message_content(row, "user")
    if not user:
        return ""
    return user.replace("<image>\n", "").replace("<image>", "").strip()


def sft_assistant_target(row: dict[str, Any]) -> str:
    """Return the SFT assistant target, if present."""
    return chat_message_content(row, "assistant")


def sft_image_path(row: dict[str, Any]) -> str:
    """Return the first image path from an SFT ``images`` list."""
    images = row.get("images")
    if isinstance(images, list) and images:
        value = images[0]
        if isinstance(value, dict):
            value = value.get("path")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""
