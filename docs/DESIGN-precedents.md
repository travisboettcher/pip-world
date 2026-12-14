# Design: precedents ("you've been here before")

Status (2026-12-13): **releases 1, 2 and 4 built** (see "As built" at the end); the engine's own sources (3), the effect on the dice (5) and the backfill are not. The roadmap's open item under "Introspection and a sense of self": "Precedents (Soar): a
project crossroads Pip resolves is stored as situation -> approach -> outcome". Sources: RESEARCH-self.md (Soar's impasse, substate
and chunking; ACT-R's retrieval), DESIGN-reminders.md (the machinery this extends), DESIGN-expectations.md.

## Why
An agent remembers what happened and what it came to believe. It does not remember *what it tried and how that went* in a form that
comes back when it faces the same thing again.
- Memory holds lines ("the third tooth chipped"), and reminders bring a line back when the situation shares its words, people or
  place. A line carries no approach and no outcome, and is cued by where the agent is, not by what it is about to decide.
- Reflections hold beliefs ("waiting on crops goes faster with a small project on the bench"): general, a few a night, the top five
  shown. Most of what a day's work taught never becomes one.
- Expectations score how well the agent predicts outcomes, by craft. They say "you are usually too hopeful about clockwork", not
  "last time you filed before fitting, and it chipped".
- Crafting's verdicts turn on the approach the agent gives (`work_on(..., approach)`), and its lessons and revealed facts stay
  inside the one project. The next project of the same kind starts from nothing.

So an agent can make the same mistake on the fifth kite as on the first, and it can't truthfully say either "I've faced this
before" or "I have no precedent for this". A precedent is the missing record: a situation, what was tried, what came of it.

## What a precedent is
```
precedents(id, at, source,             -- 'module:<name>' or an engine source ('expectation', 'calendar', ...)
           situation, approach, outcome,   -- text (<= 200 chars each); outcome is good | mixed | bad
           lesson,                      -- optional, <= 200 chars: what was learned, where the source says so
           subject,                     -- a word the source groups by (a craft, a place, a person's key)
           event,                       -- the event it came from (the evidence)
           place, people JSON, plan,    -- context, as memory_context keeps it
           uses JSON, shown_at)         -- as reminders keep them
```
It lives in the agent's own file (a mind is private) and is indexed for `recall` as its own source kind. It is always the trace of
something that happened, with the event it came from; nothing writes one from imagination.

## Where they come from
### Modules say so (the generic hook)
A module's event may carry, in its `read` (DESIGN-modules.md, "A module's own events"), one more part:
`precedent: {situation, approach, outcome, lesson?, subject?}`. The engine checks sizes and the outcome's word, attaches the context
and stores it. At most `PRECEDENTS_PER_DAY` (12) an agent; an event without an approach makes none (something that merely happened
to the agent is a memory, not a precedent).

The engine knows nothing about what the situation is. Two users, differently shaped:
- **Crafting** (both worlds): a work session whose verdict was a blowup, a setback or a breakthrough (situation: the step and the
  thing; approach: the agent's own words; outcome: the verdict; lesson: the ruling's, if any); an experiment that gave an insight or
  a surprise (situation: the open question; approach: the hypothesis); a crossroads got through (situation: the question; approach:
  the revision that settled it); a project abandoned (approach: how far it got and why it stopped; outcome: bad).
- **Ashfall's days** (the `raids` rule and gathering): going out is a decision with stakes. A trip's event carries situation (where,
  what time of day, the weather, alone or in company), approach (how long, what was looked for) and outcome (came back with finds,
  came back hurt, lost food at home meanwhile). Nothing here is a project; it is why the hook is on events and not on plans.

### The engine's own, where it already knows all three
- **An expectation that was badly wrong** (DESIGN-expectations.md): the agent said how it expected something to go and it went two
  steps otherwise. Situation and approach come from the event it settled; this adds only a row.
- **Word and meetings** (DESIGN-together.md, when built): a meeting kept or stood up, an owed to-do settled with or without evidence.
  Subject: the person. This is how "Tobin said he'd come twice and came once" becomes something that comes to mind when Tobin offers.

No model call makes a precedent. The words are the module's and the agent's own.

## When they come back
A precedent is only useful at the moment of deciding, and the prompt is built before the agent decides. So the engine needs to know
what the agent is facing, and modules are the ones who know.

- **`facing`**: a module may publish, beside its status, what the agent is up against now: `[{situation, subject?, plan?}]`, at most
  two. Crafting publishes the current step of each active project and any crossroads; gathering publishes the place the agent is at
  when it has a find table; a happening that asks for a choice may publish one.
