# Requirements Document

## Introduction

The Daily Startup Jobs Digest is a local Python program that runs on macOS and sends a daily email newsletter every morning at 9:00 AM America/New_York time. The newsletter aggregates newly discovered startup job postings from multiple sources (YC, GitHub job lists, TechCrunch, VCBacked, Crunchbase), enriches them with company funding data, generates AI-powered summaries using a local Ollama model (qwen3:8b), deduplicates results against a local SQLite database, and delivers a formatted HTML email to the user. No fit scoring, no ranking, no cloud LLM, no LinkedIn, no Notion integration.

---

## Glossary

- **Digest**: The daily HTML newsletter email compiled from all collected job and funding data.
- **Pipeline**: The end-to-end process of collecting, deduplicating, summarizing, and emailing job data.
- **Source**: An external data provider (YC, TechCrunch, Crunchbase, GitHub, VCBacked).
- **Collector**: A Python module responsible for fetching and parsing data from one Source.
- **Ollama_Client**: The module that communicates with the local Ollama API endpoint.
- **Summarizer**: The component that calls Ollama_Client to produce summaries and structured field extraction.
- **Deduplicator**: The component that identifies and suppresses duplicate job postings.
- **Emailer**: The component responsible for composing and sending the Digest email.
- **Scheduler**: The APScheduler-based component that triggers the Pipeline daily at the configured time.
- **Database**: The local SQLite database file at the path configured by `DATABASE_PATH`.
- **Job_Posting**: A record representing a single open role at a startup, stored in the `job_postings` table.
- **Company**: A record in the `companies` table containing metadata about a startup.
- **Funding_Event**: A record in the `funding_events` table representing a funding round.
- **Digest_Run**: A record in the `digest_runs` table recording metadata about each Pipeline execution.
- **dedupe_key**: A normalized string composed of `normalized_company_name + normalized_role_title + normalized_location` used for deduplication.
- **DRY_RUN**: A mode in which the Digest HTML is saved to disk but no email is sent.
- **SMTP**: Simple Mail Transfer Protocol used for sending email via a mail server.
- **AppleScript_Emailer**: The alternative Emailer that uses `osascript` to send email via macOS Outlook.
- **LLM**: Large Language Model; in this project refers exclusively to the local `qwen3:8b` model served by Ollama.
- **Crunchbase_Client**: The module that calls the Crunchbase REST API using `CRUNCHBASE_API_KEY`.
- **Config**: The configuration object loaded from `.env` and optionally `config.yaml` at startup.
- **Renderer**: The `render_email.py` module that renders the Jinja2 HTML template into a final Digest.

---

## Requirements

### Requirement 1: Scheduler and Daily Trigger

**User Story:** As the user, I want the digest to be sent automatically every morning at 9:00 AM New York time, so that I receive fresh job information without manual intervention.

#### Acceptance Criteria

1. THE Scheduler SHALL trigger the Pipeline daily using a CronTrigger with `hour=9, minute=0` in the `America/New_York` timezone.
2. WHEN the `schedule` CLI command is invoked, THE Scheduler SHALL start and remain running until the process is terminated.
3. WHEN `SEND_HOUR` and `SEND_MINUTE` are set in Config, THE Scheduler SHALL use those values instead of the defaults.
4. IF the Scheduler fails to trigger the Pipeline on a given day, THEN THE Scheduler SHALL log the failure with timestamp and reason to `logs/app.log`.
5. THE Scheduler SHALL be compatible with macOS launchd so the user can optionally configure a launchd plist for automatic startup.

---

### Requirement 2: CLI Interface

**User Story:** As the user, I want to control the program from the command line with clear commands, so that I can run, test, and debug each phase independently.

#### Acceptance Criteria

1. THE Pipeline SHALL expose the following CLI commands via `python -m startup_digest`: `run-now`, `scrape-only`, `summarize-only`, `send-test-email`, `schedule`.
2. WHEN `run-now` is invoked, THE Pipeline SHALL execute the full collection, deduplication, summarization, rendering, and email-sending flow.
3. WHEN `scrape-only` is invoked, THE Pipeline SHALL execute only the collection and deduplication steps without summarization or email sending.
4. WHEN `summarize-only` is invoked, THE Pipeline SHALL execute only the summarization step on records already stored in the Database without re-collecting.
5. WHEN `send-test-email` is invoked, THE Emailer SHALL send the most recently rendered Digest HTML to `EMAIL_TO` without running the collection pipeline.
6. IF `send-test-email` is invoked and no previously rendered Digest HTML exists, THEN THE Emailer SHALL generate a minimal test Digest and send it.

