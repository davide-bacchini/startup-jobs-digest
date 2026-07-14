# Implementation Plan: Daily Startup Jobs Digest

## Overview

Implement the Daily Startup Jobs Digest as a self-contained macOS Python package (`startup_digest`). The plan follows the pipeline phases defined in the design: project scaffolding → core infrastructure (config, models, db, utils) → five source collectors → pipeline orchestration → Ollama client → email rendering → email delivery → scheduler → CLI entry point → automated tests → documentation.

Each task builds incrementally on the previous ones. No code is left unintegrated.

## Tasks

- [x] 1. Scaffold the project structure and install dependencies
  - Create the directory tree: `startup_digest/`, `startup_digest/sources/`, `templates/`, `data/`, `output/`, `logs/`, `tests/`
  - Add `.gitkeep` files to `data/`, `output/`, `logs/`
  - Create `startup_digest/__init__.py` and `startup_digest/sources/__init__.py` with empty module stubs
  - Create `requirements.txt` listing pinned versions of: `requests`, `beautifulsoup4`, `lxml`, `pydantic`, `pydantic-settings`, `python-dotenv`, `apscheduler`, `jinja2`, `loguru`, `rapidfuzz`, `pandas`, `pyyaml`
  - Create `pyproject.toml` with package metadata (name `startup-digest`, version, Python ≥ 3.11 requirement, entry point `startup_digest.__main__`)
  - Create `.env.example` listing all 23 config variables from the design with empty or default values
  - Create `config.yaml` with a sample `github_sources` list (two example entries)
  - _Requirements: 16.1, 16.2, 16.3, 3.5_

- [x] 2. Implement `config.py` — configuration loading
  - [x] 2.1 Implement the `Config` class using `pydantic-settings BaseSettings` with all 23 fields from the design, `.env` as source, and correct defaults
    - After instantiation, load `config.yaml` using PyYAML and attach `github_sources` as a plain list attribute on the `Config` instance
    - _Requirements: 3.1, 3.2, 3.4_
  - [ ]* 2.2 Write unit tests for `Config` in `tests/test_config.py`
    - `test_config_loads_from_env`: verify each field is read from a temporary `.env` file
    - `test_config_yaml_loads_github_sources`: verify `github_sources` is populated from `config.yaml`
    - `test_empty_crunchbase_key_skips_gracefully`: verify no error when `CRUNCHBASE_API_KEY` is absent
    - `test_dry_run_skips_email`: verify `dry_run=True` is parsed correctly
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.6_

- [x] 3. Implement `models.py` — Pydantic data models
  - [x] 3.1 Implement `JobPosting`, `Company`, `FundingEvent`, and `DigestRun` Pydantic v2 models exactly as specified in the design
    - All fields, types, and defaults must match the design specification
    - _Requirements: 11.3, 11.4, 11.5, 11.6_

- [x] 4. Implement `db.py` — SQLite database access layer
  - [x] 4.1 Implement `init_db(path)` — create all four tables and all indexes using `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS`; return the open `sqlite3.Connection`
    - Schema must match the design exactly (columns, types, UNIQUE constraints, FK)
    - _Requirements: 11.1, 11.2, 11.7_
  - [x] 4.2 Implement `upsert_job(conn, job)` — insert a new `JobPosting` or update `last_seen_date` and `is_new=False` on collision; return `(row_id, is_new)`
    - _Requirements: 9.2, 11.3_
  - [x] 4.3 Implement `upsert_company(conn, company)` and `insert_funding_event(conn, event)` and `record_digest_run(conn, run)`
    - _Requirements: 11.4, 11.5, 11.6_
  - [x] 4.4 Implement read helpers: `get_existing_dedupe_keys(conn)`, `get_existing_urls(conn)`, `get_recent_jobs(conn, limit)`, `get_recent_funding_events(conn, days)`, `get_all_company_names(conn)`
    - `get_recent_jobs` must return results ordered by `is_new DESC, first_seen_date DESC`
    - _Requirements: 9.1, 9.2, 11.3_
  - [ ]* 4.5 Write unit tests for `db.py` in `tests/test_db.py`
    - Use in-memory SQLite (`:memory:`) for all tests
    - `test_db_init_creates_tables`: verify all four tables exist after `init_db`
    - Test `upsert_job` insert path and update path (duplicate `dedupe_key`)
    - Test `first_seen_date` is preserved on re-insert
    - _Requirements: 11.7, 9.2, 9.5, 9.6_

