# Design Document — Daily Startup Jobs Digest

## Overview

The Daily Startup Jobs Digest is a self-contained macOS Python application that runs entirely
locally and requires no cloud services beyond the data sources it scrapes. Every morning at 9:00 AM
New York time it executes a linear pipeline:

1. **Collect** — each enabled source scrapes or queries its data endpoint.
2. **Deduplicate** — new postings are separated from already-seen ones via `dedupe_key` + URL + fuzzy matching.
3. **Enrich** — Crunchbase data is merged into matching company records.
4. **Summarize** — a local Ollama model produces bullet-point summaries.
5. **Render** — a Jinja2 template produces an HTML newsletter.
6. **Deliver** — the Emailer sends the newsletter via SMTP or AppleScript Outlook.

The application is a standard Python package (`startup_digest`) invokable both as `python -m startup_digest <command>` and optionally via a macOS launchd plist.

### Key Design Decisions

- **Local-only LLM**: Ollama with `qwen3:8b` is the only model used; no cloud LLM is ever called. This means latency per record is measurable and the process must be robust to Ollama being unavailable.
- **SQLite as the single source of truth**: all state (seen jobs, companies, funding events, run metadata) lives in one portable file. No migrations framework is needed at this scale; tables are created with `CREATE TABLE IF NOT EXISTS` at startup.
- **Fail-open pipeline**: each collector and the summarizer wrap their work in try/except so a single-source failure never blocks digest delivery.
- **Day-level caching of raw HTTP responses**: stored on the filesystem in `data/cache/YYYY-MM-DD/`, keyed by a SHA-256 of the request URL. This keeps repeated local runs cheap without adding a caching library.
- **No fit scoring or ranking**: jobs appear in the digest in a deterministic order (new first, then recently-funded company jobs, then others). No ML scoring is applied.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        startup_digest                           │
│                                                                 │
│  __main__.py  (CLI entry)                                       │
│       │                                                         │
│       ▼                                                         │
│  pipeline.py  (orchestrates all phases)                         │
│       │                                                         │
│  ┌────┴────────────────────────────────────────────────────┐    │
│  │               PHASE 1: COLLECTION                       │    │
│  │  sources/yc.py   sources/techcrunch.py                  │    │
│  │  sources/crunchbase.py  sources/github_jobs.py          │    │
│  │  sources/vcbacked.py                                    │    │
│  └────────────────────┬────────────────────────────────────┘    │
│                       │ raw JobPosting / FundingEvent lists      │
│  ┌────────────────────▼────────────────────────────────────┐    │
│  │               PHASE 2: DEDUPLICATION                    │    │
│  │  deduplicator (inline in pipeline.py, uses db.py)       │    │
│  └────────────────────┬────────────────────────────────────┘    │
│                       │ new / updated records                    │
│  ┌────────────────────▼────────────────────────────────────┐    │
│  │               PHASE 3: ENRICHMENT                       │    │
│  │  sources/crunchbase.py  ──►  db.py (companies table)    │    │
│  └────────────────────┬────────────────────────────────────┘    │
│                       │                                          │
│  ┌────────────────────▼────────────────────────────────────┐    │
│  │               PHASE 4: SUMMARIZATION                    │    │
│  │  summarizer (inline in pipeline.py)                     │    │
│  │  ollama_client.py  ──►  Ollama HTTP :11434              │    │
│  └────────────────────┬────────────────────────────────────┘    │
│                       │                                          │
│  ┌────────────────────▼────────────────────────────────────┐    │
│  │               PHASE 5: RENDERING                        │    │
│  │  render_email.py  +  templates/digest.html.j2           │    │
│  └────────────────────┬────────────────────────────────────┘    │
│                       │                                          │
│  ┌────────────────────▼────────────────────────────────────┐    │
│  │               PHASE 6: DELIVERY                         │    │
│  │  emailer.py  (SMTP or AppleScript)                      │    │
│  └─────────────────────────────────────────────────────────┘    │
│                                                                 │
│  scheduler.py  (APScheduler CronTrigger — wraps pipeline.py)    │
│  config.py     (python-dotenv + config.yaml)                    │
│  db.py         (SQLite via sqlite3 stdlib)                      │
│  models.py     (Pydantic v2 models)                             │
│  utils.py      (normalization, caching, robots.txt, logging)    │
└─────────────────────────────────────────────────────────────────┘
```

### Threading Model

The scheduler runs `pipeline.py:run_pipeline()` in a `BlockingScheduler` main thread. There is no
async I/O; all HTTP calls are synchronous `requests` calls. Because the pipeline is expected to
complete well within the daily window (typically 5–15 minutes), no concurrency is needed.

### Caching Layer

```
data/
  cache/
    2025-07-14/
      <sha256_of_url>.json   ← JSON wrapper: {url, fetched_at, status_code, content}
      <sha256_of_url>.html
