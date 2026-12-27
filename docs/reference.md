# agent_world

Autonomous AI agent ("Pip") that wakes on its own, looks at its state, and acts via tools.
M1 is headless: a Python/FastAPI brain with an HTTP API. It runs as one container; the top-level README
has the quick start.

## Run
```sh
cp .env.tpl .env   # add ANTHROPIC_API_KEY (and TAVILY_API_KEY for web_search; the source is a provider, see `search.py`)
docker compose up -d --build
```
Served on port 8000 (`/state`, `/events`, `POST /inbox`, `POST /tick`, and the dashboard at `/ui/`).

## Swapping parts (env + restart, no rebuild)
- `LLM_BACKEND`: `anthropic` (default) | `openai_compat` (set `LLM_BASE_URL`, e.g. `http://ollama:11434/v1`) | `fake`
  A new backend implements `LLMBackend` (`app/llm/base.py`) and passes `tests/backend_contract.py`; the real ones run it against
  vendor answers in `tests/fixtures/llm/` through a mocked HTTP layer (`tests/test_llm_backends.py`).
- `PACING`: `heartbeat_events` (default) | `fixed_tick` | `manual` (only `POST /tick`)
- `MAX_CALLS_PER_TICK` (default 3): extra LLM calls in one wake happen only when a tool result needs a response (currently `web_search` and tool errors). `1` restores one-call-per-tick.
- `LLM_CACHE` (default `on`): mark what repeats from call to call for the vendor's prompt cache (DESIGN-prompt-cache.md); `off` sends prompts unmarked.
- Model tiers (DESIGN-model-tiers.md): `LLM_MODEL_LARGE` (with `LLM_EFFORT_LARGE`, and `LLM_BACKEND_LARGE`, `LLM_BASE_URL_LARGE`,
  `LLM_API_KEY_LARGE` if it is another service) takes the purposes in `LLM_LARGE_FOR` (default `reflect,night_pass,builder,review,design`);
  `LLM_LARGE_MODE` `on|alternate|off`; `LLM_LARGE_WEIGHT` is what a large token counts against the token budget; `LARGE_SHARE` (0.3) the
  most of a day the large tier may take; `LARGE_TURNS_PER_DAY` (2) an agent's own large turns. A budget in money: `LLM_PRICE_IN`,
  `LLM_PRICE_OUT`, `LLM_PRICE_IN_LARGE`, `LLM_PRICE_OUT_LARGE` (USD per million tokens) and `DAILY_BUDGET_USD` (`DAILY_BUDGET_USD_<KEY>`).
- Precedents (DESIGN-precedents.md): `PRECEDENTS` `on|log|off`, `PRECEDENTS_SHOWN` (2), `PRECEDENTS_PER_DAY` (12).
- `TOOLS`: comma list of registered tools. `DAILY_TOKEN_BUDGET` (default 5M, ~$0.70/day on Haiku 5.5) caps spend; ticks pause when hit.

Add a backend in `brain/app/llm/` and register it in `llm/__init__.py`; add a pacing policy in `pacing.py`.
Pip is told two things at every wake: the **guide** (how the world works: the world pack's `guide/*.md`, `worlds/pip/guide/` by default, one file per topic, put
together from only the tools and features that are enabled) and a **persona** (who Pip is: the file at `PERSONA_PATH`, default `/srv/persona.md`, re-read every
tick). With no persona file it is told the pack's `persona.md` (and with none there, only its name). This deployment's persona is `persona.md` next to this README.

## Tests
`cd brain && pip install -r requirements-dev.txt && pytest`

## Talking to Pip: `pipchat`
Stdlib-only CLI (`./pipchat`, or symlink it onto your PATH). Defaults to `http://localhost:8000`; override with `PIP_URL` or `--url`.
```sh
./pipchat                       # interactive chat; /status /usage /notes /log /watch /tick work inside it
./pipchat "hello Pip"           # say one thing, print the reply
./pipchat status | usage | health
./pipchat notes [diary|todo|wishlist|ambitions|learned] [--status open|done]
./pipchat log 30 --kind tool --kind say
./pipchat watch --kind tick     # live stream
./pipchat --json notes          # JSON for scripting (watch emits JSON lines)
```

