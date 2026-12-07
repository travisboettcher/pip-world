# Backlog: Testing Lattice

The work that comes out of [AUDIT-test-lattice.md](AUDIT-test-lattice.md): what it's for, why it's in this order, and which lattice
cells it fills. This file is the tracker: update an item's status and branch as work moves, and tick the scorecard when a cell turns green.

Status: `todo` · `doing` · `review` (on a branch, waiting to merge) · `done` · `blocked` (say on what) · `dropped` (say why)

## Top 5

### 1. Fill Gate 0, plus the Gate 1 dependency audit

Cells: Correctness G0, Security G0, Security G1, Performance G0

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L1.1 | `.pre-commit-config.yaml`: ruff (lint), gitleaks, an HTML/JS linter for `web/`; each hook within the 30 s budget | done | ruff (F, E9), gitleaks, ESLint + @html-eslint a11y; all < 1 s |
| L1.2 | CI `lint` job: `pre-commit run --all-files` + mypy (non-strict) on `app/` | done | CI `lint` job; mypy non-strict, real-bug codes on |
| L1.3 | SAST in CI: Semgrep (`p/python`) or CodeQL | done | Semgrep `p/python` + `p/fastapi` (CI `sast`); 3 false positives suppressed with reasons |
| L1.4 | Pin dependencies into a lockfile; Dockerfile and CI install from it | done | `requirements*.lock` via `uv pip compile --generate-hashes`; README "Dependencies" |
| L1.5 | Dependency audit in CI (pip-audit or OSV Scanner), failing on known vulnerabilities | done | pip-audit (CI `audit`); clean |
| L1.6 | Image scan (Trivy) in the `image` job, failing on fixable HIGH/CRITICAL | done | Trivy in `image`; base pinned by digest + `apt-get upgrade` (7 HIGH fixed) |
| L1.7 | Dependabot (pip, GitHub Actions, Docker) | done | weekly; pip PRs need the locks regenerated (the lock test says so) |
| L1.8 | One full-history secret scan; findings handled | done | clean; CI `secrets` job scans full history |
| L1.9 | GitHub secret scanning + push protection turned on (repo settings: owner) | done | enabled 2026-12-04 via the API (`gh api -X PATCH repos/…`) |
| L1.10 | Prompt-size budget test per world (fake backend) | done | `tests/test_guide.py`; budgets ≈ +15% over today |

### 2. Gate 4 quick win: synthetic checks that know whether the agent is thinking

Cells: Correctness G4, partly Observability G4

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L2.1 | `/healthz` (or `/readyz`) reports the last tick time, and whether it's overdue, test-first | done | `/healthz`: `status` ok/overdue/starting/unknown, per-agent detail on owner host; `TICK_OVERDUE_SECONDS` |
| L2.2 | Release an image with L2.1 and upgrade `agent_world` / `ashfall` | done | v0.70.0 released 2026-12-05; agent_world, ashfall, pip_runner on 0.70.0 |
| L2.3 | Uptime Kuma: "ticked within N minutes" JSON monitors for both worlds | dropped | Prometheus's `WorldTickOverdue` (from `world_tick_overdue`, the same verdict as `/healthz`) covers it |
| L2.4 | Uptime Kuma: keyword monitor on the public page (`pip.techdebtor.io`) | done | Kuma 32 "Pip public page" (keyword) and 33 "Pip public state" (JSON query), 120 s, Email + Matrix; created 2026-12-06 |
| L2.5 | Kuma notifications to Matrix | done | Kuma and Alertmanager both post to the Matrix "Alerts" room as @uptime-kuma (separate tokens) |

**Kuma monitor specs** (L2.3–L2.5):

- **L2.3, one per world:** type *HTTP(s) - Json Query*.
  - URL: `https://agent-world.internal.techdebtor.io/healthz` and `https://ashfall.internal.techdebtor.io/healthz`.
  - Query `status`, expected value `ok`.
  - Interval 60 s, retries 2 (retry interval 60 s), timeout 10 s.
  - The overdue threshold is the app's `TICK_OVERDUE_SECONDS` (default 900), which knows about sleep. Don't use `last_tick_age` in Kuma, or it will alarm every night.
  - `starting` (a few seconds after a restart) and `unknown` both fail the check; the retries absorb a restart.
