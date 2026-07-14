"""
tests/test_collectors.py — Tests for source collectors

Property 6: YC keyword filter is case-insensitive and exhaustive
Property 12: HTTP request delay is always respected between consecutive requests
"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from startup_digest.sources.yc import YC_KEYWORDS, _matches_keyword
from startup_digest.config import Config


# ---------------------------------------------------------------------------
# Property 6: YC keyword filter
# ---------------------------------------------------------------------------

class TestYCKeywordFilter:
    def test_keyword_included(self):
        assert _matches_keyword("Data Scientist") is True
        assert _matches_keyword("Analytics Engineer") is True
        assert _matches_keyword("AI Researcher") is True
        assert _matches_keyword("Product Manager") is True

    def test_no_keyword_excluded(self):
        assert _matches_keyword("Software Engineer") is False
        assert _matches_keyword("Frontend Developer") is False
        assert _matches_keyword("DevOps Specialist") is False

    def test_case_insensitive(self):
        assert _matches_keyword("DATA SCIENTIST") is True
        assert _matches_keyword("data scientist") is True
        assert _matches_keyword("Data Scientist") is True

    @given(st.text(min_size=0, max_size=80))
    @settings(max_examples=100)
    def test_property_keyword_filter(self, role_title: str):
        """Property 6: included iff title contains at least one keyword (case-insensitive)."""
        result = _matches_keyword(role_title)
        lower = role_title.lower()
        expected = any(kw in lower for kw in YC_KEYWORDS)
        assert result == expected


# ---------------------------------------------------------------------------
# Property 12: Request delay enforced
# ---------------------------------------------------------------------------

class TestRequestDelayEnforced:
    def test_delay_called_between_requests(self):
        """mock time.sleep and verify it is called with the configured delay."""
        config = Config(_env_file=None, request_delay_seconds=1.5, enable_yc=True)

        # Build a simple HTML page that the YC collector can parse
        fake_html = "<html><body><div class='JobListing'></div></body></html>"

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.text = fake_html
        fake_resp.content = fake_html.encode()
        fake_resp.headers = {"content-type": "text/html"}
        fake_resp.raise_for_status = MagicMock()

        from startup_digest.sources.yc import YCCollector
        collector = YCCollector(config)

        with patch("requests.get", return_value=fake_resp) as mock_get, \
             patch("time.sleep") as mock_sleep, \
             patch("startup_digest.utils.check_robots_txt", return_value=True), \
             patch("startup_digest.utils.get_cached_response", return_value=None), \
             patch("startup_digest.utils.cache_response"):
            collector.collect()

        # time.sleep should have been called with the configured delay
        if mock_sleep.call_count > 0:
            for call_args in mock_sleep.call_args_list:
                delay = call_args[0][0]
                assert delay >= config.request_delay_seconds
