# pip-world

A small world with an autonomous creature in it.

The creature, **Pip**, wakes on its own, looks after itself, tends a garden, makes things, walks to places, exchanges slow letters
with a neighbor, forms memories and reflects on them every night. You can watch it, talk to it and give it things. Nothing is scripted:
**the engine owns the rules, a language model writes the content.** Pip decides what to do; the engine keeps time, rolls the dice,
tracks hunger and energy, enforces limits and remembers; a separate "game master" model only narrates what the engine already decided.

It is an experiment in long-running agents, built to be watched for weeks rather than days.

## What is in the world

- **A life**: hunger, energy, mood, emotions, day and night, sleep. It goes to bed and wakes up.
- **Memory and a sense of self**: a journal, nightly reflections that cite their evidence, a self-portrait that changes, and a "night pass" in which it can
  tidy its own goals (and take it back).
- **Making things**: projects whose progress the world decides, experiments against facts Pip can't see, skills that grow with practice, and finished things
  that live on (a clock that has to be wound, a bird that talks).
- **Places**: a garden, woods and a junkyard to forage in, a library of real books, a neighbor's house, and places other characters mention. A map that grows.
- **People**: a neighbor invented on first start who writes back, visitors, and optionally a real chat channel (Matrix) so it can write to you.
- **The outside world, optionally**: real weather from Home Assistant, web search, your own books.

## Quick start

```sh
git clone https://github.com/travisboettcher/pip-world && cd pip-world
cp .env.example .env          # set ANTHROPIC_API_KEY
docker compose up -d          # pulls the published image (ghcr.io/travisboettcher/pip-world)
```

