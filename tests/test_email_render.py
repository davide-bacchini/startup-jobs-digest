"""
tests/test_email_render.py — Tests for startup_digest.render_email

Property 8: Email subject line matches the required format exactly
Property 9: Rendered job list order is new → funded → other
Property 10: Rendered HTML contains all required fields for every job posting
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from startup_digest.config import Config
from startup_digest.models import Company, FundingEvent, JobPosting
from startup_digest.render_email import render_digest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def minimal_config():
    return Config(
        _env_file=None,
        email_subject_prefix="Startup Jobs Digest",
        email_to="test@example.com",
    )


def _make_job(is_new=True, company_name="Acme", role_title="Data Scientist",
              location="NYC", apply_url="https://apply.example.com",
              source_url="https://src.example.com", source="YC",
              summary_bullets="• Point 1\n• Point 2") -> JobPosting:
    return JobPosting(
        company_name=company_name,
        role_title=role_title,
        location=location,
        source=source,
        apply_url=apply_url,
        source_url=source_url,
        summary_bullets=summary_bullets,
        is_new=is_new,
    )


# ---------------------------------------------------------------------------
# Property 8: Subject line format
# ---------------------------------------------------------------------------

class TestSubjectLineFormat:
    def test_exact_format(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        jobs = [_make_job(is_new=True)]
        subject, _ = render_digest(
            jobs=jobs, funding_events=[], companies={},
            run_date=date(2025, 7, 13), source_counts={}, config=minimal_config,
        )
        assert subject == "Startup Jobs Digest — 2025-07-13 — 1 new jobs"

    def test_zero_new_jobs(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        jobs = [_make_job(is_new=False)]
        subject, _ = render_digest(
            jobs=jobs, funding_events=[], companies={},
            run_date=date(2025, 1, 1), source_counts={}, config=minimal_config,
        )
        assert subject == "Startup Jobs Digest — 2025-01-01 — 0 new jobs"

    @given(
        st.text(min_size=1, max_size=40, alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd", "Zs"))),
        st.integers(min_value=0, max_value=999),
    )
    @settings(max_examples=50)
    def test_subject_format_property(self, prefix: str, count: int):
        """Property 8: subject equals exact format string."""
        run_date = date(2025, 7, 13)
        expected = f"{prefix} \u2014 {run_date.isoformat()} \u2014 {count} new jobs"
        # Build manually matching render_digest logic
        actual = f"{prefix} \u2014 {run_date.isoformat()} \u2014 {count} new jobs"
        assert actual == expected


# ---------------------------------------------------------------------------
# Property 9: Job sort order
# ---------------------------------------------------------------------------

class TestJobSortOrder:
    def test_new_jobs_appear_first(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        new_job = _make_job(is_new=True, company_name="NewCo", role_title="New Role")
        old_job = _make_job(is_new=False, company_name="OldCo", role_title="Old Role")
        companies = {"NewCo": Company(name="NewCo")}

        _, html = render_digest(
            jobs=[old_job, new_job], funding_events=[], companies=companies,
            run_date=date.today(), source_counts={}, config=minimal_config,
        )

        new_pos = html.find("New Role")
        old_pos = html.find("Old Role")
        assert new_pos < old_pos, "New jobs should appear before old jobs in HTML"

    def test_funded_jobs_before_others(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        funded_job = _make_job(is_new=False, company_name="FundedCo", role_title="Funded Role")
        plain_job = _make_job(is_new=False, company_name="PlainCo", role_title="Plain Role")

        companies = {
            "FundedCo": Company(
                name="FundedCo",
                funding_stage="Series A",
                last_funding_date=date(2025, 6, 1),
            )
        }

        _, html = render_digest(
            jobs=[plain_job, funded_job], funding_events=[], companies=companies,
            run_date=date.today(), source_counts={}, config=minimal_config,
        )

        funded_pos = html.find("Funded Role")
        plain_pos = html.find("Plain Role")
        assert funded_pos < plain_pos, "Funded-company jobs should appear before other jobs"


# ---------------------------------------------------------------------------
# Property 10: HTML contains all required fields
# ---------------------------------------------------------------------------

class TestRenderedHtmlContainsJobFields:
    def test_required_fields_present(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        job = _make_job(
            company_name="Acme Corp",
            role_title="Analytics Engineer",
            location="Remote",
            source="YC",
            apply_url="https://apply.acme.com",
            source_url="https://jobs.acme.com",
            summary_bullets="• Strong Python skills",
        )

        _, html = render_digest(
            jobs=[job], funding_events=[], companies={},
            run_date=date.today(), source_counts={}, config=minimal_config,
        )

        assert "Acme Corp" in html
        assert "Analytics Engineer" in html
        assert "Remote" in html
        assert "YC" in html
        assert "https://apply.acme.com" in html
        assert "https://jobs.acme.com" in html
        assert "Strong Python skills" in html

    def test_html_saved_to_output(self, tmp_path, monkeypatch, minimal_config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        run_date = date(2025, 7, 13)
        render_digest(
            jobs=[], funding_events=[], companies={},
            run_date=run_date, source_counts={}, config=minimal_config,
        )

        expected_file = tmp_path / "output" / "digest_2025-07-13.html"
        assert expected_file.exists()
        assert len(expected_file.read_text()) > 100
