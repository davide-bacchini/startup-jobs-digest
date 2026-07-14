"""
tests/test_db.py — Unit tests for startup_digest.db

Uses in-memory SQLite for all tests.
"""

from __future__ import annotations

from datetime import date

import pytest

from startup_digest import db
from startup_digest.models import Company, DigestRun, FundingEvent, JobPosting


@pytest.fixture
def conn():
    """Provide a fresh in-memory SQLite connection for each test."""
    c = db.init_db(":memory:")
    yield c
    c.close()


# ---------------------------------------------------------------------------
# init_db
# ---------------------------------------------------------------------------

class TestInitDb:
    def test_creates_all_four_tables(self, conn):
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {row["name"] for row in cur.fetchall()}
        assert {"job_postings", "companies", "funding_events", "digest_runs"}.issubset(tables)

    def test_creates_indexes(self, conn):
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' ORDER BY name"
        )
        indexes = {row["name"] for row in cur.fetchall()}
        assert "idx_job_dedupe_key" in indexes
        assert "idx_company_name" in indexes


# ---------------------------------------------------------------------------
# upsert_job
# ---------------------------------------------------------------------------

def _make_job(**kwargs) -> JobPosting:
    defaults = dict(
        company_name="Acme",
        role_title="Data Scientist",
        source="YC",
        dedupe_key="acme|data scientist|sf",
        first_seen_date=date(2025, 1, 1),
        last_seen_date=date(2025, 1, 1),
    )
    defaults.update(kwargs)
    return JobPosting(**defaults)


class TestUpsertJob:
    def test_insert_returns_is_new_true(self, conn):
        job = _make_job()
        row_id, is_new = db.upsert_job(conn, job)
        assert is_new is True
        assert row_id > 0

    def test_duplicate_dedupe_key_returns_is_new_false(self, conn):
        job = _make_job()
        db.upsert_job(conn, job)
        _, is_new = db.upsert_job(conn, job)
        assert is_new is False

    def test_first_seen_date_preserved_on_duplicate(self, conn):
        job = _make_job(first_seen_date=date(2024, 6, 1))
        db.upsert_job(conn, job)
        # Insert again with different first_seen
        job2 = _make_job(first_seen_date=date(2025, 12, 31))
        db.upsert_job(conn, job2)
        # Read back
        rows = db.get_recent_jobs(conn)
        assert len(rows) == 1
        assert rows[0].first_seen_date == date(2024, 6, 1)

    def test_is_new_set_to_false_after_duplicate(self, conn):
        job = _make_job()
        db.upsert_job(conn, job)
        db.upsert_job(conn, job)
        rows = db.get_recent_jobs(conn)
        assert rows[0].is_new is False


# ---------------------------------------------------------------------------
# upsert_company
# ---------------------------------------------------------------------------

class TestUpsertCompany:
    def test_insert_company(self, conn):
        c = Company(name="Stripe", funding_stage="Series B")
        row_id = db.upsert_company(conn, c)
        assert row_id > 0

    def test_update_company_on_conflict(self, conn):
        c = Company(name="Stripe", funding_stage="Series B")
        db.upsert_company(conn, c)
        c2 = Company(name="Stripe", funding_stage="Series C", website="https://stripe.com")
        db.upsert_company(conn, c2)
        names = db.get_all_company_names(conn)
        assert names.count("Stripe") == 1


# ---------------------------------------------------------------------------
# insert_funding_event
# ---------------------------------------------------------------------------

class TestInsertFundingEvent:
    def test_inserts_event(self, conn):
        ev = FundingEvent(
            source="TechCrunch",
            article_title="Acme raises $10M",
            funding_amount="$10M",
        )
        row_id = db.insert_funding_event(conn, ev)
        assert row_id > 0

    def test_recent_funding_events_returned(self, conn):
        ev = FundingEvent(source="TechCrunch", article_title="Test")
        db.insert_funding_event(conn, ev)
        events = db.get_recent_funding_events(conn, days=7)
        assert len(events) >= 1


# ---------------------------------------------------------------------------
# record_digest_run
# ---------------------------------------------------------------------------

class TestRecordDigestRun:
    def test_inserts_run(self, conn):
        run = DigestRun(run_date=date.today(), new_jobs_count=5, total_jobs_found=20)
        row_id = db.record_digest_run(conn, run)
        assert row_id > 0


# ---------------------------------------------------------------------------
# read helpers
# ---------------------------------------------------------------------------

class TestReadHelpers:
    def test_get_existing_dedupe_keys(self, conn):
        job = _make_job(dedupe_key="x|y|z")
        db.upsert_job(conn, job)
        keys = db.get_existing_dedupe_keys(conn)
        assert "x|y|z" in keys

    def test_get_existing_urls(self, conn):
        job = _make_job(apply_url="https://apply.example.com", source_url="https://src.example.com")
        db.upsert_job(conn, job)
        urls = db.get_existing_urls(conn)
        assert "https://apply.example.com" in urls
        assert "https://src.example.com" in urls

    def test_get_recent_jobs_ordering(self, conn):
        old = _make_job(dedupe_key="a|b|c", first_seen_date=date(2024, 1, 1), is_new=False)
        new = _make_job(dedupe_key="d|e|f", first_seen_date=date(2025, 1, 1), is_new=True)
        db.upsert_job(conn, old)
        db.upsert_job(conn, new)
        jobs = db.get_recent_jobs(conn)
        assert jobs[0].is_new is True  # new first

    def test_get_all_company_names(self, conn):
        db.upsert_company(conn, Company(name="Alpha"))
        db.upsert_company(conn, Company(name="Beta"))
        names = db.get_all_company_names(conn)
        assert "Alpha" in names
        assert "Beta" in names
