"""
pipeline.py — Full pipeline orchestration for the Daily Startup Jobs Digest.

Phases (all enabled by default):
  collect    — run all enabled source collectors + deduplication
  enrich     — Crunchbase enrichment for unique company names
  summarize  — Ollama summarization of jobs and funding events
  render     — Jinja2 HTML email rendering
  send       — email delivery

The pipeline is fail-open: exceptions in any phase/collector are caught,
logged, and recorded; a digest is always produced.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Optional

from rapidfuzz import fuzz

from startup_digest import db, ollama_client, utils
from startup_digest.config import Config
from startup_digest.models import Company, DigestRun, FundingEvent, JobPosting
from startup_digest.ollama_client import OllamaError
from startup_digest.utils import logger

ALL_PHASES: set[str] = {"collect", "enrich", "summarize", "render", "send"}

# ---------------------------------------------------------------------------
# Global job filters — USA, tech, junior/graduate only
# ---------------------------------------------------------------------------

# US location indicators
_US_INDICATORS = [
    "us", "usa", "united states", "u.s.", "america",
    # Common US cities/states
    "new york", "nyc", "san francisco", "sf", "bay area", "los angeles", "la",
    "chicago", "boston", "seattle", "austin", "denver", "miami", "atlanta",
    "dallas", "houston", "philadelphia", "dc", "washington", "portland",
    "remote (us", "remote us", "remote - us", "us remote", "usa remote",
    "remote (united states", "california", "texas", "colorado",
    "massachusetts", "georgia", "florida", "illinois", "virginia",
    "pennsylvania", "north carolina", "arizona", "ohio", "michigan",
    "minnesota", "maryland", "utah", "tennessee", "oregon", "indiana",
    "connecticut", "new jersey", "worldwide",  # worldwide includes US
]

# Seniority levels to EXCLUDE (we want junior/graduate/entry only)
_SENIOR_KEYWORDS = [
    "senior", "staff", "principal", "lead", "director", "head of",
    "vp ", "vice president", "chief", "cto", "cfo", "ceo",
    "manager", "architect", "distinguished", "fellow",
    "10+ years", "8+ years", "7+ years", "6+ years",
]

# Seniority levels to INCLUDE (junior/graduate/entry)
_JUNIOR_KEYWORDS = [
    "junior", "jr", "entry", "graduate", "grad", "new grad",
    "associate", "intern", "early career", "0-2", "1-3",
    "entry-level", "entry level",
]

# Tech role keywords (must contain at least one)
_TECH_ROLE_KEYWORDS = [
    "engineer", "developer", "software", "data", "machine learning",
    "ml", "ai ", "artificial intelligence", "devops", "sre",
    "frontend", "backend", "full-stack", "fullstack", "full stack",
    "ios", "android", "mobile", "cloud", "infrastructure",
    "platform", "security", "cyber", "product manager", "product analyst",
    "analytics", "scientist", "researcher", "quant", "qa", "test",
    "design", "ux", "ui", "growth", "technical",
]

# Generic/vague role titles to EXCLUDE
_VAGUE_TITLES = [
    "see description", "multiple roles", "various", "unknown role",
    "full time", "full-time", "part time", "location:",
]


def _is_us_location(job: JobPosting) -> bool:
    """Return True if the job location appears to be in the USA."""
    combined = f"{job.location} {job.remote_policy} {job.job_description[:200]}".lower()
    
    # Explicit non-US countries/cities → exclude
    non_us = [
        "denmark", "copenhagen", "aarhus", "sweden", "germany", "berlin",
        "uk", "london", "france", "paris", "spain", "italy", "brazil",
        "mexico", "uruguay", "argentina", "india", "singapore", "japan",
        "australia", "canada", "toronto", "vancouver", "montreal",
        "netherlands", "amsterdam", "poland", "ireland", "dublin",
        "portugal", "czech", "austria", "switzerland", "belgium",
        "norway", "finland", "israel", "south korea", "china",
    ]
    if any(loc in combined for loc in non_us):
        return False
    
    # Must mention US or be "worldwide" / "remote" without country restriction
    return any(ind in combined for ind in _US_INDICATORS)


def _is_junior_level(job: JobPosting) -> bool:
    """Return True if the job appears to be junior/graduate level."""
    combined = f"{job.role_title} {job.job_description[:300]}".lower()
    
    # If it explicitly mentions senior levels, exclude
    if any(kw in combined for kw in _SENIOR_KEYWORDS):
        return False
    
    # If it explicitly mentions junior/entry/grad, include
    if any(kw in combined for kw in _JUNIOR_KEYWORDS):
        return True
    
    # If no level is specified, include (many startups don't specify level)
    return True


def _is_tech_role(job: JobPosting) -> bool:
    """Return True if the role is a tech role."""
    combined = f"{job.role_title} {job.employment_type}".lower()
    return any(kw in combined for kw in _TECH_ROLE_KEYWORDS)


def _has_specific_title(job: JobPosting) -> bool:
    """Return True if the role title is specific (not vague/generic)."""
    title_lower = job.role_title.lower().strip()
    if not title_lower or len(title_lower) < 5:
        return False
    if any(vague in title_lower for vague in _VAGUE_TITLES):
        return False
    # Skip titles that start with $ or numbers (compensation info, not role)
    if title_lower[0] in "$0123456789":
        return False
    # Skip titles that look like compensation info
    if any(kw in title_lower for kw in ["equity", "salary", "k+", "k -"]):
        return False
    return True


def _passes_global_filters(job: JobPosting) -> bool:
    """Return True if the job passes all global filters."""
    if not _has_specific_title(job):
        return False
    if not _is_tech_role(job):
        return False
    if not _is_us_location(job):
        return False
    if not _is_junior_level(job):
        return False
    return True

# ---------------------------------------------------------------------------
# Prompt builders (Task 15.1)
# ---------------------------------------------------------------------------

def _build_job_extraction_prompt(job: JobPosting) -> str:
    """Build a structured field-extraction prompt for a job description."""
    return (
        "Extract structured information from the following job description. "
        "Return a JSON object with keys: role_title, company_name, location, "
        "remote_policy, employment_type, salary, equity, yc_batch.\n\n"
        f"Job description:\n{job.job_description[:3000]}"
    )


def _build_job_summary_prompt(job: JobPosting) -> str:
    """Build a bullet-point summary prompt for a job posting."""
    return (
        "Summarize the following job posting as 3-5 concise bullet points "
        "focusing on: role responsibilities, required skills, compensation, "
        "and company stage. Return a JSON object with a single key 'bullets' "
        "whose value is a newline-separated string of bullet points starting with '•'.\n\n"
        f"Company: {job.company_name}\n"
        f"Role: {job.role_title}\n"
        f"Location: {job.location}\n"
        f"Description:\n{job.job_description[:2000]}"
    )


def _build_funding_summary_prompt(event: FundingEvent) -> str:
    """Build a summary prompt for a funding/news article."""
    return (
        "Summarize the following funding news in 2-3 concise sentences. "
        "Return a JSON object with a single key 'summary' containing the summary text.\n\n"
        f"Title: {event.article_title}\n"
        f"Round: {event.funding_round}\n"
        f"Amount: {event.funding_amount}\n"
        f"Investors: {event.investors}\n"
        f"Details: {event.summary[:1000]}"
    )


# ---------------------------------------------------------------------------
# Summarization helpers (Task 15.2 / 15.3)
# ---------------------------------------------------------------------------

def summarize_jobs(jobs: list[JobPosting], config: Config) -> list[JobPosting]:
    """Summarize each JobPosting that lacks summary_bullets via Ollama.

    On OllamaError, logs the error and leaves summary_bullets as-is.
    Never uses Ollama for ranking or scoring.

    Args:
        jobs:   List of JobPosting objects to summarize.
        config: Pipeline config (provides ollama_base_url and ollama_model).

    Returns:
        The same list with summary_bullets populated where possible.
    """
    for job in jobs:
        if job.summary_bullets:
            continue  # Already summarized
        if not job.job_description:
            continue  # Nothing to summarize

        try:
            result = ollama_client.chat_json(
                prompt=_build_job_summary_prompt(job),
                system="You are a concise technical recruiter assistant. Respond only with valid JSON.",
                model=config.ollama_model,
                base_url=config.ollama_base_url,
            )
            bullets = result.get("bullets", "")
            if bullets:
                job.summary_bullets = bullets
        except OllamaError as exc:
            logger.warning(f"[pipeline] Ollama error summarizing job '{job.role_title}': {exc}")
        except Exception as exc:
            logger.error(f"[pipeline] Unexpected error summarizing job '{job.role_title}': {exc}")

    return jobs


def summarize_funding(events: list[FundingEvent], config: Config) -> list[FundingEvent]:
    """Summarize each FundingEvent that lacks a summary via Ollama.

    Args:
        events: List of FundingEvent objects to summarize.
        config: Pipeline config.

    Returns:
        The same list with summary populated where possible.
    """
    for event in events:
        if event.summary and len(event.summary) > 50:
            continue  # Already has a meaningful summary

        try:
            result = ollama_client.chat_json(
                prompt=_build_funding_summary_prompt(event),
                system="You are a financial news summarizer. Respond only with valid JSON.",
                model=config.ollama_model,
                base_url=config.ollama_base_url,
            )
            summary = result.get("summary", "")
            if summary:
                event.summary = summary
        except OllamaError as exc:
            logger.warning(
                f"[pipeline] Ollama error summarizing funding event '{event.article_title}': {exc}"
            )
        except Exception as exc:
            logger.error(
                f"[pipeline] Unexpected error summarizing funding event '{event.article_title}': {exc}"
            )

    return events


# ---------------------------------------------------------------------------
# Deduplication helpers
# ---------------------------------------------------------------------------

def _is_duplicate(
    job: JobPosting,
    existing_keys: set[str],
    existing_urls: set[str],
    existing_name_role_pairs: list[tuple[str, str]],
) -> bool:
    """Three-pass duplicate detection.

    Pass 1: exact dedupe_key match
    Pass 2: exact apply_url or source_url match
    Pass 3: fuzzy company+role match (rapidfuzz token_set_ratio >= 90)
    """
    # Pass 1 — dedupe_key
    if job.dedupe_key and job.dedupe_key in existing_keys:
        return True

    # Pass 2 — URL
    if job.apply_url and job.apply_url in existing_urls:
        return True
    if job.source_url and job.source_url in existing_urls:
        return True

    # Pass 3 — fuzzy match
    candidate = f"{job.company_name} {job.role_title}"
    for existing_company, existing_role in existing_name_role_pairs:
        existing = f"{existing_company} {existing_role}"
        if fuzz.token_set_ratio(candidate, existing) >= 90:
            return True

    return False


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_pipeline(
    config: Config,
    conn: sqlite3.Connection,
    phases: set[str] = ALL_PHASES,
) -> DigestRun:
    """Execute the digest pipeline for the given phases.

    Args:
        config: Populated Config instance.
        conn:   Open SQLite connection (from db.init_db).
        phases: Subset of ALL_PHASES to execute.

    Returns:
        A DigestRun record (also written to the database).
    """
    today = date.today()
    errors: list[str] = []
    all_jobs: list[JobPosting] = []
    all_funding: list[FundingEvent] = []
    companies: dict[str, Company] = {}
    html_path = ""
    email_sent = False
    subject_line = ""
    html_body = ""

    # ── Phase 1: COLLECTION + DEDUPLICATION ──────────────────────────────────
    if "collect" in phases:
        existing_keys = db.get_existing_dedupe_keys(conn)
        existing_urls = db.get_existing_urls(conn)
        existing_names = db.get_all_company_names(conn)
        # Build (company, role) pairs for fuzzy matching
        existing_name_role_pairs: list[tuple[str, str]] = [
            (j.company_name, j.role_title)
            for j in db.get_recent_jobs(conn, limit=2000)
        ]

        collectors = _build_collectors(config)

        for collector in collectors:
            try:
                jobs, funding = collector.collect()
            except Exception as exc:
                msg = f"Collector {collector.source_name} failed: {exc}"
                logger.error(f"[pipeline] {msg}")
                errors.append(msg)
                continue

            # Deduplication + filtering + DB upsert for jobs
            for job in jobs:
                # Apply global filters: USA, tech, junior/graduate, specific title
                if not _passes_global_filters(job):
                    continue
                    
                job.dedupe_key = utils.compute_dedupe_key(
                    job.company_name, job.role_title, job.location
                )
                is_dup = _is_duplicate(job, existing_keys, existing_urls, existing_name_role_pairs)
                if is_dup:
                    job.is_new = False
                    job.first_seen_date = today
                    job.last_seen_date = today
                else:
                    job.is_new = True
                    job.first_seen_date = today
                    job.last_seen_date = today

                try:
                    row_id, inserted = db.upsert_job(conn, job)
                    if inserted:
                        existing_keys.add(job.dedupe_key)
                        if job.apply_url:
                            existing_urls.add(job.apply_url)
                        if job.source_url:
                            existing_urls.add(job.source_url)
                        existing_name_role_pairs.append((job.company_name, job.role_title))
                except Exception as exc:
                    msg = f"DB upsert failed for job '{job.role_title}': {exc}"
                    logger.error(f"[pipeline] {msg}")
                    errors.append(msg)

                all_jobs.append(job)

            # Filter funding events too (only insert those with valid sources)
            all_funding.extend(funding)

        # Store funding events
        for event in all_funding:
            try:
                db.insert_funding_event(conn, event)
            except Exception as exc:
                logger.warning(f"[pipeline] Failed to store funding event: {exc}")

    # ── Phase 2: ENRICHMENT ───────────────────────────────────────────────────
    if "enrich" in phases and config.enable_crunchbase and config.crunchbase_api_key:
        from startup_digest.sources.crunchbase import CrunchbaseCollector
        unique_company_names = list({j.company_name for j in all_jobs if j.company_name})
        try:
            cb = CrunchbaseCollector(config)
            enriched_companies, enriched_funding = cb.enrich(unique_company_names)
            for company in enriched_companies:
                try:
                    db.upsert_company(conn, company)
                    companies[company.name] = company
                except Exception as exc:
                    logger.warning(f"[pipeline] Failed to store company '{company.name}': {exc}")
            all_funding.extend(enriched_funding)
        except Exception as exc:
            msg = f"Crunchbase enrichment failed: {exc}"
            logger.error(f"[pipeline] {msg}")
            errors.append(msg)

    # ── Phase 3: SUMMARIZATION ────────────────────────────────────────────────
    if "summarize" in phases:
        # If collect was skipped, load recent jobs from DB
        if "collect" not in phases:
            all_jobs = db.get_recent_jobs(conn, limit=500)
            all_funding = db.get_recent_funding_events(conn, days=7)

        try:
            all_jobs = summarize_jobs(all_jobs, config)
        except Exception as exc:
            msg = f"Job summarization failed: {exc}"
            logger.error(f"[pipeline] {msg}")
            errors.append(msg)

        try:
            all_funding = summarize_funding(all_funding, config)
        except Exception as exc:
            msg = f"Funding summarization failed: {exc}"
            logger.error(f"[pipeline] {msg}")
            errors.append(msg)

    # ── Phase 4: RENDERING ────────────────────────────────────────────────────
    if "render" in phases:
        from startup_digest.render_email import render_digest

        # If neither collect nor summarize ran, load jobs from DB
        if "collect" not in phases and "summarize" not in phases:
            all_jobs = db.get_recent_jobs(conn, limit=500)
            all_funding = db.get_recent_funding_events(conn, days=7)

        # Compute source counts
        source_counts: dict[str, int] = {}
        for job in all_jobs:
            source_counts[job.source] = source_counts.get(job.source, 0) + 1
        for event in all_funding:
            key = f"{event.source} (funding)"
            source_counts[key] = source_counts.get(key, 0) + 1

        try:
            subject_line, html_body = render_digest(
                jobs=all_jobs,
                funding_events=all_funding,
                companies=companies,
                run_date=today,
                source_counts=source_counts,
                config=config,
            )
            html_path = str(Path("output") / f"digest_{today.isoformat()}.html")
        except Exception as exc:
            msg = f"Rendering failed: {exc}"
            logger.error(f"[pipeline] {msg}")
            errors.append(msg)
            # Write minimal fallback HTML
            html_path = str(Path("output") / f"digest_{today.isoformat()}.html")
            _write_fallback_html(html_path, msg)

    # ── Phase 5: DELIVERY ─────────────────────────────────────────────────────
    if "send" in phases:
        # For send-test-email: load last rendered HTML if no html_body
        if not html_body:
            html_body, html_path = _load_last_digest_html(today)

        if config.dry_run:
            logger.info("[pipeline] DRY RUN — skipping email send, HTML saved to output/")
        elif html_body:
            from startup_digest.emailer import EmailDeliveryError, get_emailer
            try:
                emailer = get_emailer(config)
                emailer.send(
                    subject=subject_line or f"Startup Jobs Digest — {today.isoformat()}",
                    html_body=html_body,
                    to=config.email_to,
                )
                email_sent = True
                logger.info(f"[pipeline] Email sent to {config.email_to}")
            except EmailDeliveryError as exc:
                msg = f"Email delivery failed: {exc}"
                logger.error(f"[pipeline] {msg}")
                errors.append(msg)
            except Exception as exc:
                msg = f"Unexpected email error: {exc}"
                logger.error(f"[pipeline] {msg}")
                errors.append(msg)

    # ── Record run ────────────────────────────────────────────────────────────
    new_jobs = [j for j in all_jobs if j.is_new]
    sources_used = list({j.source for j in all_jobs} | {e.source for e in all_funding})

    run = DigestRun(
        run_date=today,
        total_jobs_found=len(all_jobs),
        new_jobs_count=len(new_jobs),
        sources_used=json.dumps(sources_used),
        email_sent=email_sent,
        html_path=html_path,
        error_log=json.dumps(errors),
    )

    try:
        db.record_digest_run(conn, run)
    except Exception as exc:
        logger.error(f"[pipeline] Failed to record digest run: {exc}")

    return run


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_collectors(config: Config):
    """Instantiate enabled source collectors based on feature flags."""
    from startup_digest.sources.yc import YCCollector
    from startup_digest.sources.techcrunch import TechCrunchCollector
    from startup_digest.sources.hnjobs import HNJobsCollector
    from startup_digest.sources.techstartups_funding import TechStartupsFundingCollector
    from startup_digest.sources.remotive import RemotiveCollector
    from startup_digest.sources.thehub import TheHubCollector

    collectors = []
    if config.enable_yc:
        collectors.append(YCCollector(config))
    if config.enable_techcrunch:
        collectors.append(TechCrunchCollector(config))
    if config.enable_github:
        collectors.append(HNJobsCollector(config))
    if config.enable_vcbacked:
        collectors.append(TechStartupsFundingCollector(config))
    # Always-on new sources (no flag needed — they're fast and free)
    collectors.append(RemotiveCollector(config))
    collectors.append(TheHubCollector(config))
    return collectors


def _write_fallback_html(path: str, error_msg: str) -> None:
    """Write a minimal error HTML to *path*."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        f"<html><body><h1>Digest Error</h1><p>{error_msg}</p></body></html>",
        encoding="utf-8",
    )


def _load_last_digest_html(today: date) -> tuple[str, str]:
    """Load the most recently rendered digest HTML from output/.

    Falls back to a minimal digest HTML if no file exists.
    """
    output_dir = Path("output")
    # Try today's file first, then most recent
    today_file = output_dir / f"digest_{today.isoformat()}.html"
    if today_file.exists():
        return today_file.read_text(encoding="utf-8"), str(today_file)

    html_files = sorted(output_dir.glob("digest_*.html"), reverse=True)
    if html_files:
        path = html_files[0]
        return path.read_text(encoding="utf-8"), str(path)

    # Generate minimal digest
    minimal = (
        f"<html><body><h1>Startup Jobs Digest — {today.isoformat()}</h1>"
        "<p>No digest available. Run <code>python -m startup_digest run-now</code> first.</p>"
        "</body></html>"
    )
    fallback_path = str(today_file)
    _write_fallback_html(fallback_path, "No previous digest found.")
    return minimal, fallback_path
