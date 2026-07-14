"""
tests/test_pipeline_summarizer.py — Tests for pipeline summarizer functions
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.config import Config
from startup_digest.models import FundingEvent, JobPosting
from startup_digest.ollama_client import OllamaError
from startup_digest.pipeline import (
    _build_funding_summary_prompt,
    _build_job_extraction_prompt,
    _build_job_summary_prompt,
    summarize_funding,
    summarize_jobs,
)


@pytest.fixture
def config():
    return Config(_env_file=None)


def _make_job(description="Do some data analysis", summary_bullets=""):
    return JobPosting(
        company_name="Acme",
        role_title="Data Scientist",
        source="YC",
        job_description=description,
        summary_bullets=summary_bullets,
    )


def _make_event(summary=""):
    return FundingEvent(
        source="TechCrunch",
        article_title="Acme raises $10M",
        funding_amount="$10M",
        summary=summary,
    )


class TestPromptBuilders:
    def test_job_extraction_prompt_contains_description(self):
        job = _make_job("Strong Python skills required")
        prompt = _build_job_extraction_prompt(job)
        assert "Python" in prompt

    def test_job_summary_prompt_contains_company(self):
        job = _make_job()
        prompt = _build_job_summary_prompt(job)
        assert "Acme" in prompt

    def test_funding_summary_prompt_contains_title(self):
        event = _make_event()
        prompt = _build_funding_summary_prompt(event)
        assert "Acme raises $10M" in prompt


class TestSummarizeJobs:
    def test_summarizes_job_without_bullets(self, config):
        job = _make_job()
        response = {"bullets": "• Strong Python\n• ML experience"}

        with patch("startup_digest.pipeline.ollama_client.chat_json", return_value=response):
            result = summarize_jobs([job], config)

        assert result[0].summary_bullets == "• Strong Python\n• ML experience"

    def test_skips_job_with_existing_bullets(self, config):
        job = _make_job(summary_bullets="• existing bullet")
        with patch("startup_digest.pipeline.ollama_client.chat_json") as mock_chat:
            result = summarize_jobs([job], config)
        mock_chat.assert_not_called()
        assert result[0].summary_bullets == "• existing bullet"

    def test_skips_job_without_description(self, config):
        job = _make_job(description="")
        with patch("startup_digest.pipeline.ollama_client.chat_json") as mock_chat:
            result = summarize_jobs([job], config)
        mock_chat.assert_not_called()

    def test_ollama_error_leaves_bullets_empty(self, config):
        job = _make_job()
        with patch("startup_digest.pipeline.ollama_client.chat_json", side_effect=OllamaError("down")):
            result = summarize_jobs([job], config)
        assert result[0].summary_bullets == ""

    def test_multiple_jobs_all_summarized(self, config):
        jobs = [_make_job("desc1"), _make_job("desc2")]
        responses = [{"bullets": f"• Point {i}"} for i in range(2)]
        call_count = 0

        def fake_chat(*args, **kwargs):
            nonlocal call_count
            r = responses[call_count]
            call_count += 1
            return r

        with patch("startup_digest.pipeline.ollama_client.chat_json", side_effect=fake_chat):
            result = summarize_jobs(jobs, config)

        assert call_count == 2
        assert all(j.summary_bullets for j in result)


class TestSummarizeFunding:
    def test_summarizes_event_without_summary(self, config):
        event = _make_event(summary="")
        response = {"summary": "Acme raised $10M for data analytics."}

        with patch("startup_digest.pipeline.ollama_client.chat_json", return_value=response):
            result = summarize_funding([event], config)

        assert "Acme raised" in result[0].summary

    def test_skips_event_with_long_summary(self, config):
        event = _make_event(summary="A" * 100)
        with patch("startup_digest.pipeline.ollama_client.chat_json") as mock_chat:
            summarize_funding([event], config)
        mock_chat.assert_not_called()

    def test_ollama_error_leaves_summary_unchanged(self, config):
        event = _make_event(summary="short")
        with patch("startup_digest.pipeline.ollama_client.chat_json", side_effect=OllamaError("down")):
            result = summarize_funding([event], config)
        assert result[0].summary == "short"