- [x] 5. Implement `utils.py` — shared utilities
  - [x] 5.1 Implement `normalize(s)` and `compute_dedupe_key(company, role, location)` — lowercase, strip punctuation, collapse whitespace, join with `|`
    - _Requirements: 9.1_
  - [x] 5.2 Implement day-level HTTP response cache: `get_cached_response(url, max_age_hours=20)` and `cache_response(url, content, content_type)` — store files under `data/cache/YYYY-MM-DD/<sha256_of_url>.{json|html}`
    - _Requirements: 15.4, 4.8, 5.6, 8.7_
  - [x] 5.3 Implement `check_robots_txt(url)` — fetch and parse `robots.txt` for the target domain; return `True` if the path is allowed, `False` if disallowed; cache the robots.txt for the session
    - _Requirements: 15.3_
  - [x] 5.4 Implement `parse_markdown_table(text)` — parse a GitHub-flavored markdown table string and return a list of dicts keyed by column header
    - _Requirements: 7.3_
  - [x] 5.5 Implement `slugify_date(d)` returning `"YYYY-MM-DD"` string; configure `loguru` logger in `utils.py` with the format and rotation settings from the design
    - _Requirements: 14.4_
  - [ ]* 5.6 Write property-based tests for `utils.py` in `tests/test_utils.py`
    - **Property 1: dedupe_key normalization is stable and deterministic**
    - `test_normalize_is_idempotent`: for any string, `normalize(normalize(s)) == normalize(s)`
    - `test_dedupe_key_composition`: for any (company, role, location) triple, `compute_dedupe_key` equals pipe-joined normalized parts
    - **Validates: Requirements 9.1**
  - [ ]* 5.7 Write property-based tests for cache and robots.txt in `tests/test_utils.py`
    - **Property 13: Day-level cache prevents re-fetching the same URL within a run**
    - `test_cache_day_level_idempotence`: mocked `requests.get` is called exactly once for a given URL on the same day; second call returns cached content
    - **Property 14: robots.txt compliance blocks disallowed URLs**
    - `test_robots_txt_compliance`: mocked `robots.txt` disallowing a path causes `check_robots_txt` to return `False`; allowed path returns `True`
    - **Validates: Requirements 15.3, 15.4**

- [x] 6. Checkpoint — core infrastructure complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Implement `sources/base.py` — abstract collector base class
  - [x] 7.1 Implement `BaseCollector` abstract class with `source_name: str` class attribute and abstract `collect() -> tuple[list[JobPosting], list[FundingEvent]]` method
    - _Requirements: 16.1_

- [x] 8. Implement `sources/yc.py` — YC Jobs Collector
  - [x] 8.1 Implement `YCCollector(BaseCollector)` with `source_name = "YC"`
    - Fetch `https://www.ycombinator.com/jobs` using `utils.get_cached_response`; parse with `BeautifulSoup(parser="lxml")`
    - For each job listing page (up to `max_pages_per_source`), extract: company name, role title, job URL, apply URL, location, remote policy, employment type, salary, equity, job description, company page URL, YC batch
    - Apply keyword filter (case-insensitive substring match against `role_title`) for the 14 keywords defined in the design
    - Respect `request_delay_seconds` between requests using `time.sleep`
    - Check `utils.check_robots_txt(url)` before fetching any URL; skip disallowed URLs
    - On HTTP error or parse failure: log the error with source name and URL; return partial results accumulated so far
    - Set `source = "YC"` on every `JobPosting`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8_
  - [ ]* 8.2 Write property-based tests for the YC keyword filter in `tests/test_collectors.py`
    - **Property 6: YC keyword filter is case-insensitive and exhaustive**
    - `test_yc_keyword_filter`: for any role title string, verify inclusion iff it contains at least one keyword (case-insensitive)
    - **Validates: Requirements 4.3**

