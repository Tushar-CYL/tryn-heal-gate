"""CLI package — Tryn-Observed operator surface (spec §13)."""

# Force UTF-8 stdout/stderr so the banner (block-drawing glyphs) and the
# ✓/✗/·/— characters render on Windows consoles, whose default code page
# (cp1252) cannot encode them and would otherwise raise UnicodeEncodeError.
# This runs on package import, before any rich Console is constructed.
import sys as _sys

for _stream in (_sys.stdout, _sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):  # pragma: no cover - non-reconfigurable stream
        pass
