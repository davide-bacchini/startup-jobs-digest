"""
tests/test_config.py — Unit tests for startup_digest.config

Tests:
  - Config loads fields from a .env file
  - config.yaml github_sources are populated
  - Missing CRUNCHBASE_API_KEY is handled gracefully
  - DRY_RUN=true is parsed correctly
  - Defaults match the design specification
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest
import yaml

from startup_digest.config import Config, load_config


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_env(tmp_path: Path, content: str) -> Path:
    env_file = tmp_path / ".env"
    env_file.write_text(textwrap.dedent(content), encoding="utf-8")
    return env_file


def _write_yaml(tmp_path: Path, data: dict) -> Path:
    yaml_file = tmp_path / "config.yaml"
    yaml_file.write_text(yaml.dump(data), encoding="utf-8")
    return yaml_file


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestConfigLoadsFromEnv:
    """Verify fields are read from a .env file via pydantic-settings."""

    def test_email_to_from_env(self, tmp_path, monkeypatch):
        env_file = _write_env(tmp_path, "EMAIL_TO=test@example.com\n")
        monkeypatch.chdir(tmp_path)
        cfg = Config(_env_file=str(env_file))
        assert cfg.email_to == "test@example.com"

    def test_ollama_model_from_env(self, tmp_path, monkeypatch):
        env_file = _write_env(tmp_path, "OLLAMA_MODEL=llama3\n")
        monkeypatch.chdir(tmp_path)
        cfg = Config(_env_file=str(env_file))
        assert cfg.ollama_model == "llama3"

    def test_send_hour_from_env(self, tmp_path, monkeypatch):
        env_file = _write_env(tmp_path, "SEND_HOUR=7\n")
        monkeypatch.chdir(tmp_path)
        cfg = Config(_env_file=str(env_file))
        assert cfg.send_hour == 7

    def test_request_delay_from_env(self, tmp_path, monkeypatch):
        env_file = _write_env(tmp_path, "REQUEST_DELAY_SECONDS=2.5\n")
        monkeypatch.chdir(tmp_path)
        cfg = Config(_env_file=str(env_file))
        assert cfg.request_delay_seconds == 2.5

    def test_smtp_port_from_env(self, tmp_path, monkeypatch):
        env_file = _write_env(tmp_path, "SMTP_PORT=465\n")
        monkeypatch.chdir(tmp_path)
        cfg = Config(_env_file=str(env_file))
        assert cfg.smtp_port == 465


class TestConfigYamlGithubSources:
    """Verify github_sources is populated from config.yaml."""

    def test_github_sources_loaded(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        yaml_file = _write_yaml(tmp_path, {
            "github_sources": [
                {"name": "Test", "owner": "org", "repo": "repo", "path": "README.md"}
            ]
        })
        cfg = load_config(yaml_path=str(yaml_file))
        assert len(cfg.github_sources) == 1
        assert cfg.github_sources[0]["name"] == "Test"

    def test_missing_yaml_gives_empty_sources(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        cfg = load_config(yaml_path=str(tmp_path / "nonexistent.yaml"))
        assert cfg.github_sources == []

    def test_yaml_without_github_sources_key(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        yaml_file = _write_yaml(tmp_path, {"other_key": "value"})
        cfg = load_config(yaml_path=str(yaml_file))
        assert cfg.github_sources == []


class TestEmptyCrunchbaseKey:
    """Verify no error when CRUNCHBASE_API_KEY is absent."""

    def test_missing_key_defaults_to_empty(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env_file = _write_env(tmp_path, "EMAIL_TO=x@x.com\n")
        cfg = Config(_env_file=str(env_file))
        assert cfg.crunchbase_api_key == ""

    def test_empty_key_in_env(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env_file = _write_env(tmp_path, "CRUNCHBASE_API_KEY=\n")
        cfg = Config(_env_file=str(env_file))
        assert cfg.crunchbase_api_key == ""


class TestDryRunParsing:
    """Verify dry_run=True is parsed correctly."""

    def test_dry_run_true(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env_file = _write_env(tmp_path, "DRY_RUN=true\n")
        cfg = Config(_env_file=str(env_file))
        assert cfg.dry_run is True

    def test_dry_run_false(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env_file = _write_env(tmp_path, "DRY_RUN=false\n")
        cfg = Config(_env_file=str(env_file))
        assert cfg.dry_run is False

    def test_dry_run_default_is_false(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        env_file = _write_env(tmp_path, "")
        cfg = Config(_env_file=str(env_file))
        assert cfg.dry_run is False


class TestConfigDefaults:
    """Verify default values match the design specification."""

    def test_default_ollama_base_url(self):
        cfg = Config(_env_file=None)
        assert cfg.ollama_base_url == "http://localhost:11434"

    def test_default_ollama_model(self):
        cfg = Config(_env_file=None)
        assert cfg.ollama_model == "qwen3:8b"

    def test_default_timezone(self):
        cfg = Config(_env_file=None)
        assert cfg.timezone == "America/New_York"

    def test_default_send_hour(self):
        cfg = Config(_env_file=None)
        assert cfg.send_hour == 9

    def test_default_send_minute(self):
        cfg = Config(_env_file=None)
        assert cfg.send_minute == 0

    def test_default_database_path(self):
        cfg = Config(_env_file=None)
        assert cfg.database_path == "data/startup_jobs.db"

    def test_default_smtp_port(self):
        cfg = Config(_env_file=None)
        assert cfg.smtp_port == 587

    def test_default_request_delay(self):
        cfg = Config(_env_file=None)
        assert cfg.request_delay_seconds == 1.5

    def test_default_max_pages(self):
        cfg = Config(_env_file=None)
        assert cfg.max_pages_per_source == 5

    def test_default_feature_flags_all_true(self):
        cfg = Config(_env_file=None)
        assert cfg.enable_yc is True
        assert cfg.enable_techcrunch is True
        assert cfg.enable_crunchbase is True
        assert cfg.enable_github is True
        assert cfg.enable_vcbacked is True
