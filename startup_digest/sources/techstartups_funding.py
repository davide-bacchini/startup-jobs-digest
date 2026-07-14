"""
sources/techstartups_funding.py — TechStartups.com Funding Collector.

Scrapes funding news from techstartups.com/category/funding/ using Playwright
for JS rendering. Filters for startup-level funding ($1M - $500M range,
proxy for Series A-C).
"""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Optional

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest.utils import logger

_URL = "https://techstartups.com/category/funding/"

# Funding amount range for Series A-C (in millions)
_MIN_AMOUNT_M = 1   # $1M minimum
_MAX_AMOUNT_M = 500  # $500M maximum (above this = late stage / public company)

# Skip articles about these (too big, public companies)
_SKIP_KEYWORDS = [
    "roundup", "weekly", "venture capital &", 
    "bezos", "blue origin", "spacex", "apple", "google", "microsoft",
    "meta", "amazon", "walmart", "uber", "paramount",
]


def _parse_amount_millions(text: str) -> Optional[float]:
    """Extract funding amount in millions from text like '$6 million' or '$76M' or '$1.8 billion'."""
    m = re.search(r'\$\s*([\d,.]+)\s*(million|billion|M|B)\b', text, re.IGNORECASE)
    if not m:
        return None
    num = float(m.group(1).replace(",", ""))
    unit = m.group(2).lower()
    if unit in ("billion", "b"):
        num *= 1000
    return num


def _should_skip(title: str) -> bool:
    """Skip articles about large companies or roundup posts."""
    lower = title.lower()
    return any(kw in lower for kw in _SKIP_KEYWORDS)


def _is_series_ac_range(amount_m: Optional[float]) -> bool:
    """Return True if amount is in the Series A-C range ($1M - $500M)."""
    if amount_m is None:
        return False
    return _MIN_AMOUNT_M <= amount_m <= _MAX_AMOUNT_M


class TechStartupsFundingCollector(BaseCollector):
    """Scrapes startup funding news from techstartups.com."""

    source_name: str = "TechStartups"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        events: list[FundingEvent] = []
        try:
            events = self._collect_funding()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Error: {exc}")
        return [], events

    def _collect_funding(self) -> list[FundingEvent]:
        """Use Playwright to scrape funding articles."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            logger.warning(f"[{self.source_name}] Playwright not installed, skipping")
            return []

        events: list[FundingEvent] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()

            try:
                page.goto(_URL, timeout=30000)
                page.wait_for_timeout(3000)
            except Exception as exc:
                logger.error(f"[{self.source_name}] Page load error: {exc}")
                browser.close()
                return []

            # Extract all article links
            links = page.query_selector_all("a")
            seen_urls: set[str] = set()

            for link in links:
                try:
                    href = link.get_attribute("href") or ""
                    text = link.inner_text().strip()
                except Exception:
                    continue

                if (not href.startswith("https://techstartups.com/20") or
                    len(text) < 30 or
                    href in seen_urls):
                    continue

                seen_urls.add(href)

                if _should_skip(text):
                    continue

                amount_m = _parse_amount_millions(text)
                if not _is_series_ac_range(amount_m):
                    continue

                # Extract company name from title
                # Pattern: "CompanyName raises $XM ..."
                company_match = re.match(
                    r'^(?:AI\s+\w+\s+startup\s+|European\s+\w+\s+startup\s+|'
                    r'\w+\s+startup\s+)?([A-Z][\w\s]+?)(?:\s+raises?|\s+closes?|\s+secures?|\s+eyes?|\s+hits?)',
                    text, re.IGNORECASE
                )
                company_name = company_match.group(1).strip() if company_match else text.split(" raises")[0].split(" closes")[0][:40]

                # Amount string
                amount_str = ""
                am = re.search(r'\$[\d,.]+\s*(million|billion|M|B)', text, re.IGNORECASE)
                if am:
                    amount_str = am.group(0)

                # Series (if mentioned)
                series_match = re.search(r'\b(Series\s+[A-F]|Seed|Pre-Seed)\b', text, re.IGNORECASE)
                series = series_match.group(0) if series_match else ""

                events.append(FundingEvent(
                    source=self.source_name,
                    article_title=text[:150],
                    article_url=href,
                    publication_date=date.today(),
                    funding_round=series,
                    funding_amount=amount_str,
                    investors="",
                    summary=f"{company_name} raised {amount_str}. {series}".strip(),
                ))

            browser.close()

        logger.info(f"[{self.source_name}] Found {len(events)} Series A-C funding articles")
        return events
