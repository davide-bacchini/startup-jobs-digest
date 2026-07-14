"""
emailer.py — Email delivery for the Daily Startup Jobs Digest.

Supports two delivery modes:
  smtp        — via smtplib with STARTTLS (default)
  outlook_mac — via osascript / macOS Outlook AppleScript

Public API
----------
get_emailer(config) → SMTPEmailer | OutlookMacEmailer
EmailDeliveryError  — raised on send failure
"""

from __future__ import annotations

import smtplib
import subprocess
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from startup_digest.config import Config
from startup_digest.utils import logger, slugify_date
from datetime import date


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered."""


# ---------------------------------------------------------------------------
# SMTP emailer
# ---------------------------------------------------------------------------

class SMTPEmailer:
    """Sends the digest via SMTP with STARTTLS."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def send(self, subject: str, html_body: str, to: str) -> None:
        """Send *html_body* to *to* via SMTP.

        On failure: logs the error, saves HTML to output/, raises EmailDeliveryError.
        """
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.config.smtp_from or self.config.smtp_user
        msg["To"] = to

        # Plain-text fallback (strip HTML tags)
        import re
        plain_text = re.sub(r"<[^>]+>", " ", html_body)
        plain_text = re.sub(r"\s+", " ", plain_text).strip()

        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(self.config.smtp_host, self.config.smtp_port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
                if self.config.smtp_user and self.config.smtp_password:
                    smtp.login(self.config.smtp_user, self.config.smtp_password)
                smtp.sendmail(msg["From"], [to], msg.as_string())
            logger.info(f"[SMTPEmailer] Email sent to {to} via {self.config.smtp_host}")
        except smtplib.SMTPException as exc:
            self._save_fallback(html_body)
            logger.error(f"[SMTPEmailer] SMTP error: {exc}")
            raise EmailDeliveryError(f"SMTP send failed: {exc}") from exc
        except OSError as exc:
            self._save_fallback(html_body)
            logger.error(f"[SMTPEmailer] Connection error: {exc}")
            raise EmailDeliveryError(f"SMTP connection failed: {exc}") from exc

    def _save_fallback(self, html_body: str) -> None:
        """Save HTML to output/ as a fallback when email fails."""
        path = Path("output") / f"digest_{slugify_date(date.today())}.html"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html_body, encoding="utf-8")
            logger.info(f"[SMTPEmailer] Fallback HTML saved to {path}")
        except OSError as exc:
            logger.error(f"[SMTPEmailer] Could not save fallback HTML: {exc}")


# ---------------------------------------------------------------------------
# Outlook (macOS) emailer
# ---------------------------------------------------------------------------

class OutlookMacEmailer:
    """Sends the digest using AppleScript via macOS Outlook."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def send(self, subject: str, html_body: str, to: str) -> None:
        """Send *html_body* to *to* using osascript / Outlook AppleScript.

        On failure: logs the error, saves HTML to output/, raises EmailDeliveryError.
        """
        # Escape HTML body for embedding in AppleScript string literal
        escaped_body = html_body.replace("\\", "\\\\").replace('"', '\\"')

        script = f'''
tell application "Microsoft Outlook"
    set newMessage to make new outgoing message with properties {{subject:"{subject}", content:"{escaped_body}"}}
    make new recipient at newMessage with properties {{email address:{{address:"{to}"}}}}
    send newMessage
end tell
'''

        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.TimeoutExpired as exc:
            self._save_fallback(html_body)
            logger.error(f"[OutlookMacEmailer] osascript timed out: {exc}")
            raise EmailDeliveryError("osascript timed out") from exc
        except FileNotFoundError as exc:
            self._save_fallback(html_body)
            logger.error("[OutlookMacEmailer] osascript not found — is this macOS?")
            raise EmailDeliveryError("osascript not available") from exc

        if result.returncode != 0:
            self._save_fallback(html_body)
            stderr = result.stderr.strip()
            logger.error(f"[OutlookMacEmailer] osascript failed (rc={result.returncode}): {stderr}")
            raise EmailDeliveryError(
                f"osascript returned non-zero exit code {result.returncode}: {stderr}"
            )

        logger.info(f"[OutlookMacEmailer] Email sent to {to} via Outlook AppleScript")

    def _save_fallback(self, html_body: str) -> None:
        """Save HTML to output/ as a fallback when email fails."""
        path = Path("output") / f"digest_{slugify_date(date.today())}.html"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html_body, encoding="utf-8")
            logger.info(f"[OutlookMacEmailer] Fallback HTML saved to {path}")
        except OSError as exc:
            logger.error(f"[OutlookMacEmailer] Could not save fallback HTML: {exc}")


# ---------------------------------------------------------------------------
# Dry-run wrapper
# ---------------------------------------------------------------------------

class DryRunEmailer:
    """No-op emailer used when DRY_RUN=true.  Saves HTML but never sends."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def send(self, subject: str, html_body: str, to: str) -> None:
        path = Path("output") / f"digest_{slugify_date(date.today())}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_body, encoding="utf-8")
        logger.info(f"[DryRunEmailer] DRY RUN — HTML saved to {path}, no email sent")


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_emailer(config: Config) -> SMTPEmailer | OutlookMacEmailer | DryRunEmailer:
    """Return the appropriate Emailer instance based on Config.

    If ``dry_run=True``, always returns a :class:`DryRunEmailer` that saves
    the HTML but never sends email.
    """
    if config.dry_run:
        return DryRunEmailer(config)
    if config.email_mode == "outlook_mac":
        return OutlookMacEmailer(config)
    return SMTPEmailer(config)
