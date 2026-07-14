"""
db.py — SQLite database access layer for the Daily Startup Jobs Digest.

Uses only the Python stdlib sqlite3 module. All tables are created with
CREATE TABLE IF NOT EXISTS so the module is safe to call on every startup.

Public API
----------
init_db(path)                  → sqlite3.Connection
upsert_job(conn, job)          → (row_id, is_new)
upsert_company(conn, company)  → row_id
insert_funding_event(conn, ev) → row_id
record_digest_run(conn, run)   → row_id
get_existing_dedupe_keys(conn) → set[str]
get_existing_urls(conn)        → set[str]
get_recent_jobs(conn, limit)   → list[JobPosting]
get_recent_funding_events(conn, days) → list[FundingEvent]
get_all_company_names(conn)    → list[str]
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timezone

from startup_digest.models import Company, DigestRun, FundingEvent, JobPosting

# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------

_CREATE_JOB_POSTINGS = """
CREATE TABLE IF NOT EXISTS job_postings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key      TEXT NOT NULL UNIQUE,
    company_name    TEXT NOT NULL,
    role_title      TEXT NOT NULL,
    location        TEXT DEFAULT '',
    remote_policy   TEXT DEFAULT '',
    source          TEXT NOT NULL,
    apply_url       TEXT DEFAULT '',
    source_url      TEXT DEFAULT '',
    job_description TEXT DEFAULT '',
    summary_bullets TEXT DEFAULT '',
    salary          TEXT DEFAULT '',
    equity          TEXT DEFAULT '',
    yc_batch        TEXT DEFAULT '',
    employment_type TEXT DEFAULT '',
    first_seen_date TEXT NOT NULL,
    last_seen_date  TEXT NOT NULL,
    is_new          INTEGER DEFAULT 1
);
"""

_CREATE_COMPANIES = """
CREATE TABLE IF NOT EXISTS companies (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL,
    website             TEXT DEFAULT '',
    headquarters        TEXT DEFAULT '',
    industry            TEXT DEFAULT '',
    funding_stage       TEXT DEFAULT 'Unknown',
    last_funding_date   TEXT DEFAULT '',
    last_funding_amount TEXT DEFAULT '',
    total_funding       TEXT DEFAULT '',
    investors           TEXT DEFAULT '',
    description         TEXT DEFAULT '',
    crunchbase_url      TEXT DEFAULT '',
    yc_batch            TEXT DEFAULT '',
    UNIQUE(name)
);
"""

_CREATE_FUNDING_EVENTS = """
CREATE TABLE IF NOT EXISTS funding_events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id       INTEGER REFERENCES companies(id),
    source           TEXT NOT NULL,
    article_title    TEXT DEFAULT '',
    article_url      TEXT DEFAULT '',
    publication_date TEXT DEFAULT '',
    funding_round    TEXT DEFAULT '',
    funding_amount   TEXT DEFAULT '',
    investors        TEXT DEFAULT '',
    summary          TEXT DEFAULT '',
    created_at       TEXT NOT NULL
);
"""

_CREATE_DIGEST_RUNS = """
CREATE TABLE IF NOT EXISTS digest_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date         TEXT NOT NULL,
    total_jobs_found INTEGER DEFAULT 0,
    new_jobs_count   INTEGER DEFAULT 0,
    sources_used     TEXT DEFAULT '[]',
    email_sent       INTEGER DEFAULT 0,
    html_path        TEXT DEFAULT '',
    error_log        TEXT DEFAULT '[]',
    created_at       TEXT NOT NULL
);
"""

_CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_job_dedupe_key ON job_postings(dedupe_key);",
    "CREATE INDEX IF NOT EXISTS idx_job_apply_url  ON job_postings(apply_url);",
    "CREATE INDEX IF NOT EXISTS idx_job_source_url ON job_postings(source_url);",
    "CREATE INDEX IF NOT EXISTS idx_company_name   ON companies(name);",
]


# ---------------------------------------------------------------------------
# Initialisation
# ---------------------------------------------------------------------------

def init_db(path: str) -> sqlite3.Connection:
    """Create the database file (if needed), create all tables and indexes,
    and return an open :class:`sqlite3.Connection`.

    Args:
        path: File-system path for the SQLite database, or ``":memory:"``.

    Returns:
        An open ``sqlite3.Connection`` with ``row_factory`` set to
        ``sqlite3.Row`` for convenient column-name access.
    """
    if path != ":memory:":
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")

    for ddl in (_CREATE_JOB_POSTINGS, _CREATE_COMPANIES, _CREATE_FUNDING_EVENTS, _CREATE_DIGEST_RUNS):
        conn.execute(ddl)
    for idx in _CREATE_INDEXES:
        conn.execute(idx)

    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------

def upsert_job(conn: sqlite3.Connection, job: JobPosting) -> tuple[int, bool]:
    """Insert a new job posting or update an existing one on ``dedupe_key`` collision.

    On insert: stores all fields; ``is_new = True``.
    On collision: updates ``last_seen_date`` and sets ``is_new = False``.
    ``first_seen_date`` is **never** overwritten.

    Returns:
        ``(row_id, is_new)`` — ``is_new`` is ``True`` only for genuine inserts.
    """
    today = date.today().isoformat()
    first_seen = (job.first_seen_date or date.today()).isoformat()
    last_seen = (job.last_seen_date or date.today()).isoformat()

    # Try insert first
    try:
        cur = conn.execute(
            """
            INSERT INTO job_postings (
                dedupe_key, company_name, role_title, location, remote_policy,
                source, apply_url, source_url, job_description, summary_bullets,
                salary, equity, yc_batch, employment_type,
                first_seen_date, last_seen_date, is_new
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                job.dedupe_key, job.company_name, job.role_title, job.location,
                job.remote_policy, job.source, job.apply_url, job.source_url,
                job.job_description, job.summary_bullets, job.salary, job.equity,
                job.yc_batch, job.employment_type, first_seen, last_seen,
                1 if job.is_new else 0,
            ),
        )
        conn.commit()
        return cur.lastrowid, True
    except sqlite3.IntegrityError:
        # Duplicate dedupe_key — update last_seen_date and mark as not new
        cur = conn.execute(
            """
            UPDATE job_postings
               SET last_seen_date = ?, is_new = 0
             WHERE dedupe_key = ?
            """,
            (today, job.dedupe_key),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM job_postings WHERE dedupe_key = ?", (job.dedupe_key,)
        ).fetchone()
        return row["id"], False


