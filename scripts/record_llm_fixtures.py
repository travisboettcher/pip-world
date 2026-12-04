"""Re-record the LLM backends' contract fixtures (tests/fixtures/llm/<vendor>/) from the real APIs. Costs a few cents; needs a key.

    LLM_BACKEND=anthropic LLM_MODEL=<model> ANTHROPIC_API_KEY=... .venv/bin/python scripts/record_llm_fixtures.py
    LLM_BACKEND=openai_compat LLM_BASE_URL=https://api.openai.com/v1 LLM_MODEL=<model> LLM_API_KEY=... \\
        .venv/bin/python scripts/record_llm_fixtures.py [scenario ...]

Each scenario sends the contract's system prompt and tools (tests/backend_contract.py) with a prompt that asks for that answer, through the
backend's own client, and keeps the vendor's body exactly as it came. `expect` is filled in from what the backend made of it: read the diff
and check every `expect` is what the engine should see before committing, because that is what the contract will hold the backend to.
Refusals, server errors, overload and rate limits can't be asked for on demand, so they stay hand-built. Nothing but the response body is
kept (no headers, so no keys or account ids).
"""
import asyncio
import dataclasses
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.llm import get_backend  # noqa: E402
from tests.backend_contract import SYSTEM, TOOLS  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "llm"
VENDOR = {"anthropic": "anthropic", "openai_compat": "openai"}
SCENARIOS = {   # name: (prompt, max_tokens)
    "text": ("Reply with one short sentence. Don't use any tool.", 256),
    "tool_call": ("Call the `say` tool once, with the text \"Hello.\", and write nothing else.", 256),
    "tool_calls": ("In this one reply call `look`, then call `say` with the text \"Back soon.\". Write nothing else.", 256),
    "text_and_tool": ("Write one short sentence, then call `say` with the text \"Nothing new.\".", 256),
    "max_tokens": ("Write a long paragraph about rivers. Don't use any tool.", 8),
    "truncated_tool_call": ("Call `say` once with a text of about two hundred words about rivers.", 24),
    "unauthorized": ("Hello.", 16),
}


def recording(transport_cls, inner, seen: list):
    class Recording(transport_cls):
        async def handle_async_request(self, request):
            response = await inner.handle_async_request(request)
            body = await response.aread()
            seen.append((response.status_code, body))
            headers = [(k, v) for k, v in response.headers.items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
            return type(response)(response.status_code, headers=headers, content=body, request=request)   # already decoded
    return Recording()


def install(backend, seen: list, bad_key: bool = False, inner=None) -> None:
    """Route the backend's own client through a transport that keeps each response body (`inner`: the real one by default)."""
    if backend.name == "anthropic":
        import httpx2
        client = httpx2.AsyncClient(transport=recording(httpx2.AsyncBaseTransport, inner or httpx2.AsyncHTTPTransport(), seen))
        opts = {"http_client": client, "max_retries": 0} | ({"api_key": "not-a-real-key"} if bad_key else {})
        backend.client = backend.client.with_options(**opts)
    else:
        import httpx
        transport = recording(httpx.AsyncBaseTransport, inner or httpx.AsyncHTTPTransport(), seen)
        backend.http = httpx.AsyncClient(transport=transport, timeout=180)
        if bad_key:
            backend.headers = {"Authorization": "Bearer not-a-real-key"}


async def record(name: str) -> None:
    settings = Settings.from_env()
    prompt, max_tokens = SCENARIOS[name]
    backend = get_backend(settings)
    seen: list = []
    install(backend, seen, bad_key=name == "unauthorized")
    try:
        resp = await backend.complete(SYSTEM, [{"role": "user", "content": prompt}], TOOLS, max_tokens)
        expect = {"text": resp.text, "tool_calls": [dataclasses.asdict(c) for c in resp.tool_calls],
                  "usage": [resp.usage.input_tokens, resp.usage.output_tokens]}
    except Exception:
        expect = {"error": True}
    status, body = seen[-1]
    vendor = VENDOR[backend.name]
    out = {"_about": f"Recorded from {vendor} ({settings.llm_model}) on {datetime.date.today()} by scripts/record_llm_fixtures.py; "
                     "check `expect` by hand before committing.", "status": status}
    try:
        out["body"] = json.loads(body)
    except ValueError:
        out["body_text"] = body.decode(errors="replace")
    out["expect"] = expect
    f = OUT / vendor / f"{name}.json"
    f.write_text(json.dumps(out, indent=1) + "\n")
    print(f"{f.relative_to(OUT.parent.parent.parent)}: {status}, expect {json.dumps(expect)[:120]}")


def main(names: list[str]) -> None:
    for name in names or list(SCENARIOS):
        if name not in SCENARIOS:
            sys.exit(f"{name}: not a recordable scenario; choose from {', '.join(SCENARIOS)}")
        asyncio.run(record(name))


if __name__ == "__main__":
    main(sys.argv[1:])