```

`utils.py` exposes `get_cached_response(url, max_age_hours=20)` and `cache_response(url, content,
content_type)`. Collectors call this wrapper instead of `requests.get` directly. The cache is
never cleared automatically; old directories can be pruned by the user or a launchd cleanup job.

---

## Components and Interfaces

### `config.py` — Configuration

```python
from pydantic import BaseSettings

class Config(BaseSettings):
    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    # Email
    email_to: str
    email_subject_prefix: str = "Startup Jobs Digest"
    email_mode: str = "smtp"          # "smtp" | "outlook_mac"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # Scheduling
    timezone: str = "America/New_York"
    send_hour: int = 9
    send_minute: int = 0
    # Database
    database_path: str = "data/startup_jobs.db"
    # Crunchbase
    crunchbase_api_key: str = ""
    # Feature flags
    enable_yc: bool = True
    enable_techcrunch: bool = True
    enable_crunchbase: bool = True
    enable_github: bool = True
    enable_vcbacked: bool = True
    # Scraping behaviour
    request_delay_seconds: float = 1.5
    max_pages_per_source: int = 5
    # Misc
    dry_run: bool = False

    class Config:
        env_file = ".env"
```

`config.py` also loads `config.yaml` for `github_sources` using PyYAML and attaches it as a
plain list on the `Config` object after initialisation.

---

### `models.py` — Pydantic Data Models

```python
from pydantic import BaseModel
from datetime import date
from typing import Optional

class JobPosting(BaseModel):
    dedupe_key: str = ""           # computed before DB insert
    company_name: str
    role_title: str
    location: str = ""
    remote_policy: str = ""        # "remote" | "hybrid" | "on-site" | ""
    source: str                    # "YC" | "TechCrunch" | "GitHub" | "VCBacked" | ...
    apply_url: str = ""
    source_url: str = ""
    job_description: str = ""
    summary_bullets: str = ""
    salary: str = ""
    equity: str = ""
    yc_batch: str = ""
    employment_type: str = ""
    first_seen_date: Optional[date] = None
    last_seen_date: Optional[date] = None
    is_new: bool = True

class Company(BaseModel):
    name: str
    website: str = ""
    headquarters: str = ""
    industry: str = ""
    funding_stage: str = "Unknown"
    last_funding_date: Optional[date] = None
    last_funding_amount: str = ""
    total_funding: str = ""
    investors: str = ""
    description: str = ""
    crunchbase_url: str = ""
    yc_batch: str = ""

class FundingEvent(BaseModel):
    company_id: Optional[int] = None
    source: str
    article_title: str = ""
    article_url: str = ""
    publication_date: Optional[date] = None
    funding_round: str = ""
    funding_amount: str = ""
    investors: str = ""
    summary: str = ""

class DigestRun(BaseModel):
    run_date: date
    total_jobs_found: int = 0
    new_jobs_count: int = 0
    sources_used: str = ""         # JSON-serialized list
    email_sent: bool = False
    html_path: str = ""
    error_log: str = ""            # JSON-serialized list of error strings
