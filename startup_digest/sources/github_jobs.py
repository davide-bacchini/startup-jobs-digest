"""
sources/github_jobs.py — GitHub-hosted Job List Collector.

Fetches markdown job-list files from GitHub repos via the GitHub REST API
and parses their markdown tables into JobPosting objects.

Sources are configured in config.yaml under github_sources:
  - name:  human-readable label (used as source on JobPosting)
    owner: GitHub org or user
    repo:  repository name
    path:  path to the markdown file (relative to repo root)
"""

from __future__ import annotations

import time
from typing import Any, Optional

import requests

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest import utils
from startup_digest.utils import logger

_GITHUB_API_BASE = "https://api.github.com"


class GitHubJobsCollector(BaseCollector):
    """Collects job postings from GitHub-hosted markdown job lists."""

    source_name: str = "GitHub"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Fetch and parse all configured GitHub job list files.

        Returns:
            ``(job_postings, [])`` — GitHub collector produces no FundingEvents.
        """
        jobs: list[JobPosting] = []

        for source_cfg in self.config.github_sources:
            try:
                source_jobs = self._collect_from_source(source_cfg)
                jobs.extend(source_jobs)
            except Exception as exc:
                owner = source_cfg.get("owner", "?")
                repo = source_cfg.get("repo", "?")
                logger.error(
                    f"[{self.source_name}] Error collecting from {owner}/{repo}: {exc}"
                )
            finally:
                time.sleep(self.config.request_delay_seconds)

        return jobs, []

    def _collect_from_source(self, source_cfg: dict[str, Any]) -> list[JobPosting]:
        """Fetch and parse one GitHub source config entry."""
        name = source_cfg.get("name", self.source_name)
        owner = source_cfg.get("owner", "")
        repo = source_cfg.get("repo", "")
        path = source_cfg.get("path", "")

        if not (owner and repo and path):
            logger.warning(f"[{self.source_name}] Incomplete source config: {source_cfg}")
            return []

        url = f"{_GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}"
        source_url = f"https://github.com/{owner}/{repo}/blob/main/{path}"

        raw_content = self._fetch_raw_content(url)
        if raw_content is None:
            return []

        # Try HTML table first (used by SimplifyJobs and similar repos), then markdown
        rows = _parse_html_table(raw_content)
        if not rows:
            rows = utils.parse_markdown_table(raw_content)

        jobs: list[JobPosting] = []

        for row in rows:
            try:
                job = self._row_to_job(row, name, source_url)
                if job is not None:
                    jobs.append(job)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Failed to parse row {row}: {exc}")

        return jobs

    def _fetch_raw_content(self, url: str) -> Optional[str]:
        """Fetch raw file content from the GitHub API."""
        try:
            resp = requests.get(
                url,
                headers={
                    "Accept": "application/vnd.github.raw",
                    "User-Agent": "startup-digest/0.1 (educational project)",
                },
                timeout=30,
            )
            resp.raise_for_status()
            return resp.text
        except requests.RequestException as exc:
            logger.error(f"[{self.source_name}] HTTP error fetching {url}: {exc}")
            return None

    def _row_to_job(self, row: dict[str, str], source_name: str, source_url: str) -> Optional[JobPosting]:
        """Convert a parsed markdown table row to a JobPosting.

        Skips rows where both company name and application link are empty.
        Column names vary across repos; we try multiple header aliases.
        """
        # Company name — try common column headers
        company_name = (
            row.get("Company", "")
            or row.get("company", "")
            or row.get("Company Name", "")
            or ""
        ).strip()

        # Strip markdown link syntax: [Text](url) → Text
        company_name = _strip_md_link_text(company_name)
        # Also strip "Text (url)" format from HTML table parsing
        company_name = re.sub(r'\s*\(https?://[^\)]+\)', '', company_name).strip()

        # Role title
        role_title = (
            row.get("Role", "")
            or row.get("Position", "")
            or row.get("Title", "")
            or row.get("Job Title", "")
            or ""
        ).strip()
        role_title = _strip_md_link_text(role_title)

        # Application link
        apply_url = (
            row.get("Application/Link", "")
            or row.get("Application", "")
            or row.get("Apply", "")
            or row.get("Link", "")
            or row.get("URL", "")
            or ""
        ).strip()
        # Extract URL from "Text (url)" format produced by _strip_html_tags
        url_match = re.search(r'\(https?://[^\s)]+\)', apply_url)
        if url_match:
            apply_url = url_match.group(0)[1:-1]
        else:
            apply_url = _extract_md_link_url(apply_url) or apply_url

        # Skip rows with neither company name nor apply link
        if not company_name and not apply_url:
            return None

        # Location
        location = (
            row.get("Location", "")
            or row.get("Locations", "")
            or ""
        ).strip()
        location = _strip_md_link_text(location)

        # Date added
        date_added = (
            row.get("Date Added", "")
            or row.get("Date", "")
            or row.get("Posted", "")
            or ""
        ).strip()

        # Sponsorship / visa
        sponsorship = (
            row.get("Sponsorship", "")
            or row.get("Visa Sponsorship", "")
            or row.get("Sponsor", "")
            or ""
        ).strip()

        # Notes
        notes = row.get("Notes", "") or row.get("Note", "") or ""
        notes = _strip_md_link_text(notes.strip())

        # Build description from available metadata
        desc_parts = []
        if date_added:
            desc_parts.append(f"Date added: {date_added}")
        if sponsorship:
            desc_parts.append(f"Sponsorship: {sponsorship}")
        if notes:
            desc_parts.append(f"Notes: {notes}")
        job_description = " | ".join(desc_parts)

        # Remote policy heuristic
        remote_policy = ""
        if location:
            loc_lower = location.lower()
            if "remote" in loc_lower:
                remote_policy = "remote"
            elif "hybrid" in loc_lower:
                remote_policy = "hybrid"

        return JobPosting(
            company_name=company_name or "Unknown",
            role_title=role_title or "Unknown Role",
            location=location,
            remote_policy=remote_policy,
            source=source_name,
            apply_url=apply_url,
            source_url=source_url,
            job_description=job_description,
        )


# ---------------------------------------------------------------------------
# Markdown link helpers
# ---------------------------------------------------------------------------

import re  # noqa: E402 — needed for module-level regex constants below

_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_LINK_URL_RE = re.compile(r"\[[^\]]*\]\(([^)]*)\)")


def _parse_html_table(text: str) -> list[dict]:
    """Parse an HTML <table> from *text* and return a list of row dicts.

    Handles the SimplifyJobs-style HTML tables embedded in GitHub READMEs.
    Strips HTML tags and markdown link syntax from cell values.
    Returns an empty list if no <table> is found.
    """
    table_start = text.find("<table")
    table_end = text.find("</table>")
    if table_start < 0 or table_end < 0:
        return []

    table_html = text[table_start:table_end + 8]

    # Extract headers from <th> tags
    headers = [
        _strip_html(_strip_html_tags(th))
        for th in re.findall(r"<th[^>]*>(.*?)</th>", table_html, re.DOTALL | re.IGNORECASE)
    ]
    if not headers:
        return []

    # Extract rows from <tr> + <td> tags
    rows: list[dict] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.DOTALL | re.IGNORECASE):
        cells = [
            _strip_html(_strip_html_tags(td))
            for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.DOTALL | re.IGNORECASE)
        ]
        if not cells:
            continue
        while len(cells) < len(headers):
            cells.append("")
        row = dict(zip(headers, cells[: len(headers)]))
        rows.append(row)

    return rows


def _strip_html_tags(text: str) -> str:
    """Remove HTML tags but preserve link text and href."""
    # Extract href from <a> tags first
    text = re.sub(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  lambda m: f"{m.group(2).strip()} ({m.group(1)})", text, flags=re.DOTALL)
    # Remove remaining tags
    text = re.sub(r"<[^>]+>", " ", text)
    return text


def _strip_html(text: str) -> str:
    """Collapse whitespace and strip."""
    return re.sub(r"\s+", " ", text).strip()


def _strip_md_link_text(text: str) -> str:
    """Convert ``[Label](url)`` to ``Label`` in *text*."""
    return _MD_LINK_RE.sub(r"\1", text).strip()


def _extract_md_link_url(text: str) -> Optional[str]:
    """Extract the URL from ``[Label](url)``; return *None* if not a link."""
    match = _MD_LINK_URL_RE.search(text)
    return match.group(1) if match else None
