"""Unit tests for the 7-day rotating file logs added to Tryn-Heal.

The same ``_add_rotating_file_handler`` logic ships in gate.main; heal.main is
imported here because its module import is side-effect-free (gate.main runs
tracing + logging config at import time).
"""

from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler

import pytest

from heal import main as heal_main


@pytest.fixture
def fresh_root():
    root = logging.getLogger()
    saved = root.handlers[:]
    root.handlers.clear()
    yield root
    root.handlers[:] = saved


def _file_handlers(root):
    return [h for h in root.handlers if isinstance(h, TimedRotatingFileHandler)]


def test_no_log_dir_means_no_file_handler(fresh_root, monkeypatch):
    monkeypatch.delenv("LOG_DIR", raising=False)
    heal_main._add_rotating_file_handler(fresh_root, logging.Formatter("%(message)s"))
    assert _file_handlers(fresh_root) == []


def test_file_handler_rotates_at_midnight_keeping_7_days(fresh_root, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("LOG_RETENTION_DAYS", "7")
    heal_main._add_rotating_file_handler(fresh_root, logging.Formatter("%(message)s"))

    handlers = _file_handlers(fresh_root)
    assert len(handlers) == 1
    fh = handlers[0]
    assert fh.backupCount == 7
    assert fh.when == "MIDNIGHT"
    assert fh.baseFilename == str(tmp_path / "heal.log")


def test_retention_override_is_respected(fresh_root, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("LOG_RETENTION_DAYS", "14")
    heal_main._add_rotating_file_handler(fresh_root, logging.Formatter("%(message)s"))
    assert _file_handlers(fresh_root)[0].backupCount == 14


def test_bad_retention_falls_back_to_7(fresh_root, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("LOG_RETENTION_DAYS", "not-a-number")
    heal_main._add_rotating_file_handler(fresh_root, logging.Formatter("%(message)s"))
    assert _file_handlers(fresh_root)[0].backupCount == 7


def test_file_handler_actually_writes(fresh_root, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    heal_main._add_rotating_file_handler(fresh_root, logging.Formatter("%(message)s"))
    fresh_root.setLevel(logging.INFO)
    logging.getLogger("heal.test").info("hello-rotation")
    for h in _file_handlers(fresh_root):
        h.flush()
    assert (tmp_path / "heal.log").read_text(encoding="utf-8").strip().endswith("hello-rotation")
