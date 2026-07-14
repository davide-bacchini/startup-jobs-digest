"""
config.py — Configuration for the Daily Startup Jobs Digest.

Loads settings from a .env file via pydantic-settings BaseSettings.
GitHub source definitions are loaded from config.yaml and attached
as a plain list attribute on the Config instance.
"""

from __future__ import annotations

import os
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """All tuneable parameters for the digest pipeline.

    Environment variables (from .env or the process environment) are mapped
    to fields by their uppercased names, e.g. OLLAMA_BASE_URL → ollama_base_url.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Ollama (local LLM) ──────────────────────────────────────────────────
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"

    # ── Email delivery ──────────────────────────────────────────────────────
    # Empty string default allows tests to run without a .env file;
    # production use requires EMAIL_TO to be set.
    email_to: str = ""
    email_subject_prefix: str = "Startup Jobs Digest"
    email_mode: str = "smtp"  # "smtp" | "outlook_mac"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    # ── Scheduling ──────────────────────────────────────────────────────────
    timezone: str = "America/New_York"
    send_hour: int = 9
    send_minute: int = 0

    # ── Database ────────────────────────────────────────────────────────────
    database_path: str = "data/startup_jobs.db"

    # ── Crunchbase API ──────────────────────────────────────────────────────
    crunchbase_api_key: str = ""

    # ── Pipeline feature flags ──────────────────────────────────────────────
    dry_run: bool = False
    enable_yc: bool = True
    enable_techcrunch: bool = True
    enable_crunchbase: bool = True
    enable_github: bool = True
    enable_vcbacked: bool = True

    # ── Scraping behaviour ──────────────────────────────────────────────────
    request_delay_seconds: float = 1.5
    max_pages_per_source: int = 5

    # ── GitHub source definitions (loaded from config.yaml by load_config) ──
    # Declared as a pydantic field so introspection works; populated at runtime
    # by load_config() which reads config.yaml and overwrites this attribute.
    github_sources: list = Field(default_factory=list)


def load_config(yaml_path: str = "config.yaml") -> Config:
    """Instantiate Config from the environment / .env file and populate
    ``github_sources`` from *yaml_path* (if it exists).

    Args:
        yaml_path: Path to the YAML file that contains ``github_sources``.
                   Defaults to ``"config.yaml"`` (project root).

    Returns:
        A fully populated :class:`Config` instance.  ``github_sources`` is a
        ``list[dict]`` populated from ``config.yaml``; it defaults to an empty
        list when the file is missing or the key is absent.
    """
    config = Config()

    github_sources: list[Any] = []
    if os.path.isfile(yaml_path):
        with open(yaml_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        github_sources = data.get("github_sources") or []

    # Use pydantic's model_copy to produce an updated instance with the
    # github_sources value populated from the YAML file.  This keeps the
    # Config object fully valid rather than bypassing pydantic's machinery.
    config = config.model_copy(update={"github_sources": github_sources})

    return config
