"""
sources/hnjobs.py — HN Jobs Collector (nchelluri.github.io/hnjobs/)

Scrapes the "Ask HN: Who is hiring?" monthly thread rendered at
https://nchelluri.github.io/hnjobs/ and filters for posts from
Series A, B, or C startups only.

Each post becomes a JobPosting with all available fields extracted
from the free-text HN comment.
"""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Optional

import requests
from bs4 import BeautifulSoup

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest import utils
from startup_digest.utils import logger

_URL = "https://nchelluri.github.io/hnjobs/"

# Funding stages we want — Series A, B, or C ONLY (no seed, no pre-seed)
_SERIES_RE = re.compile(
    r'\b(series\s+[abc]|series[abc])\b',
    re.IGNORECASE,
)

# Also capture seed/pre-seed for FundingEvent extraction (not job filter)
_STAGE_RE = re.compile(
    r'\b(pre-seed|pre\s+seed|seed|series\s+[a-f]|series[a-f]|growth|late\s+stage)\b',
    re.IGNORECASE,
)

# Salary patterns like $130k–200k, $150,000, €80k
_SALARY_RE = re.compile(
    r'[\$€£][\d,\.]+[kKmM]?\s*[-–—to]+\s*[\$€£]?[\d,\.]+[kKmM]?'
    r'|[\$€£][\d,\.]+[kKmM]',
    re.IGNORECASE,
)

# Remote/onsite/hybrid
_REMOTE_RE = re.compile(r'\bREMOTE\b', re.IGNORECASE)
_ONSITE_RE = re.compile(r'\bONSITE\b', re.IGNORECASE)
_HYBRID_RE = re.compile(r'\bHYBRID\b', re.IGNORECASE)

# URL extractor
_URL_RE = re.compile(r'https?://[^\s<>"\']+')

# Date in post header: "01 Jul 26" or "13 Jul 26 19:03 UTC"
_DATE_RE = re.compile(r'(\d{1,2}\s+\w{3}\s+\d{2,4})')


