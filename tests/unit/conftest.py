"""
Top-level conftest for ``tests/unit/``.

Resolves the bare-name import conflict between ``tests/unit/gate`` and
``tests/unit/heal``: both conftests previously tried to insert their
agent directory at ``sys.path[0]`` so that ``from services import ...``,
``from config import ...``, ``from agent import ...`` (used inside the
agent source files) would resolve to the right copy. With both
directories in the test command, whichever conftest loaded LAST won
``sys.path[0]``, and the other test suite's bare imports broke.

This conftest loads first (it's the topmost tests/unit/conftest.py),
and takes responsibility for path management via a ``pytest_collect_file``
hook that fires BEFORE pytest imports each test module. We swap
``sys.path[0]`` and purge cached modules from the OTHER agent directory
so subsequent bare-name imports inside the test module resolve against
the right copy.

The individual gate/heal conftests still set up fixtures (unique_id,
cleanup_agent, etc.) but no longer fight over sys.path[0]. They leave
``sys.path`` alone except for adding the directory they're testing if
it isn't already present (for ``from gate.X`` / ``from heal.X`` qualified
imports used in the test modules themselves).

Phase 10 addition: also purge ``tests/unit/`` sub-directories that
shadow real agent sub-packages (``fabric``, ``observability``, ``offline``,
``security``, ``infra``, ``quality``). When pytest collects an agent
test module, those empty test-package stubs would otherwise shadow
``agents/gate/fabric/`` and ``agents/heal/fabric/`` on bare-name imports
like ``from fabric import publisher`` — the root cause of the 9
heal-test collection errors fixed in Phase 10.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
GATE_DIR = REPO_ROOT / "agents" / "gate"
HEAL_DIR = REPO_ROOT / "agents" / "heal"
TESTS_UNIT_DIR = HERE

# Sub-packages in tests/unit/ that have the same name as a real agent
# sub-package. Their empty __init__.py files would shadow the real
# package on bare-name imports — e.g. ``from fabric import publisher``
# inside heal's agent.py resolves to tests/unit/fabric/__init__.py
# instead of agents/heal/fabric/__init__.py if both are on sys.path.
SHADOWING_TEST_DIRS = (
    "fabric",
    "observability",
    "offline",
    "security",
    "infra",
    "quality",
    "cli",
)


def _swap_sys_path_for(item_path: str) -> None:
    """Ensure sys.path[0] is the agent dir that owns ``item_path``.

    Also drops cached modules sourced from the *other* agent directory
    and from tests/unit's shadowing sub-packages so subsequent bare-name
    imports resolve against the target's real package.
    """
    if not item_path:
        return
    p = str(Path(item_path).resolve()).replace("\\", "/")
    target: Path | None = None
    gate_str = str(GATE_DIR).replace("\\", "/")
    heal_str = str(HEAL_DIR).replace("\\", "/")
    # Match either the agent dir itself (collector-level call) or a
    # test file living under that agent's tests/unit/<dir> tree.
    if p == gate_str or "/agents/gate/" in p:
        target = GATE_DIR
    elif p == heal_str or "/agents/heal/" in p:
        target = HEAL_DIR
    # Also match tests/unit/gate|heal paths.
    elif "/tests/unit/gate" in p:
        target = GATE_DIR
    elif "/tests/unit/heal" in p:
        target = HEAL_DIR
    if target is None:
        return
    target_str = str(target)
    other = HEAL_DIR if target is GATE_DIR else GATE_DIR
    other_str = str(other)

    # Drop cached modules from the OTHER agent directory — they would
    # shadow the target's bare-name packages on next import.
    for mod in list(sys.modules):
        mod_obj = sys.modules.get(mod)
        mod_file = getattr(mod_obj, "__file__", None) or ""
        if mod_file.startswith(other_str):
            sys.modules.pop(mod, None)

    # v1.0.0 — Drop BARE-NAME modules whose __file__ resolves to *either*
    # agent directory. When pytest collects gate tests first (alphabetical
    # order: gate < heal), it caches the module `agent` pointing at
    # agents/gate/agent.py. By the time heal collection starts and we
    # swap sys.path, the cached `agent` module is still there — so
    # `from agent import node_query_graph` inside heal tests resolves to
    # gate's version and ImportError fires. Drop the bare-name packages
    # from sys.modules so the next import re-resolves against the newly
    # inserted target path.
    BARE_NAME_PACKAGES = ("agent", "graph", "services", "config",
                          "schemas", "main", "middleware", "routers",
                          "fabric", "embedding", "observability")
    for mod_name in BARE_NAME_PACKAGES:
        sys.modules.pop(mod_name, None)
    # Also drop any sub-modules under those packages that pytest may
    # have already touched (e.g. agent.foo, services.redis_client).
    for mod_name in list(sys.modules):
        if "." not in mod_name:
            continue
        top = mod_name.split(".", 1)[0]
        if top in BARE_NAME_PACKAGES:
            sys.modules.pop(mod_name, None)

    # Drop cached modules loaded from tests/unit/<shadow>/__init__.py —
    # these are empty stubs that would otherwise mask the real agent
    # sub-package on the next bare-name import (e.g. ``from fabric``).
    tests_unit_str = str(TESTS_UNIT_DIR).replace("\\", "/")
    for mod in list(sys.modules):
        mod_obj = sys.modules.get(mod)
        mod_file = getattr(mod_obj, "__file__", None) or ""
        mod_file = mod_file.replace("\\", "/")
        if mod_file.startswith(tests_unit_str + "/"):
            # Strip tests/unit/ prefix, check if remaining path[0] is a shadow
            tail = mod_file[len(tests_unit_str) + 1 :]
            first_segment = tail.split("/", 1)[0]
            if first_segment in SHADOWING_TEST_DIRS:
                sys.modules.pop(mod, None)

    # Phase 10 — also strip tests/unit/ shadow directories from sys.path
    # itself. The earlier purge only cleared cached modules, but the next
    # bare-name import (``from fabric import publisher``) walks sys.path
    # again. Without removing the path entry, Python re-imports the empty
    # tests/unit/fabric/__init__.py. We replace the path entry by moving
    # it past the real agent dir so Python finds the real package first.
    tests_unit_path = str(TESTS_UNIT_DIR)
    if tests_unit_path in sys.path:
        sys.path.remove(tests_unit_path)
    # Re-append at end (after everything else) so the bare-name imports
    # inside the agent code don't accidentally re-bind to the test stub
    # before the real package is found.
    sys.path.append(tests_unit_path)

    # Re-insert the target at position 0. Remove any earlier occurrence
    # first so we don't end up with duplicates in the middle.
    while target_str in sys.path:
        sys.path.remove(target_str)
    sys.path.insert(0, target_str)


@pytest.hookimpl(tryfirst=True)
def pytest_collectstart(collector):
    """Swap sys.path before pytest imports each test module."""
    fspath = getattr(collector, "fspath", None)
    if fspath is None:
        return
    _swap_sys_path_for(str(fspath))


def pytest_pycollect_makemodule(module_path, parent):
    """Swap sys.path just before each test MODULE is imported. Without
    this hook, pytest only fires collectstart for the top-level test
    directory, not for each .py file — and by then ``agent`` (gate's
    version) is already cached and shadowing heal's bare-name imports.
    """
    _swap_sys_path_for(str(module_path))