def upsert_company(conn: sqlite3.Connection, company: Company) -> int:
    """Insert or update a company record.  ``name`` is the unique key.

    Returns:
        The ``row_id`` of the inserted / updated row.
    """
    last_funding = company.last_funding_date.isoformat() if company.last_funding_date else ""

    cur = conn.execute(
        """
        INSERT INTO companies (
            name, website, headquarters, industry, funding_stage,
            last_funding_date, last_funding_amount, total_funding,
            investors, description, crunchbase_url, yc_batch
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(name) DO UPDATE SET
            website             = excluded.website,
            headquarters        = excluded.headquarters,
            industry            = excluded.industry,
            funding_stage       = excluded.funding_stage,
            last_funding_date   = excluded.last_funding_date,
            last_funding_amount = excluded.last_funding_amount,
            total_funding       = excluded.total_funding,
            investors           = excluded.investors,
            description         = excluded.description,
            crunchbase_url      = excluded.crunchbase_url,
            yc_batch            = excluded.yc_batch
        """,
        (
            company.name, company.website, company.headquarters, company.industry,
            company.funding_stage, last_funding, company.last_funding_amount,
            company.total_funding, company.investors, company.description,
            company.crunchbase_url, company.yc_batch,
        ),
    )
    conn.commit()
    if cur.lastrowid:
        return cur.lastrowid
    row = conn.execute("SELECT id FROM companies WHERE name = ?", (company.name,)).fetchone()
    return row["id"]


