"""
tests/test_ollama_json.py — Property-based tests for startup_digest.ollama_client

Property 7: Ollama JSON client round-trips valid JSON responses
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from startup_digest.ollama_client import OllamaError, chat_json


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_ollama_response(payload: dict) -> MagicMock:
    """Return a mock requests.Response that returns *payload* as JSON content."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "message": {"content": json.dumps(payload)}
    }
    return resp


def _mock_ollama_text_response(text: str) -> MagicMock:
    """Return a mock response with non-JSON content string."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "message": {"content": text}
    }
    return resp


def _mock_error_response(status_code: int) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = "Internal Server Error"
    return resp


# ---------------------------------------------------------------------------
# Property 7: JSON round-trip
# ---------------------------------------------------------------------------

# Strategy: JSON-serializable dicts with string keys and simple values
_json_dict_strategy = st.dictionaries(
    keys=st.text(alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd")), min_size=1, max_size=20),
    values=st.one_of(st.text(max_size=50), st.integers(), st.booleans(), st.none()),
    max_size=10,
)


class TestChatJsonRoundTrip:
    @given(_json_dict_strategy)
    @settings(max_examples=100)
    def test_round_trip_valid_json(self, payload: dict):
        """Property 7: chat_json returns a dict equal to what the API returned."""
        with patch("requests.post", return_value=_mock_ollama_response(payload)):
            result = chat_json("test prompt", base_url="http://localhost:11434")
        assert result == payload

    def test_ollama_error_on_invalid_json(self):
        """Property 7: OllamaError raised for non-JSON response content."""
        with patch("requests.post", return_value=_mock_ollama_text_response("not json at all")):
            with pytest.raises(OllamaError):
                chat_json("test prompt", base_url="http://localhost:11434")

    def test_ollama_error_on_non_200_status(self):
        with patch("requests.post", return_value=_mock_error_response(500)):
            with pytest.raises(OllamaError):
                chat_json("test prompt", base_url="http://localhost:11434")

    def test_ollama_error_on_http_exception(self):
        import requests as req
        with patch("requests.post", side_effect=req.ConnectionError("refused")):
            with pytest.raises(OllamaError):
                chat_json("test prompt", base_url="http://localhost:11434")

    def test_empty_dict_round_trips(self):
        with patch("requests.post", return_value=_mock_ollama_response({})):
            result = chat_json("test", base_url="http://localhost:11434")
        assert result == {}

    def test_nested_dict_round_trips(self):
        payload = {"bullets": "• Point 1\n• Point 2", "count": 2}
        with patch("requests.post", return_value=_mock_ollama_response(payload)):
            result = chat_json("test", base_url="http://localhost:11434")
        assert result["bullets"] == payload["bullets"]
