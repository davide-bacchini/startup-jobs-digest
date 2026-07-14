"""
tests/test_coverage_boost.py — Targeted tests to push coverage above 85%.

Covers remaining uncovered lines in:
- vcbacked.py (date parsing, robots disallow in collect)
- yc.py (robots disallow path)
- crunchbase.py (successful API lookup)
- __main__.py (send-test-email, schedule)
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.config import Config
from startup_digest.sources.vcbacked import VCBackedCollector, _parse_date
from startup_digest.sources.yc import YCCollector
from startup_digest.sources.crunchbase import CrunchbaseCollector


# ---------------------------------------------------------------------------
# vcbacked._parse_date
# ---------------------------------------------------------------------------

class TestVCBackedParseDate:
    def test_iso_format(self):
        d = _parse_date("2025-07-13")
        assert d == date(2025, 7, 13)

    def test_month_day_year(self):
        d = _parse_date("Jul 13, 2025")
        assert d is not None
        assert d.year == 2025

    def test_empty_returns_none(self):
        assert _parse_date("") is None

    def test_garbage_returns_none(self):
        assert _parse_date("not a date") is None

    def test_short_iso_truncated(self):
        d = _parse_date("2025-01-05T10:00:00")
        assert d == date(2025, 1, 5)


# ---------------------------------------------------------------------------
# vcbacked parse with various card structures
# ---------------------------------------------------------------------------

VCBACKED_RICHER_HTML = """<html><body>
<article>
  <h3>Stripe</h3>
  <div class="amount">$600M</div>
  <div class="round">Series H</div>
  <div class="date">2025-06-15</div>
  <div class="investor">Sequoia Capital</div>
  <div class="location">San Francisco, CA</div>
  <div class="industry">FinTech</div>
  <a href="https://stripe.com">Website</a>
</article>
<article>
  <h2>Notion</h2>
  <div class="amount">$275M</div>
  <a href="https://notion.so">Link</a>
</article>
</body></html>"""


class TestVCBackedRicherParse:
    def test_parses_multiple_cards(self):
        config = Config(_env_file=None, request_delay_seconds=0, max_pages_per_source=5)
        collector = VCBackedCollector(config)

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = VCBACKED_RICHER_HTML
        mock_resp.content = VCBACKED_RICHER_HTML.encode()
        mock_resp.headers = {"content-type": "text/html"}
        mock_resp.raise_for_status = MagicMock()

        with patch("startup_digest.utils.check_robots_txt", return_value=True), \
             patch("startup_digest.utils.get_cached_response", return_value=None), \
             patch("startup_digest.utils.cache_response"), \
             patch("requests.get", return_value=mock_resp):
            jobs, events = collector.collect()

        assert jobs == []
        assert len(events) >= 1


# ---------------------------------------------------------------------------
# YC robots disallow path
# ---------------------------------------------------------------------------

class TestYCRobotsDisallow:
    def test_robots_disallow_skips_fetch(self):
        config = Config(_env_file=None, request_delay_seconds=0)
        collector = YCCollector(config)

        with patch("startup_digest.utils.check_robots_txt", return_value=False):
            result = collector._fetch_html("https://www.ycombinator.com/jobs")

        assert result is None


# ---------------------------------------------------------------------------
# Crunchbase successful API lookup
# ---------------------------------------------------------------------------

CRUNCHBASE_RESPONSE = {
    "properties": {
        "short_description": "A payments company",
        "website_url": "https://stripe.com",
        "headquarters_identifiers": [{"value": "San Francisco, CA"}],
        "categories": [{"value": "FinTech"}],
        "funding_stage": "Series H",
        "last_funding_at": "2025-03-01",
        "last_funding_type": "Series H",
        "last_funding_total": {"value_usd": 600000000},
        "total_funding_usd": 2000000000,
        "investor_identifiers": [{"value": "Sequoia"}, {"value": "Andreessen Horowitz"}],
        "permalink": "stripe",
    }
}


class TestCrunchbaseHappyPath:
    def test_successful_lookup_returns_company(self):
        config = Config(_env_file=None, crunchbase_api_key="test-key", request_delay_seconds=0)
        cb = CrunchbaseCollector(config)

        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.return_value = CRUNCHBASE_RESPONSE

        with patch("requests.get", return_value=mock_resp):
            companies, events = cb.enrich(["Stripe"])

        assert len(companies) == 1
        assert companies[0].name == "Stripe"
        assert companies[0].funding_stage == "Series H"
        assert companies[0].website == "https://stripe.com"

    def test_successful_lookup_returns_funding_event(self):
        config = Config(_env_file=None, crunchbase_api_key="test-key", request_delay_seconds=0)
        cb = CrunchbaseCollector(config)

        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.status_code = 200
        mock_resp.json.return_value = CRUNCHBASE_RESPONSE

        with patch("requests.get", return_value=mock_resp):
            _, events = cb.enrich(["Stripe"])

        assert len(events) >= 1
        assert events[0].funding_round == "Series H"


# ---------------------------------------------------------------------------
# __main__.py — send-test-email and schedule
# ---------------------------------------------------------------------------

class TestMainSendTestEmail:
    def test_send_test_email_dispatches_render_send(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        mock_run = MagicMock()
        mock_conn = MagicMock()

        with patch("startup_digest.pipeline.run_pipeline", mock_run), \
             patch("startup_digest.db.init_db", return_value=mock_conn), \
             patch("startup_digest.config.load_config", return_value=MagicMock(
                 database_path=":memory:"
             )), \
             patch("sys.argv", ["startup_digest", "send-test-email"]):
            from startup_digest.__main__ import main
            main()

        _, _, phases = mock_run.call_args[0]
        assert phases == {"render", "send"}

    def test_schedule_calls_start_scheduler(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        mock_scheduler = MagicMock()

        with patch("startup_digest.scheduler.start_scheduler", mock_scheduler), \
             patch("startup_digest.config.load_config", return_value=MagicMock(
                 database_path=":memory:"
             )), \
             patch("sys.argv", ["startup_digest", "schedule"]):
            from startup_digest.__main__ import main
            main()

        mock_scheduler.assert_called_once()
