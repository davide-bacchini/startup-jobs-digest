"""
models.py — Pydantic v2 data models for the Daily Startup Jobs Digest.

All four domain models are defined here:
  - JobPosting   : a single open role at a startup
  - Company      : metadata about a startup (from Crunchbase / other sources)
  - FundingEvent : a funding round or news article
  - DigestRun    : audit record for one pipeline execution
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel


class JobPosting(BaseModel):
    """Represents a single open role at a startup."""

    dedupe_key: str = ""                # computed before DB insert
    company_name: str
    role_title: str
    location: str = ""
    remote_policy: str = ""            # "remote" | "hybrid" | "on-site" | ""
    source: str                        # "YC" | "TechCrunch" | "GitHub" | "VCBacked" | ...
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
    """Metadata about a startup, sourced primarily from Crunchbase."""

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
    """A funding round or funding-related news article."""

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
    """Audit record for one pipeline execution, stored in digest_runs table."""

    run_date: date
    total_jobs_found: int = 0
    new_jobs_count: int = 0
    sources_used: str = ""             # JSON-serialized list
    email_sent: bool = False
    html_path: str = ""
    error_log: str = ""                # JSON-serialized list of error strings
