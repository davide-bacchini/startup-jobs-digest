"""
sources/techcrunch.py — TechCrunch Funding News Collector.

Fetches recent articles from the TechCrunch RSS feed and extracts
funding-related information from each item.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from typing import Optional

import requests

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest import utils
from startup_digest.utils import logger

_FEED_URL = "https://techcrunch.com/feed/"

# Regex patterns to extract funding info from article titles/descriptions
_AMOUNT_RE = re.compile(
    r"\$\s*(\d[\d,\.]*)\s*(million|billion|M|B|K)\b", re.IGNORECASE
)
_ROUND_RE = re.compile(
    r"\b(seed|pre[-\s]?seed|series\s+[a-f]|series[a-f]|angel|ipo|spac|growth|bridge|pre[-\s]?ipo)\b",
    re.IGNORECASE,
)
_INVESTOR_RE = re.compile(
    r"(?:led by|backed by|from|investors include[s]?)\s+([^\.]{5,80})", re.IGNORECASE
)


def _extract_funding_info(title: str, description: str) -> dict:
    """Extract funding round, amount, and investors from text."""
    combined = f"{title} {description}"

    amount_match = _AMOUNT_RE.search(combined)
    funding_amount = ""
    if amount_match:
        funding_amount = amount_match.group(0).strip()

    round_match = _ROUND_RE.search(combined)
    funding_round = round_match.group(0).strip().title() if round_match else ""

    investor_match = _INVESTOR_RE.search(combined)
    investors = investor_match.group(1).strip() if investor_match else ""

    return {
        "funding_amount": funding_amount,
        "funding_round": funding_round,
        "investors": investors,
    }


def _parse_pub_date(pub_date_str: str) -> Optional[date]:
    """Parse an RFC-2822 publication date string to a date object."""
    if not pub_date_str:
        return None
    try:
        return parsedate_to_datetime(pub_date_str).date()
    except Exception:
        return None


class TechCrunchCollector(BaseCollector):
    """Collects funding news from the TechCrunch RSS feed."""

    source_name: str = "TechCrunch"

    def __init__(self, config: Config) -> None:
        self.config = config

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Fetch TechCrunch RSS and return FundingEvent objects.

        Returns:
            ``([], funding_events)`` — TechCrunch does not produce JobPostings.
        """
        funding_events: list[FundingEvent] = []

        try:
            funding_events = self._collect_funding()
        except Exception as exc:
            logger.error(f"[{self.source_name}] Unhandled error during collection: {exc}")

        return [], funding_events

    def _fetch_feed(self) -> Optional[str]:
        """Fetch the RSS feed, using the day-level cache."""
        if not utils.check_robots_txt(_FEED_URL):
            logger.warning(f"[{self.source_name}] robots.txt disallows: {_FEED_URL}")
            return None

        cached = utils.get_cached_response(_FEED_URL)
        if cached is not None:
            return cached.text

        try:
            resp = requests.get(
                _FEED_URL,
                headers={"User-Agent": "startup-digest/0.1 (educational project)"},
                timeout=30,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.error(f"[{self.source_name}] HTTP error fetching feed: {exc}")
            return None

        utils.cache_response(_FEED_URL, resp.content, "application/rss+xml")
        time.sleep(self.config.request_delay_seconds)
        return resp.text

    def _collect_funding(self) -> list[FundingEvent]:
        """Parse the RSS feed and build FundingEvent objects."""
        events: list[FundingEvent] = []

        feed_text = self._fetch_feed()
        if feed_text is None:
            return events

        try:
            root = ET.fromstring(feed_text)
        except ET.ParseError as exc:
            logger.error(f"[{self.source_name}] XML parse error: {exc}")
            return events

        # Handle both rss/channel/item and Atom feeds
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        items = root.findall(".//item")

        for item in items:
            try:
                event = self._parse_item(item)
                if event is not None:
                    events.append(event)
            except Exception as exc:
                logger.warning(f"[{self.source_name}] Failed to parse RSS item: {exc}")
                continue

        return events

    def _parse_item(self, item: ET.Element) -> Optional[FundingEvent]:
        """Parse a single RSS <item> into a FundingEvent.
        
        Only keeps articles about startup funding/launches (not big tech news).
        """
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        pub_date_str = (item.findtext("pubDate") or "").strip()
        description = (item.findtext("description") or "").strip()

        # Filter: only keep articles about startup funding or product launches
        combined = f"{title} {description}".lower()
        
        # Must mention funding/raises/launches OR startup-related terms
        is_funding = any(kw in combined for kw in [
            "raises", "funding", "series a", "series b", "series c",
            "secures", "closes round", "seed round",
        ])
        is_launch = any(kw in combined for kw in [
            "launches", "launch", "unveils", "announces",
        ]) and any(kw in combined for kw in ["startup", "series", "seed", "yc", "backed"])
        
        if not is_funding and not is_launch:
            return None
        
        # Skip big tech / public company news
        skip_terms = [
            "apple", "google", "microsoft", "meta", "amazon", "uber",
            "spacex", "paramount", "warner", "disney", "netflix",
            "tesla", "nvidia", "openai", "anthropic",
        ]
        if any(term in combined for term in skip_terms):
            return None

        # Filter by amount: only keep $1M - $500M (Series A-C range)
        # If amount is mentioned and it's too large (>$500M), skip
        import re as _re
        amount_match = _re.search(r'\$\s*([\d,.]+)\s*(million|billion|M|B)\b', combined, _re.IGNORECASE)
        if amount_match:
            num = float(amount_match.group(1).replace(",", ""))
            unit = amount_match.group(2).lower()
            if unit in ("billion", "b"):
                num *= 1000
            if num > 200:  # Skip mega-rounds > $200M (Series D+ / growth)
                return None

        # Strip HTML tags from description
        description_clean = re.sub(r"<[^>]+>", " ", description).strip()

        pub_date = _parse_pub_date(pub_date_str)
        funding_info = _extract_funding_info(title, description_clean)

        # Try to extract company name from title
        company_name = ""
        raise_match = re.match(r"^([^,\n]+?)\s+(?:raises?|secures?|closes?|lands?|gets?|launches?|unveils?|announces?)\s+", title, re.IGNORECASE)
        if raise_match:
            company_name = raise_match.group(1).strip()

        return FundingEvent(
            source=self.source_name,
            article_title=title,
            article_url=url,
            publication_date=pub_date,
            funding_round=funding_info["funding_round"],
            funding_amount=funding_info["funding_amount"],
            investors=funding_info["investors"],
            summary=description_clean[:500] if description_clean else "",
        )