- [x] 9. Implement `sources/techcrunch.py` — TechCrunch Collector
  - [x] 9.1 Implement `TechCrunchCollector(BaseCollector)` with `source_name = "TechCrunch"`
    - Fetch `https://techcrunch.com/feed/` using `utils.get_cached_response`; parse with `xml.etree.ElementTree`
    - For each `<item>`: extract company name (if parseable), article title, article URL, publication date, funding round/amount/investors (regex from title/description), industry/category, short summary
    - Create a `FundingEvent` per item; set `source = "TechCrunch"`
    - Respect `request_delay_seconds`; check `robots.txt` before fetching
    - On HTTP or parse error: log and return partial results
    - Return `([], funding_events)`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_

- [x] 10. Implement `sources/crunchbase.py` — Crunchbase Client
  - [x] 10.1 Implement `CrunchbaseCollector(BaseCollector)` with `source_name = "Crunchbase"`
    - If `crunchbase_api_key` is empty, return `([], [])` immediately without logging an error
    - For each company name passed in: query `GET /api/v4/entities/organizations/{permalink}?field_ids=...` using the API key
    - Extract: name, website, headquarters, industry, funding stage, last funding date/amount, total funding, investors, description, Crunchbase URL
    - Return the results as `Company` objects; also create a `FundingEvent` per company for the latest round
    - Respect `request_delay_seconds` between API calls
    - On API error for a specific company: log the error, set `funding_stage = "Unknown"`, continue to next company
    - On API completely unavailable: log and return empty results
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

- [x] 11. Implement `sources/github_jobs.py` — GitHub Jobs Collector
  - [x] 11.1 Implement `GitHubJobsCollector(BaseCollector)` with `source_name = "GitHub"`
    - For each source in `config.github_sources`, call `GET https://api.github.com/repos/{owner}/{repo}/contents/{path}` with `Accept: application/vnd.github.raw` header
    - Decode the raw file content and call `utils.parse_markdown_table(text)` to extract rows
    - For each row: extract company name, role title, location, application link, date added, sponsorship/visa info, notes
    - Skip rows where both company name and application link are empty
    - Set `source` to the config entry's `name` field; set `source_url` to the GitHub file URL
    - Respect `request_delay_seconds`; on API error for a specific repo: log and continue with remaining sources
    - Return `(job_postings, [])`
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

- [x] 12. Implement `sources/vcbacked.py` — VCBacked Collector
  - [x] 12.1 Implement `VCBackedCollector(BaseCollector)` with `source_name = "VCBacked"`
    - Fetch `https://vcbacked.com/` using `utils.get_cached_response`; parse with `BeautifulSoup`
    - For each funding card: extract company name, website, industry, city/country, funding round, funding amount, funding date, investors, source URL
    - Create a `FundingEvent` per card; set `source = "VCBacked"`
    - Check `robots.txt`; respect `request_delay_seconds`; cache raw HTML at day level
    - On HTTP or parse error: log and return partial results
    - Return `([], funding_events)`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_
  - [ ]* 12.2 Write unit tests for HTTP rate-limiting behavior in `tests/test_collectors.py`
    - **Property 12: HTTP request delay is always respected between consecutive requests**
    - `test_request_delay_enforced`: mock `time.sleep` and verify it is called with at least `request_delay_seconds` between consecutive requests issued by a collector
    - **Validates: Requirements 15.1**

