"""Every response carries the browser's security headers (app/security_headers.py), the owner's and the public view's alike: found by
the ZAP baseline scan in CI's service job (2026-12-05), which flagged the page, its scripts and the API for missing all of them."""
import pytest
from fastapi.testclient import TestClient

from app import security_headers as sh
from app.config import Settings
from app.llm.fake import FakeBackend
from app.main import create_app

pytestmark = pytest.mark.security
PUBLIC = {"host": "pip.example.org"}


@pytest.fixture
def client(tmp_path):
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/x", pacing="manual", public_hosts=["pip.example.org"])
    with TestClient(create_app(s, FakeBackend())) as c:
        yield c


def csp(header: str) -> dict[str, list[str]]:
    return {d.split()[0]: d.split()[1:] for d in (p.strip() for p in header.split(";")) if d}


@pytest.mark.parametrize("path", ["/ui/", "/ui/dashboard.js", "/ui/dashboard.css", "/state", "/healthz", "/no-such-page", "/"])
@pytest.mark.parametrize("who", [{}, PUBLIC], ids=["owner", "public"])
def test_every_response_has_the_security_headers(client, path, who):
    r = client.get(path, headers=who, follow_redirects=False)
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["referrer-policy"] == "same-origin"
    assert "cross-origin-opener-policy" not in r.headers          # ignored over plain HTTP, with a console error (app/security_headers.py)
    assert r.headers["cross-origin-resource-policy"] == "same-site"
    assert "camera=()" in r.headers["permissions-policy"] and "microphone=()" in r.headers["permissions-policy"] \
        and "geolocation=()" in r.headers["permissions-policy"]
    assert r.headers["content-security-policy"] == sh.CSP


def test_the_page_may_load_only_its_own_code_and_be_framed_only_by_itself():
    policy = csp(sh.CSP)
    assert policy["default-src"] == ["'self'"] and policy["script-src"] == ["'self'"]       # no inline or third-party script, no eval
    assert policy["style-src"] == ["'self'"]                     # no inline style either (ZAP 10055): the page sets styles through the CSSOM
    assert policy["object-src"] == ["'none'"] and policy["base-uri"] == ["'self'"] and policy["frame-ancestors"] == ["'self'"]
    assert policy["connect-src"] == ["'self'"] and policy["form-action"] == ["'self'"]
    assert "'unsafe-eval'" not in sh.CSP and "*" not in sh.CSP and "http" not in sh.CSP


def test_a_route_that_sets_its_own_policy_keeps_it(client):
    """A drawing is served with a stricter policy of its own (paint and nothing else): the defaults never loosen it."""
    work_id = client.app.state.agent.state.add_work("drawing", "a box", '<svg xmlns="http://www.w3.org/2000/svg"><rect width="4" height="4"/></svg>')
    r = client.get(f"/works/{work_id}.svg")
    assert r.headers["content-security-policy"].startswith("default-src 'none'") and "sandbox" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "SAMEORIGIN"                          # and still gets the rest


def test_the_live_stream_still_streams(client):
    """The headers are added as a response starts, without buffering it: /stream (SSE) is never collected first."""
    with client.stream("GET", "/stream", params={"after_id": 0}) as r:
        assert r.headers["content-type"].startswith("text/event-stream") and r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.asyncio
async def test_a_response_that_starts_with_no_headers_still_gets_them():
    """ASGI lets a response start without a headers list; the middleware adds its own rather than failing."""
    sent = []

    async def bare(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"ok"})

    async def send(message):
        sent.append(message)
    await sh.SecurityHeaders(bare)({"type": "http", "path": "/"}, None, send)
    names = {k.lower() for k, _ in sent[0]["headers"]}
    assert b"x-content-type-options" in names and b"content-security-policy" in names