---

### Requirement 3: Configuration and Environment

**User Story:** As the user, I want all secrets and tuneable parameters in a `.env` file, so that I can configure the program without changing source code.

#### Acceptance Criteria

1. THE Config SHALL load all settings from a `.env` file at startup using `python-dotenv`.
2. THE Config SHALL expose the following variables: `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `EMAIL_TO`, `EMAIL_SUBJECT_PREFIX`, `TIMEZONE`, `SEND_HOUR`, `SEND_MINUTE`, `DATABASE_PATH`, `CRUNCHBASE_API_KEY`, `EMAIL_MODE`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `DRY_RUN`, `ENABLE_YC`, `ENABLE_TECHCRUNCH`, `ENABLE_CRUNCHBASE`, `ENABLE_GITHUB`, `ENABLE_VCBACKED`, `REQUEST_DELAY_SECONDS`, `MAX_PAGES_PER_SOURCE`.
3. WHEN `CRUNCHBASE_API_KEY` is empty or absent, THE Crunchbase_Client SHALL be skipped gracefully and the funding stage SHALL be recorded as `"Unknown"`.
4. WHERE a `config.yaml` file is present, THE Config SHALL load GitHub source definitions (`github_sources` list) from it.
5. THE Config SHALL provide a `.env.example` file in the project root listing all variables with empty or default values.
6. WHEN `DRY_RUN=true`, THE Pipeline SHALL save the rendered Digest HTML to `output/` and SHALL NOT send any email.

---

### Requirement 4: YC Jobs Collector

**User Story:** As the user, I want to collect open job postings from YC startups, so that I can discover relevant roles at venture-backed early-stage companies.

#### Acceptance Criteria

1. WHEN `ENABLE_YC=true`, THE Collector for YC SHALL fetch job listings from the YC startup jobs board using HTTP requests and HTML parsing.
2. THE YC Collector SHALL collect for each job: company name, role title, job URL, apply URL, location, remote/hybrid/on-site indicator, employment type, salary (if visible), equity (if visible), job description text, company page URL, and YC batch (if visible).
3. THE YC Collector SHALL filter results to roles matching at least one of the following keywords (case-insensitive): `data`, `analytics`, `AI`, `machine learning`, `LLM`, `product`, `operations`, `growth`, `business operations`, `strategy`, `business intelligence`, `data scientist`, `product analyst`, `analytics engineer`.
4. THE YC Collector SHALL record `source = "YC"` on every collected Job_Posting.
5. THE YC Collector SHALL respect `REQUEST_DELAY_SECONDS` between HTTP requests.
6. THE YC Collector SHALL NOT fetch pages behind login or bypass CAPTCHA.
7. IF the YC Collector encounters an HTTP error or parsing failure, THEN THE YC Collector SHALL log the error and return whatever results were collected before the failure, allowing the Pipeline to continue.
8. THE YC Collector SHALL cache raw HTML responses for the current calendar day to avoid redundant requests within the same run.

---

### Requirement 5: TechCrunch Collector

**User Story:** As the user, I want to collect recent startup funding news from TechCrunch, so that I can enrich job listings with funding context and discover recently funded companies.

#### Acceptance Criteria

1. WHEN `ENABLE_TECHCRUNCH=true`, THE Collector for TechCrunch SHALL fetch recent articles using the TechCrunch RSS feed or public HTML, without bypassing paywalls or login.
2. THE TechCrunch Collector SHALL collect for each article: company name (if extractable), article title, article URL, publication date, funding round/amount/investors (if mentioned), industry/category, and a short article summary.
3. THE TechCrunch Collector SHALL record `source = "TechCrunch"` on every collected Funding_Event.
4. IF the TechCrunch Collector encounters an HTTP error or parsing failure, THEN THE TechCrunch Collector SHALL log the error and return whatever results were collected before the failure.
5. THE TechCrunch Collector SHALL respect `REQUEST_DELAY_SECONDS` between HTTP requests.
6. THE TechCrunch Collector SHALL cache raw feed/HTML responses for the current calendar day.

---

### Requirement 6: Crunchbase Collector

**User Story:** As the user, I want to enrich company records with structured funding data from Crunchbase, so that the newsletter contains accurate and complete funding information.

#### Acceptance Criteria

1. WHEN `ENABLE_CRUNCHBASE=true` AND `CRUNCHBASE_API_KEY` is non-empty, THE Crunchbase_Client SHALL query the Crunchbase API using only the official REST API (no HTML scraping).
2. THE Crunchbase_Client SHALL collect for each company: company name, website, headquarters, industry, funding stage, last funding date, last funding amount, total funding, investors, description, and Crunchbase URL.
3. WHEN `CRUNCHBASE_API_KEY` is absent or empty, THE Crunchbase_Client SHALL skip all API calls and return an empty result set without raising an error.
4. IF the Crunchbase API returns an error response for a specific company lookup, THEN THE Crunchbase_Client SHALL log the error, record the funding stage as `"Unknown"` for that company, and continue processing remaining companies.
5. THE Crunchbase_Client SHALL respect `REQUEST_DELAY_SECONDS` between API calls.

---

### Requirement 7: GitHub Jobs Collector

**User Story:** As the user, I want to collect job listings from GitHub-hosted job list repositories, so that I can discover new grad and internship opportunities at startups.

#### Acceptance Criteria

1. WHEN `ENABLE_GITHUB=true`, THE Collector for GitHub SHALL fetch repository content using the GitHub REST API exclusively (no browser or HTML scraping).
2. THE GitHub Collector SHALL read the list of sources from the `github_sources` configuration in `config.yaml`, where each source specifies `name`, `owner`, `repo`, and `path`.
3. THE GitHub Collector SHALL parse markdown tables in the fetched file content and extract: company name, role title, location, application link, date added, sponsorship/visa info, and notes.
4. THE GitHub Collector SHALL skip rows in markdown tables that are missing both a company name and an application link.
5. THE GitHub Collector SHALL record `source = "GitHub"` (or the `name` field from the source config) on every collected Job_Posting.
6. IF the GitHub REST API returns an error for a specific repository, THEN THE GitHub Collector SHALL log the error and continue with remaining configured sources.
7. THE GitHub Collector SHALL respect `REQUEST_DELAY_SECONDS` between API requests.

---

### Requirement 8: VCBacked Collector

**User Story:** As the user, I want to collect recently funded startup information from VCBacked, so that I can discover companies with recent funding that may have open roles.

#### Acceptance Criteria

1. WHEN `ENABLE_VCBACKED=true`, THE Collector for VCBacked SHALL fetch recently funded company data from the VCBacked website using HTTP requests and HTML parsing.
2. THE VCBacked Collector SHALL collect for each company: company name, website, industry, city/country, funding round, funding amount, funding date, investors, and source URL.
3. THE VCBacked Collector SHALL record `source = "VCBacked"` on every collected Funding_Event.
4. THE VCBacked Collector SHALL NOT fetch pages behind login or bypass CAPTCHA.
5. IF the VCBacked Collector encounters an HTTP error or parsing failure, THEN THE VCBacked Collector SHALL log the error and return whatever results were collected before the failure.
6. THE VCBacked Collector SHALL respect `REQUEST_DELAY_SECONDS` between HTTP requests.
7. THE VCBacked Collector SHALL cache raw HTML responses for the current calendar day.

---

### Requirement 9: Deduplication

**User Story:** As the user, I want duplicate job postings to be suppressed across runs, so that each newsletter only contains genuinely new listings.

#### Acceptance Criteria

1. THE Deduplicator SHALL compute a `dedupe_key` for each Job_Posting as the concatenation of `normalized_company_name`, `normalized_role_title`, and `normalized_location`, where normalization lowercases, strips punctuation, and collapses whitespace.
2. WHEN a Job_Posting matches an existing Database record by `dedupe_key`, THE Deduplicator SHALL update the `last_seen_date` of the existing record and SHALL NOT include the posting as new in the current Digest.
3. WHEN a Job_Posting matches an existing Database record by exact `apply_url` or exact `source_url`, THE Deduplicator SHALL treat it as a duplicate regardless of `dedupe_key`.
4. WHEN a Job_Posting matches an existing Database record by fuzzy match on `company_name + role_title` with a similarity score above 90%, THE Deduplicator SHALL treat it as a duplicate.
5. WHEN a Job_Posting is identified as new (no duplicate found), THE Deduplicator SHALL record `first_seen_date` as the current date.
6. THE Deduplicator SHALL preserve the earliest `first_seen_date` when a duplicate is detected and SHALL NOT overwrite it.

---

### Requirement 10: Ollama Summarization

**User Story:** As the user, I want job descriptions and funding articles to be summarized into concise bullet points, so that I can quickly assess each opportunity in the newsletter.

#### Acceptance Criteria

1. THE Ollama_Client SHALL send requests to the endpoint `http://localhost:11434/api/chat` (configurable via `OLLAMA_BASE_URL`) using the model specified by `OLLAMA_MODEL` with `stream=false`.
2. THE Summarizer SHALL use three distinct prompts: one for extracting structured fields from messy job descriptions (job extraction prompt), one for summarizing a job description into bullet points (job summary prompt), and one for summarizing a funding/news article (funding/news summary prompt).
3. WHEN the Summarizer calls Ollama_Client, THE Ollama_Client SHALL expect and parse a JSON-only response from the LLM.
4. THE Summarizer SHALL NOT use Ollama for ranking, fit scoring, or application recommendations.
5. IF Ollama_Client returns an error or a non-JSON response, THEN THE Summarizer SHALL log the error, store the raw description text without a summary, and allow the Pipeline to continue.
6. WHEN `ENABLE_TECHCRUNCH=true` OR `ENABLE_VCBACKED=true`, THE Summarizer SHALL apply the funding/news summary prompt to collected articles/funding records.
7. THE Ollama_Client SHALL NOT send any data to external APIs or cloud services.

