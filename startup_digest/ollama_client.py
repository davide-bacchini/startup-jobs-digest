"""
ollama_client.py — HTTP client for the local Ollama inference server.

Provides two public functions:
  chat(prompt, system, model)      → str
  chat_json(prompt, system, model) → dict

Both functions communicate with the local Ollama /api/chat endpoint.
No data is ever sent to external cloud services.
"""

from __future__ import annotations

import json

import requests

from startup_digest.utils import logger


class OllamaError(Exception):
    """Raised when the Ollama API returns an error or an unparseable response."""


# Default values — overridden at call time by the Config values
_DEFAULT_BASE_URL = "http://localhost:11434"
_DEFAULT_MODEL = "qwen3:8b"
_TIMEOUT_SECONDS = 120


def chat(
    prompt: str,
    system: str = "",
    model: str = "",
    base_url: str = "",
) -> str:
    """Send a chat request to Ollama and return the assistant message content.

    Args:
        prompt:   The user message / prompt text.
        system:   Optional system prompt.
        model:    Model name (e.g. ``"qwen3:8b"``).  Defaults to
                  ``_DEFAULT_MODEL`` when empty.
        base_url: Ollama base URL.  Defaults to ``_DEFAULT_BASE_URL`` when empty.

    Returns:
        The assistant's response text as a plain string.

    Raises:
        OllamaError: On HTTP error, non-200 status, or missing response fields.
    """
    url = f"{(base_url or _DEFAULT_BASE_URL).rstrip('/')}/api/chat"
    model = model or _DEFAULT_MODEL

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": False,
    }

    try:
        resp = requests.post(url, json=payload, timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise OllamaError(f"HTTP request to Ollama failed: {exc}") from exc

    if resp.status_code != 200:
        raise OllamaError(
            f"Ollama returned HTTP {resp.status_code}: {resp.text[:300]}"
        )

    try:
        data = resp.json()
        content: str = data["message"]["content"]
    except (KeyError, ValueError) as exc:
        raise OllamaError(f"Unexpected Ollama response structure: {exc}") from exc

    return content


def chat_json(
    prompt: str,
    system: str = "",
    model: str = "",
    base_url: str = "",
) -> dict:
    """Like :func:`chat`, but requests JSON output and parses the response.

    Passes ``format="json"`` to Ollama so the model returns a valid JSON
    object.  Parses the assistant content string as JSON and returns a dict.

    Args:
        prompt:   The user message / prompt text.
        system:   Optional system prompt.
        model:    Model name.
        base_url: Ollama base URL.

    Returns:
        The parsed JSON response as a Python ``dict``.

    Raises:
        OllamaError: If the HTTP request fails, Ollama returns non-200, or
                     the response content cannot be decoded as JSON.
    """
    url = f"{(base_url or _DEFAULT_BASE_URL).rstrip('/')}/api/chat"
    model = model or _DEFAULT_MODEL

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload: dict = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": "json",
    }

    try:
        resp = requests.post(url, json=payload, timeout=_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise OllamaError(f"HTTP request to Ollama failed: {exc}") from exc

    if resp.status_code != 200:
        raise OllamaError(
            f"Ollama returned HTTP {resp.status_code}: {resp.text[:300]}"
        )

    try:
        data = resp.json()
        content: str = data["message"]["content"]
    except (KeyError, ValueError) as exc:
        raise OllamaError(f"Unexpected Ollama response structure: {exc}") from exc

    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise OllamaError(
            f"Ollama response is not valid JSON: {exc}. Raw content: {content[:200]}"
        ) from exc
