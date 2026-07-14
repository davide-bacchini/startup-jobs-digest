"""
tests/test_cli.py — Unit tests for the CLI entry point (__main__.py)
"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest

from startup_digest.__main__ import _build_parser


class TestCliCommandsRegistered:
    def test_all_subcommands_registered(self):
        parser = _build_parser()
        # Parse each subcommand to confirm it is registered
        for cmd in ["run-now", "scrape-only", "summarize-only", "send-test-email", "schedule"]:
            args = parser.parse_args([cmd])
            assert args.command == cmd

    def test_unknown_command_raises(self):
        parser = _build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args(["unknown-command"])


class TestCliDispatch:
    def _run_main(self, argv):
        with patch("sys.argv", ["startup_digest"] + argv):
            from startup_digest import __main__
            import importlib
            importlib.reload(__main__)

    def test_scrape_only_phases(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        mock_run = MagicMock()
        mock_conn = MagicMock()

        with patch("startup_digest.pipeline.run_pipeline", mock_run), \
             patch("startup_digest.db.init_db", return_value=mock_conn), \
             patch("startup_digest.config.load_config", return_value=MagicMock(
                 database_path=":memory:"
             )), \
             patch("sys.argv", ["startup_digest", "scrape-only"]):
            from startup_digest.__main__ import main
            main()

        mock_run.assert_called_once()
        _, _, phases = mock_run.call_args[0]
        assert phases == {"collect"}

    def test_summarize_only_phases(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        mock_run = MagicMock()
        mock_conn = MagicMock()

        with patch("startup_digest.pipeline.run_pipeline", mock_run), \
             patch("startup_digest.db.init_db", return_value=mock_conn), \
             patch("startup_digest.config.load_config", return_value=MagicMock(
                 database_path=":memory:"
             )), \
             patch("sys.argv", ["startup_digest", "summarize-only"]):
            from startup_digest.__main__ import main
            main()

        mock_run.assert_called_once()
        _, _, phases = mock_run.call_args[0]
        assert phases == {"summarize"}

    def test_run_now_uses_all_phases(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        mock_run = MagicMock()
        mock_conn = MagicMock()

        from startup_digest.pipeline import ALL_PHASES
        with patch("startup_digest.pipeline.run_pipeline", mock_run), \
             patch("startup_digest.db.init_db", return_value=mock_conn), \
             patch("startup_digest.config.load_config", return_value=MagicMock(
                 database_path=":memory:"
             )), \
             patch("sys.argv", ["startup_digest", "run-now"]):
            from startup_digest.__main__ import main
            main()

        mock_run.assert_called_once()
        _, _, phases = mock_run.call_args[0]
        assert phases == ALL_PHASES
