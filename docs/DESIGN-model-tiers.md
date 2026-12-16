# Design: model tiers (a bigger model for the few calls that shape everything else)

Status (2026-12-13): **releases 1-3 and 5 built** (see "As built" at the end); the trial's page (4) and sleeping on it (6) are not. The roadmap's open item "Model escalation (Haiku -> bigger) for hard decisions".

## Why
Every model call in a world goes through one backend with one model and one effort (`LLM_MODEL`, `LLM_EFFORT=low`): an agent's world
turn, a line of talk, a narration, and also the night's reflection, the night pass, the builder, a plan's review and the design of a
finished thing. `loop.build` already takes a separate `gm_backend`, but `main.py` never passes one.

Those calls are not alike. A world turn or a talk line happens hundreds of times a day and is forgotten by tomorrow. A handful of
calls happen once and are lived with from then on:
- the **reflection** writes the beliefs, people notes and self-portrait every later prompt carries;
- the **night pass** archives, merges, pauses and sets tomorrow's focus;
- the **builder** decides what the world gains, once a world night, and has been missing gaps (its first night chose nothing and
  missed Ivo's chain: ROADMAP, "Is the builder proposing yet?");
- a **plan's review** writes the hidden facts a project is then judged against for days;
- a **design** (a finished creation's capabilities, a place on arrival) is stored and never rewritten;
- a **program** the agent writes for something it made runs on its own from then on.

A better model on those few calls should buy more than a better model everywhere, at a small fraction of the cost. This design makes
that possible, measurable and bounded. It decides nothing about which model; that is a setting.

## Shape
### Tiers are backends, chosen by purpose
- A **tier** is a configured backend: `small` (today's settings, unchanged) and `large` (`LLM_MODEL_LARGE`, `LLM_EFFORT_LARGE`, and
  optionally `LLM_BACKEND_LARGE` and its own base URL and key, so the large tier may be another vendor or a local model). With no
  `LLM_MODEL_LARGE`, there is one tier and nothing below changes anything. More tiers are possible later; two are designed.
- A **purpose** is a word the caller gives with each call, from a short list the engine owns: `turn`, `talk`, `narrate` (the
  default for the narrator), `judge`, `reflect`, `night_pass`, `verify`, `builder`, `review`, `design`, `program`.
- A **router** (`app/llm/router.py`) holds the tiers and answers `for_(purpose) -> LLMBackend`. `LLM_LARGE_FOR` lists the purposes
  that go to the large tier (proposed default when a large model is set: `reflect,night_pass,builder,review,design`). The loop and
  `GameMaster.ask` ask the router instead of holding a backend. This follows the provider rule in CLAUDE.md: the core owns routing,
  budgets, fallback and counting; a tier is just a registered backend; the core is tested against two fakes.
- **A module's question may say it is hard.** The `narrator` source's `ask` takes `weight: "heavy"`. The engine decides whether to
  honour it (the purpose `review` or `design` is on the large list, the module is shipped or the pack's, and the day's large share
  has room). A module never names a model. Crafting marks its plan review and the finished thing's design; a sky or a stall has no
  reason to.

### One model per turn
A world turn is several calls with the earlier ones replayed (`raw`, thinking blocks included), so a turn runs on one tier from its
first call to its last. The tier is chosen before the turn starts.

### Large turns: a few a day, chosen by facts
Most of an agent's turns should stay small. Some are worth more, and the engine can tell which without a model:
- the **first turn of the day** (it reads the night's focus and decides the day);
- a turn where one of its **plans is stuck**: a module publishes `stuck: true` on a plan (crafting: at a crossroads, or two setbacks
  running on one step); the engine knows only the flag;
- the turn after a **program was refused** in its dry run (the retry is where a small model flails);
- the turn after a **major happening** or a turning point.
`LARGE_TURNS_PER_DAY` (proposed 2, 0 to turn it off) caps them per agent; the reason is logged with the tick (`tier`, `why`).
Talk lines never escalate.

### Sleeping on it (optional, no new tool)
An agent may leave itself a question: `note_to_self(section: question, text)`, one open at a time. The night's reflection, already on
the large tier, is shown it and answers it in the agent's own voice, cited like any insight; the morning's first turn shows the
answer once and the note is resolved. This gives the agent a way to choose deeper thought that costs in-world time rather than a
verb, and puts it where the large model already runs.

## Budget
Today's budget is tokens per agent per day, in a table keyed by day alone, and a token on the large tier is not a token on the small.
- `usage` gains the tier (`day, tier`), so the day's tokens are known for each. `/usage`, `pipchat usage` and the dashboard's pill
  show both.
- The budget becomes money, which the roadmap already asks for ("Dollar-based budget cap"): each tier has `LLM_PRICE_IN` /
  `LLM_PRICE_OUT` per million tokens (settings, since prices change and the engine must not carry a vendor's price list), and
  `DAILY_BUDGET_USD` (per agent: `DAILY_BUDGET_USD_<KEY>`) is the cap. With no prices set, the token budget works as now and the
  large tier's tokens count `LLM_LARGE_WEIGHT` times (a setting; the ratio of the two prices).
- **The large tier has a share** (`LARGE_SHARE`, proposed 0.3 of the day's budget): past it, large purposes run on the small tier
  and say so in the log. A day of talk can't starve the night, and the night can't spend the day: the reflection and night pass are
  reserved their usual cost from the share before large turns may draw on it.
- The world's own calls (the builder's night) are not any one agent's day. Today they are counted through the world's first agent;
  on the large tier that would take a visible bite of that agent's budget, so the world gets a meter of its own first (the
  `issue-5-night-builder-budget` branches began this; it is not on main).

## Failure
- The large tier failing (an outage, a timeout, an unreadable answer) falls back to the small tier for that call, once, counted
  (`world_llm_fallbacks`, by purpose) and logged. A reflection is never skipped because the large model was down.
- `/healthz` reports a tier that has failed its last calls. The metrics snapshot gains the `tier` label (bounded: two values).
- The backend contract (`tests/backend_contract.py`) already covers each backend; the router gets its own tests.

## Is it worth it? Measure before leaving it on
The claim is that the nights get better. Each of these is already recorded, so the comparison costs nothing to instrument:
- the support check's verdicts: the share of insights that follow from what they cite;
- night-pass decisions dropped for a bad citation, and decisions the agent undoes (`undo_decision`);
- focus kept (`focus_kept` / `focus_total`);
- the builder: nights with a proposal, proposals that pass their dry run, proposals the owner approves;
- programs: dry runs passed first time;
- plan reviews: projects that reach a crossroads the agent then gets through, against ones abandoned.

`LLM_LARGE_MODE=alternate` runs the large purposes on the large tier on even days and the small on odd, per agent, for as long as it
is set; a fortnight on both worlds gives seven nights each way for ten agents. `GET /tiers` (owner only) and a dashboard panel show
the two columns. Then the owner chooses `on`, `off`, or a shorter purpose list.

## Variations worth trying once the router exists
- **A model per agent** (`LLM_MODEL_<KEY>`): one neighbour on a larger model, or on another vendor's, to see what a different mind
  does to a village. Nothing in the engine cares; the budget is per agent already.
- **A smaller tier** for the gate and enum judgements (ROADMAP, "Typed-decision model"): the same router, a third name.

## Releases
1. Purposes named at every call site and counted (no behaviour change; the metrics show where the tokens go by purpose).
2. The router, the large tier for `LLM_LARGE_FOR`, usage by tier, the weight, the share, fallback.
3. The dollar budget.
4. `alternate` mode and `/tiers`; run the fortnight.
5. Large turns (`stuck`, first of the day, a refused program, a major happening) and the heavy `ask`.
6. Sleeping on it.

## Tests (planned)
Each purpose reaches the tier the settings name, and the small one when no large model is set; a turn keeps its tier across its
calls; the large-turn reasons and the daily cap; a heavy `ask` honoured, and not for a world-written or agent-written module; usage
recorded per tier and the weighted and dollar budgets cut off where they should; the share and the night's reserve; fallback on each
kind of failure, counted once; `alternate` by day and agent; the question shown to the reflection, answered once, resolved. No test
calls a real API.

## Decisions for the owner
1. The large model and its effort, and whether it is another vendor's.
2. The default purpose list (proposed: `reflect,night_pass,builder,review,design`; `program` and large turns after the fortnight).
3. Money or weighted tokens for the budget (proposed: money, with the weight as the fallback).
4. The share (proposed 30%) and large turns a day (proposed 2).
5. Whether "sleeping on it" is wanted at all.

## As built (2026-12-13)
`app/llm/router.py` (the purposes, `Router`, `pick`), `metrics.complete` (the routed, counted call and the fallback), `app/tiers.py`
(large turns), `State.add_usage` / `usage_today` / `large_room` / `budget_exceeded`; tests in `tests/test_router.py` and
`tests/test_tiers.py`. The owner's decisions were taken as proposed, each a setting.
- **Purposes** are named at every call: `turn` and `talk` by the loop, the narrator's by its own label (`router.LABELS`; anything
  unlisted is `narrate`). `world_llm_calls_by_purpose{purpose,tier}` and `world_llm_fallbacks{purpose}` are new metric families; the
  existing ones keep their labels, so nothing outside the repo has to change.
- **Usage by tier**: the `usage` table stays the day's total and `usage_large` holds the large tier's part of it (no migration).
  `usage_today()` adds `large`, `spent` (tokens as the budget counts them), `cost_usd` and `budget_usd`.
- **The share** is checked before each large call; past it the call runs small and a `tier_small` event says why (`share`, or `failed`
  when the large tier raised and the small one answered).
- **No night's reserve.** The design reserved the reflection's cost out of the share. It isn't needed as built: a reflection waits
  for the day's budget to come back (`memory.due`), so it runs against a fresh day's share.
- **Large turns**: after a night's sleep (three hours or more, slept through), after a program was turned down, after a major
  happening, and with a plan a module publishes as `stuck` (once a day a plan). A turning point is not a reason yet. The tier is chosen
  before the turn; if the large tier fails on the turn's first call the whole turn is small and the reason is kept for another; a
  failure later in the turn raises, as any failed call does, because the small model can't take up the large one's earlier answers.
- **A heavy question**: the `narrator` source's `ask` takes `weight: "heavy"` and is then a `review`. Only a shipped module's is
  honoured (anyone else's `weight` is dropped before the source sees it). Crafting marks its plan review and its design, and
  publishes `stuck` for a project at a crossroads or with its last two tries gone badly.
- **Money**: with `LLM_PRICE_IN` or `LLM_PRICE_OUT` set, `DAILY_BUDGET_USD` replaces the token budget; a large tier without prices
  of its own is the small one's times `LLM_LARGE_WEIGHT`. `/usage` shows whichever is in force, and the large tier's part.
- **The world's meter** (issue #5): the builder's night spends a budget of its own (`BUILDER_DAILY_TOKENS`, DESIGN-modules.md), on
  either tier. Its tokens count as they are, unweighted, and the large tier's share doesn't apply: the share is for an agent's day.
  They are in neither an agent's usage nor its `cost_usd`.
- **Not built**: `GET /tiers` and the dashboard's two columns for the alternating trial (`LLM_LARGE_MODE=alternate` itself works);
  a model per agent; `note_to_self(section: question)`.
