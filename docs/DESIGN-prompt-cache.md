# Prompt caching

## Why
Every model call sent its whole prompt at full price. Measured on a running six-agent world (2026-12-14): a turn's call is about 17,000
tokens in, of which the tools (about 16,000 characters) and the system prompt (about 14,000) are the same on every one of an agent's
turns, and the rest is what the agent sees now. Nine turns in ten make a second call, which sends all of the first again plus one
round of tool results. Turns are three quarters of a world's tokens; the rest is talk scenes.

Vendors bill a repeated opening as read back, at a fraction of the price, when the request marks where it ends. Nothing did.

## What the engine does
- A **message** may say `"cache": True` (`llm/base.py`): the caller will send everything up to and including it again, soon. The turn
  loop says so of what the agent sees (every later call of the turn opens with it) and of each round of tool results.
- A **backend** whose vendor works this way turns that into the vendor's marks; any other ignores the flag. The engine names no vendor.
- **`Usage.input_tokens` stays everything sent**, cached or not, so the day's token budget, the tick log and stamina count as they
  always did: an agent does the same day's work for less money, not more work for the same. `Usage.cache_read` and
  `Usage.cache_write` say what part of the input was read back or kept, and `/metrics` counts them as `world_llm_tokens_total`
  with `direction` `cache_read` and `cache_write` (parts of `in`, not beside it).
- `LLM_CACHE=off` sends requests as before (for a gateway that refuses the marks).

## The Anthropic backend
Three marks, of the four a request may carry, in the order the vendor reads a prompt (tools, system, messages):
1. the last tool, kept an hour: the tool list is the same for agents in the same kind of place, so they share it;
2. the system prompt, kept an hour: an agent's own, the same on every turn, and its turns are a quarter of an hour apart, further than
   the five-minute default lasts. A read renews the hour, so the dearer write (twice the price, against 1.25 times) is paid about once
   a waking day;
3. the last flagged message, kept five minutes: the turn's next call comes within seconds.

A prefix shorter than the vendor's minimum is not cached and costs nothing extra, so talk scenes (a short system prompt, one message
rebuilt each time) are unchanged.

The vendor's `input_tokens` leaves out what it cached; the backend adds the read and written counts back in.

## What it should save
Per two-call turn, at a read costing 0.1 and a five-minute write 1.25 of the input price: about 11,000 token-prices against about
35,000 today, once the hour-long part is warm. Turns being three quarters of the tokens, about half of a world's input bill. This is
arithmetic from measured prompt sizes, not yet a measured bill: check `cache_read` against `in` in `/metrics` after a day.

## Not done
- A talk scene's prompt opens with the clock and is rebuilt whole each time, so nothing of it repeats. Putting what is fixed for the
  scene first would let it cache.
- The system prompt is the persona and then the guide. The guide is the same for every agent in a world; guide first, it would be
  shared between them rather than kept once each.
- The tools offered change with where the agent is and how it fares, and a changed tool list is a new prefix for everything after it.
- The money budget (`DAILY_BUDGET_USD`) prices every input token alike, so it now overstates what a day cost.
- The OpenAI-style backend sends no marks: those servers cache on their own or not at all.