---

### Requirement 11: Database Persistence

**User Story:** As the user, I want all collected data to be persisted in a local SQLite database, so that deduplication works across runs and I can inspect historical data.

#### Acceptance Criteria

1. THE Database SHALL be a SQLite file at the path specified by `DATABASE_PATH` (default: `data/startup_jobs.db`).
2. THE Database SHALL contain the following tables: `job_postings`, `companies`, `funding_events`, `digest_runs`.
3. THE `job_postings` table SHALL store: id, dedupe_key, company_name, role_title, location, remote_policy, source, apply_url, source_url, job_description, summary_bullets, salary, equity, yc_batch, employment_type, first_seen_date, last_seen_date, is_new.
4. THE `companies` table SHALL store: id, name, website, headquarters, industry, funding_stage, last_funding_date, last_funding_amount, total_funding, investors, description, crunchbase_url, yc_batch.
5. THE `funding_events` table SHALL store: id, company_id, source, article_title, article_url, publication_date, funding_round, funding_amount, investors, summary, created_at.
6. THE `digest_runs` table SHALL store: id, run_date, total_jobs_found, new_jobs_count, sources_used, email_sent, html_path, error_log, created_at.
7. WHEN the Database file does not exist at startup, THE Pipeline SHALL create it and initialize all tables automatically.

