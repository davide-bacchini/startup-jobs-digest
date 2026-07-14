"""
sources/vcbacked.py — VCBacked Funding Collector.

Fetches recently funded startup information from https://vcbacked.com/
using HTTP requests and BeautifulSoup HTML parsing.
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

_BASE_URL = "https://vcbacked.com/"


class VCBackedCollector(BaseCollector):
    """Collects recently funded startup information from VCBacked."""

    source_name: str = "VCBacked"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Fetch VCBacked and return FundingEvent objects.

        Returns:
            ``([], funding_events)`` — VCBacked produces no JobPostings.
        """
        funding_events: list[FundingEvent] = []

        try:
            funding_events = self._collect_funding()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Unhandled error during collection: {exc}")

        return [], funding_events

    def _fetch_html(self, url: str) -> Optional[str]:
        """Fetch *url* using the day-level cache."""
        if not utils.check_robots_txt(url):
            logger.warning(f"[{self.source_name}] robots.txt disallows: {url}")
            return None

        cached = utils.get_cached_response(url)
        if cached is not None:
            return cached.text

        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "startup-digest/0.1 (educational project)"},
                timeout=30,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.error(f"[{self.source_name}] HTTP error fetching {url}: {exc}")
            return None

        utils.cache_response(url, resp.content, "text/html")
        time.sleep(self.config.request_delay_seconds)
        return resp.text

    def _collect_funding(self) -> list[FundingEvent]:
        """Parse VCBacked HTML and build FundingEvent objects."""
        events: list[FundingEvent] = []
        pages_fetched = 0

        html = self._fetch_html(_BASE_URL)
        if html is None:
            return events

        soup = BeautifulSoup(html, "lxml")
        pages_fetched += 1

        # VCBacked structure: each funded company is a card/article element
        # Try multiple selectors as the site layout may vary
        cards = (
            soup.select("article")
            or soup.select("div[class*='company']")
            or soup.select("div[class*='card']")
            or soup.select("div[class*='startup']")
            or soup.select("li[class*='company']")
        )

        for card in cards:
            if pages_fetched > self.config.max_pages_per_source:
                break
            try:
                event = self._parse_card(card)
                if event is not None:
                    events.append(event)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Failed to parse card: {exc}")
                continue

        return events

    def _parse_card(self, card) -> Optional[FundingEvent]:
        """Extract a FundingEvent from a single funding card element."""
        # Company name
        name_el = (
            card.select_one("[class*='name']")
            or card.select_one("h2")
            or card.select_one("h3")
            or card.select_one("h4")
            or card.select_one("strong")
        )
        company_name = name_el.get_text(strip=True) if name_el else ""
        if not company_name:
            return None

        # Website
        link_el = card.select_one("a[href]")
        source_url = link_el["href"] if link_el else ""
        if source_url and not source_url.startswith("http"):
            source_url = _BASE_URL.rstrip("/") + source_url

        # Industry
        industry_el = card.select_one("[class*='industry']") or card.select_one("[class*='category']")
        industry = industry_el.get_text(strip=True) if industry_el else ""

        # Location
        loc_el = card.select_one("[class*='location']") or card.select_one("[class*='city']")
        location = loc_el.get_text(strip=True) if loc_el else ""

        # Funding amount
        amount_el = (
            card.select_one("[class*='amount']")
            or card.select_one("[class*='funding']")
            or card.select_one("[class*='raised']")
        )
        funding_amount = amount_el.get_text(strip=True) if amount_el else ""

        # Funding round
        round_el = card.select_one("[class*='round']") or card.select_one("[class*='stage']")
        funding_round = round_el.get_text(strip=True) if round_el else ""

        # Funding date
        date_el = (
            card.select_one("[class*='date']")
            or card.select_one("time")
            or card.select_one("[class*='when']")
        )
        funding_date_str = date_el.get_text(strip=True) if date_el else ""
        funding_date: Optional[date] = _parse_date(funding_date_str)

        # Investors
        investors_el = card.select_one("[class*='investor']") or card.select_one("[class*='backed']")
        investors = investors_el.get_text(strip=True) if investors_el else ""

        # Build a summary from available fields
        summary_parts = []
        if location:
            summary_parts.append(f"Location: {location}")
        if industry:
            summary_parts.append(f"Industry: {industry}")
        if funding_amount:
            summary_parts.append(f"Raised: {funding_amount}")
        if funding_round:
            summary_parts.append(f"Round: {funding_round}")

        return FundingEvent(
            source=self.source_name,
            article_title=f"{company_name} — {funding_round or 'Funding'}",
            article_url=source_url,
            publication_date=funding_date,
            funding_round=funding_round,
            funding_amount=funding_amount,
            investors=investors,
            summary=" | ".join(summary_parts),
        )


# ---------------------------------------------------------------------------
# Date parsing helper
# ---------------------------------------------------------------------------

_DATE_PATTERNS = [
    # "Jan 15, 2025"
    (re.compile(r"(\w{3})\s+(\d{1,2}),?\s+(\d{4})"), "%b %d %Y"),
    # "2025-01-15"
    (re.compile(r"(\d{4})-(\d{2})-(\d{2})"), None),
    # "15/01/2025"
    (re.compile(r"(\d{1,2})/(\d{2})/(\d{4})"), None),
]


def _parse_date(text: str) -> Optional[date]:
    """Best-effort date parsing from a string."""
    if not text:
        return None
    # Try ISO format directly
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    # Try common patterns
    from datetime import datetime
    for pattern, fmt in _DATE_PATTERNS:
        if fmt and pattern.search(text):
            match = pattern.search(text)
            try:
                return datetime.strptime(
                    f"{match.group(1)} {match.group(2)} {match.group(3)}", fmt
                ).date()
            except (ValueError, AttributeError):
                pass
    return None