- [x] 13. Checkpoint — all five collectors complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. Implement `ollama_client.py` — Ollama HTTP client
  - [x] 14.1 Implement `OllamaError` exception class
    - _Requirements: 10.1_
  - [x] 14.2 Implement `chat(prompt, system, model)` — POST to `{OLLAMA_BASE_URL}/api/chat` with `stream=false` and a 120-second timeout; return the assistant message content string; raise `OllamaError` on non-200 status or HTTP exception
    - _Requirements: 10.1_
  - [x] 14.3 Implement `chat_json(prompt, system, model)` — call `chat()` with `format="json"`; parse and return the response as a Python dict; raise `OllamaError` if JSON decoding fails
    - _Requirements: 10.3_
  - [ ]* 14.4 Write property-based tests for the Ollama client in `tests/test_ollama_json.py`
    - **Property 7: Ollama JSON client round-trips valid JSON responses**
    - `test_chat_json_round_trip`: for any JSON-serializable dict, mock the Ollama API to return it encoded as JSON; verify `chat_json()` returns an equal dict
    - `test_ollama_error_on_invalid_json`: mock the API to return non-JSON text; verify `OllamaError` is raised
    - **Validates: Requirements 10.3, 10.5**

- [x] 15. Implement pipeline summarizer logic inside `pipeline.py` (summarization phase only)
  - [x] 15.1 Implement `_build_job_extraction_prompt(job)`, `_build_job_summary_prompt(job)`, and `_build_funding_summary_prompt(event)` — three distinct prompt-builder functions for the three Ollama call patterns
    - _Requirements: 10.2_
  - [x] 15.2 Implement `summarize_jobs(jobs, config)` — for each `JobPosting` without `summary_bullets`, call `ollama_client.chat_json()` with the job summary prompt; on `OllamaError`, log and leave `summary_bullets` as empty string; never use Ollama for ranking or scoring
    - _Requirements: 10.1, 10.2, 10.4, 10.5_
  - [x] 15.3 Implement `summarize_funding(events, config)` — for each `FundingEvent` without `summary`, call `ollama_client.chat_json()` with the funding/news summary prompt; same error-handling approach
    - _Requirements: 10.2, 10.6_

- [x] 16. Implement `render_email.py` — Jinja2 HTML email renderer
  - [x] 16.1 Create `templates/digest.html.j2` — complete Jinja2 HTML template with the four required sections in order: Summary header, New Startup Jobs, Recently Funded Companies to Watch, Raw Source Counts
    - Each job entry must render: company name, role title, location, remote policy, source, funding stage, last funding date, investors, salary (if non-empty), summary bullets, apply link, source link
    - Each funded company entry must render: company name, funding round, funding amount, funding date, investors, industry, website, source article link
    - Summary section must render: new_jobs_count, companies_with_funding, funded_no_jobs_count
    - Raw Source Counts section must render the count per source
    - _Requirements: 12.1, 12.2, 12.5, 12.6, 12.7, 12.8_
  - [x] 16.2 Implement `render_digest(jobs, funding_events, companies, run_date, source_counts)` in `render_email.py`
    - Sort jobs: `is_new=True` first, then jobs at recently-funded companies, then all others
    - Build template context dict as specified in the design
    - Render subject line as `f"{config.email_subject_prefix} — {run_date} — {new_jobs_count} new jobs"`
    - Save rendered HTML to `output/digest_YYYY-MM-DD.html` regardless of email outcome
    - Return `(subject_line, html_body)`
    - On Jinja2 template error: log the error and write a minimal error HTML to `output/`; do not raise
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.9, 14.5_
  - [ ]* 16.3 Write property-based tests for the renderer in `tests/test_email_render.py`
    - **Property 8: Email subject line matches the required format exactly**
    - `test_subject_line_format`: for any non-empty prefix, any date, and any non-negative count, verify subject equals the exact format string
    - **Property 9: Rendered job list order is new → funded → other**
    - `test_job_sort_order`: for any combination of `is_new` and funding metadata flags, verify the sort invariant holds
    - **Property 10: Rendered HTML contains all required fields for every job posting**
    - `test_rendered_html_contains_job_fields`: for any `JobPosting` with non-empty required fields, verify each field value appears as a substring in the rendered HTML
    - **Validates: Requirements 12.3, 12.4, 12.5**
  - [ ]* 16.4 Write unit tests for the renderer in `tests/test_email_render.py`
    - `test_html_saved_to_output`: verify `output/digest_YYYY-MM-DD.html` is written on every call using `tmp_path`
    - _Requirements: 12.9_

