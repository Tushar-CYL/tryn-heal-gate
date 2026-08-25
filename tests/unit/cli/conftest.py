"""Make the repo-root ``cli`` package importable for the CLI unit tests.

The global ``pytest.ini`` sets ``pythonpath = agents`` (so ``gate`` / ``heal``
import cleanly) but not the repo root, where the operator CLI lives. Adding
the repo root here is scoped to this directory's tests.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
