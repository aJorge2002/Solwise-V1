"""2026-12-07 audit: the server sets up timestamped logging once, at start, and leaves an existing setup alone."""

from __future__ import annotations

import logging

from gambit.web import app as app_mod


def test_configure_logging_sets_time_level_and_name(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    app_mod.configure_logging({"GAMBIT_LOG_LEVEL": "info"})
    assert root.level == logging.INFO and len(root.handlers) == 1
    fmt = root.handlers[0].formatter._fmt
    assert "%(asctime)s" in fmt and "%(name)s" in fmt and "%(levelname)s" in fmt


def test_configure_logging_keeps_an_existing_setup(monkeypatch):
    root = logging.getLogger()
    existing = logging.NullHandler()
    monkeypatch.setattr(root, "handlers", [existing])
    app_mod.configure_logging({"GAMBIT_LOG_LEVEL": "DEBUG"})
    assert root.handlers == [existing]


def test_unknown_level_falls_back_to_info(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    app_mod.configure_logging({"GAMBIT_LOG_LEVEL": "chatty"})
    assert root.level == logging.INFO