- **L2.4, the public page:**
  - Type *HTTP(s) - Keyword*, URL `https://pip.techdebtor.io/ui/`, keyword `src="dashboard.js"` (case-sensitive), interval ≥ 60 s (the public host caches and is rate-limited).
  - A keyword check alone would **not** have caught the 2026-11-22 outage: the HTML loaded and the JS broke. So also add a *Json Query* monitor on `https://pip.techdebtor.io/state` with query `$exists(identity.they) and $exists(agent)`, expected value `true`.
  - Optionally, `https://pip.techdebtor.io/healthz` with `status` == `ok`, which checks the public route through to the engine.
- **L2.5, Matrix notifications:**
  - A dedicated bot account (not the agent's own token) in a dedicated, **unencrypted** room. Kuma's Matrix notifier sends plain events.
  - Kuma needs the homeserver URL, the room's internal ID (`!…:server`) and the bot's access token.
  - Apply it to all monitors. Set "resend if down X times" to about 30.

### 3. Close the coverage contract: high-localisation tests for every integration path

Cells: Contracts G0, Contracts G2, groundwork for Contracts G4

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L3.1 | `BackendContract` suite: `FakeBackend`, `anthropic_backend`, `openai_compat` all pass, real backends via mocked HTTP (no network) | done | `tests/backend_contract.py`; 29 hand-built fixtures; fixed openai_compat non-object args |
| L3.2 | Re-record the backend fixtures from real responses once (needs API keys: owner) | done | Anthropic recorded from claude-haiku-5-5, 2026-12-06 (key from bws `CLAUDE_API_KEY`): additive drift only, contract green. OpenAI-compatible still hand-built |
| L3.3 | `RunnerContract` suite: the in-process path and `runner_service` over the socket | done | `tests/runner_contract.py`; real `runner_service` on a temp socket; fixed local path running non-`on_` functions |
| L3.4 | `/openapi.json` snapshot in the repo; a test fails when it changes unreviewed | done | `tests/fixtures/openapi.json`; regenerate with `scripts/update_openapi_snapshot.py` |
| L3.5 | Spectral lint + `oasdiff breaking` on the snapshot in CI | done | Spectral green on main (warnings only); `oasdiff breaking` ran on the first Dependabot PRs: no breaking changes |
| L3.6 | JSON Schemas for world-pack files; every shipped world validates; hook in pre-commit | done | `app/pack_schema/`; pre-commit hook + `tests/test_pack_schema.py` |

### 4. A Gate 2 job in CI against the built image

Cells: Correctness G2, Accessibility G1/G2, Security G2, Observability G2

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L4.1 | `ci/compose.yml`: engine + runner from the CI-built image, `LLM_BACKEND=fake` | done | `ci/compose.yml`: engine + runner from the built image, fake backend, project `pipci`, public host via a network alias |
| L4.2 | `service` pytest marker: health, a fake tick lands, a hook runs through the real socket, public host refuses writes | done | `tests/test_service.py` (`-m service`, skipped without `PIPCI_URL`): ticks land, a hook runs through the real socket, public refuses 7 writes |
| L4.3 | axe-core in the browser test, failing on serious/critical | done | `axe-playwright-python` (bundles axe-core); no serious/critical; fixed 2 moderate (tablist landmark, missing h1) |
| L4.4 | ZAP baseline against the container, owner and public modes | done | `ci/zap-baseline.sh` + `ci/zap-rules.tsv` (4 ignores with reasons); found missing security headers, fixed in `app/security_headers.py` |
| L4.5 | (optional) axe per dashboard panel, for high localisation | dropped | needs a fixture page per panel; axe reports per tab instead |

### 5. Observability foundation

Cells: Observability G4, Performance G4, Contracts G4, prerequisite for Observability G3

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L5.1 | JSON log formatter | done | `LOG_FORMAT=json` (`app/logs.py`); default `text` |
| L5.2 | `/metrics` (owner host only): ticks, tick duration, tokens by backend, refusals, runner failures, LLM parse errors, public refusals | done | `app/metrics.py`, `world_*` names; owner host only; see `docs/DESIGN-observability.md` |
| L5.3 | `~/docker/observability/`: Prometheus, Grafana, Loki, Alloy, Alertmanager → Matrix | done | running since 2026-12-05; all targets up; committed in ~/docker (749127a) |
| L5.4 | SLOs: ticks on schedule, public page up; token-spend alert | done | alerts route to the Alerts room; Kuma watches Prometheus, Alertmanager and Grafana |

## Found in production

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L7.1 | A talk scene that runs past a limit counts as overdue in `/healthz` (and so in `world_tick_overdue` and `WorldTickOverdue`): today `talking` is never overdue, so a hung scene goes unnoticed | done | talks record their start (`World.talks_since`); `next_due` gives a talk start + `STRETCH_MINUTES`, so a hung one turns overdue |
| L7.2 | `/metrics` names and labels are a reviewed snapshot (`tests/fixtures/metrics.json`), checked against the homelab's rules and dashboard where present | done | the metrics became an integration path with consumers outside the repo |
| L7.3 | D1: frame untrusted text so it can't pass for the engine's own lines (visitor messages and tool results keep line breaks; a book's `>>>` closes the narrator's quote) | todo | owner decision; options in `docs/DESIGN-security.md`; held by strict xfails |
| L7.4 | D2: bound how much of the inbox one turn shows (200 messages make one ~400k-character prompt) | todo | owner decision; options in `docs/DESIGN-security.md`; held by a strict xfail |
| L7.5 | Confirm the public view should list module source (`/modules`); ZAP flags it (10099), ignored as intended for now | todo | owner |
| L7.6 | The page's layout shift (CLS 0.38–0.64) costs most of its Lighthouse performance score | todo | |
| L7.7 | A tick does ~0.1 s of synchronous work, so visitors stall while all agents tick at once (seen under Gate 3's load) | todo | |
| L7.8 | In one fresh stack Pip's world had no 3D layout for its agent's place after 10+ minutes (Ashfall's had one): maybe an engine bug | todo | seen in Gate 3's local run |
| L7.9 | Gate 3 allows module hook timeouts up to 1% of runs (11 in ~1,900 under ZAP and load 15): revisit if it's noise or a real runner limit | todo | |
| L7.10 | Gate 1 is over its budget: the unit-test jobs take 11–20 min on GitHub (budget < 5 min; CLAUDE.md still says ~15 s). Profile with `--durations`, then parallelise (`pytest-xdist`) and/or move the slowest to a later gate | todo | every CI run since at least 2026-12-05 |

## Gate 3 (an ephemeral stack in CI, not a staging server)

Decided 2026-12-06: Gate 3 runs nightly and on release tags against the built image as a two-world stack on GitHub's runners
(`.github/workflows/gate3.yml`, `ci/compose.gate3.yml`); a `v*` tag publishes only after it passes. No long-running staging on the host.

| ID | Task | Status | Branch / notes |
|---|---|---|---|
| L6.1 | `~/docker/pip_staging/`: fake backend, own runner and socket volume, resource limits, fixture DB | dropped | Gate 3 runs on an ephemeral stack in CI instead |
| L6.2 | n8n flow: redeploy staging when `image.yml` publishes a `sha-` tag | dropped | nothing long-running to redeploy |
| L6.3 | Playwright E2E critical paths against staging (in the Playwright image) | done | `tests/test_e2e.py` (`-m e2e`): chat, a tick on the page, every tab, the public page, health, writes refused |
| L6.4 | Staged axe audit, ZAP full scan, Nuclei | done | staged axe (incl. the 3D scene and map; fixed 3 issues), ZAP full scan with the OpenAPI imported; Nuclei not added |
| L6.5 | `@pytest.mark.security` on the public-view and sandbox tests; prompt-injection fixtures | done | 40 tests, `pytest -m security` (166); fixed 4 weaknesses; D1/D2 open (L7.3, L7.4) |
| L6.6 | Trace + log verification against staging | done | `tests/test_stack_logs.py` (`-m verify`): JSON logs, no ERROR, ticks, LLM errors, hooks, refusals; no tracing in the app |
| L6.7 | Nightly k6 load run, off-hours | done | k6 50 VUs / 60 s in CI: errors < 1%, page p95 < 500 ms |

## Later / deferred

- ~~Kill 12 old surviving mutants in `Agent._sleep` and 1 in `Agent.tick`~~: done 2026-12-05. 6 were on a flag nothing read
  (`_urgent`, removed); the rest have tests in `tests/test_mut_loop_sleep.py`. Originally:, in lines this work didn't change: resetting the `_force` and
  `_urgent` flags, the `min_tick_interval` wait after an event, and the wake reason passed on. Found by the 2026-12-04 scoped run.
- ~~Nightly diff-scoped mutation run in CI~~: done 2026-12-05 (`.github/workflows/mutation.yml`, `scripts/mutation_scope.py`)
- ~~Lighthouse CI on the dashboard and public page~~: done 2026-12-06, in Gate 2's `service` job (a11y and SEO ≥ 0.95)
- Plausible on the public page
- CrowdSec + Traefik bouncer on the edge
- Tempo/Jaeger, LHCI server, Dependency-Track, Falco: only when a need shows up
- Pact Broker: only if an API consumer leaves this repo
- Clear Spectral's warnings on the OpenAPI snapshot (operation tags, an info description)
- 97 older surviving mutants in large functions items 4 and 5 touched by a line or two (`GameMaster.ask`, `Agent._tick`,
  `_scene_line`, `_converse`, `_run_tool`, `layouts.build_part`'s params default): gaps that predate this work
- Decide whether anything should frame the dashboard: `frame-ancestors 'self'` / `X-Frame-Options: SAMEORIGIN` now forbid it
  (nothing in `~/docker` does today; widen it in `app/security_headers.py`)

## Scorecard

Update as cells turn green. ✅ in place · 🟡 partial · ❌ missing · ⬜ empty / not applicable

| | Correctness | Contracts | Accessibility | Security | Performance | Observability |
|---|---|---|---|---|---|---|
| **G0** | ✅ | ✅ | ✅ | ✅ | ✅ | ⬜ |
| **G1** | ✅ | ⬜ | 🟡 | ✅ | ⬜ | ⬜ |
| **G2** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **G3** | ✅ | ⬜ | ✅ | ✅ | ✅ | ✅ |
| **G4** | ✅ | ✅ | ⬜ | 🟡 | 🟡 | ✅ |

Coverage contract (integration paths with a high-localisation test at ≤ G1): 8 of 8, with /metrics → the homelab's rules and
dashboard (L7.2). Anthropic against recorded responses; the OpenAI-compatible backend against hand-built ones.

G3 confirmed on GitHub 2026-12-07 (`gate3.yml`, 8 min; the first run caught a ZAP false positive, scoped out). G4 security (runtime: CrowdSec on the edge) and performance (real-user monitoring)
are partial. G4 performance
has token spend; real-user monitoring (Plausible on the public page) is still open.

## Log

- 2026-12-04: audit written; backlog created; items 1–3 started.
- 2026-12-04: items 1–3 merged (`feat/lattice-1-3`). Contract tests found and fixed two bugs: openai_compat passed non-object tool
  arguments to tools, and the in-process runner ran module functions that weren't hooks. Gitleaks over the full history: clean.
  Owner to-dos: L1.9, L2.2–L2.5, L3.2, and watching the first PR's `api-contract` job (L3.5).
- 2026-12-04: mutation on the changed functions: 96.0% (335 of 349 caught). The 14 left are 1 equivalent (`holds`: a missing
  sleep time read as 0 or 1) and 13 older ones (see Later). `scripts` added to mutmut's `also_copy`: the new tests read it.
  Clear `mutants/` after deleting or renaming a test, or mutmut keeps running the stale copy.
- 2026-12-05: fixed a flaky test (`test_meeting.py` compared rounded timestamps across a second boundary; it failed PR #20).
  Dependabot grouped to one PR per ecosystem (the first run opened 14). Nightly scoped mutation in CI. The old `_sleep`/`tick`
  survivors handled. Items 4 and 5 started.
- 2026-12-05: items 4 and 5 merged. ZAP found no security headers (now a middleware with a CSP; inline styles moved to the CSSOM
  so the CSP needs no `unsafe-inline`). axe found two moderate issues, fixed. A flake in the Ashfall day was a real sandbox race:
  a hook ending just as its time ran out raised ProcessLookupError out of the runner; fixed with a regression test.
  Owner to deploy the observability stack (`~/docker/observability/README.md`) and set `LOG_FORMAT=json` on the deployments.
  Mutation over the changed code: at least 98.7% (460+ killed in the new modules and the hook/sandbox code; 6 survivors in changed
  lines, 4 equivalent and 2 in an older expression). Whole functions: ~92.8%, the rest older gaps (see Later).
- 2026-12-06: the observability stack is running and v0.70.0 is deployed; every target up, no alerts. Alerts share Kuma's Matrix
  room. Left at Gate 4: the public page in Kuma (L2.4) and the talk-scene blind spot (L7.1).
- 2026-12-06: the public page's Kuma monitors created (L2.4); Dependabot's Actions group merged.
- 2026-12-06: Anthropic fixtures recorded from the deployed model (L3.2); the vendor's bodies only added fields.
- 2026-12-06: L7.1 (a hung talk is overdue), the /metrics snapshot, Gate 3 as an ephemeral CI stack gating releases, Lighthouse at
  Gate 2, and the prompt-injection suite (4 weaknesses fixed; D1 and D2 need the owner). Every lattice cell but G3 contracts (not
  needed), G4 security and G4 performance is now green.
- 2026-12-07: Gate 3 green on GitHub in 8 min; Gate 1 found over budget (L7.10).
