"""
render_email.py — Jinja2 HTML email renderer for the Daily Startup Jobs Digest.

Public API
----------
render_digest(jobs, funding_events, companies, run_date, source_counts, config)
    → (subject_line, html_body)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader, TemplateError

from startup_digest.config import Config
from startup_digest.models import Company, FundingEvent, JobPosting
from startup_digest.utils import logger, slugify_date

# ---------------------------------------------------------------------------
# Template environment
# ---------------------------------------------------------------------------

_TEMPLATES_DIR = Path(__file__).parent.parent / "templates"


def _get_jinja_env() -> Environment:
    """Return a Jinja2 Environment pointing at the templates directory."""
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=True,
    )


# ---------------------------------------------------------------------------
# View model helpers
# ---------------------------------------------------------------------------

@dataclass
class JobView:
    """A flat view of a JobPosting enriched with Company metadata for the template."""
    role_title: str
    company_name: str
    location: str
    remote_policy: str
    source: str
    employment_type: str
    yc_batch: str
    salary: str
    equity: str
    apply_url: str
    source_url: str
    summary_bullets: str
    is_new: bool
    funding_stage: str = ""
    last_funding_date: str = ""
    investors: str = ""


@dataclass
class CompanyView:
    """A flat view of a FundingEvent / Company for the funded-companies section."""
    name: str
    funding_round: str
    funding_amount: str
    funding_date: str
    investors: str
    industry: str
    website: str
    article_url: str


import re as _re

_STAGE_EXTRACT_RE = _re.compile(
    r'\b(pre-seed|pre\s+seed|seed|series\s+[a-f]|series[a-f])\b',
    _re.IGNORECASE,
)

def _extract_stage_from_text(text: str) -> str:
    """Extract the funding stage from free text (job description, etc.)."""
    m = _STAGE_EXTRACT_RE.search(text)
    if not m:
        return ""
    raw = m.group(0).strip()
    # Normalise: "series a" → "Series A"
    return _re.sub(r'\s+', ' ', raw).title()


def _make_job_view(job: JobPosting, companies: dict[str, Company]) -> JobView:
    """Merge a JobPosting with its Company metadata into a JobView."""
    company = companies.get(job.company_name)

    # Funding stage: prefer Crunchbase data, fall back to text extraction
    funding_stage = ""
    if company and company.funding_stage and company.funding_stage != "Unknown":
        funding_stage = company.funding_stage
    else:
        # Try to extract from job description (works for HN Jobs, YC, etc.)
        combined = f"{job.job_description} {job.company_name} {job.role_title}"
        funding_stage = _extract_stage_from_text(combined)

    return JobView(
        role_title=job.role_title,
        company_name=job.company_name,
        location=job.location,
        remote_policy=job.remote_policy,
        source=job.source,
        employment_type=job.employment_type,
        yc_batch=job.yc_batch,
        salary=job.salary,
        equity=job.equity,
        apply_url=job.apply_url,
        source_url=job.source_url,
        summary_bullets=job.summary_bullets,
        is_new=job.is_new,
        funding_stage=funding_stage,
        last_funding_date=(
            company.last_funding_date.isoformat()
            if company and company.last_funding_date
            else ""
        ),
        investors=company.investors if company else "",
    )


def _make_company_view(event: FundingEvent, companies: dict[str, Company]) -> CompanyView:
    """Build a CompanyView from a FundingEvent, enriched with Company data."""
    # Try to find a matching Company by scanning article_title for company name
    company: Optional[Company] = None
    for name, c in companies.items():
        if name and name.lower() in event.article_title.lower():
            company = c
            break

    return CompanyView(
        name=company.name if company else event.article_title.split("—")[0].strip(),
        funding_round=event.funding_round,
        funding_amount=event.funding_amount,
        funding_date=event.publication_date.isoformat() if event.publication_date else "",
        investors=event.investors,
        industry=company.industry if company else "",
        website=company.website if company else "",
        article_url=event.article_url,
    )


def _has_recent_funding(job: JobPosting, companies: dict[str, Company]) -> bool:
    """Return True if the job's company has recent funding data."""
    company = companies.get(job.company_name)
    if not company:
        return False
    return bool(company.last_funding_date or company.funding_stage not in ("Unknown", ""))


