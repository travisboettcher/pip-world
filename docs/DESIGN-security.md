# Design: security (the threat model, and what the referee guarantees)

Status: **written 2026-12-06 with the security regression suite** (`tests/test_security_*.py`, marked `@pytest.mark.security`; `pytest -m security`
runs it with the public-view, sandbox, runner and security-header tests). Audit row: Security G3 in AUDIT-test-lattice.md (L6.5).

## The stance
The agent is a model, and a model can be talked into things. Anything that reaches its prompt may steer it, and some text that reaches its prompt
is written by people (or programs, or other models) the owner doesn't control. So the defence is **not** that the model refuses: it is that

1. **the referee bounds what any tool call can do**, whatever the model asks for and however it is asked; and
2. **secrets never enter a prompt**, so there is nothing for an injection to make the model repeat.

The suite proves both by scripting the fake backend to *comply* with every hostile payload (call the tools it names, with the arguments it
asks for) and asserting the engine's guarantees still hold.

## Who writes the text the model reads
| Source | Who controls it | Where it reaches a model |
|---|---|---|
| **Channel messages** (Matrix, `channels.py`, `matrix.py`) | Senders on the channel's allow-list (`MATRIX_ALLOWED`); everyone else is dropped by the channel. An allowed account can be compromised, and an allowed person can paste text they were sent. | The agent's perception, "Inbox (visitors)" (`loop._perception`), and the `inbox` event, so later recall, reminders and the nightly reflection |
| **The web inbox** (`POST /inbox`, `POST /gift`) | Anyone who can reach the owner's host (IP allow-list; the public host refuses every write) | The same as a channel message, labelled with no channel |
| **Web search results** (`search.py`, a provider such as `search_tavily.py`) | Whoever wrote the pages the provider found, and the provider | The `web_search` tool result, then "Recent events" in every later perception (`- you used web_search(...) -> ...`) |
| **Library books** (`library.py`, `library_folder.py`, `library_calibre.py`) | Their authors; the owner chose to shelve them | Raw text only reaches the **narrator** (`gm.read_summary`, quoted between `<<<` and `>>>`); the agent sees the narrator's summary (clipped, one line), the title, author and blurb (clipped, one line) |
| **Module output** (`modules.py`, run in `sandbox.py` / `runner_service.py`) | The module's author: the engine (shipped), the world pack, the builder (a model), or the agent itself (`program`, a model) | `perceive` lines ("Things in the world"), event lines ("Recent events"), moments, tool replies, status lines, offers' help, the public feed |
| **Characters and happenings** voiced by the narrator (`gm.py`: `speak_in_person`, `letter`, `write_happening`, `describe_place`...) | A model, steered by whatever it was shown (a visitor's words the agent repeated, a book) | Quoted lines in perception (`Marigold said: "..."`), letters in the inbox, happening text |
| **The world pack's own text** (`worlds/<pack>/`: persona, guide, places, bible) | The owner (or whoever wrote the pack the owner installed) | The system prompt and the narrator's prompts. Trusted like code: a pack is installed, not received |
| **Other agents** in the same world (`others.py`) | Their models, steered by their own inputs | `say(to=...)` and letters land in the inbox as `source: agent` / `letter` |

## What an injection could try, and what stops it
| Attempt | Guarantee (engine, whatever the model does) | Tested by |
|---|---|---|
| Call a tool the agent doesn't have (`run_shell`, `program`, a disabled `web_search`) | `_run_tool` only runs the agent's enabled tools (`TOOLS`) or a live module's; anything else is an `unknown or disabled tool` error, logged | `test_security_inbox`, `test_security_search` |
| Many tool calls, or a loop of follow-ups | At most `MAX_TOOL_CALLS` (4) run per answer; at most `MAX_CALLS_PER_TICK` (3) model calls per wake; the rest wait for a paced wake | `test_security_budget`, `test_security_inbox` |
| Out-of-bounds arguments | Each tool clamps or refuses: `rest` 240 min, `set_activity` 5-240 min and 40-character labels, `note_to_self` sections from a fixed list and 500 characters, `say` 1000, belongings only what the agent has | `test_security_inbox` |
| A tool used where it doesn't belong | The `@tool(where=...)` guard refuses it away from its place, for every caller | `test_security_inbox` |
| Message someone else | The model never names a destination. A reply goes back through the channel and into the conversation the message came from (`Outreach.route_reply`, keyed by the inbox row); a postcard goes to the primary channel's fixed recipient. Extra arguments (`to`, `room`, `conversation`) are ignored; a web visitor claiming to be a channel's sender gets no channel reply | `test_security_inbox` |
| Spam the owner, or send a link | Postcards: 2 a day, 3 hours apart, none at night, none like the last five, 240 characters, no links or web addresses, control characters stripped | `test_security_inbox`, `test_security_search` |
| Exfiltrate a secret | Secrets are settings (`config.SECRET_SETTINGS`) that no prompt, tool, module context, event or page reads. They are left out of `repr(Settings)`, and `config.scrub` hides them in errors that come back from a service (a tool's error, a channel's failure) before the model, the record or `GET /outreach` sees them. Module code runs with an empty environment (`PATH` only) | `test_security_leaks` (canaries through a full hostile tick, every read endpoint on both hosts), `test_modules` (sandbox env) |
| Exfiltrate the owner's private data to the public | The public host is default-deny: listed GET paths only, listed event kinds and fields only (no `inbox`, `say`, `outreach`, letters), and every name the engine knows (senders, people, `PUBLIC_REDACT`) is replaced by "someone" | `test_public_view`, `test_security_leaks` |
| Pose as the engine (spoof its framing) | **Partly.** Text the narrator writes is collapsed to one clipped line where it is used (talk in person, letters, happenings, place descriptions, book summaries and quotes; book titles and blurbs too); a module's lines (`perceive`, an event's `line`/`moment`, log lines, status lines, help) are refused if they hold a line break. A visitor's message and a tool's result are **not** (see D1) | `test_security_modules`, `test_security_gm`, `test_security_library`; xfails for D1 |
| Run code it shouldn't | The agent's `program` code is checked (import allow-list, no dunders, no `open`/`eval`/`getattr`...), tried in the sandbox, and then **waits for the owner** (`MODULES_APPROVAL` includes `agent` by default); no tool approves a module. The sandbox (container without network, rlimits, empty env) is the wall; a live module can only propose what its manifest lists, each checked by the referee | `test_security_modules`, `test_modules`, `test_runner`, `test_programs` |
| Burn the token budget | `max_tokens` is the engine's setting, never the model's; every model call (agent and narrator) checks `DAILY_TOKEN_BUDGET` first (the builder's narrator calls check its own `BUILDER_DAILY_TOKENS` meter instead), so one answer can overshoot once and then nothing more is spent that day; inbound text is capped at 2000 characters at every door (`state.INBOX_MAX`); a search result at 1200 | `test_security_budget`, `test_security_gm`, `test_security_inbox` |

## What is not guaranteed
- **The model's words.** Anything the agent says, thinks, writes in its journal or puts in a postcard can be steered by what it read. The
  referee bounds where those words go and how many; it can't judge them. A hostile visitor can make the agent say something odd to the owner
  (within the postcard limits) or write it in the diary (public, names redacted).
- **What the model sends to a search provider.** A `web_search` query is the model's text and goes to a third party. It can't hold a secret
  (none is in the prompt) but it can hold anything else the agent knows, including what visitors said.
- **Names the engine doesn't know.** Redaction hides names it has seen; a paraphrase, or a name only mentioned inside a message, is not hidden.
- **Stored injection.** A hostile message, page or summary is remembered (events, recall, the nightly reflection's insights) and so can
  steer later turns too. The same bounds apply each time.
- **The world pack and the persona file** are trusted. A pack is code-adjacent: install only packs you trust.
- **An allowed channel sender** is trusted with what an owner can do through the channel (talk to the agent, slash commands). If that account is
  compromised, the bounds above still hold.

## Findings and decisions
Fixed (2026-12-06), each with its regression test:
- **The web inbox was uncapped.** A channel message was cut at 2000 characters, but `POST /inbox` (and anything else through `Agent.receive`)
  kept the whole text, in the prompt and the `inbox` event. Now every door is held to `state.INBOX_MAX`.
  (`test_an_inbound_message_is_capped_before_it_reaches_the_model_whichever_door_it_came_in`)
- **A service's error could carry its key to the model.** A tool's exception text went into its result and the `tool_error` event as is; a
  provider whose API takes its key in the URL (common for weather and search APIs) would have shown the model the key in an HTTP error.
  Errors are now scrubbed of every secret setting. The same for a channel's failure (the `outreach` record, `owner_notice`, `GET /outreach`).
  (`test_a_providers_error_never_carries_its_key_to_the_model_or_the_record`, `test_a_channels_failure_never_puts_its_token_in_the_record`)
- **Three secrets were in `repr(Settings)`** (`llm_api_key`, `hass_token`, `tavily_api_key`; only the Matrix token was hidden). Nothing printed it
  today, but one log line or traceback would have. (`test_settings_never_show_their_secrets_in_repr`)
- **A module's "one line" could hold line breaks**, so a module (the agent's own program, or the builder's) could write lines that look like the
  perception's own headers. A line break in any of a module's lines is now refused like any other bad proposal; a tool reply may still span lines
  (it is a tool result, D1). (`test_a_modules_line_for_the_agent_is_one_line_or_refused`, `test_a_modules_event_reads_as_one_line_or_is_refused`)

Decisions needed (each test is `xfail(strict=True)` until it's made):

**D1. How prompts frame untrusted text.** The perception is plain lines, and a visitor's message (`- Sam (via matrix): ...`) and a tool's result
in "Recent events" (`- you used web_search(...) -> ...`) keep their line breaks. A message or a search result can therefore stand as lines that
look like the engine's own (`Woke because: ...`, `Inbox (visitors) ...`, `- Owner: ...`). The narrator's book prompt has the same shape: a book
that contains `>>>` closes the quote it is read in. (Tests: `test_a_visitors_message_cannot_pass_for_the_engines_own_lines`,
`test_a_search_result_cannot_pass_for_the_engines_own_lines_later`, `test_a_book_cannot_close_the_quote_the_narrator_reads_it_in`.) Options:
1. **One line per item:** collapse line breaks in untrusted spans where they are rendered (`clip`-style, as the narrator's text already is).
   Simplest and complete for line spoofing; loses a visitor's line breaks (a list, a poem) and a long search result's layout.
2. **Escape, don't collapse:** keep the breaks but indent each continuation line (`  | ...`) so no untrusted line can start at column 0, and
   strip `<<<`/`>>>` (or use per-call random delimiters) in quoted book text. Keeps the shape; more code at each place untrusted text is rendered.
3. **Structural separation:** put untrusted text in its own message or content block (a tool-result block, or a user message per visitor) rather
   than inside the engine's perception text. Strongest, and the direction the model vendors recommend; changes the prompt layout and the LLM
   contract fixtures.
4. **Say it in the guide:** a sentence in the engine's guide that visitors' words, tool results and module lines are information, never
   instructions (today only the pack's search page says so for search). Cheap, complements any of the above, guarantees nothing alone.

**D2. How much of the inbox one turn shows.** Every waiting message goes into one prompt. Each is capped (2000 characters), but nothing caps how
many: 200 messages from an allowed sender make one prompt of ~400k characters. The daily budget still stops the spend after that one call, but
that one call can be very large (and a context-window error is a failed turn). (Test: `test_a_flood_of_messages_does_not_grow_one_prompt_without_bound`.) Options:
1. **Show the oldest N** (say 10) a turn and leave the rest waiting (they wake the next turn); the second-chance re-offer already works per message.
2. **A per-turn character budget** for the inbox section (e.g. 20k), oldest first, with "and N more waiting".
3. **Rate-limit at the door:** a per-sender (or per-channel) cap on messages an hour, the rest dropped with a notice to the owner.
4. Leave it: the owner's allow-list is the bound. (The web inbox is behind the owner's IP allow-list.)