To build the image from your checkout instead: `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.
The image is built and published by CI (`.github/workflows/image.yml`): `:latest` follows `main`, and each release tag `vX.Y.Z` is published as `:X.Y.Z`;
pin one in `docker-compose.yml` if you want upgrades to be a choice.
An install from before 0.44 upgrades through 0.44: start that version once (it moves the old tables into their modules), then the
latest; a newer version refuses a database that hasn't.

Open <http://localhost:8000/ui/> for the dashboard (Pip's world's own page, `worlds/pip/web/`; a world pack without a page gets the
engine's plain one). Talk to Pip from a terminal with the stdlib-only CLI:

```sh
./pipchat "hello there"       # say something and print the reply
./pipchat status              # what it is doing, how it feels
./pipchat give "a tiny needle file"
./pipchat --help
```

Pip wakes by itself, so give it a few minutes. The dashboard shows what it is doing, its belongings and garden, the map, its projects and journal.

**See it running:** <https://pip.techdebtor.io> is a live, read-only view of the author's own Pip (the map, belongings, garden, projects, journal and mind).
It is the `PUBLIC_HOSTS` mode described in [docs/DESIGN-public-view.md](docs/DESIGN-public-view.md), so you can offer the same for yours.

### What it costs

It makes about 125 model calls a day. Measured over a real day on the default small model: about 1.3 million input and 40 thousand output tokens, which at the
dashboard's price table (0.10 and 0.50 USD per million tokens) is roughly 15 cents. A larger model costs proportionally more. `DAILY_TOKEN_BUDGET` is a hard
cap: ticks pause when it is reached. With `MODULE_BUILDER` on, the night builder spends up to `BUILDER_DAILY_TOKENS` a day of its own, on
top of the agents' budgets. Start with the default and watch the dashboard's usage figure before changing models.

### Security

The dashboard and API have **no login** and include write endpoints (messages, gifts, waking it). The compose file publishes the port on `127.0.0.1` only. Keep it
that way unless something in front of it handles access (a VPN, or a reverse proxy with authentication). Anyone who can reach it can talk to Pip and send it
text that ends up in its prompt. To show it to the world, don't expose the dashboard: set `PUBLIC_HOSTS` and route only that hostname publicly (see docs/DESIGN-public-view.md); the owner hostname must stay private.
What the engine guarantees whatever text reaches the prompt (and what it doesn't) is in docs/DESIGN-security.md; `pytest -m security` runs its regression suite.

## Configuration

Everything is an environment variable, listed with comments in [`.env.example`](.env.example). Changing one needs a restart, not a rebuild
(`docker compose up -d`). The ones you are most likely to touch:

| Variable | What it does |
|---|---|
| `LLM_BACKEND`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` | the model: `anthropic`, or `openai_compat` (OpenAI, Ollama, vLLM...) |
| `PACING` | `heartbeat_events` (wake on events and a slow heartbeat), `fixed_tick`, or `manual` |
| `DAILY_TOKEN_BUDGET` | each agent's own daily cap on tokens (the builder's is the next row) |
| `BUILDER_DAILY_TOKENS` | the night builder's own daily cap on tokens (default 200000), the world's rather than any agent's: its calls tire no one ([design](docs/DESIGN-modules.md)) |
| `TOOLS` | which of the engine's tools Pip has (a module's tools, like the garden's `plant` and `harvest`, trade's `buy`, `sell` and `pay`, reading's `read`, or crafting's `start_project` and `work_on`, come with the module; a name the engine doesn't have is skipped with a warning) |
| `HAPPENINGS` (`on`, `log`, `off`), `HAPPENINGS_CHANCE`, `HAPPENINGS_SLOT_HOURS`, `HAPPENINGS_SEVERITY`, `HAPPENINGS_MAX_PER_DAY`, `HAPPENINGS_SEASONS`, `HEMISPHERE` | small events from the world: each slot of awake time has a chance of one (default 10% per 3 hours), sized minor / medium / major (50, 45, 5); a night's sleep rolls too, and the season makes some kinds likelier; `log` writes them without changing anything ([design](docs/DESIGN-happenings.md)) |
| `PLACE_SCENES` (`on`, `off`) | each place gets scene details (walls, roof, palette, setting, props), chosen once ([design](docs/DESIGN-world-view.md)) |
| `CHARACTER_LOOKS` (`on`, `off`) | each neighbor or resident gets a look for the world view's scenes, chosen once ([design](docs/DESIGN-world-view.md)) |
| `MODULES` (`on`, `off`) | features the world and Pip write as code, checked by the engine and run in the `pip-runner` sandbox ([design](docs/DESIGN-modules.md)) |
| `MODULE_RUNNER` | where module code runs: `unix:///run/pip-runner/runner.sock` (the `pip-runner` service), a URL, or `local` (development only); unset, modules don't run |
| `MODULES_APPROVAL` (default `world,agent`; an author it doesn't know stops the start) | whose modules wait for the owner's approval (dashboard Work tab, `pipchat modules`) before going live |
| `MODULES_NOTIFY` (`on`, `off`) | the owner gets a Matrix notice (`m.notice`, from Pip's account; Pip never sees it) when a module waits for approval or is switched off for failing |
| `MODULES_NOTIFY_ROOM` | the Matrix room for those notices (Pip's account must have joined it); default Pip's own room |
| `DASHBOARD_URL` | the owner's dashboard address, so notices can link to it |
| `MODULE_LIBRARY` (`on`, `off`) | the modules shipped with the engine (scenes for places out of doors, the gallery wall, clock workings...): live without approval, run even without `pip-runner` |
| `MODULE_BUILDER` (`on`, `off`) | once a night the world may propose one small rule module of its own, checked against the world bible, then waiting for approval |
| `WORLD_PACK` | the world pack to run: a directory with `world.json`, `persona.md`, `narrator.md`, `bible.md` and `guide/`, and its data: `stats.json` (the agent's needs), `tone.json` (what may happen and how big), `items.json`, `places.json`... (default: Pip's world, `worlds/pip`; a second world, `worlds/ashfall`, is a wasteland; [design](docs/DESIGN-world-packs.md), [guide](docs/GUIDE-world-pack.md)) |
| `PERSONA_PATH` | your own persona for the agent, re-read every tick (default `/srv/persona.md`; without it, the pack's `persona.md`) |
| `WORLD_BIBLE_PATH` | your own description of what this world is and isn't, for the builder (default: the pack's `bible.md`) |
| `CHARACTER_BOOTHS` (`on`, `off`) | neighbors have a few wares of their own (invented once by the `trade` module), sold at home and from a market stall one day a week, and offered in their letters ([design](docs/DESIGN-market.md)) |
| `REMINDERS` (`on`, `log`, `off`), `REMINDERS_SHOWN`, `REMIND_COOLDOWN_HOURS` | old memories come to mind by themselves when the situation cues them (who is here, where, the project, the newest words), two at a time, with when and where they were; memories never returned to fade but `recall` still finds them; `log` chooses and logs without showing ([design](docs/DESIGN-reminders.md)) |
| `TALK_SCENES` (`on`, `off`) | a talk in person (a neighbor at home, a resident at their place) runs as its own short scene: a small prompt with the talk so far, only `say` and `feel`, until either says goodbye or six of Pip's lines ([design](docs/DESIGN-conversation.md)) |
| `WISH_SHARE` (`on`, `off`) | Pip's wishes that are not things (something it would like to do, wishes it could do, wants to understand) are told to its friend, one a day, as a postcard ([design](docs/DESIGN-wishes.md)) |
| `GROW_SPEED`, `WORK_SPEED` | make crops (which take about a day) and work sessions pass faster than real time (handy for testing) |
| `OUTREACH_CHANNELS`, `MATRIX_*` | let Pip write to a chat room |
| `TICK_OVERDUE_SECONDS` | how late a tick may be before `/healthz` says `"status": "overdue"` (default 900; see [Health](#health)) |
| `MONITOR_SECONDS` | how often the world steps (its modules, places and post) and each agent's stats are checked (default 30; CI's service stack uses 2) |
| `LOG_FORMAT` (`text`, `json`) | `json` writes one JSON object per line (`time`, `level`, `logger`, `message`, `exception`, and any structured extras), the web server's lines included, for a log collector (see [Metrics and logs](#metrics-and-logs)) |

## Health

`GET /healthz` answers 200 whenever the process is up (the image's `HEALTHCHECK` and the `pip-runner` checks rely on that), and says
whether the world is still *thinking*:

```json
{"ok": true, "status": "ok", "last_tick_at": "2026-12-04T10:15:02+00:00", "last_tick_age": 74,
 "agents": [{"key": "pip", "status": "ok", "last_tick_at": "2026-12-04T10:15:02+00:00",
             "next_tick_due": "2026-12-04T10:20:02+00:00", "waiting_for": "timer"}]}
```

- `last_tick_at` / `last_tick_age`: when the latest tick of any agent finished (UTC), and how many seconds ago; `null` before the first.
- `next_tick_due`: when the agent's next tick is due by its pacing, put off by whatever holds its heartbeat back, named in `waiting_for`:
  `timer` (just the heartbeat), `asleep` (until it wakes), `resting`, `busy` (a walk or a session), `waiting`, `talking` (in a talk
  scene with another agent: due to be over a stretch after it began, so a talk that hangs turns overdue); or `null` with `on_demand`
  (`PACING=manual`).
- `status`: `"overdue"` once any agent's tick is more than `TICK_OVERDUE_SECONDS` later than due, else `"ok"`; `"starting"` (and no other
  fields) while the world is still being built at startup; `"unknown"` (and no other fields) if the report itself failed. An overdue tick never makes `/healthz` fail: a restart wouldn't make the agent think, so a monitor
  reads the body instead (an Uptime Kuma JSON-query monitor on `status` == `ok`).

On a public host (`PUBLIC_HOSTS`) the same report comes without `agents`.

### Metrics and logs

`GET /metrics` serves Prometheus's text format on the owner host (a public host gets a 404): ticks by agent, wake reason and outcome,
tick and model-call durations, model calls, errors by kind (`unparseable` is an answer the backend couldn't read: the vendor's API may
have changed) and tokens by backend and model, tool calls and refusals by tool, module hook runs by outcome, the public view's refusals,
and each agent's last tick, whether it is overdue (as `/healthz` says), its tokens today and its budget. The list and the alerts built on
it are in [docs/DESIGN-observability.md](docs/DESIGN-observability.md). `LOG_FORMAT=json` makes the logs one JSON object per line:

```json
{"time": "2026-12-05T10:15:02.114Z", "level": "ERROR", "logger": "agent", "message": "tick failed", "exception": "Traceback (most recent call last): ..."}
```

## Pluggable parts

Where something comes from is a provider chosen by a setting, so the engine never depends on one service:

| Part | Setting | Providers |
|---|---|---|
| The model | `LLM_BACKEND` | `anthropic`, `openai_compat` |
| Chat channel | `OUTREACH_CHANNELS` | `matrix` |
| Real weather | `WEATHER_PROVIDER` (with `WEATHER=1`) | `homeassistant` (read-only: the weather entity and `sun.sun`, nothing else) |
| Books | `LIBRARY_PROVIDER` | `calibre`, `folder` (a plain folder of EPUB, PDF, text and Markdown; `auto` picks) |
| Web search | `SEARCH_PROVIDER` | `tavily` |

Adding one is a small class registered by name; see `app/weather.py`, `app/library.py` and `app/search.py` for the pattern.

## Who Pip is

Pip is told two things at every wake. The **guide** is the engine's own manual for how the world works (the journal, the garden, projects, places and so on); it is
written in a neutral voice and built from only the tools and features you have enabled. The **persona** is optional and yours: a text file saying who Pip is.
**By default there is none**: Pip is told only its name ("You are Pip.") and left to find out the rest by living, which is what the journal, reflections and self-portrait
are for.

To give Pip a character, write a persona file and mount it at `/srv/persona.md` (see the commented volume in `docker-compose.yml`; [`persona.example.md`](persona.example.md)
is a two-line example, not loaded by default). It is re-read every tick, so editing it changes Pip on its next wake. The guide's topics are in `app/guide/`.

## Deploying with hll (alternative)

[`pip-world.hll`](pip-world.hll) describes the same service for [hll](https://github.com/travisboettcher/hl-lang), a small language that generates Compose files.
If you already manage your services that way: `hllc build pip-world.hll --out docker-compose.yml`. `docker-compose.yml` is what the project ships and
tests; the `.hll` is an alternative, not a requirement. Both run the published image.

## Development

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q                      # about 1,300 tests, no network, about half a minute
.venv/bin/pre-commit install             # once: ruff, gitleaks and eslint (web/) on every commit; CI runs the same, plus mypy
```

### Dependencies

`requirements.txt` (the app) and `requirements-dev.txt` (the tests and tools) are the files you edit. The image and CI install from
`requirements.lock` and `requirements-dev.lock`, which pin every package, with hashes, for Python 3.12. After changing a source, or to
take newer versions, regenerate both (`pip install uv` if you don't have it):

```sh
uv pip compile requirements.txt --universal --python-version 3.12 --generate-hashes -o requirements.lock
uv pip compile requirements-dev.txt --universal --python-version 3.12 --generate-hashes -o requirements-dev.lock
```

A test (`tests/test_public_files.py`) fails while a lock is missing something its source asks for.

Changes are test-driven, and engine code is checked with mutation testing (a 95% cutoff on what you change): the rules, and the one hard-won one about running
mutation tests, are in [`CLAUDE.md`](CLAUDE.md). The engine stays generic: a feature of the world (a garden, a market, letters, the weather)
is a module, and the engine only gains generic hooks and checks ([`CLAUDE.md`](CLAUDE.md), "Keep the engine generic";
[`docs/DESIGN-world-packs.md`](docs/DESIGN-world-packs.md)). The design of each area is in [`docs/`](docs/): start with
[`docs/reference.md`](docs/reference.md) (everything Pip can do, tool by tool) and [`docs/ROADMAP.md`](docs/ROADMAP.md) (what is done and what is next).

## License

[MIT](LICENSE).
