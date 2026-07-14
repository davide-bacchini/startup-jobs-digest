"""
sources/remotive.py — Remotive.com Job Collector.

Uses the public Remotive API (remotive.com/api/remote-jobs) to fetch
remote startup jobs. No API key needed.
"""

from __future__ import annotations

import time
from typing import Optional

import requests

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest.utils import logger

_API_URL = "https://remotive.com/api/remote-jobs"


class RemotiveCollector(BaseCollector):
    """Collects remote startup jobs from Remotive.com API."""

    source_name: str = "Remotive"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        jobs: list[JobPosting] = []
        try:
            jobs = self._collect_jobs()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Error: {exc}")
        return jobs, []

    def _collect_jobs(self) -> list[JobPosting]:
        """Fetch jobs from Remotive API."""
        # Fetch software-dev and product categories
        categories = ["software-dev", "product", "data"]
        all_jobs: list[JobPosting] = []

        for category in categories:
            try:
                resp = requests.get(
                    _API_URL,
                    params={"category": category, "limit": 50},
                    headers={"User-Agent": "startup-digest/0.1"},
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()
                jobs = data.get("jobs", [])

                for j in jobs:
                    posting = self._parse_job(j)
                    if posting:
                        all_jobs.append(posting)

                time.sleep(self.config.request_delay_seconds)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Error fetching category {category}: {exc}")

        logger.info(f"[{self.source_name}] Collected {len(all_jobs)} jobs")
        return all_jobs

    def _parse_job(self, j: dict) -> Optional[JobPosting]:
        """Parse a single Remotive API job object into a JobPosting."""
        title = j.get("title", "").strip()
        company = j.get("company_name", "").strip()
        url = j.get("url", "")
        salary = j.get("salary", "")
        location = j.get("candidate_required_location", "Worldwide")
        job_type = j.get("job_type", "")

        if not title or not company:
            return None

        # Skip non-startup companies (very large / generic)
        if not url:
            return None

        return JobPosting(
            company_name=company,
            role_title=title,
            location=location,
            remote_policy="remote",
            source=self.source_name,
            apply_url=url,
            source_url=url,
            job_description=f"[Remote] {job_type}. Tags: {', '.join(j.get('tags', [])[:5])}",
            salary=salary if salary else "",
            employment_type=job_type,
        )