```

---

### `db.py` — Database Access

`db.py` uses only the Python stdlib `sqlite3` module.

**Public API:**

```python
def init_db(path: str) -> sqlite3.Connection
    """Create tables if they don't exist; return open connection."""

def upsert_job(conn, job: JobPosting) -> tuple[int, bool]
    """Insert or update a job posting; return (row_id, is_new)."""

def upsert_company(conn, company: Company) -> int
    """Insert or update a company record; return row_id."""

def insert_funding_event(conn, event: FundingEvent) -> int

def record_digest_run(conn, run: DigestRun) -> int

def get_existing_dedupe_keys(conn) -> set[str]
    """Return all dedupe_keys currently in job_postings."""

def get_existing_urls(conn) -> set[str]
    """Return all apply_url + source_url values currently stored."""

def get_recent_jobs(conn, limit: int = 500) -> list[JobPosting]
    """Return jobs ordered by is_new DESC, first_seen_date DESC."""

def get_recent_funding_events(conn, days: int = 7) -> list[FundingEvent]

def get_all_company_names(conn) -> list[str]
    """For fuzzy matching — returns list of stored company names."""
```

---

### `sources/base.py` — Abstract Collector

```python
from abc import ABC, abstractmethod
from startup_digest.models import JobPosting, FundingEvent

