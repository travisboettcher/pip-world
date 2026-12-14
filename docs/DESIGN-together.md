# Design: doing things together (meetings, joint plans, word given)

Status (2026-12-13): **designed, not built.** Nothing here is decided; the owner's decisions are listed at the end.

## Why
Agents meet, talk, give and write (DESIGN-multi-agent.md), but nothing they do can be done *by two of them*. DESIGN-multi-agent.md says
so itself ("Trade, gifts and shared projects come later, through modules"), and what the two worlds have shown since points the same way:
- **They agree to things the world can't hold.** Sela promised to look at Wren's vent and had no way to get there (0.60.0 gave her the
  way; nothing yet records that she said she would). Ivo and Hester agreed a price in a talk and had no way to keep the deal (0.61.0
  gave them `give`). Each fix was one more thing an agreement needed; the agreement itself is still only words.
- **They converge on shared work with nowhere to put it.** Four agents in Pip's world were converging on a marsh survey around Oriel's
  tide book (DESIGN-logbooks.md). The book became writable; the survey is still four separate intentions.
- **Company without anything to do becomes talk.** Wren, Tobin and Sela talked all day in the shelter and two of them spent their 3M
  tokens by early afternoon (0.71.0). The goodbye fix stops the compulsion; it doesn't give three people in a room something to do.
- **Meeting is left to chance** (a decision of 2026-11-15). The calendar (DESIGN-calendar.md) lets one agent keep an appointment, but
  only its own side: the other may never have put it down, and neither is told what became of it.

The aim: two or more agents can agree to meet and the world knows whether they did; can work on one plan and the world knows who did
what; and can owe each other something and see, as a number, whether they keep their word.

## What is the engine's and what is a module's
By the rule in CLAUDE.md (mechanism versus policy; roles, not nouns):
- **Engine (mechanism):** a calendar entry that names someone and how it is settled for both; a plan that has *parties*; carrying a
  contribution from one agent's instance of a module to another's; whether two agents are together; the ledger of who contributed
  what; a to-do owed to someone and the counts of word kept. It knows the roles `plan`, `party`, `meeting`, and no feature.
- **Modules (policy):** what a joint plan is (a project, a salvage run, a watch), what a contribution does to it, whether two must be
  side by side, how skill combines, what the helper gets out of it.
- **Minds stay private.** Nothing here lets one agent or a module read another's notes, calendar or plans' hidden parts. An agent
  learns what another intends the way it does now: by being told, in person or by letter. The engine only adds facts about what
  happened in the open (who was where, who handed what, who worked on what).

No new tool. Everything is carried by `note_to_self`, `resolve_note`, `say`, `give`, `go_to` and the tools modules already offer.

## 1. Meetings: a calendar entry with someone
`note_to_self(section: calendar, when, where, with)`: `with` is the name of an agent the writer has met (or a character who can be met
in person). One new optional argument on an existing tool.

- **The other is told as words, not given an entry.** If they are here (or in a talk), it shows in the talk as it happened, the way a
  handing-over does: "Pip: (puts down Thursday 4:30 pm at the marsh, with you)". If they aren't, the writer is told so, and that a
  letter or a visit is how to ask. The engine writes nothing into the other's calendar: their calendar is their mind.
- **Their own entry links it.** When the other writes a calendar entry `with` the first, on the same day, the two are one meeting
  (matched on the pair and the day, not on wording; each keeps its own time and words). Until then the first agent's entry reads
  "you've put this down; Oriel hasn't said she has".
