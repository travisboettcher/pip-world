# Backlog: Testing Lattice

The work that comes out of [AUDIT-test-lattice.md](AUDIT-test-lattice.md): what it's for, why it's in this order, and which lattice
cells it fills. This file is the tracker: update an item's status and branch as work moves, and tick the scorecard when a cell turns green.

Status: `todo` · `doing` · `review` (on a branch, waiting to merge) · `done` · `blocked` (say on what) · `dropped` (say why)

## Top 5

### 1. Fill Gate 0, plus the Gate 1 dependency audit

Cells: Correctness G0, Security G0, Security G1, Performance G0

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L1.1 | `.pre-commit-config.yaml`: ruff (lint), gitleaks, an HTML/JS linter for `web/`; each hook within the 30 s budget | todo | |
| L1.2 | CI `lint` job: `pre-commit run --all-files` + mypy (non-strict) on `app/` | todo | |
| L1.3 | SAST in CI: Semgrep (`p/python`) or CodeQL | todo | |
| L1.4 | Pin dependencies into a lockfile; Dockerfile and CI install from it | todo | |
| L1.5 | Dependency audit in CI (pip-audit or OSV Scanner), failing on known vulnerabilities | todo | |
| L1.6 | Image scan (Trivy) in the `image` job, failing on fixable HIGH/CRITICAL | todo | |
| L1.7 | Dependabot (pip, GitHub Actions, Docker) | todo | |
| L1.8 | One full-history secret scan; findings handled | todo | |
| L1.9 | GitHub secret scanning + push protection turned on (repo settings: owner) | todo | owner |
| L1.10 | Prompt-size budget test per world (fake backend) | todo | |

### 2. Gate 4 quick win: synthetic checks that know whether the agent is thinking

Cells: Correctness G4, partly Observability G4

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L2.1 | `/healthz` (or `/readyz`) reports the last tick time, and whether it's overdue, test-first | todo | |
| L2.2 | Release an image with L2.1 and upgrade `agent_world` / `ashfall` | todo | owner |
| L2.3 | Uptime Kuma: "ticked within N minutes" JSON monitors for both worlds | todo | |
| L2.4 | Uptime Kuma: keyword monitor on the public page (`pip.techdebtor.io`) | todo | |
| L2.5 | Kuma notifications to Matrix | todo | |

### 3. Close the coverage contract: high-localisation tests for every integration path

Cells: Contracts G0, Contracts G2, groundwork for Contracts G4

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L3.1 | `BackendContract` suite: `FakeBackend`, `anthropic_backend`, `openai_compat` all pass, real backends via mocked HTTP (no network) | todo | |
| L3.2 | Re-record the backend fixtures from real responses once (needs API keys: owner) | todo | owner |
| L3.3 | `RunnerContract` suite: the in-process path and `runner_service` over the socket | todo | |
| L3.4 | `/openapi.json` snapshot in the repo; a test fails when it changes unreviewed | todo | |
| L3.5 | Spectral lint + `oasdiff breaking` on the snapshot in CI | todo | |
| L3.6 | JSON Schemas for world-pack files; every shipped world validates; hook in pre-commit | todo | |

### 4. A Gate 2 job in CI against the built image

Cells: Correctness G2, Accessibility G1/G2, Security G2, Observability G2

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L4.1 | `ci/compose.yml`: engine + runner from the CI-built image, `LLM_BACKEND=fake` | todo | |
| L4.2 | `service` pytest marker: health, a fake tick lands, a hook runs through the real socket, public host refuses writes | todo | |
| L4.3 | axe-core in the browser test, failing on serious/critical | todo | |
| L4.4 | ZAP baseline against the container, owner and public modes | todo | |
| L4.5 | (optional) axe per dashboard panel, for high localisation | todo | |

### 5. Observability foundation

Cells: Observability G4, Performance G4, Contracts G4, prerequisite for Observability G3

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L5.1 | JSON log formatter | todo | |
| L5.2 | `/metrics` (owner host only): ticks, tick duration, tokens by backend, refusals, runner failures, LLM parse errors, public refusals | todo | |
| L5.3 | `~/docker/observability/`: Prometheus, Grafana, Loki, Alloy, Alertmanager → Matrix | todo | |
| L5.4 | SLOs: ticks on schedule, public page up; token-spend alert | todo | |

## Next: staging and Gate 3

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L6.1 | `~/docker/pip_staging/`: fake backend, own runner and socket volume, resource limits, fixture DB | todo | |
| L6.2 | n8n flow: redeploy staging when `image.yml` publishes a `sha-` tag | todo | |
| L6.3 | Playwright E2E critical paths against staging (in the Playwright image) | todo | |
| L6.4 | Staged axe audit, ZAP full scan, Nuclei | todo | |
| L6.5 | `@pytest.mark.security` on the public-view and sandbox tests; prompt-injection fixtures | todo | |
| L6.6 | Trace + log verification against staging | todo | |
| L6.7 | Nightly k6 load run, off-hours | todo | |

## Later / deferred

- Nightly diff-scoped mutation run in CI (GitHub's runners, never the homelab)
- Lighthouse CI on the dashboard and public page
- Plausible on the public page
- CrowdSec + Traefik bouncer on the edge
- Tempo/Jaeger, LHCI server, Dependency-Track, Falco: only when a need shows up
- Pact Broker: only if an API consumer leaves this repo

## Scorecard

Update as cells turn green. ✅ in place · 🟡 partial · ❌ missing · ⬜ empty / not applicable

| | Correctness | Contracts | Accessibility | Security | Performance | Observability |
|---|---|---|---|---|---|---|
| **G0** | ❌ | ❌ | ❌ | ❌ | ❌ | ⬜ |
| **G1** | ✅ | ⬜ | ❌ | ❌ | ⬜ | ⬜ |
| **G2** | 🟡 | 🟡 | ❌ | ❌ | ❌ | ❌ |
| **G3** | 🟡 | ⬜ | ❌ | 🟡 | ❌ | ❌ |
| **G4** | 🟡 | ❌ | ⬜ | 🟡 | 🟡 | 🟡 |

Coverage contract (integration paths with a high-localisation test at ≤ G1): 3 of 7.

## Log

- 2026-12-04: audit written; backlog created; items 1–3 started.
