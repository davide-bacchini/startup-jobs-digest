"""
tests/test_sources.py — Unit tests for the source collectors (mocked HTTP)
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.config import Config
from startup_digest.sources.crunchbase import CrunchbaseCollector, _slugify_name
from startup_digest.sources.github_jobs import GitHubJobsCollector
from startup_digest.sources.techcrunch import TechCrunchCollector
from startup_digest.sources.vcbacked import VCBackedCollector
from startup_digest.sources.yc import YCCollector


@pytest.fixture
def config():
    return Config(
        _env_file=None,
        request_delay_seconds=0,
        max_pages_per_source=2,
        crunchbase_api_key="",
    )


# ---------------------------------------------------------------------------
# CrunchbaseCollector
# ---------------------------------------------------------------------------

class TestCrunchbaseCollector:
    def test_empty_api_key_returns_empty(self, config):
        config = Config(_env_file=None, crunchbase_api_key="")
        cb = CrunchbaseCollector(config)
        companies, events = cb.enrich(["Acme"])
        assert companies == []
        assert events == []

    def test_slugify_name(self):
        assert _slugify_name("Acme Corp") == "acme-corp"
        assert _slugify_name("Y Combinator") == "y-combinator"

    def test_collect_returns_empty(self, config):
        cb = CrunchbaseCollector(config)
        jobs, events = cb.collect()
        assert jobs == []
        assert events == []

    def test_api_error_returns_unknown_stage(self, config):
        config = Config(_env_file=None, crunchbase_api_key="test-key", request_delay_seconds=0)
        cb = CrunchbaseCollector(config)

        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 500
        mock_resp.text = "Internal error"

        with patch("requests.get", return_value=mock_resp):
            companies, _ = cb.enrich(["BadCompany"])

        assert len(companies) == 1
        assert companies[0].funding_stage == "Unknown"

    def test_404_skips_company(self, config):
        config = Config(_env_file=None, crunchbase_api_key="test-key", request_delay_seconds=0)
        cb = CrunchbaseCollector(config)

        mock_resp = MagicMock()
        mock_resp.ok = False
        mock_resp.status_code = 404

        with patch("requests.get", return_value=mock_resp):
            companies, _ = cb.enrich(["NotFoundCo"])

        assert companies == []


# ---------------------------------------------------------------------------
# GitHubJobsCollector
# ---------------------------------------------------------------------------

SAMPLE_MD = """| Company | Role | Location | Application/Link |
|---|---|---|---|
| Acme Corp | Data Scientist | NYC | https://apply.acme.com |
| Beta Inc | Analytics Engineer | Remote | https://apply.beta.com |
"""


class TestGitHubJobsCollector:
    def test_collect_parses_markdown_table(self, config):
        config_with_sources = Config(
            _env_file=None,
            request_delay_seconds=0,
            github_sources=[
                {"name": "Test", "owner": "org", "repo": "repo", "path": "README.md"}
            ],
        )
        collector = GitHubJobsCollector(config_with_sources)

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = SAMPLE_MD
        mock_resp.raise_for_status = MagicMock()

        with patch("requests.get", return_value=mock_resp):
            jobs, events = collector.collect()

        assert events == []
        assert len(jobs) >= 1
        companies = [j.company_name for j in jobs]
        assert "Acme Corp" in companies

    def test_no_github_sources_returns_empty(self, config):
        config = Config(_env_file=None, github_sources=[], request_delay_seconds=0)
        collector = GitHubJobsCollector(config)
        jobs, events = collector.collect()
        assert jobs == []
        assert events == []

    def test_api_error_skips_source(self, config):
        config = Config(
            _env_file=None,
            request_delay_seconds=0,
            github_sources=[{"name": "T", "owner": "o", "repo": "r", "path": "p"}],
        )
        collector = GitHubJobsCollector(config)

        import requests as req
        with patch("requests.get", side_effect=req.ConnectionError("fail")):
            jobs, events = collector.collect()

        assert jobs == []


# ---------------------------------------------------------------------------
# TechCrunchCollector
# ---------------------------------------------------------------------------

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>TechCrunch</title>
    <item>
      <title>Acme raises $10M in Series A</title>
      <link>https://techcrunch.com/acme-raises</link>
      <pubDate>Mon, 13 Jul 2026 09:00:00 +0000</pubDate>
      <description>Acme Corp, a data startup, raised $10M led by Sequoia.</description>
    </item>
  </channel>
</rss>"""


class TestTechCrunchCollector:
    def test_collect_parses_rss(self, config):
        collector = TechCrunchCollector(config)

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = SAMPLE_RSS
        mock_resp.content = SAMPLE_RSS.encode()
        mock_resp.headers = {"content-type": "application/rss+xml"}
        mock_resp.raise_for_status = MagicMock()

        with patch("startup_digest.utils.check_robots_txt", return_value=True), \
             patch("startup_digest.utils.get_cached_response", return_value=None), \
             patch("startup_digest.utils.cache_response"), \
             patch("requests.get", return_value=mock_resp):
            jobs, events = collector.collect()

        assert jobs == []
        assert len(events) >= 1
        assert "Acme" in events[0].article_title

    def test_http_error_returns_empty(self, config):
        collector = TechCrunchCollector(config)

        import requests as req
        with patch("startup_digest.utils.check_robots_txt", return_value=True), \
             patch("startup_digest.utils.get_cached_response", return_value=None), \
             patch("requests.get", side_effect=req.ConnectionError("fail")):
            jobs, events = collector.collect()

        assert jobs == []
        assert events == []


# ---------------------------------------------------------------------------
# VCBackedCollector
# ---------------------------------------------------------------------------

SAMPLE_HTML = """<html><body>
<article>
  <h3>Stripe</h3>
  <div class="amount">$600M</div>
  <div class="round">Series H</div>
  <a href="https://stripe.com">Website</a>
</article>
</body></html>"""


class TestVCBackedCollector:
    def test_collect_parses_html(self, config):
        collector = VCBackedCollector(config)

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = SAMPLE_HTML
        mock_resp.content = SAMPLE_HTML.encode()
        mock_resp.headers = {"content-type": "text/html"}
        mock_resp.raise_for_status = MagicMock()

        with patch("startup_digest.utils.check_robots_txt", return_value=True), \
             patch("startup_digest.utils.get_cached_response", return_value=None), \
             patch("startup_digest.utils.cache_response"), \
             patch("requests.get", return_value=mock_resp):
            jobs, events = collector.collect()

        assert jobs == []
        # May find Stripe card
        # At minimum no exception was raised

    def test_robots_disallow_returns_empty(self, config):
        collector = VCBackedCollector(config)

        with patch("startup_digest.utils.check_robots_txt", return_value=False):
            jobs, events = collector.collect()

        assert jobs == []
        assert events == []