class HNJobsCollector(BaseCollector):
    """Collects Series A/B/C startup job posts from the HN Who Is Hiring thread."""

    source_name: str = "HN Jobs"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Fetch HN Jobs and return Series A/B/C job postings.

        Returns:
            ``(job_postings, [])``
        """
        jobs: list[JobPosting] = []
        try:
            jobs = self._collect_jobs()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Unhandled error: {exc}")
        return jobs, []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_html(self) -> Optional[str]:
        if not utils.check_robots_txt(_URL):
            logger.warning(f"[{self.source_name}] robots.txt disallows: {_URL}")
            return None

        cached = utils.get_cached_response(_URL)
        if cached is not None:
            return cached.text

        try:
            resp = requests.get(
                _URL,
                headers={"User-Agent": "startup-digest/0.1 (educational project)"},
                timeout=30,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.error(f"[{self.source_name}] HTTP error: {exc}")
            return None

        utils.cache_response(_URL, resp.content, "text/html")
        time.sleep(self.config.request_delay_seconds)
        return resp.text

    def _collect_jobs(self) -> list[JobPosting]:
        html = self._fetch_html()
        if not html:
            return []

        soup = BeautifulSoup(html, "lxml")

        # Page title gives us the month context
        title_el = soup.select_one("h1.title, title")
        page_title = title_el.get_text(strip=True) if title_el else ""

        comments = soup.select("div.content")
        logger.info(f"[{self.source_name}] Found {len(comments)} total posts")

        jobs: list[JobPosting] = []
        for comment in comments:
            try:
                job = self._parse_comment(comment, page_title)
                if job is not None:
                    jobs.append(job)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Failed to parse comment: {exc}")

        logger.info(f"[{self.source_name}] {len(jobs)} Series A/B/C posts found")
        return jobs

    def _parse_comment(self, comment, page_title: str) -> Optional[JobPosting]:
        """Extract a JobPosting from one HN comment div.

        Returns None if the post is not from a Series A/B/C startup.
        """
        text = comment.get_text(separator=" ", strip=True)

        # Filter: only Series A, B, or C
        if not _SERIES_RE.search(text):
            return None

        # ── Extract fields ──────────────────────────────────────────────

        # Company name + role title: usually in the first line as
        # "CompanyName | Role Title | Location | ..."
        # The first line is the bold/strong header of the comment
        first_line = ""
        strong = comment.select_one("strong")
        # The actual job header is the text right after the metadata header
        # Structure: <strong>by <a>username</a></strong> <small>...</small> <br> JOB TEXT
        # Get all text nodes directly under the comment div
        raw_html = str(comment)
        # Find the job text after the last <br/><br/>
        after_meta = re.split(r'<br\s*/?>(?:\s*<br\s*/?>)+', raw_html, maxsplit=1)
        if len(after_meta) > 1:
            job_html = after_meta[1]
            job_soup = BeautifulSoup(job_html, "lxml")
            first_line = job_soup.get_text(separator=" ", strip=True).split("\n")[0].strip()
        else:
            first_line = text[:200]

        # Parse "Company | Role | Location | ..." pattern
        parts = [p.strip() for p in first_line.split("|")]
        company_name = parts[0] if parts else ""
        role_title = parts[1] if len(parts) > 1 else ""
        location_raw = parts[2] if len(parts) > 2 else ""

        # Clean up role_title — if it looks like a URL or is too long, use generic
        if role_title and (role_title.startswith("http") or len(role_title) > 80):
            role_title = ""

        # Clean up location — strip URLs
        if location_raw.startswith("http"):
            location_raw = ""

        # Clean up company name (remove parenthetical funding stage if present)
        company_name = re.sub(r'\s*\([^)]*series\s*[a-f][^)]*\)', '', company_name, flags=re.IGNORECASE).strip()
        company_name = re.sub(r'\s*,\s*series\s*[a-f].*', '', company_name, flags=re.IGNORECASE).strip()

        if not company_name:
            return None

        # Remote policy
        remote_policy = ""
        if _REMOTE_RE.search(text):
            if _ONSITE_RE.search(text) or _HYBRID_RE.search(text):
                remote_policy = "hybrid"
            else:
                remote_policy = "remote"
        elif _ONSITE_RE.search(text):
            remote_policy = "on-site"

        # Location: take from header or extract from text
        location = location_raw
        if not location:
            # Try to find "City, State" or "City, Country" patterns
            loc_match = re.search(r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?,\s+(?:[A-Z]{2}|[A-Z][a-z]+))\b', text)
            if loc_match:
                location = loc_match.group(1)

        # Salary — be more specific: must contain k/K or comma+digits, not just $XM
        salary = ""
        salary_matches = _SALARY_RE.findall(text)
        # Filter out large numbers that are funding amounts (>$10M standalone)
        for sm in salary_matches:
            # Skip if it looks like a funding amount (e.g. "$54M", "$150M")
            if re.match(r'^\$\d+[mM]$', sm.strip()):
                continue
            salary = sm.strip()
            break

        # Funding stage (for metadata)
        stage_match = _SERIES_RE.search(text)
        funding_stage = stage_match.group(0).strip().title() if stage_match else ""

        # Apply URL: prefer links that look like job applications (greenhouse, lever, ashby, etc.)
        # over generic company website links
        apply_url = ""
        all_links = []
        for a in comment.select("a[href]"):
            href = a["href"]
            if href.startswith("http") and "ycombinator.com" not in href and "news.ycombinator" not in href:
                all_links.append(href)

        # Prioritize job-board URLs
        job_board_patterns = [
            "greenhouse.io", "grnh.se", "lever.co", "ashbyhq.com", "workday",
            "jobs.", "careers.", "apply.", "boards.", "job-boards.", "/jobs",
            "/careers", "/apply", "smartrecruiters", "bamboohr",
            "wellfound.com", "angel.co", "/openings", "/positions",
        ]
        # URLs to skip (not apply links)
        skip_patterns = [
            "youtube.com", "twitter.com", "linkedin.com/company",
            "github.com", "medium.com", "blog.", "docs.",
        ]
        
        for link in all_links:
            link_lower = link.lower()
            if any(pat in link_lower for pat in skip_patterns):
                continue
            if any(pat in link_lower for pat in job_board_patterns):
                apply_url = link
                break

        # If no job-board URL found, try links with meaningful paths (not homepages)
        if not apply_url:
            from urllib.parse import urlparse
            for link in all_links:
                link_lower = link.lower()
                if any(pat in link_lower for pat in skip_patterns):
                    continue
                parsed = urlparse(link)
                if parsed.path and parsed.path != "/" and len(parsed.path) > 5:
                    apply_url = link
                    break

        # HN post URL (Original Post link)
        hn_link = comment.select_one("a[href*='news.ycombinator.com/item']")
        source_url = hn_link["href"] if hn_link else _URL

        # Post date
        date_match = _DATE_RE.search(comment.get_text())
        post_date: Optional[date] = None
        if date_match:
            try:
                from datetime import datetime
                post_date = datetime.strptime(date_match.group(1), "%d %b %y").date()
            except ValueError:
                try:
                    post_date = datetime.strptime(date_match.group(1), "%d %b %Y").date()
                except ValueError:
                    pass

        # Job description: full text of the comment body
        job_description = BeautifulSoup(
            re.split(r'<br\s*/?>(?:\s*<br\s*/?>)+', str(comment), maxsplit=1)[-1],
            "lxml"
        ).get_text(separator=" ", strip=True)[:3000]

        # Equity hints
        equity = ""
        equity_match = re.search(r'[\d\.]+\s*[-–]\s*[\d\.]+\s*%\s*equity|equity\s*:?\s*[\d\.]+', text, re.IGNORECASE)
        if equity_match:
            equity = equity_match.group(0).strip()

        return JobPosting(
            company_name=company_name,
            role_title=role_title or "See description",
            location=location,
            remote_policy=remote_policy,
            source=self.source_name,
            apply_url=apply_url,
            source_url=source_url,
            job_description=f"[{funding_stage}] {job_description}",
            salary=salary,
            equity=equity,
            first_seen_date=post_date or date.today(),
            last_seen_date=date.today(),
        )
