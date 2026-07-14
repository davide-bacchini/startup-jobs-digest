"""
tests/test_utils.py — Unit and property-based tests for startup_digest.utils

Property 1: dedupe_key normalization is stable and deterministic
Property 13: Day-level cache prevents re-fetching the same URL within a run
Property 14: robots.txt compliance blocks disallowed URLs
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from startup_digest import utils
from startup_digest.utils import (
    cache_response,
    check_robots_txt,
    compute_dedupe_key,
    get_cached_response,
    normalize,
    parse_markdown_table,
    slugify_date,
)


# ---------------------------------------------------------------------------
# normalize + compute_dedupe_key (Property 1)
# ---------------------------------------------------------------------------

class TestNormalize:
    def test_lowercases(self):
        assert normalize("Hello World") == "hello world"

    def test_strips_punctuation(self):
        assert normalize("Hello, World!") == "hello world"

    def test_collapses_whitespace(self):
        assert normalize("  hello   world  ") == "hello world"

    def test_empty_string(self):
        assert normalize("") == ""

    @given(st.text())
    @settings(max_examples=100)
    def test_idempotent(self, s: str):
        """Property 1a: normalize is idempotent."""
        assert normalize(normalize(s)) == normalize(s)


class TestDedupeKey:
    def test_basic_key(self):
        key = compute_dedupe_key("Acme Corp", "Data Scientist", "San Francisco")
        assert key == "acme corp|data scientist|san francisco"

    def test_pipe_separated(self):
        key = compute_dedupe_key("A", "B", "C")
        parts = key.split("|")
        assert len(parts) == 3

    @given(
        st.text(min_size=0, max_size=50),
        st.text(min_size=0, max_size=50),
        st.text(min_size=0, max_size=50),
    )
    @settings(max_examples=100)
    def test_dedupe_key_composition(self, company: str, role: str, location: str):
        """Property 1b: dedupe_key equals pipe-joined normalized parts."""
        key = compute_dedupe_key(company, role, location)
        expected = normalize(company) + "|" + normalize(role) + "|" + normalize(location)
        assert key == expected


# ---------------------------------------------------------------------------
# Day-level cache (Property 13)
# ---------------------------------------------------------------------------

class TestCache:
    def test_cache_and_retrieve(self, tmp_path, monkeypatch):
        monkeypatch.setattr(utils, "_CACHE_BASE", tmp_path / "cache")
        url = "https://example.com/page"
        content = b"<html>hello</html>"
        cache_response(url, content, "text/html")
        resp = get_cached_response(url)
        assert resp is not None
        assert "hello" in resp.text

    def test_cache_miss_returns_none(self, tmp_path, monkeypatch):
        monkeypatch.setattr(utils, "_CACHE_BASE", tmp_path / "cache")
        resp = get_cached_response("https://not-cached.example.com/")
        assert resp is None

    def test_cache_idempotence(self, tmp_path, monkeypatch):
        """Property 13: second call returns cached content without new fetch."""
        monkeypatch.setattr(utils, "_CACHE_BASE", tmp_path / "cache")
        url = "https://example.com/feed"
        content = b'{"items": []}'
        cache_response(url, content, "application/json")

        fetch_count = 0

        def fake_get(*args, **kwargs):
            nonlocal fetch_count
            fetch_count += 1
            resp = MagicMock()
            resp.text = '{"items": []}'
            resp.content = content
            resp.status_code = 200
            return resp

        with patch("requests.get", side_effect=fake_get):
            r1 = get_cached_response(url)
            r2 = get_cached_response(url)

        assert r1 is not None
        assert r2 is not None
        # requests.get should never have been called — served from cache
        assert fetch_count == 0


# ---------------------------------------------------------------------------
# robots.txt (Property 14)
# ---------------------------------------------------------------------------

class TestRobotsTxt:
    def setup_method(self):
        utils._reset_robots_cache()

    def test_allowed_url_returns_true(self):
        robots_content = b"User-agent: *\nAllow: /\n"
        with patch("urllib.robotparser.RobotFileParser.read") as mock_read:
            mock_read.return_value = None
            with patch("urllib.robotparser.RobotFileParser.can_fetch", return_value=True):
                result = check_robots_txt("https://example.com/page")
        assert result is True

    def test_disallowed_url_returns_false(self):
        utils._reset_robots_cache()
        with patch("urllib.robotparser.RobotFileParser.read") as mock_read:
            mock_read.return_value = None
            with patch("urllib.robotparser.RobotFileParser.can_fetch", return_value=False):
                result = check_robots_txt("https://example.com/private")
        assert result is False

    def test_unreachable_robots_txt_defaults_to_allowed(self):
        utils._reset_robots_cache()
        with patch("urllib.robotparser.RobotFileParser.read", side_effect=Exception("timeout")):
            result = check_robots_txt("https://example.com/any")
        assert result is True


# ---------------------------------------------------------------------------
# parse_markdown_table
# ---------------------------------------------------------------------------

class TestParseMarkdownTable:
    def test_basic_table(self):
        md = "| Company | Role | Location |\n|---|---|---|\n| Acme | Engineer | NYC |\n"
        rows = parse_markdown_table(md)
        assert len(rows) == 1
        assert rows[0]["Company"] == "Acme"
        assert rows[0]["Role"] == "Engineer"

    def test_empty_string_returns_empty(self):
        assert parse_markdown_table("") == []

    def test_no_separator_row(self):
        md = "| A | B |\n| 1 | 2 |\n"
        rows = parse_markdown_table(md)
        assert len(rows) == 1

    def test_multirow_table(self):
        md = "| Name | City |\n|---|---|\n| Alice | NYC |\n| Bob | LA |\n"
        rows = parse_markdown_table(md)
        assert len(rows) == 2
        assert rows[1]["Name"] == "Bob"


# ---------------------------------------------------------------------------
# slugify_date
# ---------------------------------------------------------------------------

class TestSlugifyDate:
    def test_format(self):
        d = date(2025, 7, 13)
        assert slugify_date(d) == "2025-07-13"

    def test_zero_padded(self):
        d = date(2025, 1, 5)
        assert slugify_date(d) == "2025-01-05"
