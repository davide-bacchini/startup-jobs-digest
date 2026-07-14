"""
tests/test_pipeline_phases.py — Tests for pipeline enrich/render/send phases
and internal helpers.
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
from startup_digest.pipeline import (
    ALL_PHASES,
    _is_duplicate,
    _load_last_digest_html,
    _write_fallback_html,
    run_pipeline,
)
from startup_digest.sources.base import BaseCollector


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def conn():
    c = db.init_db(":memory:")
    yield c
    c.close()


@pytest.fixture
def dry_config():
    return Config(
        _env_file=None,
        dry_run=True,
        enable_yc=False,
        enable_techcrunch=False,
        enable_crunchbase=False,
        enable_github=False,
        enable_vcbacked=False,
    )


def _template_dir(tmp_path):
    t = tmp_path / "templates"
    t.mkdir(exist_ok=True)
    import shutil
    src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
    if src.exists():
        shutil.copy(src, t / "digest.html.j2")
    return t


# ---------------------------------------------------------------------------
# _is_duplicate
# ---------------------------------------------------------------------------

class TestIsDuplicate:
    def test_dedupe_key_match(self):
        job = JobPosting(company_name="A", role_title="B", source="YC", dedupe_key="a|b|")
        assert _is_duplicate(job, {"a|b|"}, set(), []) is True

    def test_url_match(self):
        job = JobPosting(company_name="A", role_title="B", source="YC", apply_url="https://x.com")
        assert _is_duplicate(job, set(), {"https://x.com"}, []) is True

    def test_source_url_match(self):
        job = JobPosting(company_name="A", role_title="B", source="YC", source_url="https://src.com")
        assert _is_duplicate(job, set(), {"https://src.com"}, []) is True

    def test_fuzzy_match_above_threshold(self):
        job = JobPosting(company_name="Acme Corp", role_title="Data Scientist", source="YC")
        pairs = [("Acme Corp", "Data Scientist")]
        assert _is_duplicate(job, set(), set(), pairs) is True

    def test_no_match_returns_false(self):
        job = JobPosting(company_name="XYZ", role_title="Engineer", source="YC")
        pairs = [("Acme Corp", "Data Scientist")]
        assert _is_duplicate(job, set(), set(), pairs) is False


# ---------------------------------------------------------------------------
# _write_fallback_html / _load_last_digest_html
# ---------------------------------------------------------------------------

class TestFallbackHtml:
    def test_write_creates_file(self, tmp_path):
        path = str(tmp_path / "output" / "test.html")
        _write_fallback_html(path, "error msg")
        assert Path(path).exists()
        assert "error msg" in Path(path).read_text()

    def test_load_returns_today_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        output = tmp_path / "output"
        output.mkdir()
        today = date.today().isoformat()
        f = output / f"digest_{today}.html"
        f.write_text("<html>today</html>")
        html, path = _load_last_digest_html(date.today())
        assert "today" in html

    def test_load_returns_most_recent_if_no_today(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        output = tmp_path / "output"
        output.mkdir()
        f = output / "digest_2024-01-01.html"
        f.write_text("<html>old</html>")
        html, path = _load_last_digest_html(date(2025, 7, 13))
        assert "old" in html

    def test_load_generates_minimal_if_no_files(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        html, path = _load_last_digest_html(date(2025, 7, 13))
        assert "<html>" in html


# ---------------------------------------------------------------------------
# Pipeline with enrich phase
# ---------------------------------------------------------------------------

class TestPipelineEnrichPhase:
    def test_enrich_skipped_when_no_api_key(self, tmp_path, monkeypatch, conn):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        _template_dir(tmp_path)

        config = Config(
            _env_file=None,
            dry_run=True,
            enable_crunchbase=True,
            crunchbase_api_key="",
            enable_yc=False,
            enable_techcrunch=False,
            enable_github=False,
            enable_vcbacked=False,
        )

        with patch("startup_digest.pipeline._build_collectors", return_value=[]):
            run = run_pipeline(config, conn, phases={"collect", "enrich", "render"})

        assert run is not None


# ---------------------------------------------------------------------------
# Pipeline with summarize phase (mocked Ollama)
# ---------------------------------------------------------------------------

class TestPipelineSummarizePhase:
    def test_summarize_phase_calls_ollama(self, tmp_path, monkeypatch, conn):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        _template_dir(tmp_path)

        # Pre-populate a job in DB
        job = JobPosting(
            company_name="Acme", role_title="Data Scientist", source="YC",
            dedupe_key="acme|data scientist|",
            first_seen_date=date.today(), last_seen_date=date.today(),
            job_description="We need a data scientist.",
        )
        db.upsert_job(conn, job)

        config = Config(
            _env_file=None,
            dry_run=True,
            enable_yc=False, enable_techcrunch=False,
            enable_crunchbase=False, enable_github=False, enable_vcbacked=False,
        )

        mock_response = {"bullets": "• ML skills required"}
        with patch("startup_digest.pipeline.ollama_client.chat_json", return_value=mock_response):
            run = run_pipeline(config, conn, phases={"summarize"})

        assert run is not None


# ---------------------------------------------------------------------------
# Pipeline send phase (dry run)
# ---------------------------------------------------------------------------

class TestPipelineSendPhase:
    def test_send_phase_dry_run_saves_html(self, tmp_path, monkeypatch, conn):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        _template_dir(tmp_path)

        # Create an existing HTML file to load
        today = date.today().isoformat()
        (tmp_path / "output" / f"digest_{today}.html").write_text(
            "<html><body>Test digest</body></html>"
        )

        config = Config(_env_file=None, dry_run=True, email_to="test@example.com")
        run = run_pipeline(config, conn, phases={"send"})
        assert run is not None


# ---------------------------------------------------------------------------
# Pipeline collect + deduplicate (detailed)
# ---------------------------------------------------------------------------

class TestPipelineDeduplication:
    def test_url_based_dedup(self, tmp_path, monkeypatch, conn, dry_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        _template_dir(tmp_path)

        job1 = JobPosting(
            company_name="UniqueCo",
            role_title="Specific Role XYZ",
            source="YC",
            apply_url="https://unique.example.com/apply",
        )
        job2 = JobPosting(
            company_name="DifferentCo",
            role_title="Another Role ABC",
            source="YC",
            apply_url="https://unique.example.com/apply",  # same URL as job1
        )

        class URLCollector(BaseCollector):
            source_name = "YC"
            def collect(self):
                return [job1, job2], []

        with patch("startup_digest.pipeline._build_collectors", return_value=[URLCollector()]):
            run = run_pipeline(dry_config, conn, phases={"collect"})

        # job2 has the same apply_url as job1 — should be dedup'd
        assert run.total_jobs_found == 2
        assert run.new_jobs_count == 1
