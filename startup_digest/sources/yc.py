"""
sources/yc.py — YC Jobs Collector.

Uses the public YC API (api.ycombinator.com/v0.1/companies) to find
hiring YC startups, then scrapes their individual job pages on
ycombinator.com to get specific roles with direct apply links.

Filters for early-stage startups (team size < 200, proxy for Series A-C).
"""

from __future__ import annotations

import re
import time
from typing import Optional

import requests
from bs4 import BeautifulSoup

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest import utils
from startup_digest.utils import logger

_API_URL = "https://api.ycombinator.com/v0.1/companies"
_BASE_URL = "https://www.ycombinator.com"

# Max team size to be considered early-stage (Series A-C proxy)
_MAX_TEAM_SIZE = 150
_MIN_TEAM_SIZE = 5  # Skip pre-seed / solo founders

# Job board URL patterns that indicate a direct apply link
_APPLY_PATTERNS = [
    "greenhouse.io", "grnh.se", "lever.co", "ashbyhq.com", "workday",
    "jobs.", "boards.", "apply.", "job-boards.", "smartrecruiters",
    "bamboohr", "wellfound.com", "angel.co",
]

# Keywords to filter roles
YC_KEYWORDS: list[str] = [
    "data", "analytics", "ai", "machine learning", "llm", "product",
    "operations", "growth", "business operations", "strategy",
    "business intelligence", "data scientist", "product analyst",
    "analytics engineer",
]


def _matches_keyword(role_title: str) -> bool:
    """Return True if role_title contains at least one keyword."""
    lower = role_title.lower()
    return any(kw in lower for kw in YC_KEYWORDS)


class YCCollector(BaseCollector):
    """Collects job postings from YC startups using the public API + page scraping."""

    source_name: str = "YC"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        jobs: list[JobPosting] = []
        try:
            jobs = self._collect_jobs()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Unhandled error: {exc}")
        return jobs, []

    def _collect_jobs(self) -> list[JobPosting]:
        """Fetch hiring YC companies and their job listings."""
        jobs: list[JobPosting] = []
        pages_to_fetch = min(self.config.max_pages_per_source, 5)

        for page in range(1, pages_to_fetch + 1):
            try:
                companies = self._fetch_companies_page(page)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Error fetching page {page}: {exc}")
                break

            # Filter for early-stage (team 5-150 = likely Series A-C)
            early_stage = [c for c in companies 
                          if _MIN_TEAM_SIZE <= c.get("teamSize", 0) <= _MAX_TEAM_SIZE]

            for company in early_stage:
                try:
                    company_jobs = self._fetch_company_jobs(company)
                    jobs.extend(company_jobs)
                except Exception as exc:
                    logger.warning(f"[{self.source_name}] Error fetching jobs for {company.get('name')}: {exc}")

                time.sleep(self.config.request_delay_seconds)

                if len(jobs) >= 20:  # Cap at 20 jobs per run
                    return jobs

        logger.info(f"[{self.source_name}] Collected {len(jobs)} jobs from YC startups")
        return jobs

    def _fetch_companies_page(self, page: int) -> list[dict]:
        """Fetch one page of hiring companies from the YC API."""
        resp = requests.get(
            _API_URL,
            params={"page": page, "isHiring": "true"},
            headers={"User-Agent": "startup-digest/0.1"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("companies", [])

    def _fetch_company_jobs(self, company: dict) -> list[JobPosting]:
        """Scrape job listings from a YC company's jobs page."""
        slug = company.get("slug", "")
        if not slug:
            return []

        jobs_url = f"{_BASE_URL}/companies/{slug}/jobs"
        html = self._fetch_page(jobs_url)
        if not html:
            return []

        soup = BeautifulSoup(html, "lxml")
        # Find job links like /companies/{slug}/jobs/{id}-{title}
        job_links = soup.select(f'a[href*="/companies/{slug}/jobs/"]')
        # Dedupe by href
        seen_hrefs = set()
        unique_links = []
        for a in job_links:
            href = a.get("href", "")
            if href and href not in seen_hrefs and "/jobs/" in href and href != f"/companies/{slug}/jobs":
                seen_hrefs.add(href)
                unique_links.append(a)

        jobs: list[JobPosting] = []
        for link in unique_links[:5]:  # Max 5 jobs per company
            href = link.get("href", "")
            role_title = link.get_text(strip=True)

            if not role_title:
                continue

            # Apply keyword filter
            if not _matches_keyword(role_title):
                continue

            # Fetch the individual job page to get apply link
            job_page_url = f"{_BASE_URL}{href}" if href.startswith("/") else href
            apply_url = self._get_apply_url(job_page_url)

            company_name = company.get("name", "")
            batch = company.get("batch", "")
            team_size = company.get("teamSize", 0)

            # Infer funding stage from team size
            if team_size <= 10:
                funding_stage = "Seed/Pre-Seed"
            elif team_size <= 50:
                funding_stage = "Series A"
            elif team_size <= 150:
                funding_stage = "Series B"
            else:
                funding_stage = "Series C"

            location = ", ".join(company.get("locations", []))
            remote_policy = ""
            regions = company.get("regions", [])
            if any("Remote" in r for r in regions):
                remote_policy = "remote"
            elif location:
                remote_policy = "on-site"

            jobs.append(JobPosting(
                company_name=company_name,
                role_title=role_title,
                location=location,
                remote_policy=remote_policy,
                source=self.source_name,
                apply_url=apply_url or job_page_url,
                source_url=job_page_url,
                job_description=f"[{funding_stage}] [YC {batch}] {company.get('oneLiner', '')}",
                yc_batch=batch,
            ))

            time.sleep(self.config.request_delay_seconds * 0.5)

        return jobs

    def _get_apply_url(self, job_page_url: str) -> str:
        """Fetch a job page and extract the direct apply link (Greenhouse, Lever, etc.)."""
        html = self._fetch_page(job_page_url)
        if not html:
            return ""

        soup = BeautifulSoup(html, "lxml")
        # Look for external links that are job boards
        for a in soup.select("a[href]"):
            href = a.get("href", "")
            if href.startswith("http"):
                href_lower = href.lower()
                if any(pat in href_lower for pat in _APPLY_PATTERNS):
                    return href

        return ""

    def _fetch_page(self, url: str) -> Optional[str]:
        """Fetch a page with caching."""
        cached = utils.get_cached_response(url)
        if cached is not None:
            return cached.text

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "startup-digest/0.1"},
                timeout=15,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.debug(f"[{self.source_name}] Fetch error for {url}: {exc}")
            return None

        utils.cache_response(url, resp.content, "text/html")
        return resp.text
