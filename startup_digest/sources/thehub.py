"""
sources/thehub.py — TheHub.io Job Collector.

Uses TheHub.io public API to fetch startup jobs filtered by funding stage
(Series A, B, C). No API key required.
"""

from __future__ import annotations

import time
from typing import Optional

import requests

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest.utils import logger

_API_URL = "https://thehub.io/api/jobs"


class TheHubCollector(BaseCollector):
    """Collects Series A/B/C startup jobs from TheHub.io."""

    source_name: str = "TheHub"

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
        """Fetch Series A/B/C jobs from TheHub API."""
        all_jobs: list[JobPosting] = []
        pages = min(self.config.max_pages_per_source, 3)

        for page in range(1, pages + 1):
            try:
                resp = requests.get(
                    _API_URL,
                    params={
                        "page": page,
                        "per_page": 20,
                        "funding_stage": "series_a,series_b,series_c",
                    },
                    headers={"User-Agent": "startup-digest/0.1"},
                    timeout=15,
                )
                resp.raise_for_status()
                data = resp.json()
                jobs = data.get("docs", [])

                for j in jobs:
                    posting = self._parse_job(j)
                    if posting:
                        all_jobs.append(posting)

                time.sleep(self.config.request_delay_seconds)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Error on page {page}: {exc}")
                break

        logger.info(f"[{self.source_name}] Collected {len(all_jobs)} Series A-C jobs")
        return all_jobs

    def _parse_job(self, j: dict) -> Optional[JobPosting]:
        """Parse a single TheHub API job into a JobPosting."""
        title = j.get("title", "").strip()
        company_data = j.get("company", {})
        company_name = company_data.get("name", "").strip()
        job_url = j.get("absoluteJobUrl", "")

        if not title or not company_name:
            return None

        # Location
        loc_data = j.get("location", {})
        if isinstance(loc_data, dict):
            location = loc_data.get("address", "") or loc_data.get("locality", "")
        else:
            location = str(loc_data)

        # Remote
        is_remote = j.get("isRemote", False)
        remote_policy = "remote" if is_remote else "on-site"

        # Salary
        salary_range = j.get("salaryRange", {})
        salary = ""
        if salary_range and isinstance(salary_range, dict):
            min_sal = salary_range.get("min", "")
            max_sal = salary_range.get("max", "")
            currency = salary_range.get("currency", "EUR")
            if min_sal and max_sal:
                salary = f"{currency} {min_sal:,}-{max_sal:,}" if isinstance(min_sal, (int, float)) else f"{min_sal}-{max_sal}"
            elif min_sal:
                salary = f"{currency} {min_sal}+"
        if not salary:
            sal_text = j.get("salary", "")
            if sal_text and sal_text != "competitive":
                salary = sal_text

        # Funding stage from company
        funding_stage = company_data.get("stage", "") or company_data.get("funding_stage", "")
        num_employees = company_data.get("numberOfEmployees", "")

        # Infer stage from employee count if not available
        if not funding_stage and num_employees:
            try:
                n = int(str(num_employees).split("-")[0])
                if n <= 50:
                    funding_stage = "Series A"
                elif n <= 200:
                    funding_stage = "Series B"
                else:
                    funding_stage = "Series C"
            except (ValueError, IndexError):
                pass

        return JobPosting(
            company_name=company_name,
            role_title=title,
            location=location,
            remote_policy=remote_policy,
            source=self.source_name,
            apply_url=job_url,
            source_url=job_url,
            job_description=f"[{funding_stage}] {company_data.get('whatWeDo', '')[:200]}",
            salary=salary,
        )
