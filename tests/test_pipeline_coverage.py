"""
tests/test_pipeline_coverage.py — Additional coverage for pipeline.py
targeting the enrich, send (non-dry-run), error paths, and _build_collectors.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from startup_digest import db
from startup_digest.config import Config
from startup_digest.models import Company, FundingEvent, JobPosting
from startup_digest.pipeline import ALL_PHASES, _build_collectors, run_pipeline
from startup_digest.sources.base import BaseCollector


@pytest.fixture
def conn():
    c = db.init_db(":memory:")
    yield c
    c.close()


def _setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "output").mkdir()
    (tmp_path / "templates").mkdir()
    import shutil
    src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
    if src.exists():
        shutil.copy(src, tmp_path / "templates" / "digest.html.j2")


# ---------------------------------------------------------------------------
# _build_collectors
# ---------------------------------------------------------------------------

class TestBuildCollectors:
    def test_all_disabled_returns_empty(self):
        config = Config(
            _env_file=None,
            enable_yc=False, enable_techcrunch=False,
            enable_github=False, enable_vcbacked=False,
        )
        collectors = _build_collectors(config)
        assert collectors == []

    def test_yc_enabled_returns_yc(self):
        config = Config(
            _env_file=None,
            enable_yc=True, enable_techcrunch=False,
            enable_github=False, enable_vcbacked=False,
        )
        collectors = _build_collectors(config)
        names = [c.source_name for c in collectors]
        assert "YC" in names

    def test_all_enabled_returns_four_collectors(self):
        config = Config(
            _env_file=None,
            enable_yc=True, enable_techcrunch=True,
            enable_github=True, enable_vcbacked=True,
        )
        collectors = _build_collectors(config)
        assert len(collectors) == 4


# ---------------------------------------------------------------------------
# Pipeline enrich phase with API key
# ---------------------------------------------------------------------------

class TestEnrichWithApiKey:
    def test_enrich_calls_crunchbase(self, tmp_path, monkeypatch, conn):
        _setup(tmp_path, monkeypatch)

        config = Config(
            _env_file=None,
            dry_run=True,
            enable_crunchbase=True,
            crunchbase_api_key="test-key",
            enable_yc=False, enable_techcrunch=False,
            enable_github=False, enable_vcbacked=False,
        )

        # Pre-populate a job so enrich has company names to work with
        job = JobPosting(
            company_name="Acme",
            role_title="Data Scientist",
            source="YC",
            dedupe_key="acme|data scientist|",
            first_seen_date=date.today(),
            last_seen_date=date.today(),
        )
        db.upsert_job(conn, job)

        mock_company = Company(name="Acme", funding_stage="Series A")
        mock_event = FundingEvent(source="Crunchbase", article_title="Acme funds")

        with patch("startup_digest.pipeline._build_collectors", return_value=[]), \
             patch("startup_digest.sources.crunchbase.CrunchbaseCollector.enrich",
                   return_value=([mock_company], [mock_event])):
            run = run_pipeline(config, conn, phases={"collect", "enrich", "render"})

        assert run is not None


# ---------------------------------------------------------------------------
# Pipeline send phase (non-dry-run)
# ---------------------------------------------------------------------------

class TestPipelineSendNonDryRun:
    def test_send_succeeds(self, tmp_path, monkeypatch, conn):
        _setup(tmp_path, monkeypatch)

        config = Config(
            _env_file=None,
            dry_run=False,
            email_to="to@example.com",
            email_mode="smtp",
            enable_yc=False, enable_techcrunch=False,
            enable_crunchbase=False, enable_github=False, enable_vcbacked=False,
        )

        today = date.today().isoformat()
        (tmp_path / "output" / f"digest_{today}.html").write_text(
            "<html><body>Test</body></html>"
        )

        mock_emailer = MagicMock()
        with patch("startup_digest.emailer.SMTPEmailer") as mock_class:
            mock_class.return_value = mock_emailer
            run = run_pipeline(config, conn, phases={"send"})

        mock_emailer.send.assert_called_once()
        assert run.email_sent is True

    def test_send_email_delivery_error_recorded(self, tmp_path, monkeypatch, conn):
        _setup(tmp_path, monkeypatch)

        config = Config(
            _env_file=None,
            dry_run=False,
            email_to="to@example.com",
            enable_yc=False, enable_techcrunch=False,
            enable_crunchbase=False, enable_github=False, enable_vcbacked=False,
        )

        today = date.today().isoformat()
        (tmp_path / "output" / f"digest_{today}.html").write_text("<html>Test</html>")

        from startup_digest.emailer import EmailDeliveryError
        mock_emailer = MagicMock()
        mock_emailer.send.side_effect = EmailDeliveryError("SMTP down")

        with patch("startup_digest.emailer.SMTPEmailer") as mock_class:
            mock_class.return_value = mock_emailer
            run = run_pipeline(config, conn, phases={"send"})

        errors = json.loads(run.error_log)
        assert any("SMTP down" in e for e in errors)


# ---------------------------------------------------------------------------
# Pipeline with funding events (collect phase)
# ---------------------------------------------------------------------------

class TestPipelineFundingEvents:
    def test_funding_events_stored(self, tmp_path, monkeypatch, conn):
        _setup(tmp_path, monkeypatch)

        config = Config(
            _env_file=None,
            dry_run=True,
            enable_yc=False, enable_techcrunch=False,
            enable_crunchbase=False, enable_github=False, enable_vcbacked=False,
        )

        event = FundingEvent(
            source="TechCrunch",
            article_title="Acme raises $5M",
            funding_amount="$5M",
        )

        class FundingCollector(BaseCollector):
            source_name = "TechCrunch"
            def collect(self):
                return [], [event]

        with patch("startup_digest.pipeline._build_collectors", return_value=[FundingCollector()]):
            run = run_pipeline(config, conn, phases={"collect"})

        events = db.get_recent_funding_events(conn, days=7)
        assert len(events) >= 1


# ---------------------------------------------------------------------------
# Crunchbase enrich error path
# ---------------------------------------------------------------------------

class TestCrunchbaseEnrichError:
    def test_enrich_exception_recorded(self, tmp_path, monkeypatch, conn):
        _setup(tmp_path, monkeypatch)

        config = Config(
            _env_file=None,
            dry_run=True,
            enable_crunchbase=True,
            crunchbase_api_key="test-key",
            enable_yc=False, enable_techcrunch=False,
            enable_github=False, enable_vcbacked=False,
        )

        job = JobPosting(
            company_name="Acme", role_title="Engineer", source="YC",
            dedupe_key="acme|engineer|", first_seen_date=date.today(), last_seen_date=date.today(),
        )
        db.upsert_job(conn, job)

        with patch("startup_digest.pipeline._build_collectors", return_value=[]), \
             patch("startup_digest.sources.crunchbase.CrunchbaseCollector.enrich",
                   side_effect=Exception("API down")):
            run = run_pipeline(config, conn, phases={"collect", "enrich", "render"})

        errors = json.loads(run.error_log)
        assert any("API down" in e for e in errors)
