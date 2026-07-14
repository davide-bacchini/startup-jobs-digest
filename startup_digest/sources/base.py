"""
sources/base.py — Abstract base class for all data collectors.

Every collector must subclass BaseCollector and implement collect().
Collectors never write to the database directly; that is the pipeline's
responsibility.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from startup_digest.models import FundingEvent, JobPosting


class BaseCollector(ABC):
    """Abstract collector.  Subclasses set ``source_name`` and implement ``collect``."""

    source_name: str = ""

    @abstractmethod
    def collect(self) -> tuple[list[JobPosting], list[FundingEvent]]:
        """Fetch and parse data from this source.

        Returns:
            A 2-tuple ``(job_postings, funding_events)``.  Either list may be
            empty.  Implementations must never raise unhandled exceptions — on
            failure they should log the error and return whatever partial
            results were accumulated before the failure.
        """
        ...
