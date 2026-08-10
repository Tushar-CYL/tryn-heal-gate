# UI tests (Playwright)

End-to-end tests that drive the React control plane at
`http://localhost:3100`. The tests cover the five screens listed in the
master spec §19/§23 plus the extra `/healing` route.

## Setup

```bash
pip install playwright pytest-playwright
playwright install chromium

# Bring the stack up
bash scripts/verify-all-phases.sh

# Run the tests
pytest tests/ui/ -v
```

The whole module is skipped automatically if the UI is not reachable
at localhost:3100, so it's safe to run on hosts without the stack.

## What's tested

| file                    | screens                                                |
|-------------------------|--------------------------------------------------------|
| `test_ui_playwright.py` | agents, approvals, graph, config.model, audit, healing |

The tests check that each route renders *something* on the page —
either a `<svg>` (graph) or text mentioning the topic. They do not
deeply inspect the rendered DOM because the React app uses TanStack
Router, which renders route components lazily and the exact markup
varies.

For deeper testing, extend each `test_*` to assert specific UI elements
your team wants locked down (e.g. "Approval card has Approve button
that POSTs to /gate/approve/{id}").