- [x] 17. Implement `emailer.py` — email delivery
  - [x] 17.1 Implement `EmailDeliveryError` exception class
    - _Requirements: 13.1_
  - [x] 17.2 Implement `SMTPEmailer.send(subject, html_body, to)` — build a `MIMEMultipart("alternative")` message with plain-text fallback and HTML body; connect via `smtplib.SMTP` with `starttls()`; on failure, log to `logs/app.log` and save HTML to `output/` as fallback; raise `EmailDeliveryError`
    - _Requirements: 13.1, 13.3, 13.5_
  - [x] 17.3 Implement `OutlookMacEmailer.send(subject, html_body, to)` — construct AppleScript inline as an f-string; call `subprocess.run(["osascript", "-e", script])`; if `returncode != 0`, log error, save HTML to `output/`, raise `EmailDeliveryError`
    - _Requirements: 13.2, 13.3, 13.6_
  - [x] 17.4 Implement `get_emailer(config)` — return `OutlookMacEmailer(config)` if `email_mode == "outlook_mac"`, else `SMTPEmailer(config)`; when `dry_run=True`, skip send and save HTML only
    - _Requirements: 13.4_

- [x] 18. Checkpoint — rendering and delivery complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 19. Implement `pipeline.py` — full pipeline orchestration
  - [x] 19.1 Implement `run_pipeline(config, conn, phases)` with the six-phase structure from the design
    - Collection phase: instantiate enabled collectors based on feature flags; call `collect()` on each inside a `try/except`; catch and log exceptions with source name; continue with remaining collectors
    - Deduplication phase (inside collection): implement three-pass deduplication — `dedupe_key` set lookup, URL set lookup, `rapidfuzz.fuzz.token_set_ratio >= 90` fuzzy match; set `is_new`, `first_seen_date`, `last_seen_date` appropriately; call `db.upsert_job` for each posting
    - Enrichment phase: pass unique company names to `CrunchbaseCollector`; call `db.upsert_company` for each returned `Company`
    - Summarization phase: call `summarize_jobs` and `summarize_funding` from task 15
    - Rendering phase: call `render_digest`; save HTML to `output/`
    - Delivery phase: call `get_emailer(config).send()`; respect `dry_run` flag
    - Always call `db.record_digest_run` with outcome and error log at the end, even on partial failure
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 14.1, 14.2, 14.3, 14.5, 14.6_
  - [x] 19.2 Wire `phases` parameter into `run_pipeline` so that `scrape-only`, `summarize-only`, and `send-test-email` CLI modes skip the appropriate phases
    - `send-test-email`: skip collection, dedup, enrichment, summarization; load last rendered HTML from `output/`; send it (or generate minimal digest if no file exists)
    - _Requirements: 2.2, 2.3, 2.4, 2.5, 2.6_
  - [ ]* 19.3 Write property-based and unit tests for pipeline resilience in `tests/test_pipeline.py`
    - **Property 11: Pipeline always produces a digest and continues after any collector failure**
    - `test_pipeline_resilience`: inject arbitrary exceptions into a subset of collectors; verify HTML is written, `digest_runs` record is saved, and no exception propagates out of `run_pipeline`
    - `test_error_recorded_in_digest_runs`: verify that errors from failing collectors appear in the `error_log` field of the `DigestRun` record
    - **Validates: Requirements 14.1, 14.5, 14.6**

