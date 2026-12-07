# Audit: pip-world against the Testing Lattice

*2026-12-04. A snapshot of what checks this repo and its deployment in `~/docker` have, measured against the
[Testing Lattice Model](https://testing-lattice-model.netlify.app/) (Shubham Sharma).*

## The model, briefly

The lattice has **three axes**:

- **Gate**: when a check runs, and how fast it must be. Each gate is a *blocking* threshold in the pipeline.
- **Quality attribute**: what property is verified.
- **Fault localisation**: how precisely a failure points to its cause.
  - **H**: high, the exact function, module or line.
  - **M**: mid, a service or component boundary.
  - **L**: low, a system-level symptom.

It prescribes **a coverage contract, not a shape**:

> Every integration path has at least one high-localisation test at Gate 1 or below.

That backing is what makes low-localisation tests (end-to-end, synthetic monitoring, real-user monitoring) legitimate at Gates 3 and 4.
Without it, "a Gate 3 failure triggers an expensive full-system debugging cycle."

**Adoption, per the model:** "Audit your current suite against the grid. Empty cells expose your actual risk surface. Fill cells in gate
order, starting from 0." But "don't wait for a perfect Gate 3 before populating Gate 4": a synthetic check "takes an hour to configure and
gives you immediate production coverage." Two of its framings bear on priorities here:

- "A Gate 0 with empty cells is a build configuration failure."
- "No Gate 4 coverage = untested software."

| Gate | When | Budget | Correctness | Contracts | Accessibility | Security | Performance | Observability |
|---|---|---|---|---|---|---|---|---|
| **0** | pre-commit | < 30 s | types + lint **H** | schema linting **H** | static a11y lint **H** | secret scan + SAST **H** | bundle budget **H** | — |
| **1** | pre-merge | < 5 min | unit + mutation **H** | — | component axe **H** | dependency audit **M** | — | — |
| **2** | pre-deploy | < 15 min | integration **M** | consumer contracts **H** | pa11y / Lighthouse a11y **M** | DAST **M** | Lighthouse CI **M** | preview smoke **L** |
| **3** | pre-production | < 30 min | E2E critical paths **L** | broker verification **H** | staged axe audit **M** | security regression **M** | load **M** | trace + log verification **M** |
| **4** | continuous | — | synthetic monitoring **L** | production contract monitoring **M** | — | runtime security **L** | real-user monitoring **L** | SLO / alerting **L** |

The model assumes a TypeScript front end. In this repo that maps to Python (FastAPI engine) plus about 155 KB of hand-written, unbundled
JS in `web/`, so each cell below uses the Python equivalent. Tool names in the cells marked *(catalogue)* come from the model's own tool
catalogue.

## Where things stand today

The **correctness column at Gates 0–2 is strong**: test-first development, about 120 test files, 95% line coverage, a 95% mutation gate,
six-timezone CI, a Playwright browser job, and an Ashfall day that proves the engine against a second world. **Almost everything from
Gate 2 rightward and from Gate 3 down is missing**, and **two integration paths break the coverage contract** (see below). The reasons
are structural, not neglect:

1. **Gate 0 is empty.** There is no pre-commit hook, linter or type checker (only `pyflakes` is in the venv), and no secret scan. The
   repo is public and the app holds several API keys. By the model's terms this is a build-configuration failure, and the cheapest to fix.
2. **There is no environment between CI and production.** CI builds an image, and the owner moves a tag in `~/docker/agent_world/agent_world.hll`.
   No staging or preview stack exists for Gate 2/3 checks to run against.
3. **CI runs on GitHub-hosted runners**, which can't reach anything in the homelab (`*.internal.techdebtor.io`).
4. **There is no metrics or logs stack.** Uptime Kuma, Diun, Plausible and Watchtower exist. Prometheus, Grafana and Loki do not. The app
   logs plain text to stdout and exposes `/healthz` only, which says the process is up, not that the agent is thinking.
5. **Dependencies are unpinned** (`>=` in `requirements*.txt`, no lockfile), so builds aren't reproducible and audits have nothing fixed to check.

One enabling fact: **`LLM_BACKEND=fake` already exists**, so a staging instance costs no API spend and behaves deterministically. That makes
Gates 2–3 cheap here.

## The coverage contract: integration paths

These are pip-world's integration paths. For each one, does a high-localisation test exist at Gate 1 or below?

| Integration path | High-localisation test at ≤ G1? | Evidence | What closes it |
|---|---|---|---|
| Engine ↔ **Channels** (Matrix, …) | ✅ | `tests/channel_contract.py`: a shared contract suite every channel subclasses; `test_matrix_channel.py` runs it over a fake transport. | — (the pattern to copy) |
| Engine ↔ **public view** (anonymous visitors) | ✅ | `test_public_view.py` pins the allowlist, redaction, caps and refusals at unit level. | — |
| Engine ↔ **module code** (hooks, effects) | ✅ | `test_module_hooks*.py`, `test_mut_module_*`, the Ashfall day. | — |
| Engine ↔ **module runner** (JSON over a Unix socket, separate container) | ❌ | The hook logic is tested in process. The socket protocol between `sandbox.py` and `runner_service.py` has no contract suite, so a protocol change that both sides don't agree on fails only in the deployed pair. | A `RunnerContract` suite run against both the in-process path and `runner_service` (G1, **H**). |
| Engine ↔ **LLM vendors** (`anthropic_backend.py`, `openai_compat.py`) | ❌ | Both are excluded from mutation and faked everywhere. Nothing checks the wire format they send and parse. Vendor drift surfaces only as tick errors in production. | A `BackendContract` suite that `FakeBackend` and both real backends pass, the real ones against recorded responses (G1/G2, **H**). |
| API ↔ **dashboard JS and `pipchat`** | 🟡 | `test_api*.py` covers endpoints from the Python side. The browser job catches breakage only as a low-localisation "the page errored". There's no schema both sides check against. | Snapshot `/openapi.json` and lint/diff it (G0, **H**), plus **schemathesis** against it (G2). |
| **World packs** ↔ engine (`worlds/*/*.json`) | 🟡 | Validated by engine code at load time (tested), but no schema a pack author can check against before running. | JSON Schemas for pack files, checked in pre-commit (G0, **H**). |

The two red rows are also the two places the repo depends on something it doesn't control or deploys separately, which is why they rank high below.

## Cell by cell

Legend: ✅ in place · 🟡 partial / informal · ❌ missing · ⬜ empty in the lattice, or not applicable here. The localisation the model gives
each cell is in brackets.

### Correctness

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0 | Types + lint [H] | ❌ | No ruff/mypy/pyright config or hook. JS has no linting at all. | **ruff** (lint + format) and **mypy** or **pyright** (start in non-strict mode on `app/`), plus **ESLint** or **Biome** *(catalogue)* for `web/`, through the `pre-commit` framework. Mirror these as a CI job so the hook isn't the only enforcement. |
| 1 | Unit + mutation [H] | ✅ / 🟡 | `pytest` on 6 TZs in CI. `mutmut` with a 95% gate (`scripts/mutation-gate.sh`), but it runs **locally by convention, not in CI**. | Diff-scoped mutation in CI: a nightly or `workflow_dispatch` job that runs `mutmut` on the files changed since the last tag. A full run (~30 min, 20k mutants) is too slow for the 5-min budget, and per CLAUDE.md it must never run in parallel on the shared host, so it belongs on GitHub's runners, not the homelab. |
| 2 | Integration [M] | 🟡 | Many tests are integration-shaped already (FastAPI `TestClient`, the Ashfall day, `pip-runner` sandbox tests). Nothing exercises **the built image** with the runner over the real Unix socket. | A **compose-based service test**: bring up `pip-world` + `pip-runner` from the CI-built image with `LLM_BACKEND=fake` and hit the API with pytest (`docker compose up --wait`). This catches the class of bug where every unit test passes but the container doesn't (the public page outage, 2026-11-22 to 12-04, was this shape). |
| 3 | E2E critical paths [L] | 🟡 | `tests/test_public_render.py` (browser job) loads each world, public and private, every tab, with no console errors, against an in-process server. | Run the same Playwright suite against **a staging deployment** of the image, and add the critical journeys: chat with the agent, the public page, `pipchat` round-trip, a full fake-LLM tick. |
| 4 | Synthetic monitoring [L] | 🟡 | Uptime Kuma exists, and the image has a `HEALTHCHECK`. Whether Kuma has HTTP monitors on `pip.techdebtor.io` and `agent-world.internal` isn't recorded in either repo. `/healthz` can't tell "up" from "thinking". | Kuma **keyword/JSON monitors** on the public page and on a "last tick within N minutes" field (add one to `/healthz` or a new `/readyz`). The model's "an hour to configure" applies directly. Later, a scheduled Playwright check (the **Checkly** pattern *(catalogue)*, self-hosted). |

### Contracts

This repo has real contracts, though none is the OpenAPI/Pact kind the model assumes. The coverage-contract table above lists them.

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0 | Schema linting [H] | ❌ | World-pack JSON is validated by engine code at load time, not by a schema. No OpenAPI snapshot. | **JSON Schemas** for world-pack files, checked with `check-jsonschema` in pre-commit. Snapshot FastAPI's `/openapi.json` into the repo and lint it with **Spectral** *(catalogue)*. Diff it in CI with **oasdiff** to flag breaking changes. |
| 1 | — | ⬜ | | |
| 2 | Consumer contract tests [H] | 🟡 | `ChannelContract` is exactly this pattern. `test_public_view.py` pins the public API's fields. The LLM backends and the runner protocol have none (see the coverage-contract table). | Extend the contract-suite pattern: a **`BackendContract`** driven by **recorded responses** (`vcrpy`/`pytest-recording` cassettes, re-recorded deliberately), and a **`RunnerContract`**. For `pipchat`/dashboard → API, **schemathesis** against the OpenAPI spec. **Pact** *(catalogue)* only if a consumer moves to another repo. |
| 3 | Contract broker verification [H] | ⬜ | One producer and its consumers live in one repo and are released together, so **a Pact Broker earns little**. The model's reason for this cell (independently deployed services verifying each other) doesn't apply yet. | Skip. Revisit **Pact Broker / PactFlow** *(catalogue)* if a consumer leaves the repo (the `~/docker/mcp` servers, n8n flows). |
| 4 | Production contract monitoring [M] | ❌ | Vendor API drift shows up only as tick errors in logs. | Count backend parse/validation errors by vendor as a metric (see Observability) and alert on it. An optional weekly **live canary** calls each real backend once with a tiny prompt (costs cents) and asserts the response passes the same `BackendContract` checks. |

### Accessibility

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0 | Static a11y lint [H] | ❌ | Plain HTML/JS, so `eslint-plugin-jsx-a11y` *(catalogue)* doesn't apply. Some `aria-`/`role` usage in `web/dashboard`. | **@html-eslint** with its a11y rules, or **htmlhint**, in pre-commit. |
| 1 | Component axe [H] | ❌ | There are no isolated components: panels are built by plain JS functions in `web/dashboard/panels.js`. | Run **axe-core** *(catalogue)* against each panel's rendered output in a tiny Playwright fixture page, so a violation names the panel (high localisation). If that's too much ceremony, fold into Gate 2 and accept mid localisation. |
| 2 | Page a11y [M] | ❌ | | Inject **axe-core** into the existing browser test (`axe-playwright-python`) and fail on serious/critical violations, one check per tab. Optionally **pa11y-ci** or **Lighthouse CI** *(catalogue)* against the compose-started image. |
| 3 | Staged axe audit [M] | ❌ | | The same axe run against staging, including the 3D world view (`web/vendor/three`), where a text alternative is the likely finding. |
| 4 | — | ⬜ | | |

### Security

The deployment hardening is unusually good for a personal project: the module runner has `network_mode: none`, is read-only, uses
`cap_drop ALL`, runs as an unprivileged UID with pids/mem/cpu limits, and runs each hook in its own subprocess. The public view refuses
anything not allowlisted, redacts names and caps streams (`test_public_view.py`), and Traefik rate-limits `pip.techdebtor.io`. What's
missing is **automated scanning**.

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0 | Secret scan + SAST [H] | ❌ | `.env` is gitignored, and that's the only protection. The repo is public and the app holds Anthropic, Matrix, HA and Tavily keys. | **gitleaks** or **truffleHog** *(catalogue)* in pre-commit + CI, with one full-history scan. **Semgrep** *(catalogue)* (`p/python`, `p/fastapi`) or **bandit**, or ruff's `S` rules as the cheap start. **CodeQL** *(catalogue)* is free on public repos. Turn on GitHub **secret scanning + push protection**. |
| 1 | Dependency audit [M] | ❌ | Unpinned deps, no lockfile, no Dependabot. | **Pin with `uv pip compile`/`pip-tools`** (`requirements.lock`), then **pip-audit** or **OSV Scanner** *(catalogue)* in CI and **Dependabot/Renovate** for updates. Image scanning with **Trivy** (or Grype) in the `image` job, failing on fixable HIGH/CRITICAL. |
| 2 | DAST scan [M] | ❌ | | **OWASP ZAP** *(catalogue)* baseline (`zaproxy/zap-stable`, `zap-baseline.py`) against the compose-started image in both modes (owner host and public host), with the API scan fed from `/openapi.json`. |
| 3 | Security regression suite [M] | 🟡 | `test_public_view.py` and the sandbox tests are a de-facto security suite but aren't named or gated as one. Nothing checks **prompt-injection** paths: content from Matrix, the web search, the library and module output all reach the model. | Mark them `@pytest.mark.security` so they run as a named gate. Add injection fixtures (hostile Matrix message, hostile book or search result) asserting the referee still refuses out-of-bounds effects, using the fake backend scripted to "comply". **ZAP** full scan and **Nuclei** *(catalogue)* templates against staging. |
| 4 | Runtime security [L] | 🟡 | Traefik rate limit; Authentik exists but doesn't front `agent-world.internal` (IP allowlist only). Diun flags new images. | **CrowdSec** with the Traefik bouncer on the edge (reads Traefik access logs) is the homelab-sized equivalent of the catalogue's WAF entries. Optionally **Falco** for container syscall anomalies, though that's heavy for one host. Alert on the public-view refusals rate. |

### Performance

There's no bundle, so the "bundle budget" cell becomes **payload and cost budgets**. For this app the real performance risks are **LLM
token spend and tick latency**, plus SQLite growth, more than page weight.

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0 | Bundle budget [H] | ❌ | `web/` is ~155 KB of JS plus three.js vendored. Prompt size is the real "bundle": the engine prompt + guide + memory grows with every feature. | A test that asserts **the assembled system prompt for each world stays under N tokens** (count with the fake backend; it's deterministic). This is the budget that costs money. Optionally a byte-size check on `web/` via **size-limit** *(catalogue)* or a 10-line pytest. |
| 1 | — | ⬜ | | |
| 2 | Lighthouse CI [M] | ❌ | | **Lighthouse CI** *(catalogue)* on the dashboard and the public page from the compose-started image, with assertions on performance and accessibility. Self-host the **LHCI server** in `~/docker` only if you want history graphs. |
| 3 | Load tests [M] | ❌ | `pip.techdebtor.io` is public and streams (`/stream`), capped per test. Nothing measures what the box does under, say, 200 concurrent public viewers. | **k6** *(catalogue)* (or **Locust**, if staying in Python) against staging: public page + `/state` + SSE `/stream` concurrency, and `pip-runner` hook throughput. Keep it modest and **schedule it off-hours**, since staging shares the host. |
| 4 | Real user monitoring [L] | 🟡 | **Plausible** is already running in `~/docker` but isn't (as far as either repo shows) on the public page. | Add the Plausible script to the public view (pageviews, no cookies), optionally with **web-vitals** *(catalogue)*. For this app, the more meaningful "RUM" is **per-tick latency and tokens** as metrics. |

### Observability

| Gate | Cell | Status | Evidence / gap | Tooling to fill it |
|---|---|---|---|---|
| 0–1 | — | ⬜ | | |
| 2 | Preview smoke tests [L] | ❌ | No preview environment. | **Playwright (smoke)** *(catalogue)*: in the compose job first, then after each staging deploy. Hit `/healthz`, wait for a fake-LLM tick to land in `/events`, and load the public page. |
| 3 | Trace + log verification [M] | ❌ | `logging.basicConfig` plain text. Token usage is tracked in-app (`stats.spend`, `Usage`) but not exported. | **Structured JSON logs** (stdlib `logging` + a JSON formatter; no new framework needed) and **OpenTelemetry** *(catalogue)* (`opentelemetry-instrumentation-fastapi`, plus manual spans around tick → LLM call → tool → module hook), viewed in **Jaeger** or **Tempo**. The gate then asserts that a staged tick produces the expected spans and log fields, with no ERROR lines. |
| 4 | SLO / alerting [L] | 🟡 | Kuma can alert on up/down. Nothing measures "the agent is alive and thinking". | A **Prometheus `/metrics`** endpoint (`prometheus-client`): ticks, tick duration, tokens by backend, tool refusals, runner hook failures/timeouts, public-view refusals, LLM errors. SLOs such as "≥ 99% of scheduled ticks complete" and "public page available 99.5%", in **Grafana** *(catalogue)*, with alerts through **Alertmanager → Matrix** (a Matrix server is already running; this stands in for **PagerDuty** in the catalogue) or **ntfy**. |

## Infrastructure needed in `~/docker`

All of it follows the existing conventions: an `.hll` per service generating its compose file, `container_name` set, the `docker_default`
network, and `*-internal` routers behind `local-ipwhitelist@file`. It's listed in the order the priorities below need it. Items 1–3 of
the top 5 need **no new infrastructure**.

| # | Stack | What it's for | Notes |
|---|---|---|---|
| 1 | (none) **Uptime Kuma monitors** | Gate 4 synthetic checks | Kuma is already running; this is configuration, not a stack. |
| 2 | **`observability/`**: Prometheus (or VictoriaMetrics), Grafana, Loki + Alloy (or Promtail), Alertmanager | Gate 3 trace/log verification, Gate 4 SLOs and alerting; also benefits every other service on the host | Alloy/Promtail reads Docker logs for every container. Grafana goes behind Authentik. Alertmanager → Matrix webhook. **Tempo** or **Jaeger** (traces) can come later; start with metrics and logs. Mind the disk on the shared host: set retention (15–30 days). |
| 3 | **`pip_staging/`**: `pip-staging` + `pip-staging-runner` | Gate 2/3 target: smoke, E2E, axe, ZAP, k6 | Same image, a **pre-release tag** (`:sha-…` from `image.yml`), `LLM_BACKEND=fake`, its own volume and its own runner socket volume (`pip-runner-socket` is a fixed shared name today; staging must not share it). `pip-staging.internal.techdebtor.io`. A second, public-mode router, still IP-allowlisted, lets the public view be tested. Seeded from a fixture DB, reset on each deploy. |
| 4 | A deploy path to staging: **n8n pull** (preferred) or **`gh_runner/`** | Lets staging follow `main` and run Gate 3 against it | n8n already polls GitHub Actions for the blog deploys, so the same pattern can redeploy staging when `image.yml` publishes a `sha-` tag. A self-hosted runner is the alternative, but **this repo is public**: it must only run jobs from `push` to `main`/tags, never `pull_request` from forks, and should be ephemeral (`myoung34/github-runner` with `EPHEMERAL=true`) on a network that can reach only staging. |
| 5 | **`zap/`**, **`k6/`** (on demand, not long-running) | DAST and load against staging | Run-to-completion containers (`zaproxy/zap-stable`, `grafana/k6`). k6 can write to Prometheus (`--out experimental-prometheus-rw`) for trend graphs. |
| 6 | **CrowdSec** + Traefik bouncer | Gate 4 runtime security on the edge | Reads Traefik access logs. Fits beside `docker/` (the Traefik stack). |
| 7 | (optional) **LHCI server**, **Dependency-Track**, **Falco** | History for Lighthouse scores, SBOM tracking, syscall monitoring | Nice to have. CI artifacts are enough to start. |

Not needed: a Pact Broker (see Contracts) and a SAST server (Semgrep/CodeQL run in CI).

Also available: Microsoft's Playwright image (`mcr.microsoft.com/playwright/python:v1.65.2-noble`, already pulled on the host). The host
itself lacks Chromium's system libraries, so any browser check that runs on the homelab (staging E2E, axe, scheduled synthetic checks)
should run in that image.

Load to watch: the host is shared, and CLAUDE.md already records a mutation run taking it down. Staging runs on the fake backend and is
idle most of the time, but put `cpus`/`mem_limit` on staging, the runner and the observability stack, and schedule k6/ZAP off-hours.
Keep mutation testing on GitHub's runners, never the homelab.

## Proposed top 5, in order

The order follows the model's adoption guidance:

- Gate 0 first.
- Close the coverage contract, so every integration path has a high-localisation test at ≤ G1.
- Take the cheap Gate 4 win early, without waiting for Gate 3.
- Then fill Gates 2 → 3, ranked by risk reduced ÷ effort and by what each step unlocks.

### 1. Fill Gate 0, plus the Gate 1 dependency audit

*Cells: Correctness G0, Security G0, Security G1, Performance G0 (prompt budget).* **Effort: ~1 day. Infra: none.**

- `.pre-commit-config.yaml`: ruff (lint + format), gitleaks, @html-eslint/ESLint for `web/`. Each hook must stay inside the 30-second budget.
- CI `lint` job running the same hooks (`pre-commit run --all-files`) plus mypy in non-strict mode on `app/`, so the hook isn't the only enforcement. Add Semgrep or CodeQL.
- Pin dependencies (`uv pip compile` → `requirements.lock`, used by the Dockerfile and CI), then add **pip-audit/OSV Scanner** in CI, **Trivy** in the `image` job and **Dependabot**.
- Turn on GitHub secret scanning + push protection. Run one full-history secret scan.
- A prompt-size budget test per world (fake backend, deterministic).

Why first: the model calls an empty Gate 0 "a build configuration failure", and here it's also the biggest live risk. The repo is public,
the app holds several API keys, and nothing stops one being committed. Unpinned deps mean the image that passed CI isn't necessarily the
one that ships. Everything is cheap, local and fast.

### 2. Gate 4 quick win: synthetic checks that know whether the agent is *thinking*

*Cells: Correctness G4, partly Observability G4.* **Effort: ~1–2 hours. Infra: none (Uptime Kuma is running).**

- Add a `last_tick_at` field to `/healthz` (or a new `/readyz`), test-first like any engine change.
- Uptime Kuma monitors:
  - a JSON-query monitor on `agent-world.internal` and `ashfall.internal`: last tick within N minutes;
  - a keyword monitor on `pip.techdebtor.io`: the public page's HTML includes a known string;
  - an HTTP monitor on the runner's health, through the engine;
  - notifications to Matrix.

Why second: the model's explicit advice ("a Checkly check takes an hour… don't wait for a perfect Gate 3"). Today you'd learn the agent
had stopped only by noticing. The public page was broken for 12 days; a keyword monitor would have flagged it within minutes.

### 3. Close the coverage contract: high-localisation tests for every integration path

*Cells: Contracts G0, Contracts G2, and the groundwork for Contracts G4.* **Effort: ~2 days. Infra: none.**

- **`BackendContract`** (same pattern as `ChannelContract`), which `FakeBackend`, `anthropic_backend` and `openai_compat` all pass. The real backends run against recorded cassettes (`pytest-recording`), covering tool calls, usage, stop reasons, refusals and errors.
- **`RunnerContract`** for the JSON-over-socket protocol, run against both the in-process path and `runner_service`.
- Snapshot `/openapi.json`, lint it with Spectral, and fail CI on unreviewed breaking changes (`oasdiff breaking`).
- JSON Schemas for world-pack files, with `check-jsonschema` added to the pre-commit hooks from #1.

Why third: these are the two paths that fail the model's central rule, and they're where the repo depends on something it doesn't
control (paid vendor APIs) or deploys separately (the runner container). They're also the least-tested code in the repo: excluded from
mutation, faked everywhere. It reuses a pattern the repo already likes.

### 4. A Gate 2 job in CI against the built image: service smoke, axe and ZAP baseline

*Cells: Correctness G2, Accessibility G2 (and G1 if panels are tested in isolation), Security G2, Observability G2 (in CI form).* **Effort: ~1–2 days. Infra: none (runs on GitHub's runner).**

- In `ci.yml`: build the image, `docker compose -f ci/compose.yml up --wait` with `pip-world` + `pip-runner` + `LLM_BACKEND=fake`.
- A pytest `service` marker: `/healthz`, a fake tick lands in `/events`, a module hook runs **through the real runner socket**, and the public host refuses writes.
- Add **axe-core** to the existing Playwright browser test (one fixture; fail on serious/critical), run against the container.
- **ZAP baseline** against the container in owner and public modes.

Why fourth: the last real outage passed every unit test, and this is the gate that catches that shape. It needs no homelab
infrastructure, because GitHub's runner can run Docker. It comes after #3 because the model wants these mid/low-localisation checks
backed by high-localisation ones; with #3 done, a Gate 2 failure points at a contract, not at "the container".

### 5. Observability foundation: structured logs, `/metrics`, and the observability stack in `~/docker`

*Cells: Observability G4 (SLOs), Performance G4, Contracts G4, and the prerequisite for Observability G3.* **Effort: ~2–3 days. Infra: `observability/`.**

- App: a JSON log formatter. A `prometheus-client` `/metrics` endpoint, on the owner host only (add it to the public view's refusals), with:
  - ticks and tick duration;
  - tokens by backend and model;
  - tool refusals;
  - runner failures and timeouts;
  - LLM parse errors by vendor (production contract monitoring);
  - public refusals.
- `~/docker/observability/`: Prometheus + Grafana + Loki + Alloy + Alertmanager → Matrix. Two starting SLOs: *ticks complete on schedule* and *the public page is up*. Add a token-spend alert; cost is this app's real performance risk.

Why fifth: #2 tells you *that* something is wrong; this tells you *what*. It also serves every other service on the host, and it's the
prerequisite for Gate 3's trace/log verification on staging.

### Next after the top 5: Gate 3

*Planned here as a `pip_staging/` stack on the homelab, redeployed by n8n. Built instead (2026-12-06) as an **ephemeral stack in CI**,
which needs no long-running server on the shared host and nothing that reaches the homelab from GitHub.* "Pre-production" means
**before a release**:

- **Where:** `.github/workflows/gate3.yml` starts the built image on GitHub's runner as a stack of both worlds (Pip's and Ashfall), their
  shared `pip-runner` sandbox, the fake model and JSON logs (`ci/compose.yml` + `ci/compose.gate3.yml`, project `pipci3`), then runs the
  cells below against it and takes it down. One job, 30-minute timeout.
- **When:** nightly, by hand, and for every `v*` tag: `image.yml` calls it (`workflow_call`), and its `publish` job needs it, so **a tag's
  image is published only once Gate 3 passed**. `main` still publishes `:latest` after the unit tests alone; Gate 2 in CI covers it.
- **The cells:**
  - *E2E critical paths* (`tests/test_e2e.py`, `pytest -m e2e`, Playwright in Microsoft's image on the stack's network): the owner
    chats and the reply appears; a fake-model tick shows up live in the feed; every tab of both worlds, owner and public, with no
    console error or failed request; the public page shows the agent and its map and none of the owner's controls; its writes are
    refused, each counted in `/metrics`; `/healthz` is ok. Low localisation by design, so few, and they wait on what the page shows.
  - *Staged axe audit* (`tests/test_staged_axe.py`): axe on every tab of both worlds, owner and public, and on the world card's map
    and 3D scene, serious/critical failing; and every canvas has a text alternative (axe has no rule for one). Its first run found a
    scroll box that took no keyboard focus and both canvases without one, fixed in `web/`.
  - *Security regression*: ZAP's **full** (active) scan of the owner's and the public view at once (`ci/zap-full-scan.sh`), with the
    app's OpenAPI schema imported so the attacks reach the API, not only the script-built page; `ci/zap-full-rules.tsv` lists what is
    accepted and why. The `@pytest.mark.security` suite and prompt-injection fixtures are separate work.
  - *Load* (`ci/k6-load.js`, `grafana/k6`): 50 public visitors for 60 s on `/ui/` and `/state`, 5 held `/stream`s, the owner's
    `/healthz` each second; under 1% errors, every stream held, and the page's p95 under 500 ms. CI only; locally a 5-visitor,
    10-second run, which measured p95 31 ms, p99 125 ms and a slowest request of 213 ms (after the ZAP scan, host load 15). The budget
    allows for ten times the request rate on the engine's one event loop and for the moments every agent ticks at once, which hold
    requests for up to about 0.2 s at this pacing; the gate's stack ticks every 10 s, because at ci/compose.yml's 2 s five agents keep
    the loop busy and p95 was 1.06 s at 5 visitors. Tune it down from a CI run's `k6-summary.json`.
  - *Trace + log verification* (`tests/test_stack_logs.py`, after the rest): the engine has **no tracing**, so this is the logs and
    `/metrics` read together (docs/DESIGN-observability.md): every engine line is JSON, nothing at ERROR, every agent's ticks counted
    and none raised, no model error but the fake model's `unusable`, every module hook `ok`, the tests' public refusals counted.
- **Reports:** JUnit, Playwright traces of failing tests, ZAP's and k6's reports, the stack's logs: the run's `gate3-reports` artifact.

Promotion to `agent_world`/`ashfall` stays a manual tag change; it can now follow a published tag, which means a green Gate 3. Nuclei and
a homelab staging stack are not built; revisit if the CI stack misses something only the deployment shows.

**Gate 2: Lighthouse CI** (the Performance G2 cell, built with Gate 3): the `service` job runs `ci/lighthouse.sh` (the LHCI client image,
`@lhci/cli` 0.16.1 and Chrome) on the stack it already runs, three desktop runs each of the owner's dashboard and the public page, and
fails on a missed budget in `ci/lighthouserc.json`. Budgets, from local runs (2026-12-06) on a loaded shared host:

| | measured (median of 3, owner / public) | budget |
|---|---|---|
| accessibility | 1.0 / 1.0 | ≥ 0.95 (axe at Gates 2 and 3 holds the detail) |
| SEO | 1.0 / 1.0 (0.9 before the page got a description) | ≥ 0.95 |
| best practices | 0.78 / 0.78 (the rest is HTTPS: CI serves plain HTTP; a 404'd favicon scored 0.74) | ≥ 0.75, and no console error |
| performance | 0.77-0.82 / 0.37-0.64 | owner ≥ 0.7; public ≥ 0.3 |
| first / largest contentful paint | 0.3 s / 0.6-1.0 s, both pages | ≤ 1.0 s / ≤ 2.0 s |

The public page lands on the 3D scene, which a GPU-less runner draws in software: its blocking time swung from 0.3 s to 4 s with the
host's load, so its performance score is held only to a floor and its paints to a budget. Both pages lose most of their performance
score to layout shift (CLS 0.38-0.64: cards and the footer move as panels fill), the next thing to fix there.

### Deferred, on purpose

- **Pact Broker**: one repo, one producer, consumers released together. Revisit if an external consumer appears.
- **Mutation testing in CI on every PR**: too slow for the 5-minute budget. Run it nightly, diff-scoped, on GitHub's runners instead.
- **Falco**, **Tempo/Jaeger**, **LHCI server**, **Dependency-Track**: real value, but each is a service to keep running on a shared host. Add when a need shows up.
- **Gate 4 RUM beyond Plausible**: for this app, tick latency and token metrics say more than web vitals.

## Scorecard

Today:

| | Correctness | Contracts | Accessibility | Security | Performance | Observability |
|---|---|---|---|---|---|---|
| **G0** | ❌ | ❌ | ❌ | ❌ | ❌ | ⬜ |
| **G1** | ✅ (mutation local only) | ⬜ | ❌ | ❌ | ⬜ | ⬜ |
| **G2** | 🟡 | 🟡 | ❌ | ❌ | ❌ | ❌ |
| **G3** | 🟡 | ⬜ (not needed) | ❌ | 🟡 | ❌ | ❌ |
| **G4** | 🟡 | ❌ | ⬜ | 🟡 | 🟡 | 🟡 |

Coverage contract: 3 of 7 integration paths fully backed, 2 partly, 2 not.

**After the top 5**:

- **G0**: every cell green except static a11y lint, if `@html-eslint` proves noisy.
- **G1**: security green.
- **G2**: green except Lighthouse CI.
- **G4**: correctness, contracts and observability green.
- **Coverage contract**: all 7 integration paths backed.

G3 stays mostly red until staging exists.