class BaseCollector(ABC):
    source_name: str = ""

    @abstractmethod
    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Return (job_postings, funding_events) collected from this source."""
        ...
```

All collectors implement `BaseCollector`. They never write to the database directly; that is the
pipeline's responsibility.

---

### `sources/yc.py` — YC Collector

- Target URL: `https://www.ycombinator.com/jobs` (static HTML, publicly accessible)
- Uses `requests` + `BeautifulSoup(parser="lxml")`
- Per-page request wraps `utils.get_cached_response(url)`
- After fetching each job detail page, applies keyword filter (Requirement 4.3) before appending
- Fallback: if `requests` raises or parsing fails, logs and returns accumulated partial results

**Keyword filter list** (case-insensitive, substring match against `role_title`):
`data`, `analytics`, `ai`, `machine learning`, `llm`, `product`, `operations`, `growth`,
`business operations`, `strategy`, `business intelligence`, `data scientist`, `product analyst`,
`analytics engineer`

---

### `sources/techcrunch.py` — TechCrunch Collector

- Target: TechCrunch RSS feed `https://techcrunch.com/feed/`
- Uses `requests` + `xml.etree.ElementTree` (stdlib) to parse RSS
- Each `<item>` becomes a candidate `FundingEvent`
- Ollama summarization happens later in the pipeline (not inside the collector)

---

### `sources/crunchbase.py` — Crunchbase Client

- Uses only the official Crunchbase REST API v4: `https://api.crunchbase.com/api/v4/`
- Relevant endpoint: `GET /entities/organizations/{permalink}?field_ids=...`
- No HTML scraping
- Returns empty list if `crunchbase_api_key` is absent
- Called once per unique company name collected by other sources (batched, with delay)

---

### `sources/github_jobs.py` — GitHub Jobs Collector

- Uses GitHub REST API: `GET https://api.github.com/repos/{owner}/{repo}/contents/{path}`
  with `Accept: application/vnd.github.raw` header to receive raw file content
- Sources list read from `config.github_sources` (loaded from `config.yaml`)
- Markdown table parser in `utils.py` (`parse_markdown_table(text: str) -> list[dict]`)
- Each valid row becomes a `JobPosting` with `source` set to the config entry's `name`

---

### `sources/vcbacked.py` — VCBacked Collector

- Target URL: `https://vcbacked.com/` (public HTML listing)
- Uses `requests` + `BeautifulSoup`
- Each funding card becomes a `FundingEvent`
- Day-level caching via `utils.get_cached_response`

---

### `ollama_client.py` — Ollama Client

```python
def chat(prompt: str, system: str = "", model: str = "") -> str:
    """
    POST to OLLAMA_BASE_URL/api/chat with stream=false.
    Returns the assistant message content string.
    Raises OllamaError on HTTP failure or non-200 status.
    """

def chat_json(prompt: str, system: str = "", model: str = "") -> dict:
    """
    Like chat(), but passes format="json" and parses the response as JSON.
    Raises OllamaError if the response cannot be decoded as JSON.
    """
```

The `format="json"` parameter in Ollama's `/api/chat` endpoint instructs the model to return valid
JSON. `qwen3:8b` supports structured output. The client sets a 120-second timeout.

---

### `pipeline.py` — Pipeline Orchestration

```python
def run_pipeline(config: Config, conn: sqlite3.Connection, phases: set[str] = ALL_PHASES) -> DigestRun:
    """
    Execute the pipeline for the given phases.
    phases: subset of {"collect", "enrich", "summarize", "render", "send"}
    Always writes DigestRun to DB regardless of failures.
    """
```

The `phases` parameter is used by CLI commands:
- `run-now` → all phases
- `scrape-only` → `{"collect"}`
- `summarize-only` → `{"summarize"}`
- `send-test-email` → `{"send"}` (loads last rendered HTML)

**Deduplication logic** (inside pipeline, `collect` phase):

```python
def compute_dedupe_key(company: str, role: str, location: str) -> str:
    return normalize(company) + "|" + normalize(role) + "|" + normalize(location)

def normalize(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^\w\s]", "", s)   # strip punctuation
    s = re.sub(r"\s+", " ", s).strip()
    return s
```

Three-pass deduplication per new job:
1. Exact `dedupe_key` match against `existing_keys` set (O(1))
2. Exact URL match against `existing_urls` set (O(1))
3. Fuzzy match: `rapidfuzz.fuzz.token_set_ratio(company+role, candidate)` ≥ 90 against DB company+role pairs (O(n) but n is small for daily volumes)

---

### `render_email.py` — Email Renderer

```python
def render_digest(jobs: list[JobPosting], funding_events: list[FundingEvent],
                  companies: dict[str, Company], run_date: date,
                  source_counts: dict[str, int]) -> tuple[str, str]:
    """
    Returns (subject_line, html_body).
    Saves HTML to output/digest_YYYY-MM-DD.html regardless of send outcome.
    """
```

Template context passed to Jinja2:
```python
{
    "run_date": date,
    "new_jobs": [...],           # is_new=True, sorted
    "funded_jobs": [...],        # is_new=True, company has funding data
    "other_jobs": [...],
    "funded_companies": [...],   # companies with recent funding events
    "funded_no_jobs": [...],     # funded companies with no matching job postings
    "source_counts": {...},
    "summary": {
        "new_jobs_count": int,
        "companies_with_funding": int,
        "funded_no_jobs_count": int,
    }
}
```

---

### `emailer.py` — Email Delivery

```python
class SMTPEmailer:
    def send(self, subject: str, html_body: str, to: str) -> None: ...

class OutlookMacEmailer:
    def send(self, subject: str, html_body: str, to: str) -> None:
        """Constructs and executes an osascript AppleScript command."""
        ...

def get_emailer(config: Config) -> SMTPEmailer | OutlookMacEmailer:
    if config.email_mode == "outlook_mac":
        return OutlookMacEmailer(config)
    return SMTPEmailer(config)
```

`SMTPEmailer` builds a `MIMEMultipart("alternative")` message with both a plain-text fallback and
the HTML body. It connects using `smtplib.SMTP` with `starttls()`.

`OutlookMacEmailer` constructs the AppleScript inline as a Python f-string and calls
`subprocess.run(["osascript", "-e", script])`. The HTML body is embedded as a string literal in
the AppleScript. If `returncode != 0`, it raises `EmailDeliveryError`.

---

### `scheduler.py` — APScheduler Wrapper

```python
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

def start_scheduler(config: Config) -> None:
    scheduler = BlockingScheduler(timezone=config.timezone)
    trigger = CronTrigger(hour=config.send_hour, minute=config.send_minute,
                          timezone=config.timezone)
    scheduler.add_job(run_pipeline_job, trigger, args=[config])
    scheduler.start()   # blocks until SIGINT/SIGTERM
```

Errors raised inside `run_pipeline_job` are caught and logged; the scheduler continues running.

---

### `__main__.py` — CLI Entry Point

Uses Python `argparse`:

```
python -m startup_digest run-now
python -m startup_digest scrape-only
python -m startup_digest summarize-only
python -m startup_digest send-test-email
python -m startup_digest schedule
```

---

### `utils.py` — Shared Utilities

Key functions:

```python
def get_cached_response(url: str, max_age_hours: int = 20) -> requests.Response | None
def cache_response(url: str, content: bytes, content_type: str) -> None
def check_robots_txt(url: str) -> bool          # True if allowed
def parse_markdown_table(text: str) -> list[dict]
def normalize(s: str) -> str
def compute_dedupe_key(company: str, role: str, location: str) -> str
def slugify_date(d: date) -> str                # "YYYY-MM-DD"
```

---

## Data Models

### SQLite Schema

```sql
CREATE TABLE IF NOT EXISTS job_postings (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key        TEXT NOT NULL UNIQUE,
    company_name      TEXT NOT NULL,
    role_title        TEXT NOT NULL,
    location          TEXT DEFAULT '',
    remote_policy     TEXT DEFAULT '',
    source            TEXT NOT NULL,
    apply_url         TEXT DEFAULT '',
    source_url        TEXT DEFAULT '',
    job_description   TEXT DEFAULT '',
    summary_bullets   TEXT DEFAULT '',
    salary            TEXT DEFAULT '',
    equity            TEXT DEFAULT '',
    yc_batch          TEXT DEFAULT '',
    employment_type   TEXT DEFAULT '',
    first_seen_date   TEXT NOT NULL,   -- ISO-8601 date string
    last_seen_date    TEXT NOT NULL,
    is_new            INTEGER DEFAULT 1
);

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
    created_at       TEXT NOT NULL    -- ISO-8601 datetime
);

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

CREATE INDEX IF NOT EXISTS idx_job_dedupe_key ON job_postings(dedupe_key);
CREATE INDEX IF NOT EXISTS idx_job_apply_url  ON job_postings(apply_url);
CREATE INDEX IF NOT EXISTS idx_job_source_url ON job_postings(source_url);
CREATE INDEX IF NOT EXISTS idx_company_name   ON companies(name);
```

### Relationships

```
companies 1──* job_postings      (via company_name, no FK enforced)
companies 1──* funding_events    (via company_id FK)
digest_runs                      (standalone audit log)
```

No strict foreign key enforcement between `job_postings.company_name` and `companies.name` is
used to avoid constraint failures when a company name is slightly different between sources.
Linkage is done at read time by name normalization.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of
a system — essentially, a formal statement about what the system should do. Properties serve as the
bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: dedupe_key normalization is stable and deterministic

*For any* company name, role title, and location string (including strings with mixed case,
punctuation, extra whitespace, or Unicode), the computed `dedupe_key` SHALL equal the pipe-joined
concatenation of their lowercased, punctuation-stripped, whitespace-collapsed forms. Applying
`normalize()` twice to the same string SHALL produce the same result as applying it once
(idempotence).

**Validates: Requirements 9.1**

---

### Property 2: Deduplication preserves first_seen_date and never re-marks a job as new

*For any* `JobPosting` that has already been inserted into the database, inserting the same posting
a second time (by `dedupe_key`) SHALL result in: `is_new = False`, `last_seen_date` updated to the
current date, and `first_seen_date` unchanged (i.e., the earliest value is preserved). A subsequent
query for that posting SHALL never return `is_new = True`.

**Validates: Requirements 9.2, 9.5, 9.6**

---

### Property 3: URL-based deduplication catches collisions regardless of dedupe_key

*For any* two `JobPosting` records that share the same non-empty `apply_url` or `source_url`, the
second record SHALL be detected as a duplicate and SHALL NOT be included as a new posting in the
current digest, even if all other fields (company name, role title, location) are completely
different.

**Validates: Requirements 9.3**

---

### Property 4: Fuzzy deduplication blocks near-duplicate jobs above the 90% threshold

*For any* pair of `(company_name, role_title)` strings where
`rapidfuzz.fuzz.token_set_ratio(a, b) >= 90`, the second posting SHALL be treated as a duplicate.
*For any* pair where the ratio is strictly below 90, the second posting SHALL be treated as new
(not a duplicate). The threshold behavior is strict and symmetric.

**Validates: Requirements 9.4**

---

### Property 5: Scheduler uses configured send hour and minute

*For any* valid `send_hour` (0–23) and `send_minute` (0–59) values set in Config, the
`BlockingScheduler`'s `CronTrigger` SHALL be initialized with exactly those `hour` and `minute`
values and the configured `timezone`. The default values (hour=9, minute=0,
timezone="America/New_York") SHALL be used when the environment variables are absent.

**Validates: Requirements 1.1, 1.3**

---

### Property 6: YC keyword filter is case-insensitive and exhaustive

*For any* role title string, the YC Collector's keyword filter SHALL include the posting if and
only if the lowercased role title contains at least one of the configured keywords as a substring.
A role title that contains none of the keywords in any casing SHALL always be excluded. A role
title that contains any keyword in any casing SHALL always be included.

**Validates: Requirements 4.3**

---

### Property 7: Ollama JSON client round-trips valid JSON responses

*For any* Python dict that is JSON-serializable, if the Ollama API returns that dict encoded as a
JSON string, `ollama_client.chat_json()` SHALL return a Python dict that is equal to the original.
The function SHALL raise `OllamaError` for any input that is not valid JSON.

**Validates: Requirements 10.3**

---

### Property 8: Email subject line matches the required format exactly

*For any* non-empty `EMAIL_SUBJECT_PREFIX` string, `run_date`, and non-negative `new_jobs_count`
integer, the rendered email subject SHALL equal exactly:
`f"{EMAIL_SUBJECT_PREFIX} — {run_date} — {new_jobs_count} new jobs"`.
The subject SHALL not contain extra whitespace, different separators, or truncated fields.

**Validates: Requirements 12.3**

---

### Property 9: Rendered job list order is new → funded → other

*For any* collection of `JobPosting` records with arbitrary combinations of `is_new` and funding
metadata, `render_digest()` SHALL return a jobs list in which all `is_new=True` postings appear
before any `is_new=False` posting at a recently-funded company, and all recently-funded-company
postings appear before all other postings. No posting SHALL appear in an earlier group than its
classification warrants.

**Validates: Requirements 12.4**

---

### Property 10: Rendered HTML contains all required fields for every job posting

*For any* `JobPosting` with non-empty values for company_name, role_title, location, remote_policy,
source, summary_bullets, apply_url, and source_url, the rendered HTML for that posting in the
"New Startup Jobs" section SHALL contain each of those non-empty field values as a substring.
No required field SHALL be silently dropped by the template.

**Validates: Requirements 12.5**

---

### Property 11: Pipeline always produces a digest and continues after any collector failure

*For any* non-empty set of enabled collectors where any arbitrary subset of them raises an
unhandled exception, the pipeline SHALL: (a) catch and log each exception without re-raising it,
(b) collect and include results from all non-failing collectors, (c) produce and save a valid
`output/digest_YYYY-MM-DD.html` file, and (d) record the run in `digest_runs` with the errors
captured in `error_log`. The HTML file SHALL always be written even if zero jobs are collected.

**Validates: Requirements 14.1, 14.5, 14.6**

---

### Property 12: HTTP request delay is always respected between consecutive requests

*For any* configured `REQUEST_DELAY_SECONDS` value and any two consecutive HTTP requests issued
by the same Collector to the same domain, the elapsed time between the two requests SHALL be at
least `REQUEST_DELAY_SECONDS` seconds. This property holds regardless of how fast the first
response was received.

**Validates: Requirements 15.1**

---

### Property 13: Day-level cache prevents re-fetching the same URL within a run

*For any* URL that has been fetched and cached on the current calendar day, a subsequent call to
`utils.get_cached_response(url)` within the same day SHALL return the cached content without
issuing a new HTTP request. Calls on a different calendar day SHALL issue a fresh request and
update the cache.

**Validates: Requirements 15.4**

---

### Property 14: robots.txt compliance blocks disallowed URLs

*For any* URL whose path is marked as `Disallow` for the user-agent in the target domain's
`robots.txt`, `utils.check_robots_txt(url)` SHALL return `False`, and the Collector SHALL not
attempt to fetch that URL. For any URL that is allowed (or whose domain has no `robots.txt`),
the function SHALL return `True`.

**Validates: Requirements 15.3**

---

## Error Handling

### General Strategy

The pipeline is designed to be fail-open: every phase is wrapped in a try/except block so that
a failure in one component never propagates to the next. All errors are logged via `loguru` at
`ERROR` level with timestamp, component name, and a traceback excerpt.

### Per-Component Error Handling

| Component | Failure Scenario | Handling |
|---|---|---|
| Any `BaseCollector` | HTTP error, parse failure, timeout | Log error with `source_name`; return partial results collected before failure; pipeline continues |
| `Crunchbase_Client` | Missing API key | Return empty result set immediately; no error logged (expected path) |
| `Crunchbase_Client` | API error for a specific company | Log error; record `funding_stage = "Unknown"` for that company; continue to next company |
| `Crunchbase_Client` | API unavailable | Log error; return empty enrichment results; pipeline continues |
| `Ollama_Client` | HTTP error, timeout | Raise `OllamaError`; caught by Summarizer |
| `Ollama_Client` | Non-JSON response | Raise `OllamaError` with raw text; caught by Summarizer |
| `Summarizer` | `OllamaError` received | Log error; store raw `job_description` text as-is (no `summary_bullets`); continue to next record |
| `Summarizer` | Ollama unavailable (connection refused) | Log once at startup; skip all summarization; pipeline continues |
| `SMTPEmailer` | SMTP connection failure, auth failure | Log error to `logs/app.log`; save HTML to `output/` as fallback; re-raise `EmailDeliveryError` |
| `OutlookMacEmailer` | `osascript` returns non-zero exit | Log error; save HTML to `output/`; raise `EmailDeliveryError` |
| `render_email.py` | Template render error | Log error; write a minimal error HTML to `output/`; do not raise |
| `db.py` | SQLite write failure | Log error; raise `DatabaseError`; pipeline records run with error |
| `scheduler.py` | Job exception during scheduled run | APScheduler catches and logs; scheduler continues running for next day's trigger |

### Fallback File Policy

In every case where email delivery fails, the HTML digest is always saved to
`output/digest_YYYY-MM-DD.html`. If the renderer itself fails, a minimal error HTML is saved.
This ensures the user can always retrieve the day's digest manually even if delivery failed.

### Logging Format

All log entries use `loguru` with the following format:

```
{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} — {message}
```

Structured error context is appended as a `| extra={...}` suffix where relevant (e.g.,
`| extra={"source": "YC", "url": "https://..."}`).

Log rotation: `logs/app.log` rotates at 10 MB with a 30-day retention.

---

## Testing Strategy

### Overview

Testing uses a dual approach: example-based unit tests for specific behaviors and edge cases,
and property-based tests for universal correctness guarantees. The test suite lives in `tests/`
as required by the project structure.

### Test Framework

- **Test runner**: `pytest`
- **Property-based testing library**: `hypothesis` (well-maintained, excellent Python integration)
- **HTTP mocking**: `responses` library (pins HTTP calls during tests; no real network access)
- **Mocking**: `unittest.mock` stdlib

### Property-Based Tests

Each property test uses `hypothesis` with `@settings(max_examples=100)` minimum. Each test is
tagged with a comment referencing the design property it validates.

**Tag format**: `# Feature: daily-startup-jobs-digest, Property {N}: {property_text}`

| Test File | Test Name | Design Property |
|---|---|---|
| `tests/test_dedupe.py` | `test_normalize_is_idempotent` | Property 1 |
| `tests/test_dedupe.py` | `test_dedupe_key_composition` | Property 1 |
| `tests/test_dedupe.py` | `test_deduplication_round_trip` | Property 2 |
| `tests/test_dedupe.py` | `test_url_deduplication` | Property 3 |
| `tests/test_dedupe.py` | `test_fuzzy_deduplication_threshold` | Property 4 |
| `tests/test_ollama_json.py` | `test_chat_json_round_trip` | Property 7 |
| `tests/test_email_render.py` | `test_subject_line_format` | Property 8 |
| `tests/test_email_render.py` | `test_job_sort_order` | Property 9 |
| `tests/test_email_render.py` | `test_rendered_html_contains_job_fields` | Property 10 |
| `tests/test_pipeline.py` | `test_pipeline_resilience` | Property 11 |
| `tests/test_collectors.py` | `test_request_delay_enforced` | Property 12 |
| `tests/test_utils.py` | `test_cache_day_level_idempotence` | Property 13 |
| `tests/test_utils.py` | `test_robots_txt_compliance` | Property 14 |
| `tests/test_scheduler.py` | `test_scheduler_uses_configured_time` | Property 5 |
| `tests/test_collectors.py` | `test_yc_keyword_filter` | Property 6 |

### Example-Based Unit Tests

Unit tests cover specific behaviors, error paths, and integration points that are not suited to
property-based testing:

| Test File | Test Name | Requirement |
|---|---|---|
| `tests/test_cli.py` | `test_cli_commands_registered` | 2.1 |
| `tests/test_cli.py` | `test_scrape_only_phases` | 2.3 |
| `tests/test_cli.py` | `test_summarize_only_phases` | 2.4 |
| `tests/test_cli.py` | `test_send_test_email_with_existing_html` | 2.5 |
| `tests/test_cli.py` | `test_send_test_email_generates_minimal_digest` | 2.6 |
| `tests/test_config.py` | `test_config_loads_from_env` | 3.1, 3.2 |
| `tests/test_config.py` | `test_empty_crunchbase_key_skips_gracefully` | 3.3 |
| `tests/test_config.py` | `test_config_yaml_loads_github_sources` | 3.4 |
| `tests/test_config.py` | `test_dry_run_skips_email` | 3.6 |
| `tests/test_ollama_json.py` | `test_ollama_error_on_invalid_json` | 10.3, 10.5 |
| `tests/test_db.py` | `test_db_init_creates_tables` | 11.7 |
| `tests/test_email_render.py` | `test_html_saved_to_output` | 12.9 |
| `tests/test_pipeline.py` | `test_error_recorded_in_digest_runs` | 14.6 |

### Smoke / Integration Tests

Smoke tests verify one-time setup and environment expectations. These are not run in CI by
default but can be run explicitly with `pytest -m smoke`.

- `tests/test_smoke.py::test_db_file_created_on_init` — verifies database initialization
- `tests/test_smoke.py::test_env_example_exists` — verifies `.env.example` is present and complete
- `tests/test_smoke.py::test_scheduler_config` — verifies CronTrigger defaults

Integration tests that require real external services (Ollama running, Crunchbase API key) are
marked `@pytest.mark.integration` and excluded from the default `pytest` run. They are documented
in `README.md` for manual execution.

### Test Isolation

- All tests use in-memory SQLite (`:memory:`) for database operations.
- All HTTP calls are intercepted by the `responses` library; no real network traffic is made.
- Ollama calls are mocked via `unittest.mock.patch`.
- Filesystem tests use `tmp_path` pytest fixtures to avoid polluting `output/` and `data/`.

### Coverage Target

The property and unit tests together target ≥ 85% line coverage on the `startup_digest/` package,
excluding `scheduler.py` (long-running blocking process) and the Jinja2 template itself.
