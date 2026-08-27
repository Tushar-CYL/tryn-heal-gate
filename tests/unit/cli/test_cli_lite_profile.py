"""Unit tests for the low-RAM ("lite") profile auto-detection in `tryn start`."""

from __future__ import annotations

from cli.commands import start
from cli.utils import preflight


def test_explicit_lite_true_wins(monkeypatch):
    # Even on a huge box, an explicit --lite is honored.
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: 64.0)
    assert start._resolve_lite(True) is True


def test_explicit_no_lite_wins(monkeypatch):
    # Even on a tiny box, an explicit --no-lite is honored.
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: 4.0)
    assert start._resolve_lite(False) is False


def test_auto_enables_on_low_ram(monkeypatch):
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: 7.0)  # client's box
    assert start._resolve_lite(None) is True


def test_auto_disabled_on_ample_ram(monkeypatch):
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: 16.0)
    assert start._resolve_lite(None) is False


def test_auto_defaults_off_when_ram_unknown(monkeypatch):
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: None)
    assert start._resolve_lite(None) is False


def test_boundary_near_8gb(monkeypatch):
    # 7.7 GB box that reports "8" should NOT trigger lite (the +0.5 grace,
    # mirroring the preflight RAM check).
    monkeypatch.setattr(preflight, "_total_ram_gb", lambda: 7.7)
    assert start._resolve_lite(None) is False