## Pip's journal
`note_to_self` writes to one of five sections (`diary`, `todo`, `wishlist`, `ambitions`, `learned`); `resolve_note`
crosses off a todo/wishlist/ambition item. Open items and the latest diary entries are shown to Pip every tick, and the
guide (the `journal` topic) tells it how and encourages it to keep them. HTTP: `GET /notes`.

## Belongings and garden
Pip owns items (kind `tool`: kept, `material`: used up by `use_item`, `food`: eaten, `seed`: planted) and has a small
garden (`GARDEN_PLOTS`, default 3). It starts with tomato and carrot seeds (given once). Crops grow in real time
(about a day each: tomatoes 24 h, carrots 18 h; `GROW_SPEED` speeds that up for testing), a ripe crop wakes Pip, and harvested produce is food that fills more than a plain meal.
```sh
./pipchat give "tiny needle file" --message "for the clock!"          # tool (kept)
./pipchat give "spare brass" --kind material -q 5                     # used up as Pip works
./pipchat give "basil seeds" --kind seed --grow-minutes 30            # Pip can plant it
./pipchat items | garden
```
HTTP: `GET /items`, `POST /items` (gift; wakes Pip), `GET /standing` (what live modules show Pip every time: the garden), `GET /garden` (gone in 0.35.0), `GET /map` (every place at its fixed spot, and where Pip is; drawn in the dashboard's World tab).

## Projects and creations
Design and rationale: [DESIGN-creations.md](DESIGN-creations.md). Pip chooses what to make; the engine decides how it
goes; a "game master" LLM call (same backend and budget) only writes flavor and picks from a fixed vocabulary.
- `start_project(name, goal, steps)`: **Pip writes the plan**; the GM reviews it (tags abilities, sets craft and
  difficulty, holds the truth about what Pip can't know yet) and never rewrites it. `work_on(project, minutes, approach)` runs a
  real-time session (`WORK_SPEED` speeds it up), and Pip isn't woken by the heartbeat until it ends. Then a dice roll
  (skill, owned helpful tools, difficulty, fatigue) sets the odds; if Pip described an approach the GM judges it and
  may move the result one step either way (up to a blowup that costs progress, energy and a material); otherwise the
  GM only narrates. Resting cuts a session short at half credit; `set_activity` only re-describes it. `abandon_project` gives up.
- **Discovery** ([DESIGN-discovery.md](DESIGN-discovery.md)): plans are partial. The GM lists what Pip doesn't know yet
  (and writes hidden facts it never sees); `experiment(project, hypothesis)` is a timed session whose outcome the engine
  rolls and the GM narrates, revealing facts and answering questions. `revise_plan(project, steps, drop, because)`
  lets Pip edit its own plan freely, and bring in what it learned from searches, books or visitors (the GM judges that). Abilities (precision, patience, ingenuity, knowledge,
  handiness) transfer between crafts; Pip sees them as words, `pipchat projects` shows the numbers.
- A finished project becomes a creation. Most (art, writing, keepsakes) have no behaviour and simply exist. Ones that
  genuinely work get up to 3 generic capabilities (`timekeeper`, `upkeep`, `periodic`, `sensor`, `helper`,
  `companion`), with the specifics (what it does, how it's tended, what it finds) written by the GM, plus quirks
  (setbacks leave marks). The engine runs them every monitor pass without the LLM: timekeepers drift, things that
  need upkeep stop until Pip `tend`s them, a running clock gives the exact time and a running radio (`provides`) bulletins, sensors wake Pip, helpers speed the garden, find things or comfort Pip.
  `use_item` on a creation asks the GM what happens, with only small capped effects.
- A `companion` creation talks: it chatters now and then and answers `say(text, to=<name>)`, capped at
  `COMPANION_REPLIES_PER_HOUR`.
```sh
./pipchat projects [--status active|paused|done|abandoned]  # stages, progress, what's needed, the last session, skills
./pipchat creations                                         # what Pip has made and what it's doing
```
HTTP: `GET /published` (the crafting module's `projects` and `skills`, among what every live module publishes), `GET /abilities`,
`GET /creations`; `GET /state` says what Pip is busy with (`session`). New tools must be listed in `TOOLS` in `.env` (see `.env.tpl`).

## Long-term memory
Design: [DESIGN-memory.md](DESIGN-memory.md).
- **Sleep**: once a day after `REFLECT_HOUR` (local, default 3; the first one runs right away) Pip reflects in its
  own voice on everything since the last time: a day summary, up to 5 insights with importance, notes on the people
  involved, and a fresh self-portrait. These sit at the top of every prompt at a fixed size (~500-900 tokens).
- **`recall(query)`**: Pip searches its journal, visitor messages, gifts, work, reflections and people notes
  (SQLite FTS5).
- **Who's talking**: visitor messages carry a sender (`pipchat --from`, default `$PIP_NAME` or `visitor`; the web UI
  uses the name from the gift form), so Pip can remember people.
```sh
./pipchat memory                      # self-portrait, people, beliefs, recent days
./pipchat reflect                     # reflect now instead of at night
./pipchat recall "first gift"         # search Pip's memory like its recall tool does
```
HTTP: `GET /memory`, `GET /recall?q=`, `POST /reflect`; `POST /inbox` takes `sender`.

## The neighbor
Design: [DESIGN-neighbor.md](DESIGN-neighbor.md). On first start (`NEIGHBOR=1`, the default) the GM invents a
neighbor - name, private persona, a public one-liner - whose first letter arrives soon after. Pip writes back with
`write_letter(to, text, enclose?)` (up to `LETTERS_PER_DAY`; `enclose` gives away one item or creation). Letters take
`LETTER_DELAY_MINUTES` each way; the neighbor answers on delivery, writes first every `NEIGHBOR_WRITES_EVERY_HOURS`,
may send a small parcel (`PARCELS_PER_DAY`), and has a life that moves on between letters. Letters arrive in Pip's
inbox with the neighbor as sender, so memory, recall and the nightly reflection pick them up. Pip can also
`go_to` the neighbor's home: they greet it and talk in person (`say` with `to`). Their letters and talk can point Pip to places
that don't exist yet (below).
```sh
./pipchat letters      # the neighbor, what's new with them, and every letter (in transit too)
```
HTTP: `GET /letters` (every letter), `GET /characters` (everyone Pip knows of, whatever their role: the neighbor, residents, talking
creations).

## Emotion state
Design: [DESIGN-emotions.md](DESIGN-emotions.md). Eight emotions (0-100) that rise and fall with what happens to Pip and settle on their own; Pip is shown the ones that
stand out plus an overall tone, and can `settle` a strong one. `EMOTIONS=on|quiet|off`. `./pipchat emotions` shows the numbers and what moved them; HTTP `GET /emotions`.

## Matrix commands
In the Matrix room, `/help`, `/status`, `/items`, `/creations`, `/notes`, `/emotions` and `/usage` return information straight from the engine
(no LLM, not a reply from Pip, nothing reaches Pip), and so does each live module that shows Pip something, by its name: `/garden`,
`/crafting` (its projects; `/projects` until 0.48.0), `/reading`. Anything else is a message to Pip. See [DESIGN-outreach.md](DESIGN-outreach.md).

## Places and the library
Design: [DESIGN-library.md](DESIGN-library.md). Pip lives in its `workshop` (projects and garden happen there) and
can `go_to` the **library**: any collection of books, mounted **read-only** at `LIBRARY_PATH` (default `/library`). Where the
books come from is a provider (`LIBRARY_PROVIDER`, default `auto`): a Calibre library (its `metadata.db`), or a plain folder of
EPUB, PDF, text and Markdown files, where a sub-folder is a shelf and an EPUB's own metadata gives the title and author. A walk
takes `WALK_MINUTES`. At the library Pip can `browse` (search or wander the shelves) and `read(book, minutes)`: when the session
ends, the next stretch of the book (from Pip's bookmark) is condensed by the GM into what Pip read, which feeds memory, recall and
reflection. No library mounted = no library place and no library tools. To add another source, see `library.py`.
```sh
./pipchat library                 # what Pip is reading, and how far in
./pipchat library numenera        # search the catalogue
```
HTTP: `GET /library/search?q=`; the reading module's `bookmarks` in `GET /published`.

## Day, night and sleep
See [DESIGN-sleep.md](DESIGN-sleep.md). Pip perceives the period of day and which day of its life it is. At night (`BEDTIME_HOUR`-`WAKE_HOUR`)
it can `sleep` until morning: no ticks, faster recovery, slower hunger; the nightly reflection runs as it falls asleep.
Only a visitor (or `pipchat tick`) wakes it early. `SLEEP=0` turns the rhythm off.

## Firsts
See [DESIGN-self.md](DESIGN-self.md) and [RESEARCH-self.md](RESEARCH-self.md). Every logged event yields facets; the first time one is seen
it is recorded (`facets` table), marked on the event, shown to Pip as plain fact under "New for you", and listed for the
nightly reflection. Major firsts (first sleep, first visitor, first setback...) can also prompt a diary moment. The engine
never says what a first means. Existing history was backfilled silently on first start.

## Cited reflections
The nightly reflection tags every event line with its id and lists Pip's earlier beliefs as `i<number>`. Each new insight
lists the ids it rests on (`because`); unknown ids are dropped and an insight with nothing cited is a *hunch*, shown to Pip
apart from its beliefs. A small GM call (`VERIFY_INSIGHTS`) checks that the cited lines support each claim and demotes
unsupported ones to hunches. `recall` shows the moments behind a belief. Events carry a deterministic importance that
decides what survives the reflection's character budget. Nothing is rewritten: a revised belief is a new insight that
cites the old one.

## Portrait versions and change
Every nightly self-portrait is kept (`GET /memory` -> `portraits`); the reflection sees the last three, dated, plus the last
days in plain counts (`day_stats`). If Pip sees itself differently it can record a cited `changed` claim; supported ones
show up in its prompt as "How you've changed".

## Expectations and surprise
See [DESIGN-expectations.md](DESIGN-expectations.md). `work_on` and `experiment` take an optional `expect`
(`well`/`slowly`/`badly`, `works`/`partly`/`fails`); the engine compares it with the outcome and Pip sees the plain comparison.
Step durations are compared with Pip's own minutes guess. Big misses are flagged as surprises (better/worse/longer/shorter), feed
the first-surprise facts, the nightly reflection and a small calibration block; `GET /memory` lists the records.

## Turning points
At each reflection the engine looks for signals that the day changed more than usual (major firsts, surprises, counts far
from Pip's own usual, goal changes, a new main conversation partner, returns after a long gap). Three or more make a
candidate that the reflection is asked about as facts; Pip may mark at most one day as mattering, with cited evidence.

## Capabilities
Each night the engine counts how Pip's tools, crafts and abilities have actually gone (worked / didn't, went well / badly), keeps a
dated snapshot, and shows the counts (with the change since last time) to the reflection so the self-portrait is grounded in what
Pip really did. `GET /memory` exposes the latest snapshot.

## The night pass
See [DESIGN-nightpass.md](DESIGN-nightpass.md). After a nightly reflection that found something to go over, Pip's sleeping self gets a
second call (once per sleep, at least 6 h apart). Using only cited evidence it may archive or merge old notes, mark one done, put a
project on hold or take it off, add one goal, and choose up to three things to focus on tomorrow. Nothing is deleted; Pip is told what
was decided and why and can `undo_decision`. Yesterday's focus is reviewed against the log (kept / carried / dropped) and counted.
`NIGHT_PASS=off|log|apply` (default apply); `GET /memory` lists decisions and focus.

## Tools belong to places
Each tool is scoped (`anywhere`, `home`, or a place): the model is offered only the tools that work where Pip is, and the registry refuses
a tool used from the wrong place ("you're at the library; go_to home first"). Home: `work_on`, `experiment`, `plant`, `harvest`, `tend`,
`sleep`. Library: `browse` (was `browse_library`; the old name still works), `read`. Everything else works anywhere. Away from home Pip is told what the place offers. See
[DESIGN-places.md](DESIGN-places.md).
Places are records (`places.py`: home, the library, each neighbor's home); the prompt lists where Pip can go, how long it takes, whether it is
closed, and what each place is for.

## Gathering
The woods (8 min away) and the junkyard (15 min) are open in daylight. `gather` is a timed session (15-60 min) that rolls a haul from the
place's loot table (sticks, bark, berries, seeds; scrap brass, wire, gears, the odd tool); the place's stock runs down and refills with
time, so camping there yields less. The GM only narrates what the engine found. Finds are remembered per place; `where_to` answers
"where could I get brass?" from the directory and what Pip has found, and a project step missing a material says where it was found.
`WILD_PLACES` chooses which of the world pack's starting places exist (unset: all of them). See [DESIGN-places.md](DESIGN-places.md).

## Places characters mention
Design: [DESIGN-invented-places.md](DESIGN-invented-places.md). When a neighbor (in a letter or in person), a resident or a visitor in
chat points Pip at a place that doesn't exist yet ("ask the ironmonger in Saltholm"), it becomes a **heard-of** place. Companions don't
report places as they talk; a place one of them named only becomes heard-of if Pip later tries `go_to` it (the backstop searches the
last things others said to Pip, companions included). The prompt names a heard-of place under "Heard of, but not
been to"; `go_to` without a place adds who said what. It has a walk the engine fixes once (near 12-20 min, far 20-35; a place called very far is known but can't be walked to),
and `go_to Saltholm` just works. On Pip's first arrival one GM call designs it from a fixed set of kinds (`wild`, `yard`, `shop`,
`sight` - a sight is just somewhere to go and see); the engine keeps the kind only if what was said backs it and builds the loot itself,
including anything a character promised was there. Shops keep hours, restock slowly, and what Pip rummages there goes on account until
there are coins. The design may also name someone who lives or works there (a shop's keeper, usually): a **resident**, a character Pip
meets only there, who greets it once per visit and answers `say` with `to`, like a neighbor at home, but never writes letters.
Later mentions add to a real place (three times at most). Caps: `INVENTED_PLACES_PER_DAY` (2) new places a day,
`INVENTED_PLACES_MAX` (12) in all; a heard-of place nobody mentions for 30 days is forgotten.
```sh
./pipchat places                  # heard-of and real places, who mentioned them, finds, what's on account, who lives there
./pipchat places rm Saltholm      # take one out of the world (kept for history, never offered again)
```
HTTP: `GET /places`, `PATCH /places/<key>` (`walk_minutes` (null: too far to walk), `hours` for a shop, `description`, `loot`; the same
validation as a design), `DELETE /places/<key>`.

## The web UI
`/ui/` has five tabs (Now, Journal, World, Work, Mind), a chat bubble (bottom-right; unread badge; remembers whether it was open) and a header
with Pip's activity, hunger/energy meters and a token-usage pill (hover or tap for the breakdown and cost). The Mind tab shows the
self-portrait, beliefs and hunches, how Pip has changed, days that mattered, people, what its sleeping self decided, and what it can do.
The files are bind-mounted: edit `brain/web/` and refresh, no rebuild.

## Reaching out
See [DESIGN-outreach.md](DESIGN-outreach.md). `OUTREACH_CHANNELS` names the channel(s) Pip can use (empty = none, and `send_postcard` is not offered). A channel
receives messages from allowed people into Pip's inbox (shown in the web chat as "via <channel>") and Pip's `say` answers go back through the same channel
into the same thread; `send_postcard` starts a new thread, at most `OUTREACH_PER_DAY` (2) a day, `OUTREACH_MIN_GAP_HOURS` (3) apart, never at night, plain
short text without links, never twice alike. `pipchat outreach` shows channels, today's allowance and what was sent. New channels implement the small `Channel`
interface in `channels.py` and pass `tests/channel_contract.py`.

The Matrix channel (`OUTREACH_CHANNELS=matrix`, settings `MATRIX_*` in `.env.tpl`) uses one private, unencrypted room on the owner's own homeserver; the homeserver
service and account/room bootstrap are separate (see the design).

## Changing the world
A finished project can leave a lasting change. The GM may give it a `world` capability naming one effect from the registry in `world_effects.py` (today a new
garden plot, or a better workbench so more projects fit at once); the engine checks the project's own words, its difficulty and a hard cap, then applies it once.
A new kind of change is one entry in that registry. Changes without an entry still exist as ordinary creations. Foraging in the woods yields wild seeds and food.

## Pictures and writing
See [DESIGN-art.md](DESIGN-art.md). `draw(title, svg)` takes an SVG on a 400 x 300 canvas, which is parsed against a strict whitelist and re-serialised (scripts,
images, links, styles and external references are refused with a reason Pip can fix); `write_piece(title, text)` keeps a public piece of writing. Both appear in the
gallery (`GET /works`, the Work tab, `pipchat gallery`), are paced by `WORKS_PER_DAY`, and a drawing can go with a postcard as a PNG.

## Coins and markets
Design: [DESIGN-market.md](DESIGN-market.md). Pip has a purse (10 coins to start; `GET /state` shows `coins`). At a shop or market (a place kind
that trades) the tools `buy`, `sell` and `pay` appear, and `browse` lists the day's prices. Prices move a little with trade and drift back, a booth
pays 60% of what it charges and has only a day's coins to pay out, and anything Pip can find can be bought. Add `buy,sell,pay` to `TOOLS`.

## Waiting
`set_activity` takes an optional `minutes` (5-240) for when Pip is only waiting on something slow (a crop, a letter, a clock). The world then skips the heartbeat
until that time is up; a visitor, a ripe crop, a stat alert or a different activity still ends the wait early. Without `minutes`, any earlier wait is over.

## Happenings
Design: [DESIGN-happenings.md](DESIGN-happenings.md). Small events from the world, a few a week: each three-hour slot of awake time rolls `HAPPENINGS_CHANCE` (10%) for one. The engine
picks the category, whether it is good, bad or neutral, its severity (`HAPPENINGS_SEVERITY`, 50/45/5 minor/medium/major), the effects and their caps, and the emotion it is told
through; the model writes two or three sentences; the engine appends what really changed in brackets. Pip is told, and `feel(emotion)` says how it takes it (any of the eight
emotions, or `nothing`), which decides where the event's meaning lands. `HAPPENINGS=on|log|off`, `HAPPENINGS_MAX_PER_DAY`, `HAPPENINGS_SLOT_HOURS`; HTTP `GET /happenings`; `./pipchat happenings` lists them. The dice are the shipped `happenings` rule (a module), and any module may propose one (`happen`). There are eleven categories (the garden, a creature, the pantry, a find, the body, the market,
a mishap in the workshop, news of a neighbor, a memory, a kindness, the atmosphere); a major mishap can leave a creation needing a part before it can be tended again. The Now tab has a "Lately" card. A night's sleep rolls too (once per slot slept, found on waking), and the season (`HEMISPHERE`, `HAPPENINGS_SEASONS`) makes some kinds likelier.

## Pip's stall and wishes
At a market, `sell` with an `ask` sets goods out on Pip's own stall (`ask` 0 takes them back); customers stop only while Pip is there. See [DESIGN-market.md](DESIGN-market.md). The wishlist takes a `kind` (thing,
activity, ability, idea); wishes that are not things are told to Pip's friend, one a day (`WISH_SHARE`). See [DESIGN-wishes.md](DESIGN-wishes.md).

## Conversation
Pip sees a visit and a visitor's chat in full, and is stopped from saying the same thing twice; a neighbor who repeats herself is asked once more. See [DESIGN-conversation.md](DESIGN-conversation.md).
