# Observability: metrics and logs

What the engine tells an outside observer about its work: `/metrics` for Prometheus and JSON logs for a log collector. The homelab
stack that reads them (Prometheus, Grafana, Loki, Alloy, Alertmanager to Matrix) lives outside this repo, in the deployment's
`observability/` directory. Testing Lattice item 5 (docs/AUDIT-test-lattice.md).

## Principles

- **One hook point.** `app/metrics.py` is the only module that knows Prometheus. The engine calls it where it already has the fact:
  `metrics.complete(backend, ...)` around every model call, `metrics.run_hook(runner, ...)` around every module hook run,
  `metrics.tick(...)` when a tick finishes, `metrics.tool(...)` for each tool call, `metrics.public_refused(...)` in the public view.
  A new model call or hook run goes through the same helper, so it is counted without new metric code.
- **Generic names and bounded labels.** Every metric starts `world_` and names no world. Labels are an agent's key, a backend and its
  model, a tool's own name (a name the model made up is `unknown`), a hook, a reason or an outcome: never message text, ids or anything
  a visitor types.
- **One source of truth.** The per-agent gauges are computed at scrape time from the health report (`app/health.py`) and each agent's
  usage row, so `/metrics`, `/healthz` and the budget check never disagree.
- **Owner only.** `/metrics` is not on the public view's list, so a public host gets a 404 (and the refusal is counted). It is left out of
  `/openapi.json` (`include_in_schema=False`): it is for a scraper, not part of the API.

## Metrics

| Name | Type | Labels | What |
|---|---|---|---|
| `world_ticks_total` | counter | `agent`, `reason` (`timer`, `event`, `forced`), `outcome` (`ok`, `error`) | ticks finished |
| `world_tick_duration_seconds` | histogram | `agent` | how long a tick took |
| `world_llm_calls_total` | counter | `backend`, `model` | model calls (the agents' and the narrator's) |
| `world_llm_errors_total` | counter | `backend`, `model`, `kind` | failed or unusable calls; `kind` is `unparseable` (the backend couldn't read the answer, or a tool call's arguments), `unusable` (the narrator got no report it could use), `timeout`, `http`, `connection`, `other` |
| `world_llm_tokens_total` | counter | `backend`, `model`, `direction` (`in`, `out`; of `in`, `cache_read` and `cache_write`: DESIGN-prompt-cache.md) | tokens |
| `world_llm_call_duration_seconds` | histogram | `backend` | how long a model call took |
| `world_tool_calls_total` | counter | `tool` | tool calls |
| `world_tool_refusals_total` | counter | `tool`, `reason` (`unknown_tool`, `too_many`, `not_allowed`, `error`) | tool calls the engine refused or that raised |
| `world_module_hook_calls_total` | counter | `hook`, `outcome` (`ok`, `missing`, `failed`, `timeout`, `unreachable`) | module hook runs, through any runner |
| `world_public_refusals_total` | counter | `reason` (`not_allowed`, `too_many_streams`) | requests the public view refused |
| `world_last_tick_timestamp_seconds` | gauge | `agent` | when the agent's last tick finished (0: none yet) |
| `world_tick_overdue` | gauge | `agent` | 1 while `/healthz` says the agent's tick is overdue |
| `world_tokens_today` | gauge | `agent` | tokens the agent spent today (its usage row) |
| `world_token_budget` | gauge | `agent` | its daily budget (`DAILY_TOKEN_BUDGET`, or `DAILY_TOKEN_BUDGET_<KEY>`) |

A backend raises `UnparseableResponse` (`app/llm/base.py`) for an answer it cannot read and sets `LLMResponse.unparsed` for tool calls
whose arguments it had to drop, so a vendor's API drifting shows as `kind="unparseable"` rather than as an outage. The sandbox marks a
hook stopped at its time or CPU limit with `"timeout": true`.

The names and labels are a contract with consumers outside this repo, so they are a reviewed snapshot (`tests/fixtures/metrics.json`,
regenerated with `scripts/update_metrics_snapshot.py`): `tests/test_metrics_snapshot.py` fails on an unreviewed rename, and where the
homelab's stack is on the machine (`~/docker/observability`, or `OBSERVABILITY_DIR`) it also checks that every `world_*` series its rules
and dashboards name is one the engine serves.

## Alerts (in the deployment's Prometheus rules)

- **Ticks on schedule**: `world_tick_overdue == 1` for 15 minutes.
- **Scrape target down**: `up == 0` for 5 minutes.
- **LLM error rate**: errors over calls above 20% for 15 minutes.
- **Unparseable answers**: any increase in `world_llm_errors_total{kind="unparseable"}` over 15 minutes.
- **Token spend**: `world_tokens_today / world_token_budget` above 0.9 (the engine stops calling at 1.0, so this warns before an agent
  goes quiet for the day).

## Logs

`LOG_FORMAT=json` (default `text`) installs one handler on the root logger with `app/logs.py`'s `JsonFormatter`: one object per line with
`time` (UTC, milliseconds), `level`, `logger`, `message`, `exception` when there is one, and any extras a call passes with `extra=`. The web
server's own loggers send their lines through the same handler, so every line is parseable.

## Checked at Gate 3

The engine has no tracing: no spans, no trace ids. What the Testing Lattice calls Gate 3's "trace + log verification"
(docs/AUDIT-test-lattice.md) is therefore these two signals read together. The Gate 3 workflow (`.github/workflows/gate3.yml`) runs both
worlds with `LOG_FORMAT=json`, puts them through the end-to-end tests, the axe audit, ZAP's full scan and a load test, then
`tests/test_stack_logs.py` reads the stack's logs and each world's `/metrics`: every engine line is a JSON record, nothing is logged at
ERROR or above, every agent's ticks are counted and none raised, no model call failed (but the narrator's `unusable` answers, which the
fake model gives by construction), every module hook ran `ok`, and the public view counted at least the refusals the tests made.
