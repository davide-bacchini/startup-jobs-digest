"""
tests/test_emailer.py — Unit tests for startup_digest.emailer
"""

from __future__ import annotations

import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.config import Config
from startup_digest.emailer import (
    DryRunEmailer,
    EmailDeliveryError,
    OutlookMacEmailer,
    SMTPEmailer,
    get_emailer,
)


@pytest.fixture
def config():
    return Config(
        _env_file=None,
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="user@example.com",
        smtp_password="secret",
        smtp_from="from@example.com",
        email_to="to@example.com",
        dry_run=False,
        email_mode="smtp",
    )


class TestGetEmailer:
    def test_returns_smtp_by_default(self, config):
        emailer = get_emailer(config)
        assert isinstance(emailer, SMTPEmailer)

    def test_returns_outlook_for_outlook_mac(self, config):
        config = Config(_env_file=None, email_mode="outlook_mac")
        emailer = get_emailer(config)
        assert isinstance(emailer, OutlookMacEmailer)

    def test_returns_dry_run_when_dry_run_true(self, config):
        config = Config(_env_file=None, dry_run=True)
        emailer = get_emailer(config)
        assert isinstance(emailer, DryRunEmailer)


class TestSMTPEmailer:
    def test_send_calls_smtp(self, tmp_path, monkeypatch, config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        mock_smtp = MagicMock()
        mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
        mock_smtp.__exit__ = MagicMock(return_value=False)

        with patch("smtplib.SMTP", return_value=mock_smtp):
            emailer = SMTPEmailer(config)
            emailer.send("Subject", "<html>body</html>", "to@example.com")

        mock_smtp.sendmail.assert_called_once()

    def test_smtp_failure_raises_delivery_error(self, tmp_path, monkeypatch, config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        with patch("smtplib.SMTP", side_effect=smtplib.SMTPException("fail")):
            emailer = SMTPEmailer(config)
            with pytest.raises(EmailDeliveryError):
                emailer.send("Subject", "<html>body</html>", "to@example.com")

    def test_smtp_failure_saves_fallback_html(self, tmp_path, monkeypatch, config):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()

        with patch("smtplib.SMTP", side_effect=OSError("connection refused")):
            emailer = SMTPEmailer(config)
            with pytest.raises(EmailDeliveryError):
                emailer.send("Subject", "<html>test fallback</html>", "to@example.com")

        html_files = list((tmp_path / "output").glob("digest_*.html"))
        assert len(html_files) == 1
        assert "test fallback" in html_files[0].read_text()


class TestOutlookMacEmailer:
    def test_send_calls_osascript(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        config = Config(_env_file=None, email_mode="outlook_mac")

        mock_result = MagicMock()
        mock_result.returncode = 0

        with patch("subprocess.run", return_value=mock_result):
            emailer = OutlookMacEmailer(config)
            emailer.send("Subject", "<html>body</html>", "to@example.com")

    def test_nonzero_exit_raises_delivery_error(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        config = Config(_env_file=None, email_mode="outlook_mac")

        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "AppleScript error"

        with patch("subprocess.run", return_value=mock_result):
            emailer = OutlookMacEmailer(config)
            with pytest.raises(EmailDeliveryError):
                emailer.send("Subject", "<html>body</html>", "to@example.com")


class TestDryRunEmailer:
    def test_saves_html_does_not_raise(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "output").mkdir()
        config = Config(_env_file=None, dry_run=True)

        emailer = DryRunEmailer(config)
        emailer.send("Subject", "<html>dry run body</html>", "to@example.com")

        html_files = list((tmp_path / "output").glob("digest_*.html"))
        assert len(html_files) == 1
        assert "dry run body" in html_files[0].read_text()
