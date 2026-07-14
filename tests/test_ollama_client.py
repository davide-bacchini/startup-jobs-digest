"""
tests/test_ollama_client.py — Additional coverage tests for ollama_client
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.ollama_client import OllamaError, chat, chat_json


def _mock_resp(content: str, status: int = 200):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = {"message": {"content": content}}
    resp.text = content
    return resp


class TestChat:
    def test_returns_content_string(self):
        with patch("requests.post", return_value=_mock_resp("hello")):
            result = chat("prompt", base_url="http://localhost:11434")
        assert result == "hello"

    def test_with_system_prompt(self):
        with patch("requests.post", return_value=_mock_resp("response")) as mock_post:
            chat("prompt", system="be concise", base_url="http://localhost:11434")
        payload = mock_post.call_args[1]["json"]
        messages = payload["messages"]
        roles = [m["role"] for m in messages]
        assert "system" in roles

    def test_non_200_raises_ollama_error(self):
        resp = MagicMock()
        resp.status_code = 503
        resp.text = "Service Unavailable"
        with patch("requests.post", return_value=resp):
            with pytest.raises(OllamaError, match="503"):
                chat("prompt", base_url="http://localhost:11434")

    def test_connection_error_raises_ollama_error(self):
        import requests as req
        with patch("requests.post", side_effect=req.ConnectionError("refused")):
            with pytest.raises(OllamaError):
                chat("prompt", base_url="http://localhost:11434")

    def test_missing_message_key_raises_ollama_error(self):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"unexpected": "structure"}
        with patch("requests.post", return_value=resp):
            with pytest.raises(OllamaError):
                chat("prompt", base_url="http://localhost:11434")

    def test_uses_default_model_when_empty(self):
        with patch("requests.post", return_value=_mock_resp("ok")) as mock_post:
            chat("prompt", model="", base_url="http://localhost:11434")
        payload = mock_post.call_args[1]["json"]
        assert payload["model"] == "qwen3:8b"


class TestChatJson:
    def test_returns_parsed_dict(self):
        payload = {"bullets": "• Point 1"}
        with patch("requests.post", return_value=_mock_resp(json.dumps(payload))):
            result = chat_json("prompt", base_url="http://localhost:11434")
        assert result == payload

    def test_invalid_json_raises_ollama_error(self):
        with patch("requests.post", return_value=_mock_resp("not json")):
            with pytest.raises(OllamaError):
                chat_json("prompt", base_url="http://localhost:11434")