- [x] 20. Implement `scheduler.py` — APScheduler CronTrigger wrapper
  - [x] 20.1 Implement `start_scheduler(config)` using `BlockingScheduler` with `CronTrigger(hour=config.send_hour, minute=config.send_minute, timezone=config.timezone)`; catch exceptions inside the job function and log them; scheduler continues running for next trigger
    - _Requirements: 1.1, 1.2, 1.3, 1.4_
  - [ ]* 20.2 Write tests for scheduler configuration in `tests/test_scheduler.py`
    - **Property 5: Scheduler uses configured send hour and minute**
    - `test_scheduler_uses_configured_time`: for any valid `send_hour` (0–23) and `send_minute` (0–59), verify the `CronTrigger` is initialized with those exact values and the configured timezone; verify defaults when env vars are absent
    - **Validates: Requirements 1.1, 1.3**

- [x] 21. Implement `__main__.py` — CLI entry point
  - [x] 21.1 Implement `argparse`-based CLI with subcommands: `run-now`, `scrape-only`, `summarize-only`, `send-test-email`, `schedule`
    - `run-now`: call `run_pipeline(config, conn, ALL_PHASES)`
    - `scrape-only`: call `run_pipeline(config, conn, {"collect"})`
    - `summarize-only`: call `run_pipeline(config, conn, {"summarize"})`
    - `send-test-email`: call `run_pipeline(config, conn, {"send"})`
    - `schedule`: call `start_scheduler(config)`
    - Initialize `Config` and call `init_db` before dispatching
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_
  - [ ]* 21.2 Write unit tests for CLI dispatch in `tests/test_cli.py`
    - `test_cli_commands_registered`: verify all five subcommands are registered in the argument parser
    - `test_scrape_only_phases`: mock `run_pipeline`; verify it is called with `{"collect"}` when `scrape-only` is used
    - `test_summarize_only_phases`: mock `run_pipeline`; verify it is called with `{"summarize"}` when `summarize-only` is used
    - `test_send_test_email_with_existing_html`: mock filesystem; verify HTML is sent without running collection
    - `test_send_test_email_generates_minimal_digest`: verify minimal digest is generated when no HTML file exists
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

- [x] 22. Checkpoint — full pipeline and CLI wired together
  - Ensure all tests pass, ask the user if questions arise.

- [x] 23. Write remaining unit and smoke tests
  - [x] 23.1 Write unit tests for `Config` (complete `tests/test_config.py` to match design test table)
    - All tests listed in the design's unit test table for `test_config.py`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.6_
  - [ ]* 23.2 Write smoke tests in `tests/test_smoke.py`
    - `test_db_file_created_on_init`: verify database file is created at the configured path on `init_db`
    - `test_env_example_exists`: verify `.env.example` exists in project root and contains all 23 config variable names
    - `test_scheduler_config`: verify `CronTrigger` defaults (hour=9, minute=0, timezone=`America/New_York`)
    - Mark all smoke tests with `@pytest.mark.smoke`
    - _Requirements: 1.1, 3.5, 11.7_

- [x] 24. Write `README.md` with setup and usage instructions
  - [x] 24.1 Create `README.md` with sections: Prerequisites, Installation, Configuration (with `.env.example` reference), `config.yaml` format, Usage (all five CLI commands), Scheduler / launchd setup, Running tests, Project structure overview
    - _Requirements: 16.4_

- [x] 25. Final checkpoint — full test suite green
  - Ensure all tests pass (`pytest tests/` excluding `smoke` and `integration` marks by default), confirm coverage target of ≥ 85% on `startup_digest/` package, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. Core implementation tasks must not be skipped.
- Each task references specific requirements for full traceability to the requirements document.
- Deduplication logic (three-pass: dedupe_key, URL, fuzzy) lives inside `pipeline.py`, not in a separate file.
- All HTTP calls use synchronous `requests`; no async I/O is needed.
- All tests use in-memory SQLite, mocked HTTP (`responses` library), and `unittest.mock.patch` for Ollama — no real network calls.
- Property tests use `hypothesis` with `@settings(max_examples=100)`.
- The `scheduler.py` module and the Jinja2 template are excluded from the 85% coverage target.
- Smoke and integration tests are excluded from the default `pytest` run and documented in `README.md`.