def _is_bad_apply_url(url: str) -> bool:
    """Return True if the URL is not a valid direct application link."""
    if not url:
        return True
    lower = url.lower()
    # Skip YouTube, LinkedIn company pages, etc.
    bad_patterns = ["youtube.com", "linkedin.com/company", "twitter.com", "facebook.com"]
    if any(pat in lower for pat in bad_patterns):
        return True
    # Skip bare homepages (no meaningful path)
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if not parsed.path or parsed.path == "/":
        return True
    return False


# ---------------------------------------------------------------------------
# Main render function
# ---------------------------------------------------------------------------

def render_digest(
    jobs: list[JobPosting],
    funding_events: list[FundingEvent],
    companies: dict[str, Company],
    run_date: date,
    source_counts: dict[str, int],
    config: Config,
) -> tuple[str, str]:
    """Render the HTML digest email from collected data.

    Sorting order:
      1. New jobs (is_new=True)
      2. Jobs at recently-funded companies
      3. All other jobs

    Also saves the rendered HTML to ``output/digest_YYYY-MM-DD.html``.

    Args:
        jobs:           All collected JobPosting objects.
        funding_events: All collected FundingEvent objects.
        companies:      Dict mapping company name → Company metadata.
        run_date:       The date of this pipeline run.
        source_counts:  Counts of items per source.
        config:         Pipeline configuration.

    Returns:
        ``(subject_line, html_body)``
    """
    # Classify jobs — only include those with valid apply URLs
    all_filtered_jobs = [j for j in jobs if j.apply_url and not _is_bad_apply_url(j.apply_url)]
    
    new_jobs = [_make_job_view(j, companies) for j in all_filtered_jobs if j.is_new]
    funded_jobs = [
        _make_job_view(j, companies)
        for j in all_filtered_jobs
        if not j.is_new and _has_recent_funding(j, companies)
    ]
    other_jobs = [
        _make_job_view(j, companies)
        for j in all_filtered_jobs
        if not j.is_new and not _has_recent_funding(j, companies)
    ]

    # Funded companies section
    funded_companies = [_make_company_view(e, companies) for e in funding_events]

    # Companies with funding data (from companies dict)
    companies_with_funding = sum(
        1 for c in companies.values()
        if c.funding_stage and c.funding_stage != "Unknown"
    )

    # Companies with funding but no matching job postings
    job_company_names = {j.company_name for j in jobs}
    funded_no_jobs_count = sum(
        1 for c in companies.values()
        if c.funding_stage and c.funding_stage != "Unknown"
        and c.name not in job_company_names
    )

    new_jobs_count = len(new_jobs)
    subject_line = (
        f"{config.email_subject_prefix} \u2014 {slugify_date(run_date)} \u2014 {new_jobs_count} new jobs"
    )

    template_context = {
        "subject_line": subject_line,
        "run_date": slugify_date(run_date),
        "new_jobs": new_jobs,
        "funded_jobs": funded_jobs,
        "other_jobs": other_jobs,
        "funded_companies": funded_companies,
        "funded_no_jobs": [],
        "source_counts": source_counts,
        "summary": {
            "new_jobs_count": new_jobs_count,
            "companies_with_funding": companies_with_funding,
            "funded_no_jobs_count": funded_no_jobs_count,
        },
    }

    html_body = ""
    output_path = Path("output") / f"digest_{slugify_date(run_date)}.html"

    try:
        env = _get_jinja_env()
        template = env.get_template("digest.html.j2")
        html_body = template.render(**template_context)
    except TemplateError as exc:
        logger.error(f"[render_email] Jinja2 template error: {exc}")
        html_body = (
            f"<html><body><h1>Render Error</h1>"
            f"<p>Template rendering failed: {exc}</p></body></html>"
        )

    # Always save HTML to output/
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(html_body, encoding="utf-8")
        logger.info(f"[render_email] HTML saved to {output_path}")
    except OSError as exc:
        logger.error(f"[render_email] Failed to save HTML to {output_path}: {exc}")

    return subject_line, html_body
