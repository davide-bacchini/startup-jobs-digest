"""
sources/crunchbase.py — Crunchbase API Client.

Uses only the official Crunchbase REST API v4 to enrich company records.
Returns empty results immediately if CRUNCHBASE_API_KEY is absent.
"""

from __future__ import annotations

import re
import time
from datetime import date
from typing import Optional

import requests

from startup_digest.config import Config
from startup_digest.models import Company, FundingEvent, JobPosting
from startup_digest.sources.base import BaseCollector
from startup_digest.utils import logger

_API_BASE = "https://api.crunchbase.com/api/v4"

# Fields to request from the organizations endpoint
_FIELD_IDS = ",".join([
    "short_description",
    "website_url",
    "headquarters_identifiers",
    "categories",
    "funding_stage",
    "last_funding_at",
    "last_funding_type",
    "last_funding_total",
    "total_funding_usd",
    "num_investors",
    "investor_identifiers",
    "permalink",
])


def _slugify_name(name: str) -> str:
    """Convert a company name to a Crunchbase-style permalink slug."""
    slug = name.lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = slug.strip("-")
    return slug


class CrunchbaseCollector(BaseCollector):
    """Enriches company records using the Crunchbase REST API."""

    source_name: str = "Crunchbase"

    def __init__(self, config: Config, company_names: Optional[list[str]] = None) -> None:
        self.config = config
        self.company_names: list[str] = company_names or []

    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """This method is not used for Crunchbase; use enrich() instead.

        Returns empty lists — Crunchbase enrichment is triggered by the
        pipeline directly via enrich().
        """
        return [], []

    def enrich(self, company_names: list[str]) -> tuple[list[Company], list[FundingEvent]]:
        """Look up Crunchbase data for each company in *company_names*.

        Returns:
            ``(companies, funding_events)`` — one Company and one FundingEvent
            per successfully enriched company name.
        """
        if not self.config.crunchbase_api_key:
            # Silently skip — no API key is expected in many setups
            return [], []

        companies: list[Company] = []
        funding_events: list[FundingEvent] = []

        for name in company_names:
            try:
                company, event = self._lookup_company(name)
                if company is not None:
                    companies.append(company)
                if event is not None:
                    funding_events.append(event)
            except Exception as exc:
                logger.error(f"[{self.source_name}] Error enriching '{name}': {exc}")
            finally:
                time.sleep(self.config.request_delay_seconds)

        return companies, funding_events

    def _lookup_company(self, name: str) -> tuple[Optional[Company], Optional[FundingEvent]]:
        """Query the Crunchbase API for *name* and return a Company + FundingEvent."""
        permalink = _slugify_name(name)
        url = f"{_API_BASE}/entities/organizations/{permalink}"

        try:
            resp = requests.get(
                url,
                params={"field_ids": _FIELD_IDS},
                headers={
                    "X-cb-user-key": self.config.crunchbase_api_key,
                    "User-Agent": "startup-digest/0.1 (educational project)",
                },
                timeout=30,
            )
        except requests.RequestException as exc:
            logger.error(f"[{self.source_name}] HTTP error for '{name}': {exc}")
            return Company(name=name, funding_stage="Unknown"), None

        if resp.status_code == 404:
            logger.debug(f"[{self.source_name}] Not found on Crunchbase: '{name}'")
            return None, None

        if not resp.ok:
            logger.error(
                f"[{self.source_name}] API error {resp.status_code} for '{name}': {resp.text[:200]}"
            )
            return Company(name=name, funding_stage="Unknown"), None

        data = resp.json()
        props = data.get("properties", {})

        # Extract fields
        website = props.get("website_url", "")
        hq_list = props.get("headquarters_identifiers", [])
        headquarters = hq_list[0].get("value", "") if hq_list else ""
        cats = props.get("categories", [])
        industry = ", ".join(c.get("value", "") for c in cats[:3]) if cats else ""
        funding_stage = props.get("funding_stage", "Unknown") or "Unknown"
        last_funding_date_str = props.get("last_funding_at", "")
        last_funding_date: Optional[date] = None
        if last_funding_date_str:
            try:
                last_funding_date = date.fromisoformat(last_funding_date_str[:10])
            except ValueError:
                pass
        last_funding_type = props.get("last_funding_type", "")
        last_funding_total = props.get("last_funding_total", {})
        last_funding_amount = (
            f"${last_funding_total.get('value_usd', '')}" if last_funding_total else ""
        )
        total_funding_usd = props.get("total_funding_usd", "")
        total_funding = f"${total_funding_usd:,}" if isinstance(total_funding_usd, (int, float)) else str(total_funding_usd)
        investors_list = props.get("investor_identifiers", [])
        investors = ", ".join(i.get("value", "") for i in investors_list[:5]) if investors_list else ""
        description = props.get("short_description", "")
        crunchbase_url = f"https://www.crunchbase.com/organization/{permalink}"

        company = Company(
            name=name,
            website=website,
            headquarters=headquarters,
            industry=industry,
            funding_stage=funding_stage,
            last_funding_date=last_funding_date,
            last_funding_amount=last_funding_amount,
            total_funding=total_funding,
            investors=investors,
            description=description,
            crunchbase_url=crunchbase_url,
        )

        funding_event: Optional[FundingEvent] = None
        if last_funding_type or last_funding_amount:
            funding_event = FundingEvent(
                source=self.source_name,
                article_title=f"{name} — {last_funding_type or 'Funding'}",
                article_url=crunchbase_url,
                publication_date=last_funding_date,
                funding_round=last_funding_type,
                funding_amount=last_funding_amount,
                investors=investors,
            )

        return company, funding_event