- **Settled for both, by the monitor, with no model.** The calendar already notes whether the agent was at the place from half an
  hour before to an hour after. A meeting adds whether the other was there in the same window. Outcomes: `met` (both came), `stood_up`
  (you came, they didn't), `missed` (you didn't), `called_off` (either resolved it beforehand; the other is told in person or by the
  world's post). Each side gets a `calendar` event with its own outcome, and the people note for the other gains a plain count: "kept
  3 of 4 meetings with you".
- **A meeting starts a scene when they arrive**, as arriving at someone's home does now. Nothing else changes about talks.

A meeting with a character works on the agent's side only (a character has no calendar); a module that brings characters may read
that an agent expects one of them (`whereabouts` is already how a module puts a character somewhere).

## 2. Joint plans: a plan with parties
The night pass already knows a module's *plans* (`[{id, name, status, progress?, last_touched, about?}]`, DESIGN-nightpass.md). A plan
gains parties, and the engine carries work between them.

### The hooks (api 2, additive; none names a feature)
- **`plans[].with`**: a list of agent keys party to the plan beside its owner, published by the owner's instance. The engine checks
  each has met the owner and keeps at most `PARTIES_MAX` (4). A plan may also publish `open: true` (anyone the owner has met may
  join by contributing) and `brief` (up to 400 characters of what a party may know: the module chooses what leaves the owner's side).
- **The `joint` read**: in a party's call, the plans of *this* module that other agents have published naming this agent (or `open`):
  `[{owner, plan, name, status, progress, about, brief, together}]`. `together` is the engine's fact: the two are at the same place
  now. Only the published line crosses; the owner's store does not.
- **`request` with `to`**: a module's instance acting for one agent asks the same module's instance of another agent:
  `{module, what, args, to: <agent key>, plan: <id>}`, heard on that agent's next step as `on_request` with `from_agent`. Refused by
  the engine unless the sender is a party to that plan (or it is open), and capped (`JOINT_REQUESTS_PER_DAY`, 24 a pair). This is the
  `to` DESIGN-multi-agent.md set aside "until a module needs it".
- **A joint `session`**: `session` may carry `with: <agent key>` and `plan`. The engine starts it only if the two are together and
  the other is free, makes both busy with the same label, ends it for both when either leaves, rests or is called away, and runs
  `on_time` once, in the owner's instance, with `ctx["session"]["parties"]`. One narrator call covers both; each agent's log gets the
  line from its own side.
- **The ledger**: the engine records every accepted contribution (`plan_contributions`, in the world's file: owner, module, plan,
  who, what, minutes, when). A plan's line in each party's prompt and the night pass says who has done what and when. A `creation`
  proposal may name `made_with` (party keys the ledger confirms); the thing stays with its maker, as creations do, and each party
  logs a first ("the first time you made something with someone").

### What an agent sees and does
- The owner names someone when starting or revising a plan (a module's tool argument: crafting's `start_project(..., with)` and
  `revise_plan(..., with)`), or says it is open. The other hears it as words when they are together, like a meeting.
- A party sees, under the module's status, "Plans you're part of: Oriel's tide gauge (40%; she last worked on it yesterday; you
  haven't yet)". They work on it with the module's own tool, naming it (`work_on(project: "Oriel's tide gauge")`).
- The night pass shows joint plans it doesn't own as facts and may set a focus on one; it can't pause someone else's plan.

### Two worlds, two shapes (the proof, in `tests/test_ashfall.py` and Pip's world's own tests)
- **Pip's world: a long project.** Crafting lets a party's `work_on` count toward the owner's current step. Apart, the helper works
  on what the step can spare (the module's choice: half speed, and only steps the owner marked as shareable). Together it is a joint
  session judged on the better of the two's abilities for the step, and the less practised of the two gains practice from it
  (`practice`, already a proposal). The tide gauge on the marsh and the survey in Oriel's book are the test cases.
- **Ashfall: one outing.** Gathering lets two go out as a pair: a joint session at a place, the finds split, and the world's harm
  (`raids`) sized for company. There is no long plan at all here, only an `open` plan that lasts as long as the trip, which is why it
  is a good second user: it exercises the joint session and the ledger without any of crafting's shape. A repair at someone's home
  (Sela and Wren's vent) is crafting's joint session with the owner's materials.

If a shipped module needs something the hooks above don't give, that is a missing hook to design, not a branch in the engine.

### Cost
A joint session is a session: no model calls while it runs, one narration at its end. Two agents working side by side for an hour
cost less than the same hour of talk (about 150-200k tokens each, DESIGN-multi-agent.md), and they have a reason not to talk.

## 3. Word given: a to-do owed to someone
`note_to_self(section: todo, text, for)`: `for` is someone the agent knows. A to-do that is owed.
- It is shown with the person ("for Hester, 2 days old") in the to-do list, in the talk scene's "to-dos about them" (already there),
  and when the agent is at the place where they are.
- **Settled with evidence.** `resolve_note` on an owed to-do is recorded with what the engine can see happened between the two since
  it was written: something handed over, a meeting kept, a contribution to their plan, a letter sent, or nothing. "Done, and you gave
  Hester 11 x copper wire that day" or "crossed off; you haven't seen Hester since".
- **Counted, not judged.** The day counts gain `word_kept` and `word_given` (beside `focus_kept`), and the night pass's list of old
  items names owed to-dos first. Whether someone is reliable is for each agent's own reflection to conclude, from the meeting counts
  and what they were handed.
- The other side is told nothing by the engine: they heard the promise or they didn't.

This is deliberately small. Reading promises out of speech would need a model's judgement on every line; an agent that means it
writes it down, as it writes a calendar entry.

## What this is not
- Not the intent stack DESIGN-multi-agent.md anticipates ("a small stack of what it is doing and why"). It would sit well on top of
  this (a joint plan and a meeting are two things an intent could point at), and the evidence asked for there (agents returning
  poorly to what they meant to do after a goodbye) is still the trigger.
- Not group scenes. A talk is still between two; three working together are three parties to a plan. (A scene of several is its own
  piece of engine machinery; see ROADMAP, "Ideas, 2026-12-13".)
- Not shared ownership of things. A made thing has one maker and `made_with`; coins and items move by `give`.

## Releases (each test-first, mutation-tested, Ashfall first)
1. **Meetings.** `with` on a calendar entry, the told-as-words line, linking, the four outcomes, the people note's count.
2. **Owed to-dos.** `for`, the evidence line on resolving, `word_kept` / `word_given`.
3. **The joint hooks, proved on gathering.** `plans[].with` / `open` / `brief`, the `joint` read, `request` with `to`, the joint
   session, the ledger; Ashfall's pair outing in the Ashfall day.
4. **Crafting on them.** `with` on `start_project` and `revise_plan`, a party's `work_on`, `made_with`; Pip's world.
5. Watch a fortnight, then decide about the intent stack.

## Tests (planned)
A meeting with one side only reads as unconfirmed; a second entry on the same day links, on another day doesn't; each outcome from
where the two were; called off reaches the other only in person or by post. An owed to-do's evidence line for each kind of evidence
and for none. `joint` shows only published lines naming the agent; `request` with `to` refused for a non-party, a stranger and past
the cap; a joint session refused apart, ended for both when one leaves, narrated once; the ledger after each; `made_with` only for
parties the ledger knows. Minds: no read or prompt carries another agent's notes, calendar or store (a regression test beside the
security suite's). The engine-neutral test still passes: no hook, prompt or fixture names a feature.

## Measures
Meetings made, linked, kept and stood up, per pair. Joint plans started, contributions per party, how many finish against solo
plans. Owed to-dos kept against crossed off with no evidence. Tokens an agent spends in talk per hour in company, before and after.
Whether "with" shows up in the diaries.

## Decisions for the owner
1. **Is the other told by the engine, or only by the speaker?** Proposed: told as a line in the talk when present (as a hand-over
   is), never by the engine otherwise.
2. **Does a party need to say yes?** Proposed: no step for it. Being named costs nothing; contributing is the yes.
3. **Apart or only together?** Proposed: the module's choice; crafting allows apart at half speed, gathering only together.
4. **Does a stood-up meeting move feelings?** Proposed: a small fixed appraisal (trust down a little, sadness up a little), like
   other events; the reading of it stays the agent's.
5. **Is "meeting is left to chance" still the rule for first meetings?** This design leaves it alone: `with` needs someone already met.
