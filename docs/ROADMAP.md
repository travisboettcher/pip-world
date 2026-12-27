# agent_world roadmap

Autonomous AI agent ("Pip") in a small virtual world, started 2026-10-29 as an exploration. Day-to-day usage is in
[README.md](../README.md); this file tracks what's done, what's next, and the decisions behind it. "Next" holds only what is open now;
what is built is recorded in its milestone, below, and test and CI work in [BACKLOG-test-lattice.md](BACKLOG-test-lattice.md).

## Status at a glance
| | Milestone | Status |
|---|---|---|
| M1 | Headless brain | Done |
| M1.5 | Local LLM experiment | Not started (optional) |
| M2a | Web dashboard + chat (same info as `pipchat`) | Done |
| M1.6 | Projects, living creations, companions ([design](DESIGN-creations.md)) | Deployed |
| M2b | Visual world: HD-2D scenes and the parchment map ([design](DESIGN-world-view.md)) | Steps 1-4 deployed; step 5 open |
| M3 | Long-term memory ([design](DESIGN-memory.md)) | Steps 1-3 deployed; step 4 open |
| M3.5 | A neighbor and slow letters ([design](DESIGN-neighbor.md)) | Deployed |
| M3.6 | Places + the library (Calibre) ([design](DESIGN-library.md)) | Deployed |
| M3.7 | Day/night and sleep ([design](DESIGN-sleep.md)) | Deployed |
| M3.8 | Sense of self: firsts, cited reflections, portraits, expectations, turning points, capabilities, night pass | Deployed |
| M4 | Richer tools: drawing, modules and the builder ([design](DESIGN-modules.md)) | Deployed |
| M5 | World packs: a world-neutral engine ([design](DESIGN-world-packs.md), [guide](GUIDE-world-pack.md)) | Deployed (0.46.0); engine audit done (0.53.0) |
| M6 | Multiple agents in one world ([design](DESIGN-multi-agent.md)) | Deployed on both worlds (Pip's neighbours are agents since 0.67.0); the experiment is open |
| M7 | The engine's dashboard ([design](DESIGN-dashboard.md)) | Built (0.58.0) |
| M8 | Doing things together, model tiers, precedents ([together](DESIGN-together.md), [tiers](DESIGN-model-tiers.md), [precedents](DESIGN-precedents.md)) | Released (0.72.0); parts left and watching open (see Next) |

## Next
To build:
- [ ] The builder and unmet wishes (issue #6: it saw that everyone wanted leather gloves on Ashfall, and declined because they'd be new
      items). What *plans* need and can't be had is looked up and named to it since 0.73.0 (`builder.gaps`); a wish is still only
      words for it to read, and nothing tells it plainly that new items are its job. Names looked for and never found are looked up for
      it too since 0.75.0 (`builder.sought`), and it may bring a person into the world (`character`)
- [ ] M8, what is left:
  - [ ] Tiers: `GET /tiers` and the page comparing the alternating nights; a model per agent
  - [ ] Precedents: the engine's own sources (expectations, meetings, word given), an effect on the dice, the backfill of past events
  - [ ] Together: accepting an invitation in one step, a module calling a gathering, the narrator's characters in a talk of several
- [ ] The map shows only the agent whose page it is; with several agents it could show everyone
- [ ] A window and a sign in the owner's world (see "Ideas, 2026-12-13")

To watch:
- [ ] Whether the builder now proposes a place for a gap on Ashfall (its nightly `builder` event names the gaps)
- [ ] Whether agents use what came in 0.72.0-0.74.0: meetings, shared plans, word kept, precedents, hosting, the paper, tunes,
      striking out (the counts are in the event log)
- [ ] Multiple agents, release 4: what the experiment showed, written up (it ran on Ashfall from 0.57.0, and Pip's world has run on the
      same line since 0.67.0)

For the owner to decide:
- [ ] Emotions step 3: small mechanical effects, or prompt only for good
- [ ] The public view: read exactly what it exposes, module source included (L7.5 in the test backlog); then the README link and a screenshot
- [ ] Untrusted text in prompts: how it is framed (L7.3), and how much of the inbox one turn shows (L7.4); options in DESIGN-security.md
- [ ] Whether Authentik is wanted in front of the dashboard (internal-only and IP whitelisted today)

Upkeep:
- [ ] The test suite takes about ten minutes (issue #2; L7.10 in the test backlog)
- [ ] Drop `api: 1` (due since a few releases after 0.53.0, once nothing live is written in it): `_from_api1`, the `log` path and its
      `module` moments in firsts, memory and the day go, and the `weather` read with them

## M1 - Headless brain (done)
- [x] Python/FastAPI service, plain asyncio loop, SQLite state in a named volume
- [x] Pluggable LLM backend (`anthropic`, `openai_compat`, `fake`) and pacing policy (`heartbeat_events`, `fixed_tick`, `manual`)
- [x] Stats that decay by time (hunger, energy); alerts wake the agent
- [x] Tools: `say`, `set_activity`, `eat`, `rest`, `note_to_self`, `resolve_note`, `use_item`, `plant`, `harvest`, `web_search`
- [x] Multi-call ticks (`MAX_CALLS_PER_TICK`) so tool results can be used immediately
- [x] Journal with sections (diary, todo, wishlist, ambitions, learned), archive, duplicate/stat-number guards,
      "diary moments" prompt for visits/gifts/garden events
- [x] Belongings and garden (real-time growth, starter seeds); visitors give items via `POST /items`
- [x] Daily token budget (5M ~ $0.70/day on Haiku 5.5); `pipchat usage` shows cost
- [x] `pipchat` CLI: chat, status, usage, health, notes, log, watch, tick, give, items, garden, `--json`
- [x] A backup script for the data volume (lives with the deployment, not in this project)
- [x] Internal-only route through the reverse proxy

## M1.5 - Local LLM experiment (optional)
- [ ] Separate `llm_local/` stack serving an OpenAI-compatible endpoint on the shared Docker network; point `LLM_BACKEND=openai_compat` at it
- [ ] Try a 3-4B model on a small GPU (a few GB of VRAM, shared with other services) via a runtime that supports it; measure tool-calling
      reliability and tokens/sec
- [ ] If a dedicated NVIDIA GPU is added (12-16+ GB): stock Ollama with passthrough and a larger model
- [ ] Compare against the Claude default through the same loop (cost vs quality)

## M2a - Web dashboard + chat (done)
Browser equivalent of `pipchat`, served by the existing service at `/ui/`
(plain HTML/JS; live updates over SSE at `/stream`).
- [x] Live status (activity, mood, hunger/energy, model/pacing/tools, token usage and cost)
- [x] Event feed with group filters, live updates
- [x] Chat with Pip (send message, typing indicator, reply)
- [x] Journal browser (sections, open/done/archived)
- [x] Belongings and garden views; give-item form; wake button
- [x] Verified in a real browser (in daily use)
- [x] **Rework the layout** (built 2026-10-30; the owner should check it in a browser, esp. phone width and dark mode):
  chat is a hideable bubble (bottom-right, unread badge, remembers open/closed; a bottom sheet on phones); usage moved to a
  header pill with a hover/tap popover; hunger/energy are small header meters; the old 12-card column is five tabs
  (*Now*: activity and Pip right now; *Journal*; *World*: belongings, garden, letters, give; *Work*: projects and creations;
  *Mind*: self-portrait, beliefs and hunches, how Pip has changed, days that mattered, people, night decisions, capabilities).
  The feed marks firsts with a star and shows experiments, gathers, sleeping, and night decisions. The tab is in the URL hash.
  Checked in an embedded V8 with a stub DOM against the live API's real data (boot, tabs, chat toggle/unread, usage popover); not yet seen in a real browser.

## M2b - Visual world
- [x] Decide 2D vs 3D (2026-11-08): HD-2D scenes (pixel art on 3D shapes, fixed camera, dollhouse cutaways) and a procedural parchment map; **designed: [DESIGN-world-view.md](DESIGN-world-view.md)**
- [x] Step 1, the parchment map in the World tab (0.12.0)
- [x] Step 2: the scene kit and the home scene, on live data; any place opens from the map (0.13.0)
- [x] Step 3: neighbor, market and shop scenes; character looks; props from records (0.14.0)
- [x] Step 4: library, wild, yard and sight scenes; place scene details from the GM (0.15.0)
- [ ] Step 5: weather, seasons and happenings shown in scenes beyond the light and sky (rain on roofs, snow on the ground, a happening's thing appearing); later an art pass
- [ ] Map `set_activity` labels and garden state to visuals; live push from the backend
- [ ] Optional: evaluate a16z AI Town on the side (Convex-based, probably too heavy)

## M3 - Long-term memory (see DESIGN-memory.md)
- [x] Deploy: add `recall` to `TOOLS` in `.env`, rebuild; the first reflection runs right away
- [x] Visitor identity: inbox `sender`, shown in perception, moments and the feed
- [x] Nightly reflection in Pip's voice: day summaries, insights with importance, people notes, self-portrait
- [x] `recall(query)` over journal, events, reflections and people (SQLite FTS5)
- [x] Step 3: "this reminds you of..." (0.10.0; [DESIGN-reminders.md](DESIGN-reminders.md)). Episodes keep their context (where, who, doing, mood);
      activation that fades and is refreshed by use (ACT-R), with faded memories still found by `recall`; a cue from the situation and a two-slot
      competition whose winners and losers are logged (Global Workspace); recall results framed with when, where and how Pip was (Tulving)
- [ ] Step 4: forgetting - stop indexing raw events covered by summaries (insights losing rank is part of step 3's activation)
- [ ] Embeddings (sqlite-vec) if FTS relevance proves too noisy; add Chroma only if retrieval quality demands it
- [ ] Revisit LangGraph if the loop needs checkpointing or branching
- [ ] Keep prompts well under 100k tokens (Haiku 5.5 pricing steps up 5x past that); prompts are ~3-5k today

## M4 - Richer tools and exposure
- [x] Image generation (canvas/drawing): pixel drawing, occasions as facts, drawings in the world (0.16.0; DESIGN-art.md)
- [x] Modules: the world and Pip write features as sandboxed code against hooks, with owner approval at first (**designed: [DESIGN-modules.md](DESIGN-modules.md)**; replaces "sandboxed code execution")
  - [x] Step 1: runner, protocol, dry run, approval (Work tab, `pipchat modules`); the gear clock as a module (0.17.0)
  - [x] Step 2: show and anchors; wall and stall pictures as modules (0.18.0)
  - [x] Step 3: Pip programs its creations; a Matrix notice when a module waits for approval (0.19.0)
  - [x] Step 4: the builder, for rules (0.20.0)
  - [x] Step 5: parts and layouts; the woods as a layout (0.21.0)
  - [x] Step 6: the builder proposes places (0.22.0)
  - [x] Shipped modules live without approval and run without the runner; kind-level layouts; the outdoors template retired (0.23.0)
  - [x] Live elements in layouts (garden, creations, Pip's poses, residents, booths, crowds), conditional shapes, moving sprites; the
        home, neighbor, market, shop and library templates retired: every scene is a layout (0.24.0)
  - [x] Module reads for the garden, visitors and Pip's needs; `affect`, `garden` and `find` effects; creations' workings (upkeep,
        clock, periodic lines, sensors, helpers) as a shipped module (0.25.0)
  - [x] Stall reads and `sell`: customers at Pip's stall as a shipped module (0.26.0)
  - [x] Voices, `on_message`, `ask`/`on_answer`, `speak`: things to talk to owned by modules; companions and creation news on them (0.27.0)
  - [x] `happen`: happenings any module can propose, with the engine's checks; the dice as a shipped rule (0.28.0)
  - [x] Remove the engine's built-in fallbacks for what now runs as shipped modules: creations' workings and companions (0.29.0);
        stall customers and happenings' dice (0.30.0)
- [x] World packs (done 0.46.0): a world-neutral engine; everything that makes a world *that* world comes from a pack, and features are modules a world
      includes (**designed: [DESIGN-world-packs.md](DESIGN-world-packs.md)**, from the 2026-11-11 audit; bootstrapping guide:
      [GUIDE-world-pack.md](GUIDE-world-pack.md))
  - [x] Phase 1: the pack with Pip's world in it (0.31.0: the loader, `WORLD_PACK`, persona, narrator, bible and guide in `worlds/pip/`;
        0.32.0: the agent's name and pronoun through every engine prompt, the `agent` read, and the test that keeps "Pip" out of the engine) (`WORLD_PACK`, persona, narrator, bible, guide); the agent's name and pronoun as settings;
        engine prompts written around them; a CI check that engine code names no world
  - [x] Phase 2 (0.33.0): data out of code: place kinds, items and find tables, starting belongings, scene vocabulary, happenings' categories,
        world effects and abilities move to the pack
  - [x] Phase 3 (0.34.0): stats and tone: pack-declared needs (hunger and energy become two of them), `affect` on any stat, `tone.json` with the
        engine's floor
  - [x] Phase 4 (0.35.0): hooks for features as modules: tools, storage, belongings, status, logged moments, requests between
        modules (and from happenings and world effects), sessions; proved on the garden, now a shipped module (the engine's garden
        removed; an older install's plots move into its store). The market moves in phase 5
  - [x] Phase 5: features move, one a release (DESIGN-world-packs.md, "Phase 5 in detail")
    - [x] 5a (0.36.0): gathering as a shipped module, on the engine's place data (`app/finds.py`: find tables, stock, glimpses); the
          `here` and `abilities` reads, `practice`, `deplete`, `doing`, a moment's `items` and `tool`, tools offered where a place lists
          them, and `owe` (until the market moves)
    - [x] 5b (0.37.0): neighbours: the shipped `neighborhood` module invents the neighbour and asks them to write first; structured asks,
          the `character` and `letter` hooks (letters stay the engine's, as conversation at a distance)
    - [x] 5c (0.38.0): trade: the shipped `trade` module (booths, prices, tills, the agent's stall and its customers, accounts, the
          neighbours' wares and market days); `coins`, `part_with`, `whereabouts` and `notes`; module tools that take over an engine
          tool's name where they apply; the `scene` and `for_sale` conventions (the engine's market removed; an older install's moves
          into the module's store)
    - [x] 5d (0.39.0): the library: the shipped `reading` module on the engine's first source (`books`: search, wander, find, read
          condensed); sources, the `source` proposal and the `on_source` hook (the engine's reading and bookmarks removed; an older
          install's bookmarks move into the module's store)
    - [x] 5e (0.40.0): weather and calendar: the shipped `sky` module asks the `weather` source and publishes the world's weather and
          season, which the scene, happenings, layouts and modules read (the engine's weather line and refresh removed)
    - [x] 5f's hooks (0.41.0): the `narrator` source (a judgement as data within the call), sources asked three deep, tool arguments that
          are lists of small objects and maps, public events (`logs`, `event`: `work`, `experiment`, `plan_revised`, with the expectations
          they settle), `creation` (a module makes one, the engine checks it), and a module session's `about` and work pose
    - [x] 5f (0.42.0): crafting: the shipped `crafting` module (projects on the agent's own plans, the die and the narrator's rulings,
          materials, experiments, plan revisions, craft skills, the finished thing as a `creation`), published as `projects`, `skills`
          and `project_limit`; the night pass asks it to pause and resume (the engine's projects, its six tools, its crafting prompts and
          the `work`/`experiment` session kinds removed; an older install's projects, skills and workshop space move into the module's store)
  - [x] Phase 6: stakes and a second world
    - [x] 6a (0.43.0): stakes: a stat's `at_zero` (`knocked_out`: comes to at home hours later; `weak`: only eat, rest, sleep, talk
          and think until it recovers), and a happening's `harm`; Pip's world has none
    - [x] 6b (0.44.0): Ashfall (`worlds/ashfall`), a small wasteland pack, run for a simulated day in CI with fake models; a pack's
          `modules` (the engine's it runs, and its own); stats that change away from home; what it found of Pip's world in the engine
          made the world's
  - [x] Phase 7: remove the engine's fallbacks for every moved feature (its own workings, companions, customers and happenings' dice
        went as each feature moved, in phase 5)
    - [x] 7a (0.45.0): the season is the world's (no module publishing one, no season); the one-time moves for installs from before
          0.35.0 to 0.42.0 removed (a database that never moved its old tables must be started on 0.44 once first)
    - [x] 7b (0.46.0): a module's events say how the engine reads them (`read`: remembered, the day's moment, weight, feelings,
          firsts, turning points, crafts and abilities, the day's counts, the feed); none of the engine's readers knows crafting's kinds
- [x] The engine audit (docs/DESIGN-engine-audit.md, 2026-11-14; decisions taken): the small leaks and `pip` renamed completely; the
      dashboard into Pip's pack; the night pass and the guide; people (characters of any role, talk scenes and letters as engine machinery
      any module's characters use); capabilities and happenings' effects from the pack; the module API consolidated (`api: 2`)
    - [x] 1 (0.47.0): the small leaks; `pip` is `agent` everywhere in the engine, with a migration and no aliases
    - [x] 2 (0.48.0): the dashboard is Pip's pack's page (`worlds/pip/web/`), a pack without one gets the engine's plain page; `/published`,
          `/characters` and `/abilities` replace `/projects`, `/library/bookmarks` and the letters' neighbours; a module's standing is a
          chat command by its name; the renderer draws no garden (the garden module shows its crops) and the agent from its pack
          (`sprite.json` or a `look`); `home`, `gallery-wall` and `stall-pictures` are Pip's world's own modules
    - [x] 3 (0.49.0): the night pass looks after any module's `plans` (cited `crafting:2`, paused and resumed by asking the module); guide
          pages say when they apply in a front matter, and the engine names none
    - [x] 4 (0.50.0): people of any role, living at the place their record names (a home of their own where the world gives none),
          met in person wherever they are; place kinds from the pack; `browse` scoped where a place lists it; Ashfall's villagers
    - [x] 5 (0.51.0): letters with anyone a module brings as writing, of any role; the offer in a neighbour's letter is the trade
          module's (with a `wishes` read); parcels of any kind the world has
    - [x] 6 (0.52.0): what a made thing can notice and do is the pack's (`content.json` `sensors` and `helpers`, in the engine's
          words: `ready:`, `next:`, `low:`, `request:`, `affect:`), offered only where the world can run it; a happening loses some of
          any kind of thing (`loss`), stops a thing through its workings (`request` `stop`) and brings news of anyone; Ashfall's
          water filter works
    - [x] 7 (0.53.0): the module API consolidated (`api: 2`): `take` and `give` for all belongings (coins and creations among them),
          `event` for a line or a whole event, the weather a published fact; `api: 1` still taken, its old proposals made into the new
- [x] Multiple agents in one world (owner, 2026-11-15; [DESIGN-multi-agent.md](DESIGN-multi-agent.md): a world database and one per
      agent; one process, supervisor and actors; private minds; meeting left to chance), tried on Ashfall with Ivo, a scavenger trader
    - [x] 1 (0.54.0): the world's tables in their own file; `loop.World` and `loop.Agent`
    - [x] 2 (0.55.0): several agents (world.json `agents`, `AGENTS`, a budget each, `?agent=`, the plain page's picker)
    - [x] 3 (0.56.0, 0.57.0): modules' working data by agent (`scope`), then meeting (`others.py`: presence, `say`, letters and parcels
          by the world's post, the `agents` read)
    - [x] 0.57.4: the builder runs once a world night as the world and sees every agent
    - [x] 0.59.0: Ashfall's three villagers (agents of their own), with temperaments and neighbours who know each other
    - [x] 0.60.0: talk between agents as a scene (about a sixth of the tokens a line); the diary written at home
    - [x] 0.61.0: `give` between agents, a purse each, talks kept in view, agents in each other's scenes, guide pages by `role`
    - [x] 0.66.0, 0.67.0: a character becomes an agent; Pip's neighbours are agents
    - [ ] 4: the experiment (see Next)
- [x] Model escalation (Haiku -> bigger) for hard decisions: the model tiers (M8, below)
- [x] Public access: a read-only view that denies by default, with its own limits (DESIGN-public-view.md), and prompt-injection tests
      (DESIGN-security.md); what is left of both is the owner's, under Next

## M7 - The engine's dashboard, and the calendar (done)
- [x] **A shared dashboard in the engine** (owner, 2026-11-17; built 0.58.0, [DESIGN-dashboard.md](DESIGN-dashboard.md)): Pip's page
      as the engine's panels, a pack's `dashboard.json` choosing tabs and adding its own; Everyone (each agent side by side, what passes
      between them) and the world's doings (the builder's nights, failing module calls)
- [x] A calendar in the journal (owner, 2026-11-19; built 0.63.0, [DESIGN-calendar.md](DESIGN-calendar.md)): commitments with a time, woken to keep them

## M8 - Doing things together, model tiers, precedents (released 0.72.0)
Each design's "As built" says what isn't; what is left is under Next.
- [x] **Doing things together** ([DESIGN-together.md](DESIGN-together.md)): a calendar entry with someone, settled for both; plans with
      parties, joint sessions and a ledger of who did what; to-dos owed to someone and word kept as a count
- [x] **Model tiers** ([DESIGN-model-tiers.md](DESIGN-model-tiers.md)): a large tier for the reflection, the night pass, the builder,
      plan reviews and designs; usage by tier and a money budget; alternate nights to measure it
- [x] **Precedents** ([DESIGN-precedents.md](DESIGN-precedents.md)): situation, approach and outcome from modules' events, brought back
      when a module says what the agent is facing; groups offered to the reflection
- [x] What a plan needs and nothing yields, looked up for the builder (0.73.0; DESIGN-modules.md, "The builder")
- [x] Fixes found on Ashfall, merged 2026-12-15: an agent's closing narration is no longer logged as speech to another agent (issue
      #3); the calendar reads the date form it prints, and a commitment written again near its time is rewritten (issue #4); the
      builder spends a budget of its own (`BUILDER_DAILY_TOKENS`) and its tokens show in the world's doings (issue #5); an agent's
      home names its owner (issue #7)

## Ideas (not yet scheduled)
Collected 2026-10-29 after watching Pip's first ~60 ticks. The main gap: Pip's projects exist only in its head.
Nothing in the world reports results, so it repeats activities ("filing pallets" x6), accumulates near-duplicate
todos (#19/#34/#38/#43/#50), and only moves on by deciding it's "close enough". Diary #26 says it itself: "the loop
is in my notes, not in the gears".

### Projects and creations (M1.6: phases 1-3 built, see DESIGN-creations.md)
- [x] Deployed (tools are in `.env`)
- [x] **Projects with world-decided progress**: `start_project(name, goal, needs, effort)` and `work_on(project, minutes)`.
      The engine owns progress, cost (energy, materials) and outcome rolls; Pip only chooses what to do. Work takes
      real time like crops do, so Pip can sleep until it's done instead of re-stating its activity every minute
- [x] **Referee pattern**: the engine rolls success / partial / setback (from skill, tools, materials); an LLM call
      only *narrates* that result ("the third tooth chipped"). The engine decides what happened, the LLM describes it
- [x] **Living creations without scripting each one**: on completion, a one-time "world" LLM call turns the project
      into a stored spec built from a small fixed set of **capabilities** the engine knows how to run, plus a quirk or
      two. Capabilities compose (timekeeper + chime = cuckoo clock), so adding one capability benefits every future
      creation. Candidates:
  - `timekeeper(drift)`: Pip's perception shows the time by its clock ("reads 3:14, runs 2 min fast")
  - `upkeep(verb, hours)`: stops working until Pip tends it, however that thing is tended (upkeep = attachment)
  - `periodic(event, every)`: chirps, plays a tune, ticks; shows in the event feed
  - `sensor(condition)`: wakes Pip when something happens (crop ripe, visitor, dusk)
  - `helper(effect, every)`: hurries the garden, finds things (GM-chosen), or comforts Pip, on a schedule
  - `companion(persona)`: becomes a small agent of its own (see social: same multi-agent seam as a neighbor)
- [x] **Generic `use` fallback**: actively using a creation calls the world LLM with its spec and context and returns
      narration plus effects from a small, capped vocabulary (adjust stat, add/remove item, change crop timer, schedule
      an event, write an event). Specs are persisted so items behave consistently instead of being re-improvised
- [x] A shelf of finished creations: perception, `GET /creations`, `pipchat creations`, "Made by Pip" UI panel

### World mechanics
- [x] (built; DESIGN-sleep.md; deploy: add `sleep` to `TOOLS`) **Day/night and real sleep**: Pip goes to bed at night and the loop pauses for hours (cost saving). The nightly
      reflection (M3) already exists; tie it to Pip actually going to bed
- [x] **Places and place-scoped tools** (DESIGN-places.md): tool scoping, place records, `browse`, the directory, `gather` at the woods and
      junkyard (loot tables, depletion, daylight hours), `where_to`, the missing-material hint
- [x] **Places characters mention become real** ([DESIGN-invented-places.md](DESIGN-invented-places.md)): built (heard-of places, backstop,
      backfill, chat mentions, design on arrival, shops on account, growth, `GET/PATCH/DELETE /places`, `pipchat places`, residents
      (owner decision 5), and the `mentions_place` field / "Places in Pip's world" line in the neighbors' and residents' prompts)
- [x] **Pip's map** (built 2026-11-01; [DESIGN-map.md](DESIGN-map.md)): `GET /map` and a Map card in the World tab. Home in the middle, every place at a spot it keeps forever
      (distance = walking minutes), unvisited and heard-of places faint, and a marker for Pip that moves along its walk. The seed of the visual world (M2b).
- [ ] Places, remaining: a user-editable `places.json` (places, hours, loot). (Markets are built: DESIGN-market.md.)
- [x] **Small economy, phase 1** (DESIGN-market.md): coins, shop and market booths, `buy`/`sell`/`pay`, prices that move a little, a daily till as the throttle.
- [x] Small economy, phase 2a (0.8.0): Pip's own stall with simulated customers.
- [x] Small economy, phase 2b (0.11.0; DESIGN-market.md): neighbors sell at home and at the market one day a week, their letters offer wares, Pip sells creations and copies of works
- [x] **Skills that grow with practice**: per-craft xp from work minutes; feeds the referee's odds
- [x] **Happenings (0.5.0, completed in 0.6.0)** (owner, 2026-11-03; designed in [DESIGN-happenings.md](DESIGN-happenings.md)): small events from a fixed category menu: a 10% chance per three-hour slot, severity
      50/45/5 (minor/medium/major) as the limiter, the emotion lens rolled independently of the outcome, and Pip's own reading of it (`feel`). Live from the first release. Replaces the LLM-free surprises idea. Built: all eleven categories, the Now-tab card, pipchat, firsts, the creation repair, night happenings and a seasonal layer (0.7.0). Open: choices, neighbor-originated.
- [ ] Scarcity: gifts currently grant wishes within minutes; consider delivery delays or partial gifts so wants persist
- [x] **Pip changes its world** (built 2026-10-30; generic registry): a finished project can carry a `world` capability naming an effect from
      `world_effects.py`; the GM only proposes it for work that plainly made that kind of change, and the engine checks (the effect exists, difficulty
      >= 2, the project's own words are about it, a hard cap) and applies it once. Today: `garden_plot` (up to `GARDEN_PLOTS_MAX`, 8) and `workbench`
      (more projects at once, up to `MAX_ACTIVE_PROJECTS_CAP`, 5). Adding a kind of change is one registry entry. Changes with no entry (a pond, a path)
      still exist as ordinary creations, just without a mechanical effect. Candidates when Pip asks for them: a path that shortens a walk, more
      storage, a cellar that slows spoilage. Foraging gives wild seeds and food.

- [x] **Objects that grant abilities** (built 2026-11-01; [DESIGN-abilities.md](DESIGN-abilities.md); owner idea, 2026-10-31): a `provides` capability from a small registry (`abilities.py`): a running clock
      tells the exact time, a running radio brings up to 3 in-world bulletins a day via `use_item`. Original idea: a creation or item can give Pip something it can't otherwise do, and the GM narrates the result. Examples:
      a clock offers a `time` ability (today only the perception shows the time it keeps, with its drift), a radio brings news (a GM-written bulletin, perhaps seeded from real headlines
      or Home Assistant). Open question: a new capability primitive (`provides`) with an engine-owned limit per day, versus a generic `use_item` outcome. Pip should only see
      the ability while it owns a working object that provides it (a stopped clock gives no time).

### Social
- [x] More agents (owner, 2026-11-08): other individual agents in the world, each with its own loop, memory and needs: built as M6 (above)
- [x] **Pip can reach out** (DESIGN-outreach.md): a pluggable two-way `Channel` (contract-tested), `send_postcard` (2 new threads a day, replies free
      in the thread, never at night), the Matrix channel, and a Matrix homeserver stack (outside this project) with a bootstrap script and a backup.
      Live since 2026-10-30. A message Pip reads but doesn't answer is put back once.
- [x] **Slash commands in the Matrix channel** (owner feedback, 2026-10-30; built 2026-10-31, `commands.py`): a message that starts with `/word` is answered by the engine from
      state: `/help /status /items /garden /projects /creations /notes [section] /usage`. No LLM call, nothing in Pip's inbox, no wake, no event; the reply goes into the same
      thread as kind `reply`. Unknown commands get a pointer to `/help`; strangers are still dropped by the channel; `OUTREACH=log` sends nothing. Works on every channel.
- [ ] Outreach, remaining: Element Web for a desktop view; inbound photos; a Telegram or webhook channel if ever wanted; end-to-end encryption (later);
      add the homeserver to uptime monitoring
- [x] Companion creations talk (chatter + answers to `say(to=...)`), on a `characters` table meant to be reused
- [x] **A neighbor** (built; DESIGN-neighbor.md; deploy: add `write_letter` to `TOOLS`): a second creature with its own persona exchanging letters with delivery delays, so Pip has
      relationships beyond Morgan. Build multi-agent support once and reuse it for `companion` creations
- [x] Visitor identity: remember who visited and what they talked about, per person (M3 people notes)

### Integrations with the host environment
- [x] **Real weather / daylight from Home Assistant** (built 2026-11-01; [DESIGN-weather.md](DESIGN-weather.md); deploy: `WEATHER=1` and a `HASS_TOKEN` in `.env`): Pip is told the conditions and
      when the sun turns; rain speeds crops and snow slows them, within 15%. Read-only, two entities only. Still open: sunset moving bedtime; storms damaging plots (with random events).
- [x] A bookshelf: the Calibre library is a place Pip walks to and reads in (M3.6, DESIGN-library.md)

## Ideas, 2026-12-13: what would bring something new
Most are built. Each is a new *kind* of thing an agent can do or perceive, carried by a general tool where one will do.
- [x] **Know-how that travels** (built 2026-12-14, DESIGN-precedents.md, "Passing them on"): an entry written in a writable thing
      carries the writer's own precedent it is about; whoever reads it holds it as told (lower weight, named as theirs). Not yet:
      a plan's settled facts, and the library as the place such pieces are kept.
- [x] **A world with regularities to find** (built 2026-12-14, [DESIGN-regularities.md](DESIGN-regularities.md)): a module may
      give a carried thing a use (`uses`), `use_item` takes `expect`, and the shipped `signs` module runs a world's hidden cycles
      from its data: the tide and the birds in Pip's world, the dust and the reservoir in Ashfall. Not built: signs other modules
      read, happenings that disturb one, a chart of readings
- [x] **Scenes of several** (built 2026-12-14, DESIGN-multi-agent.md, "A talk of several"): speaking to someone in a talk joins it;
      one timeline, each line heard by all, one speaker at a time, and one who leaves is out while the rest go on. Engine machinery.
      Not yet: the narrator's characters in the same scene, and a gathering a module calls
- [x] **Fixtures** (built 2026-12-14, DESIGN-logbooks.md, "Things that belong to a place"): a thing that stays where it is and is
      used there with `use_item` by whoever comes by; from the world's data (a notice board at the library, a tally board at the
      village) or left to stay by an agent (`leave` with `stays`)
- [x] **Hosting** (built 2026-12-14, DESIGN-together.md, "Open to everyone"): a calendar entry with everyone, at a place and a
      time, written on a fixture where it is put down; met when anyone comes, and the gathering is a talk of several
- [ ] **A window.** A `sight` source (provider behind an interface: a camera entity, a folder of photos) gives an agent one real
      picture a day to `look` at, draw and talk about. The world has had real weather since 0.40.0; this is the first real thing seen
- [ ] **A sign in the owner's world.** The other direction: one allowlisted effect outside (a lamp, a line on a display) that a
      made thing may switch through a provider, capped per day. Pip's lighthouse actually lighting something
- [x] **Tunes** (built 2026-12-15, DESIGN-art.md, "Tunes"): `write_piece` with kind "tune" keeps a short tune in a plain notation
      the engine checks; the dashboard's gallery plays it. Not yet: a made thing that plays one
- [x] **Going somewhere nobody has named** (built 2026-12-15, DESIGN-invented-places.md, "Striking out"): `go_to` a direction from a
      known place; the place is known only by where it lies, and the world designs what is there on arrival. One new way a day
- [x] **A paper** (built 2026-12-15, DESIGN-modules.md, "News and posting"): the shipped `paper` module posts the week's news on
      a fixture once a week, built on two new generic hooks (the `news` read, the `post` proposal). Not yet: what was made
      (works and creations) in the news, and the paper on the public page as more than its headline

## Ideas to design (2026-10-30)
Not scheduled unless marked built; each needs a DESIGN doc first. Prior art is noted in the design docs and RESEARCH-self.md.

### Discovery in projects and transferable skills (built; DESIGN-discovery.md)
- [x] The plan is Pip's (`start_project(name, goal, steps)`); the GM reviews and arbitrates, never rewrites; Pip edits freely
      with `revise_plan`; `work_on(..., approach)` is judged within one step of the die (blowups possible)
- [x] `experiment(project, hypothesis)` against hidden facts, with a pity timer; research (`web_search`, library, visitors)
      feeds the plan through `revise_plan(..., because)`
- [x] Five transferable abilities (precision, patience, ingenuity, knowledge, handiness) plus craft familiarity, narrated to Pip
      in words and numeric only in the API and `pipchat`

### Extract to a public repo
- [x] Split out of the original deployment's repository with its history. Audited first: a secret scan of every commit, a search for the real secret values, and the private domain and
      personal names scrubbed from files and commit messages (authorship kept).
- [x] Deployment specifics removed; a plain `docker-compose.yml`, `.env.example`, README, license and a cost warning ship, with an hll file as an alternative to the compose file.
- [x] Built and published by CI as a container image (`ghcr.io/travisboettcher/pip-world`); deployments run the image instead of building it.
- [x] First release tag (`v0.1.0`), and the original deployment moving to the published image.

### A public, read-only view of the dashboard (owner idea, 2026-11-01)
- [x] Built (`PUBLIC_HOSTS`, `app/public_view.py`, DESIGN-public-view.md). Still to do: the owner reads exactly what it exposes, then the public hostname, a README link and screenshot. The requirements it follows:
      - **Default deny, in the app**: a `PUBLIC_VIEW` mode where only an allowlist of GET endpoints answers (map, garden, belongings, creations, works, emotions, projects, the diary
        sections that are Pip's own) and everything else (writes, `/tick`, `/inbox`, letters, outreach, people, recall, memory internals, `/stream` as it is) is refused. A Traefik
        path rule alone is not enough: the next endpoint someone adds would be public by accident.
      - **Private data stays private**: visitor and Matrix messages, names of real people, letters, anything from the owner's channels. Every endpoint and event kind needs a
        public/owner-only classification, and the event stream needs a filtered public variant.
      - **Viewers never cost anything or change anything**: no LLM call, no wake, no write from a public request; responses cached; Traefik rate limit; no `forwardAuth`.
      - **The UI in view mode**: the existing dashboard with its forms and chat hidden (no "give Pip something", no message box), the Map and World tabs first.
      - **Rollout**: a private/internal URL first, then a public hostname once the owner has read exactly what it exposes; the README embeds a link (and a screenshot).
      The public view belongs in the engine as a mode, so anyone running it can offer the same.

### Day, night and sleep (built; DESIGN-sleep.md)
- [x] Time of day and "day N of your life here"; the `sleep` tool; no ticks while asleep; the reflection runs as Pip sleeps

### Introspection and a sense of self (RESEARCH-self.md; DESIGN-self.md, DESIGN-expectations.md, DESIGN-nightpass.md)
- [x] Survey of the prior work (LLM agents, classic AI and cognitive architectures, psychology and philosophy of self),
      with a verification status per source
- [x] Firsts computed from the log and shown as facts
- [x] Cited reflections: evidence ids, validation, nightly support check, hunches, `recall` shows the evidence, event importance
- [x] Versioned self-portrait (all versions kept), cited `changed` claims, daily counts as evidence
- [x] Expectations and surprise: optional `expect`, step-duration guesses, calibration, learning progress
- [x] Turning-point detector; capabilities table
- [x] Night pass: archive/merge/resolve notes, pause/resume projects, adopt a goal, set a focus; cited, reversible
      (`undo_decision`), `NIGHT_PASS=off|log|apply`
- [ ] Life periods / chapters: group days by place, people and goals
- [x] Recall frame: show Pip's state at the time of a recalled memory (Tulving) - built with memory step 3 (0.10.0)
- [x] Precedents (Soar): a situation, the approach and the outcome are kept, so later Pip can truthfully see "I've faced this before"
      (built in M8, DESIGN-precedents.md)
- [ ] Self-prediction (Binder et al. 2024): now and then Pip predicts its own next action; the log scores the hit rate (expectations cover
      the world's outcomes, not Pip's own behaviour)
- [ ] Agency (Gallagher): mark each event as caused by Pip or happened to Pip; the reflection sees the ratio (happenings made it relevant)
- [ ] Link-making in the reflection (Pennebaker; Habermas & Bluck): ask for event-to-event, event-to-self and event-to-future links and
      count them, without rewarding insight words
- [ ] Pip's own cost as a fact (metareasoning): the tokens and time its thinking took, visible to it
- [ ] Behaviour counts behind "I used to be more careful": checks before acting, risks taken, added to the daily counts
- [ ] Stepping through episodes (Soar): `recall` can return what came just before or after a memory
- [ ] Salience beyond memory: let other prompt blocks (wishes, to-dos, people) compete for space the way reminders do, once step 3 shows
      whether the competition helps
- [ ] Evaluations: does the self-portrait predict Pip's behaviour better than a stranger's description (Introspect-Bench style); a
      continuity audit over memory, goals, self-correction, style and persona (Natangelo); the support check's verdicts trended over time
- [ ] Delayed-self recognition test: show Pip an old undated entry or portrait and see whether it recognizes its voice
- [ ] Rare open-question prompts, not scripted performances
- [x] Watch the first nights (2026-10-30 onward): reflection prompt size and cost, the live shape of `changed`/`turning_points`,
      the support check's verdicts, and what the night pass decides

### Typed-decision model (idea, 2026-10-30)
- [ ] A fast "System One" model that returns typed decisions instead of text (TypeSafe's Jev is one; claims of 100x+ faster
      and cheaper are the company's own and unverified). Candidate fits: the GM's enum judgments (`verify_insights`
      verdicts, experiment `relevant`, `accepted`), and a pre-tick gate ("is there anything new worth a full call?").
      Not the narration or Pip itself. Cost today is tiny (~$0.0003/call), so revisit only if cost or latency starts to
      matter; the seam would be a `DecisionBackend` beside `LLMBackend`.

### Writing and drawing (built 2026-10-30; DESIGN-art.md)
- [x] `draw` (sanitised SVG on a fixed canvas) and `write_piece`; a gallery (API, Work tab, `pipchat gallery`); drawings travel with postcards as PNGs
- [x] Pip sees its own pictures (built 2026-10-30): tool results can carry images (Anthropic image blocks; a user message for OpenAI-compatible models, `LLM_VISION=1`);
      `draw` shows the result and `replaces=<id>` redoes it (3 times at most); `look(drawing)` shows any of them (`LOOKS_PER_DAY`)
- [x] Pixel drawing (`pixels` + `palette`), occasions named as facts, `of=<creation>`; drawings on the workshop wall, creations and stalls in the world view (0.16.0)
- [ ] Measure drawing after 0.16.0 (it was zero in ten days before)
- [ ] Drawing as a timed session; inbound pictures from the owner

### Emotions (DESIGN-emotions.md; steps 1-2 built 2026-10-31)
- [x] Plutchik's eight, 0-100, with baselines and half-lives; appraisal from events; loneliness; waking eases; every move logged with its cause (`emotion_log`);
      valence, arousal and a blend derived; shown to Pip as a short readout (prompt only: no mechanical effect yet); `settle` tool; `GET /emotions`, `pipchat emotions`,
      Matrix `/emotions`, Now-tab meters. Deploy: add `look,settle` to `TOOLS` in `.env`; `EMOTIONS=on|quiet|off`, `EMOTION_SETTLE_PER_DAY`.
- [ ] Step 3 (waits on the owner's call, see Next): small capped effects (dice +-0.05, wake pace, event importance), each behind a setting. Step 4: nightly emotional arc for the reflection, a turning-point signal
      from big swings, optional `feel` self-report vs the engine's numbers.
- [ ] The dashboard changes (Now-tab meters, feed lines) were checked by parsing the JS and exercising the API, not seen in a real browser.

## Backlog / known issues
- [x] **Resources not used up** (owner feedback, 2026-10-30; fixed 2026-10-31). Findings: food *was* decremented (`eat` -> `take_item`), but `tomato` (harvest) and `tomatoes` (gift)
      were separate stacks, so counts looked wrong: plural and case variants now stack (`name_key`), and existing duplicates merge at startup. The clock's stages never listed
      the gifted `pendulum` (Pip writes the plan), so it was never used: a stage now also uses up owned materials its name plainly mentions (whole words, one unit, never tools),
      and tells Pip. Tools named in a stage are checked but kept (pinned by a test). Still open: a stage that started before the gift (the finished clock) keeps its old plan.
- [ ] Mutation testing baseline (2026-10-30): score 63.2% (13061 killed, 7614 survived of 20717), against the 95% cutoff in `CLAUDE.md`. Worst: `gm` (prompt text),
      `memory`, `state`, `nightpass`, `config`, `loop`, `projects`. Plan: raise it module by module when touching them; consider excluding prompt-text mutants in `gm`
- [x] Let Pip edit its own notes: `edit_note` for todo/wishlist/ambitions/learned (not the diary), and wishes are flagged
      when Pip has since received a related item
- [x] `set_activity` restating the same activity/description is a no-op (hidden from feeds and Pip's recent events)
- [ ] Diary moments: any diary entry clears all offered moments, so a visit and a garden event may share one entry.
      Consider per-moment coverage
- [x] Dollar-based budget cap (`DAILY_BUDGET_USD` with prices per tier) instead of tokens only (0.72.0, with the model tiers)
- [x] Healthcheck delayed Traefik registration by ~30 s after a recreate (404s meanwhile): the image now probes every 2 s during its 30 s start period (0.4.0)
- [x] Verified the backup script against the live container and restored a snapshot (2026-10-30: integrity ok, 1013 events)
- [ ] `pipchat` interactive terminal mode (spinner, line editing, `/watch`) has only been exercised via pipes
- [ ] Pip's diary entries still drift toward status logs sometimes; keep an eye on it after prompt changes
- [x] Briar's letters are getting repetitive (owner, 2026-10-30; parts 1-2 built in 0.9.0; part 3, a self-check, not built). **Designed 2026-10-31: [DESIGN-neighbor-memory.md](DESIGN-neighbor-memory.md)** (she sees gists of her own letters and a list of what Pip already knows, not her own sentences; no matching; the notes below are the earlier thinking). Likely causes in `gm.neighbor_letter`: nothing tells the GM to avoid
      repeating openings/topics, each letter shares one `life_update` sentence so Briar's life barely moves, and the prompt shows only the
      correspondence so far. Owner likes the storytelling; the specific problem is a verbatim recurring line ("If you come over the marsh, the blue
      door is the one that rattles") that reads as forgetful, not as a deliberate motif. Fix target: no verbatim repeat of a sentence from recent
      letters (deterministic check + one retry); a recurring *motif* is fine if varied or acknowledged. Ideas: list recent openings/topics to avoid, give Briar a small evolving agenda (events with a due date, things
      they ask Pip), a deterministic repeat check (shared opening words / topic overlap) with one retry, and letters that react to Pip's world facts
- [x] Pip reuses identical activity text across ticks while waiting on slow things (crops): `set_activity(minutes=N)` is an explicit wait (5-240 min); the heartbeat leaves Pip alone for that long, while visitors, ripe crops and alerts still wake it (0.4.0)
- [x] `rest(minutes)`: timed rest; the heartbeat sleeps through it (Pip was resting every 60 s tick)
- [x] Todos pile up as near-duplicate restatements: new open to-dos/wishes/ambitions that cover the same ground as an
      open one (3+ shared content words, 60% of the shorter) are refused with a pointer to `edit_note`
- [x] Wishes of every kind (0.8.0; DESIGN-wishes.md): a kind on each wish, hints for where a thing could be had, the night's reflection adds wishes, wishes that are not things are told to the friend, and a trading place is never bare.
- [x] Conversation, part 1 (0.8.1; DESIGN-conversation.md): no saying the same thing twice, the visit and the chat shown whole, the neighbor told to talk like a person, the day and time in the prompt.
- [x] Conversation, part 2 (0.9.0; DESIGN-conversation.md): the conversation scene for in-person talk, the letter repeat fix, and a line about free time.
- [x] Happening writer (0.8.1): a length in the prompt, slightly long text cut at a sentence, every turned-down try logged (`happening_rejected`), the memory quoted, "1 stick".
- [x] Wishes to do something are shown where they can be done, and a quick sale at a market says what a stall would fetch (0.8.1).

## Key decisions
- **Internal only**, safe tools only in v1; no code execution until M4.
- **Plain asyncio loop** over LangGraph for M1 (a deviation from the original note); revisit in M3.
- **Pluggable seams**: `LLMBackend` and `PacingPolicy` chosen by env, tools by name via `TOOLS`.
- **Default model** `claude-haiku-5-5` at low effort; pricing $0.10 / $0.50 per M tokens (flat under 100k prompt tokens).
- **Speech via a `say` tool**, not free text: Haiku 5.5 can return text as hidden thinking, and a tool works on any backend.
- **Eating stays unlimited**; food is a bonus. Food can be grown in the garden.
- **Guard rails over prompt tuning** where possible (stat-number and duplicate note refusal, event-driven diary moments);
  deliberately no diary rate limit.
- **Hardware:** a small shared GPU won't do; a good local LLM likely needs a dedicated NVIDIA GPU.