- **The cue** is each `facing` entry's words and subject, with the usual context (who is here, where). Candidates are precedents
  only, by the same BM25 as reminders, with a bonus for the same subject and for a shared person or place.
- **The bar is absolute** (as reminders learned: relevance against a fixed scale, not against the best match), and higher than for a
  reminder: a wrong "you've been here before" is worse than none.
- **Shown, at most two, under the module's status line they belong to:**
  ```
  You've been here before:
  - 12 days ago, on the kite (bending the cane for the frame): you soaked it overnight first -> it went well.
  - 5 days ago, on the weathervane (bending wire round a former): you forced it cold -> it went badly; "anneal it first".
  ```
  Both good and bad are shown when both exist (one of each before two of a kind).
- **"Nothing like this before"**: when the agent is at a crossroads or `stuck` and nothing clears the bar, the engine may say so as
  a fact, once per situation. DESIGN-self.md has so far kept novelty as something computed and never told; this is a decision for
  the owner (below). It is the honest half of the pair, and it is where an experiment or asking someone becomes the obvious move.
- **Activation** as for reminders: a precedent that is taken up (the agent's next approach shares words with it) is used and stays
  easy to bring back; one that never is fades, and `recall` still finds it.
- In a talk scene nothing changes, except that a precedent whose subject is the partner can win the scene's one reminder slot.

`recall` returns precedents with their frame ("situation -> what you tried -> how it went"), and can be asked for them by subject.

## From precedents to rules of thumb (chunking)
Soar's point is that solving an impasse leaves a rule behind. Here the rule is the agent's to write, and the engine only puts the
evidence together:
- The night's reflection is shown **groups**: three or more precedents with the same subject whose approaches share words and whose
  outcomes agree ("three times you rushed the fitting on clockwork; all three went badly"). Grouping is by code.
- An insight that cites a group is validated like any cited insight, and it is stored with its precedents as evidence. The support
  check already screens whether a belief follows from what it cites.
- A group of precedents the agent has written no belief about is offered again on later nights, a few at a time. No extra call.

## Does a precedent change the dice? (step 3, behind a setting)
First built, a precedent only informs: the agent reads it and chooses. A later step may let it count:
- a module may read `precedents` for a subject (`[{situation, approach, outcome}]`, its own source's only) and decide what
  experience is worth. Crafting could treat an approach that follows a good precedent, on a step like the one it came from, as
  one level of familiarity. The engine's clamp (a verdict within one step of the die) still holds.
- `PRECEDENT_EFFECT=off|on`, off until the first weeks show whether agents take precedents up at all.

## Passing them on (built 2026-12-14)
A precedent is three short sentences with a subject, so it can be written down, and it is: no new tool, and no model call.
- **Writing it.** When an agent writes an entry in a writable thing (`use_item(write=...)`, DESIGN-logbooks.md), `precedents.written`
  looks for one of their own *lived* precedents that the entry is about (it shares at least `WRITTEN_WORDS`, 2, content words with
  the entry; the most shared wins, the newer of equals). The page then carries it as `knows`: situation, approach, outcome, lesson
  and who lived it. The answer says so ("It carries what you learned: ..."). Something only told is never passed on as one's own.
- **Reading it.** When another agent reads the thing (`use_item(purpose="read")`), `precedents.learn` records what the pages carry
  that the reader doesn't already hold (same situation and approach), at most `TOLD_MOST` (3) a reading, newest first, with
  `source: "told:<who>"`. The reading ends "You take in what <who> learned: ...". One's own pages teach one nothing.
- **Holding it.** A told precedent is chosen like any other with its score times `TOLD_WEIGHT` (0.8), so a lived one about the same
  thing comes first, and its line says whose it is: "<who> wrote that they tried ... They learned: ...".
The page goes wherever the thing goes (given, enclosed in a letter, left at a place and picked up), so know-how spreads by the
ways things already move. With precedents off, pages carry nothing and reading takes nothing in. Proved in the Ashfall day
(`test_what_tobin_learned_at_the_ruins_reaches_sela_on_a_slate`) and `tests/test_knowhow.py`.

## Cost
No model calls. One more FTS query a turn when a module publishes `facing`, and at most two lines of prompt (about 100 tokens).
The reflection's prompt grows by the groups (a few lines; inside `REFLECT_MAX_CHARS`).

## Settings
`PRECEDENTS=on|log|off` (`log` records and scores but shows nothing, for a week of reading the log first), `PRECEDENTS_SHOWN=2`,
`PRECEDENTS_PER_DAY=12`, `PRECEDENT_EFFECT=off`.

## Releases
1. The table, the `read.precedent` part and its checks, crafting's events carrying it, `recall` (useful by itself; `log` mode).
2. `facing`, the cue, the bar, the block; Ashfall's outings as the second user, in the Ashfall day.
3. The engine's own sources (expectations; meetings and word when DESIGN-together.md is built).
4. Groups in the reflection.
5. The effect on the dice, if the measures support it.

## Tests (planned)
A module's event with a precedent stores one with its context, and one without an approach or over the sizes or the day's cap doesn't;
each of crafting's four occasions and the outing's; `facing` cues only precedents; the bar (a shared common word alone shows
nothing); one good and one bad before two alike; the wording with and without a lesson; "nothing like this before" once per
situation and only at a crossroads; taken up counts as a use and shown doesn't; fading and recall; grouping by subject, shared words
and agreeing outcomes; a cited group validates. The engine-neutral test passes: no engine string knows a craft or a place.

## Measures
- **Repeats of a bad approach**: sessions whose approach shares its words with an earlier bad precedent on the same subject, a week
  before against a week after. This is the number the feature exists to move.
- Taken up: how often a shown precedent is followed, and whether verdicts are better when one is.
- How often nothing clears the bar (if nearly always, the cue is too narrow, or it is time for embeddings: ROADMAP, M3).
- Beliefs written from groups, and the support check's verdicts on them.

## Decisions for the owner
1. **Is the agent told "nothing like this before"?** Proposed: yes, at a crossroads only, as a fact.
2. **Do bad precedents show as readily as good ones?** Proposed: yes, one of each first.
3. **Should experience ever move the dice?** Proposed: not at first; decide from the measures.
4. **Backfill?** Crafting's past `work` and `experiment` events hold an approach and a verdict, so the first agents could start
   with their history as precedents. Proposed: yes, once, from events that have both.

## As built (2026-12-13)
`app/precedents.py`, the `precedents` table and its `State` methods, `modules.facing`, `read.precedent` in `modules._read`; tests in
`tests/test_precedents.py`, and in the Ashfall day. The owner's decisions 1 and 2 were taken as proposed.
- **Likeness is counted in words, not BM25.** The design borrowed the reminders' relevance, but BM25 depends on the size of the
  index, and an agent has dozens of precedents, not hundreds of memories. Two situations are alike by the content words they share:
  three is fully alike (1.0), the same subject adds 0.5, being at the same place away from home or with someone who was there adds
  0.5, and it takes 1.0 and at least one shared word to be shown. So three shared words are enough alone, two need the subject or
  the place, and the subject alone never is. The newest 500 are looked through; there is no index to keep.
- **The place is something faced, and it is the engine's.** Away from home, where the agent is counts as a situation ("at the
  ruins", subject the place's label), so a module that only records precedents about a place needs to publish nothing. Modules'
  `facing` comes first; four things faced are looked up a turn.
- **The block stays while the situation does.** It is shown every turn the agent still faces the thing (it may not decide on the
  first), and logged (`precedents_shown`) only when what is shown changes. Being shown is not a use; a tool call sharing three
  content words with what was tried is, and so is `recall` finding it.
- **Fading** is the reminders' activation with a line at about four weeks unused. Nothing is deleted.
- **Recall** adds "What you tried before:" (three at most) when the query names a precedent's subject or shares two content words
  with what was faced, tried or learned.
- **Crafting** makes a precedent of every work session that had an approach (not only the notable ones: an ordinary success is the
  "went well" half of the pair), with the ruling's lesson, and of every experiment (the hypothesis is what was tried); it publishes
  each going project's current step, or its open question, as `facing`, `hard` when the project is stuck. Crossroads got through by
  a revision, and abandoned projects, make none yet.
- **Gathering** makes a precedent of each outing, about the place: how long was given to it, and whether it came to anything
  (and whether the place was picked over). It is Ashfall's second user in practice, since Ashfall's `raids` are happenings with no
  approach of the agent's in them.
- **Groups** (`precedents.groups`): three or more about the same subject, with the same plain outcome, whose approaches share a
  word, and at least one new since the last reflection. They are cited by the events they came from (`e12`), so the reflection's
  citations and the support check needed no new kind of evidence.
- **Not built**: precedents from expectations, meetings and word given (release 3); `PRECEDENT_EFFECT`; the backfill from past
  `work` and `experiment` events; a precedent winning the talk scene's slot; passing one on in writing.