---

### Requirement 12: Email Rendering

**User Story:** As the user, I want to receive a well-formatted HTML email newsletter with clearly structured sections, so that I can read job listings efficiently.

#### Acceptance Criteria

1. THE Renderer SHALL use a Jinja2 HTML template (`templates/digest.html.j2`) to render the Digest.
2. THE Renderer SHALL produce a Digest with the following sections in order: Summary header, New Startup Jobs, Recently Funded Companies to Watch, Raw Source Counts.
3. THE Renderer SHALL set the email subject to: `{EMAIL_SUBJECT_PREFIX} — {date} — {new_jobs_count} new jobs`.
4. THE Renderer SHALL sort jobs in the following order: new jobs first, then jobs at recently funded companies, then all other jobs.
5. THE Renderer SHALL include for each Job_Posting in the New Startup Jobs section: company name, role title, location, remote/hybrid/on-site policy, source, funding stage, last funding date, investors, salary (if available), summary bullet points, apply link, and source link.
6. THE Renderer SHALL include for each company in the Recently Funded Companies to Watch section: company name, funding round, funding amount, funding date, investors, industry, website, and source article link.
7. THE Renderer SHALL include in the Summary section: count of new jobs found, count of companies with funding data, count of recently funded companies with no jobs found.
8. THE Renderer SHALL include in the Raw Source Counts section: number of items collected per Source.
9. THE Renderer SHALL save the rendered HTML to `output/digest_YYYY-MM-DD.html` on every run regardless of email sending outcome.

---

### Requirement 13: Email Delivery