def insert_funding_event(conn: sqlite3.Connection, event: FundingEvent) -> int:
    """Insert a new funding event row.

    Returns:
        The ``row_id`` of the new row.
    """
    pub_date = event.publication_date.isoformat() if event.publication_date else ""
    created_at = datetime.now(timezone.utc).isoformat()

    cur = conn.execute(
        """
        INSERT INTO funding_events (
            company_id, source, article_title, article_url, publication_date,
            funding_round, funding_amount, investors, summary, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            event.company_id, event.source, event.article_title, event.article_url,
            pub_date, event.funding_round, event.funding_amount, event.investors,
            event.summary, created_at,
        ),
    )
    conn.commit()
    return cur.lastrowid


def record_digest_run(conn: sqlite3.Connection, run: DigestRun) -> int:
    """Insert a digest run audit record.

    Returns:
        The ``row_id`` of the new row.
    """
    created_at = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        """
        INSERT INTO digest_runs (
            run_date, total_jobs_found, new_jobs_count, sources_used,
            email_sent, html_path, error_log, created_at
        ) VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            run.run_date.isoformat(), run.total_jobs_found, run.new_jobs_count,
            run.sources_used, 1 if run.email_sent else 0,
            run.html_path, run.error_log, created_at,
        ),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------

def get_existing_dedupe_keys(conn: sqlite3.Connection) -> set[str]:
    """Return the set of all ``dedupe_key`` values in ``job_postings``."""
    rows = conn.execute("SELECT dedupe_key FROM job_postings").fetchall()
    return {row["dedupe_key"] for row in rows}


def get_existing_urls(conn: sqlite3.Connection) -> set[str]:
    """Return the set of all ``apply_url`` and ``source_url`` values."""
    rows = conn.execute("SELECT apply_url, source_url FROM job_postings").fetchall()
    urls: set[str] = set()
    for row in rows:
        if row["apply_url"]:
            urls.add(row["apply_url"])
        if row["source_url"]:
            urls.add(row["source_url"])
    return urls


def get_recent_jobs(conn: sqlite3.Connection, limit: int = 500) -> list[JobPosting]:
    """Return up to *limit* job postings ordered by ``is_new DESC, first_seen_date DESC``."""
    rows = conn.execute(
        """
        SELECT * FROM job_postings
         ORDER BY is_new DESC, first_seen_date DESC
         LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [_row_to_job(row) for row in rows]


def get_recent_funding_events(conn: sqlite3.Connection, days: int = 7) -> list[FundingEvent]:
    """Return funding events created within the last *days* calendar days."""
    cutoff = date.today().isoformat()
    rows = conn.execute(
        """
        SELECT * FROM funding_events
         WHERE date(created_at) >= date(?, ?)
         ORDER BY created_at DESC
        """,
        (cutoff, f"-{days} days"),
    ).fetchall()
    return [_row_to_funding_event(row) for row in rows]


def get_all_company_names(conn: sqlite3.Connection) -> list[str]:
    """Return a list of all company names stored in the ``companies`` table."""
    rows = conn.execute("SELECT name FROM companies").fetchall()
    return [row["name"] for row in rows]


# ---------------------------------------------------------------------------
# Row-to-model converters
# ---------------------------------------------------------------------------

def _row_to_job(row: sqlite3.Row) -> JobPosting:
    return JobPosting(
        dedupe_key=row["dedupe_key"],
        company_name=row["company_name"],
        role_title=row["role_title"],
        location=row["location"] or "",
        remote_policy=row["remote_policy"] or "",
        source=row["source"],
        apply_url=row["apply_url"] or "",
        source_url=row["source_url"] or "",
        job_description=row["job_description"] or "",
        summary_bullets=row["summary_bullets"] or "",
        salary=row["salary"] or "",
        equity=row["equity"] or "",
        yc_batch=row["yc_batch"] or "",
        employment_type=row["employment_type"] or "",
        first_seen_date=date.fromisoformat(row["first_seen_date"]) if row["first_seen_date"] else None,
        last_seen_date=date.fromisoformat(row["last_seen_date"]) if row["last_seen_date"] else None,
        is_new=bool(row["is_new"]),
    )


def _row_to_funding_event(row: sqlite3.Row) -> FundingEvent:
    return FundingEvent(
        company_id=row["company_id"],
        source=row["source"],
        article_title=row["article_title"] or "",
        article_url=row["article_url"] or "",
        publication_date=date.fromisoformat(row["publication_date"]) if row["publication_date"] else None,
        funding_round=row["funding_round"] or "",
        funding_amount=row["funding_amount"] or "",
        investors=row["investors"] or "",
        summary=row["summary"] or "",
    )
