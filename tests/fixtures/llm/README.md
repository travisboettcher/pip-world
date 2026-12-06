# LLM backend fixtures

The vendors' answers that the `BackendContract` (`tests/backend_contract.py`) drives the real backends with, through a mocked HTTP layer
(`tests/test_llm_backends.py`). No test touches the network.

One file per scenario, per vendor (`anthropic/` for `app/llm/anthropic_backend.py`, `openai/` for `app/llm/openai_compat.py`):

```json
{"_about": "where it came from", "status": 200, "body": {...the vendor's response body...},
 "expect": {"text": "...", "tool_calls": [{"id", "name", "arguments"}], "usage": [input, output]}}
```

`body_text` replaces `body` for an answer that isn't JSON. `expect` is what the engine should see once the backend has read the body
(`{"error": true}`: the call must raise).

## Recorded and hand-built

- **`anthropic/`**: the seven scenarios the recorder can ask for were **recorded** from `claude-haiku-5-5` (what the deployments run) on
  2026-12-06 (`_about` says so). The real bodies only add fields to the documented ones (`container`, `stop_details`, a richer `usage`, a
  `caller` on tool calls); nothing the backend reads differs. The others (refusals, server errors, overload, rate limits) stay
  hand-built.
- **`openai/`**: still **hand-built** from the documented wire format, until an OpenAI-compatible endpoint is recorded.

Re-record whenever a backend, the vendor's SDK or the deployed model changes in a way that matters.

## Re-recording (needs an API key; costs a few cents)

```sh
LLM_BACKEND=anthropic LLM_MODEL=<model> ANTHROPIC_API_KEY=... .venv/bin/python scripts/record_llm_fixtures.py
LLM_BACKEND=openai_compat LLM_BASE_URL=https://api.openai.com/v1 LLM_MODEL=<model> LLM_API_KEY=... \
    .venv/bin/python scripts/record_llm_fixtures.py
```

The script asks for each scenario it can (a text reply, one and several tool calls, words beside a call, a reply and a tool call cut off
at max tokens, a bad key) through the backend's own client, keeps the body exactly as it came, and fills `expect` from what the backend
made of it. **Read the diff before committing**: a changed body is vendor drift worth knowing about, and each `expect` must be what the
engine should see, because the contract holds the backend to it. Refusals, server errors, overload and rate limits can't be asked for on
demand and stay hand-built. Only the body is kept: no headers, keys or account ids.
