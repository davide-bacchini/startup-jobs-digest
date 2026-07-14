"""
utils.py — Shared utilities for the Daily Startup Jobs Digest.

Covers:
  - Text normalisation and dedupe key computation
  - Day-level HTTP response caching (filesystem)
  - robots.txt compliance checking (session-level cache)
  - GitHub-Flavored Markdown table parser
  - Date slugifier
  - Loguru logger configuration
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from loguru import logger

# ---------------------------------------------------------------------------
# Logger configuration
# ---------------------------------------------------------------------------

_LOG_PATH = Path("logs") / "app.log"

logger.remove()  # Remove default stderr sink

# Human-readable stderr sink (INFO+)
logger.add(
    sys.stderr,
    level="INFO",
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> — <level>{message}</level>",
    colorize=True,
)

# File sink with rotation (DEBUG+)
logger.add(
    str(_LOG_PATH),
    level="DEBUG",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} — {message}",
    rotation="10 MB",
    retention="30 days",
    encoding="utf-8",
    enqueue=True,
)


# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------

def normalize(s: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace.

    Idempotent: ``normalize(normalize(s)) == normalize(s)`` for any *s*.
    """
    s = s.lower()
    s = re.sub(r"[^\w\s]", "", s)   # strip punctuation (keep word chars + space)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def compute_dedupe_key(company: str, role: str, location: str) -> str:
    """Return the canonical deduplication key for a job posting.

    The key is the pipe-joined concatenation of the normalised company name,
    role title, and location.
    """
    return normalize(company) + "|" + normalize(role) + "|" + normalize(location)


# ---------------------------------------------------------------------------
# Day-level HTTP response cache
# ---------------------------------------------------------------------------

_CACHE_BASE = Path("data") / "cache"


def _cache_path(url: str, content_type: str) -> Path:
    """Return the filesystem path for caching *url* on today's date."""
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    ext = "json" if "json" in content_type else "html"
    today = date.today().isoformat()
    return _CACHE_BASE / today / f"{url_hash}.{ext}"


def get_cached_response(url: str, max_age_hours: int = 20) -> Optional[requests.Response]:
    """Return a cached response for *url* if one exists for today.

    Looks for a cache file under ``data/cache/YYYY-MM-DD/``.  If found,
    returns a minimal :class:`requests.Response`-like object populated from
    the cached JSON wrapper.  Returns ``None`` if no valid cache entry exists.

    Args:
        url:           The URL whose cached response is sought.
        max_age_hours: Reserved for future use; today's date is the cache key.

    Returns:
        A ``requests.Response`` with ``.text``, ``.content``, and
        ``.status_code`` populated, or ``None``.
    """
    today = date.today().isoformat()
    url_hash = hashlib.sha256(url.encode()).hexdigest()

    # Check both json and html extensions
    for ext in ("json", "html"):
        candidate = _CACHE_BASE / today / f"{url_hash}.{ext}"
        if candidate.exists():
            try:
                wrapper = json.loads(candidate.read_text(encoding="utf-8"))
                resp = requests.Response()
                resp.status_code = wrapper.get("status_code", 200)
                resp._content = wrapper.get("content", "").encode("utf-8")
                resp.encoding = "utf-8"
                return resp
            except Exception:
                pass
    return None


def cache_response(url: str, content: bytes, content_type: str = "text/html") -> None:
    """Persist *content* to the day-level cache for *url*.

    Creates ``data/cache/YYYY-MM-DD/<sha256>.{json|html}`` as a JSON wrapper
    containing the URL, fetch timestamp, and content.

    Args:
        url:          The URL that was fetched.
        content:      The raw response bytes.
        content_type: MIME type of the response (used to choose the extension).
    """
    path = _cache_path(url, content_type)
    path.parent.mkdir(parents=True, exist_ok=True)

    wrapper = {
        "url": url,
        "fetched_at": date.today().isoformat(),
        "content_type": content_type,
        "status_code": 200,
        "content": content.decode("utf-8", errors="replace"),
    }
    path.write_text(json.dumps(wrapper, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# robots.txt compliance
# ---------------------------------------------------------------------------

# Session-level cache keyed by domain
_robots_cache: dict[str, RobotFileParser] = {}


def check_robots_txt(url: str) -> bool:
    """Return ``True`` if *url* is allowed by the target domain's ``robots.txt``.

    Caches the parsed ``robots.txt`` per domain for the lifetime of the
    process.  Returns ``True`` if the domain has no ``robots.txt`` or if
    fetching it fails (fail-open policy).

    Args:
        url: The URL to check.

    Returns:
        ``True`` if the URL is allowed (or ``robots.txt`` is unavailable),
        ``False`` if the path is explicitly disallowed.
    """
    parsed = urlparse(url)
    domain = f"{parsed.scheme}://{parsed.netloc}"

    if domain not in _robots_cache:
        rp = RobotFileParser()
        robots_url = f"{domain}/robots.txt"
        rp.set_url(robots_url)
        try:
            rp.read()
        except Exception:
            # If robots.txt is unreachable, default to allowing the URL
            _robots_cache[domain] = None  # type: ignore[assignment]
            return True
        _robots_cache[domain] = rp

    rp = _robots_cache[domain]
    if rp is None:
        return True
    return rp.can_fetch("*", url)


def _reset_robots_cache() -> None:
    """Clear the session-level robots.txt cache (test helper)."""
    _robots_cache.clear()


# ---------------------------------------------------------------------------
# Markdown table parser
# ---------------------------------------------------------------------------

def parse_markdown_table(text: str) -> list[dict]:
    """Parse a GitHub-Flavored Markdown table and return a list of row dicts.

    Handles tables with an optional header separator row (``|---|---|``).
    Strips leading/trailing whitespace and pipe characters from each cell.

    Args:
        text: A string containing (at least) one Markdown table.

    Returns:
        A list of ``dict`` objects where keys are the column headers and
        values are the cell contents (strings).  Returns an empty list if
        no valid table is found.
    """
    lines = [line.strip() for line in text.splitlines()]
    table_lines: list[str] = []
    in_table = False

    for line in lines:
        if line.startswith("|") and line.endswith("|"):
            table_lines.append(line)
            in_table = True
        elif in_table:
            # End of table block
            break

    if len(table_lines) < 2:
        return []

    # Parse header row
    headers = [cell.strip() for cell in table_lines[0].strip("|").split("|")]

    # Skip separator row (contains only dashes, colons, pipes)
    data_start = 1
    if len(table_lines) > 1 and re.match(r"^[\|\s\-:]+$", table_lines[1]):
        data_start = 2

    rows: list[dict] = []
    for line in table_lines[data_start:]:
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        # Pad or trim to match header count
        while len(cells) < len(headers):
            cells.append("")
        row = dict(zip(headers, cells[: len(headers)]))
        rows.append(row)

    return rows


# ---------------------------------------------------------------------------
# Date utilities
# ---------------------------------------------------------------------------

def slugify_date(d: date) -> str:
    """Return an ISO-8601 date string ``"YYYY-MM-DD"`` for *d*."""
    return d.strftime("%Y-%m-%d")