**User Story:** As the user, I want the newsletter delivered to my email address reliably, with a fallback if sending fails, so that I never miss a digest.

#### Acceptance Criteria

1. WHEN `EMAIL_MODE=smtp`, THE Emailer SHALL send the Digest via SMTP with STARTTLS using `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM`.
2. WHEN `EMAIL_MODE=outlook_mac`, THE Emailer SHALL send the Digest using `osascript` to invoke macOS Outlook via AppleScript.
3. THE Emailer SHALL send the Digest to the address specified by `EMAIL_TO`.
4. WHEN `DRY_RUN=true`, THE Emailer SHALL save the HTML Digest to `output/` and SHALL NOT attempt to send any email.
5. IF the SMTP send fails, THEN THE Emailer SHALL log the error to `logs/app.log` and save the HTML to `output/` as fallback.
6. IF `EMAIL_MODE=outlook_mac` and the AppleScript invocation fails, THEN THE Emailer SHALL log the error to `logs/app.log` and save the HTML to `output/` as fallback.

---

### Requirement 14: Error Isolation and Logging

**User Story:** As the user, I want the pipeline to continue running even if one data source or component fails, so that a partial digest is always produced.

#### Acceptance Criteria

1. WHEN a Collector raises an unhandled exception, THE Pipeline SHALL catch the exception, log it to `logs/app.log` with timestamp and source name, and continue executing remaining Collectors.
2. WHEN the Ollama_Client is unavailable or returns an error, THE Summarizer SHALL log the error and proceed without summaries for affected records.
3. WHEN the Crunchbase API is unavailable, THE Crunchbase_Client SHALL log the error and return empty enrichment results without halting the Pipeline.
4. THE Pipeline SHALL log all errors to `logs/app.log` using structured log entries that include timestamp, severity level, component name, and error message.
5. THE Pipeline SHALL always produce and save a Digest HTML to `output/digest_YYYY-MM-DD.html` even when one or more components fail.
6. THE Pipeline SHALL record the outcome of each run (including errors encountered) in the `digest_runs` table.

---

### Requirement 15: Scraping Ethics and Rate Limiting

**User Story:** As the user, I want the program to behave ethically toward external websites, so that my IP is not blocked and I comply with site policies.

#### Acceptance Criteria

1. THE Collector for each HTTP-based Source SHALL wait at least `REQUEST_DELAY_SECONDS` between consecutive HTTP requests to the same domain.
2. THE Collector for each HTTP-based Source SHALL NOT fetch pages that require login authentication or CAPTCHA solving.
3. THE Collector for each HTTP-based Source SHALL check and respect the `robots.txt` file of the target domain before fetching any URL.
4. THE Pipeline SHALL cache raw HTTP responses (HTML or JSON) for the current calendar day so that repeated runs on the same day do not re-fetch the same URLs.
5. THE Collector for each Source SHALL stop after fetching `MAX_PAGES_PER_SOURCE` pages per run.

---

### Requirement 16: Project Structure and Packaging

**User Story:** As the user, I want the project to be organized in a standard Python package structure, so that it is easy to install, run, and extend.

#### Acceptance Criteria

1. THE Pipeline SHALL be organized in the directory structure: `startup_digest/` package with modules `__init__.py`, `__main__.py`, `config.py`, `models.py`, `db.py`, `pipeline.py`, `scheduler.py`, `emailer.py`, `ollama_client.py`, `render_email.py`, `utils.py`; `sources/` sub-package with `__init__.py`, `base.py`, `yc.py`, `techcrunch.py`, `crunchbase.py`, `github_jobs.py`, `vcbacked.py`; `templates/digest.html.j2`; `data/.gitkeep`; `output/.gitkeep`; `logs/.gitkeep`; `tests/` with `test_dedupe.py`, `test_email_render.py`, `test_ollama_json.py`.
2. THE Pipeline SHALL declare its dependencies in `requirements.txt` including: `requests`, `beautifulsoup4`, `lxml`, `pydantic`, `python-dotenv`, `apscheduler`, `jinja2`, `loguru`, `rapidfuzz`, `pandas`, `pyyaml`.
3. THE Pipeline SHALL provide a `pyproject.toml` for package metadata.
4. THE Pipeline SHALL provide a `README.md` with setup and usage instructions.
5. WHERE a source cannot be parsed with `requests` and `beautifulsoup4`, THE Collector for that Source MAY use `playwright` as an optional dependency.
