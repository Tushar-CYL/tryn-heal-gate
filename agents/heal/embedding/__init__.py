"""
Embedding encoder for Tryn-Heal.

Heal embeds failure signatures (component_type + error class + graph-state
hash) into the same 1024-dim space used by Gate, so fix-memory and any future
cross-agent signal can rely on a consistent embedding. Doc §9.2.

We re-export Gate's encoder. We must not do `from embedding import ...`
because that creates a circular reference (Python sees our own package
first when both `agents/heal` and `agents/gate` are on sys.path). The fix
is to import Gate's `embedding` module via `gate.embedding` and re-export
its public surface.
"""

from __future__ import annotations

# Import via gate.* so this Heal-side `embedding` package does not shadow itself.
from gate.embedding import encode, cosine, get_encoder  # noqa: F401  (re-export)

__all__ = ["encode", "cosine", "get_encoder"]
