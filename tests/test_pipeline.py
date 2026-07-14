"""
tests/test_pipeline.py — Tests for pipeline resilience

Property 11: Pipeline always produces a digest and continues after any collector failure
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from startup_digest import db
from startup_digest.config import Config
from startup_digest.models import JobPosting, FundingEvent
from startup_digest.pipeline import run_pipeline, ALL_PHASES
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
def config(tmp_path):
    return Config(
        _env_file=None,
        dry_run=True,
        enable_yc=False,
        enable_techcrunch=False,
        enable_crunchbase=False,
        enable_github=False,
        enable_vcbacked=False,
    )


# ---------------------------------------------------------------------------
# Property 11: Pipeline resilience
# ---------------------------------------------------------------------------

class TestPipelineResilience:
    def test_pipeline_continues_after_collector_failure(self, tmp_path, monkeypatch, conn, config):
        """Pipeline catches collector exceptions and continues."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        (tmp_path / "templates").mkdir()
        # Copy template
        import shutil, os
        template_src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
        if template_src.exists():
            shutil.copy(template_src, tmp_path / "templates" / "digest.html.j2")

        class BrokenCollector(BaseCollector):
            source_name = "Broken"
            def collect(self):
                raise RuntimeError("Simulated failure")

        class GoodCollector(BaseCollector):
            source_name = "Good"
            def collect(self):
                job = JobPosting(
                    company_name="GoodCo",
                    role_title="Engineer",
                    source="Good",
                )
                return [job], []

        collectors = [BrokenCollector(), GoodCollector()]

        with patch("startup_digest.pipeline._build_collectors", return_value=collectors):
            run = run_pipeline(config, conn, phases={"collect", "render"})

        # No exception propagated
        assert run is not None
        # HTML file was written
        html_files = list((tmp_path / "output").glob("digest_*.html"))
        assert len(html_files) >= 1

    def test_error_recorded_in_digest_runs(self, tmp_path, monkeypatch, conn, config):
        """Errors from failing collectors appear in error_log of DigestRun."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        (tmp_path / "templates").mkdir()
        import shutil
        template_src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
        if template_src.exists():
            shutil.copy(template_src, tmp_path / "templates" / "digest.html.j2")

        class AlwaysFails(BaseCollector):
            source_name = "AlwaysFails"
            def collect(self):
                raise ValueError("Test error message")

        with patch("startup_digest.pipeline._build_collectors", return_value=[AlwaysFails()]):
            run = run_pipeline(config, conn, phases={"collect", "render"})

        error_log = json.loads(run.error_log)
        assert any("Test error message" in e for e in error_log)

    def test_pipeline_writes_html_even_with_zero_jobs(self, tmp_path, monkeypatch, conn, config):
        """Pipeline always writes HTML even when no jobs are collected."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        (tmp_path / "templates").mkdir()
        import shutil
        template_src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
        if template_src.exists():
            shutil.copy(template_src, tmp_path / "templates" / "digest.html.j2")

        with patch("startup_digest.pipeline._build_collectors", return_value=[]):
            run = run_pipeline(config, conn, phases={"collect", "render"})

        html_files = list((tmp_path / "output").glob("digest_*.html"))
        assert len(html_files) >= 1
        content = html_files[0].read_text()
        assert len(content) > 50  # Not empty


# ---------------------------------------------------------------------------
# Deduplication tests
# ---------------------------------------------------------------------------

class TestDeduplication:
    def test_duplicate_dedupe_key_not_marked_new(self, tmp_path, monkeypatch, conn, config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        (tmp_path / "templates").mkdir()
        import shutil
        template_src = Path(__file__).parent.parent / "templates" / "digest.html.j2"
        if template_src.exists():
            shutil.copy(template_src, tmp_path / "templates" / "digest.html.j2")

        job = JobPosting(
            company_name="Acme",
            role_title="Data Scientist",
            location="NYC",
            source="YC",
        )

        class SingleJobCollector(BaseCollector):
            source_name = "YC"
            def collect(self):
                return [job], []

        # First run — should be new
        with patch("startup_digest.pipeline._build_collectors", return_value=[SingleJobCollector()]):
            run1 = run_pipeline(config, conn, phases={"collect"})
        assert run1.new_jobs_count == 1

        # Second run — same job should be duplicate
        with patch("startup_digest.pipeline._build_collectors", return_value=[SingleJobCollector()]):
            run2 = run_pipeline(config, conn, phases={"collect"})
        assert run2.new_jobs_count == 0
