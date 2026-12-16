import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
import json

from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import art
from . import tunes
from . import creations as cr
from . import dashboard
from . import emotions as emo
from . import invented_places as invented
from . import happenings
from . import health
from . import logs
from . import metrics
from . import modules
from . import places
from . import stakes
from . import stats as stats_mod
from . import world as world_content
from . import world_pack
from . import public_view as pv
from . import projects as proj
from . import worldmap
from . import world_view
from .config import Settings
from .security_headers import SecurityHeaders
from .llm import get_backend
from . import loop
from .loop import Agent
from .state import SECTIONS, clean_sender
from .stream import event_stream



class InboxItem(BaseModel):
    text: str
    sender: str = "A visitor"


class Gift(BaseModel):
    name: str
    qty: int = Field(1, ge=1, le=999)
    kind: str = "tool"
    description: str = ""
    attrs: dict = {}
    sender: str = "A visitor"
    message: str = ""


class NoCacheStaticFiles(StaticFiles):
    """The UI is a few small files that change together; make browsers revalidate (cheap, ETag) instead of
    pairing a stale stylesheet with new markup."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


class PageFiles(NoCacheStaticFiles):
    """The page at /ui (docs/DESIGN-dashboard.md): the engine's shared files (the scene and map renderer, three.js, the fonts) and its
    dashboard; a world pack's own `web/` (its dashboard.json, theme and panels) is served beside it at /ui/pack/, adding, never replacing."""

    def __init__(self, dirs: list[Path]):
        self.dirs = dirs
        super().__init__(html=True)                         # its directories are `dirs` (get_directories)

    def get_directories(self, directory=None, packages=None):
        return self.dirs


logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per request (every 30 s for Matrix sync) is just noise


_asked: ContextVar = ContextVar("asked", default=None)    # the agent a request is about (?agent=<key>)


class AskedAgent:
    """What `app.state.agent` stands for: the agent the request asks about (?agent=<key>), else the world's first."""

    def __init__(self, world):
        self._world = world

    def __getattr__(self, name):
        return getattr(_asked.get() or self._world.agents[0], name)


def create_app(settings: Settings | None = None, backend=None) -> FastAPI:
    settings = settings or Settings.from_env()
    logs.setup(settings.log_format)                                        # LOG_FORMAT: text, or one JSON object a line (app/logs.py)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        world = loop.build(settings, backend or get_backend(settings))       # the world and its agents (docs/DESIGN-multi-agent.md)
        app.state.world, app.state.agent = world, AskedAgent(world)
        for a in world.agents:
            a.state.log("start", backend=a.backend.name, model=settings.llm_model, pacing=a.pacing.name, tools=list(a.tools))
        task = asyncio.create_task(world.run())                   # the world's steps, and its agents' loops (supervised)
        yield
        task.cancel()

    app = FastAPI(title="pip-world", lifespan=lifespan)
    app.state.settings = settings
    app.state.public_streams = 0

    @app.middleware("http")
    async def asked_agent(request: Request, call_next):
        """?agent=<key>: the request is about that agent (app.state.agent, and whatever names the agent); else the world's first."""
        key, world = request.query_params.get("agent"), getattr(app.state, "world", None)
        if not key or world is None:
            return await call_next(request)
        a = next((x for x in world.agents if x.identity.key == key), None)
        if a is None:
            return JSONResponse({"error": f"no agent called {key!r} in this world"}, status_code=404)
        token = _asked.set(a)
        try:
            with a.acting():
                return await call_next(request)
        finally:
            _asked.reset(token)

    @app.get("/agents")
    def agents():
        """Who lives in this world with a mind of their own."""
        return {"agents": [{"key": a.identity.key, "name": a.identity.name} for a in app.state.world.agents]}

    @app.get("/world/agents")
    def world_agents():
        """Everyone at a glance (docs/DESIGN-dashboard.md): where, doing, how, today's tokens; nothing of anyone's mind."""
        return dashboard.glance(app.state.world)

    @app.get("/world/between")
    def world_between(limit: int = 60):
        """What happens between the agents, and the post on its way."""
        return dashboard.between(app.state.world, min(limit, 300))

    @app.get("/world/doings")
    def world_doings(limit: int = 40):
        """The world's own doings: the builder's nights, modules live, off or turned down, people brought, modules failing, the builder's tokens today."""
        return dashboard.doings(app.state.world, min(limit, 300))

    @app.middleware("http")
    async def public_view(request: Request, call_next):
        """Requests on a PUBLIC_HOSTS host: default-deny, read-only, names hidden, cacheable (see public_view.py)."""
        request.state.public = pv.is_public(request, settings)
        if not request.state.public:
            return await call_next(request)
        if not pv.allowed(request.method, request.url.path):
            metrics.public_refused("not_allowed")
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("application/json") and response.status_code == 200:
            body = b"".join([chunk async for chunk in response.body_iterator])
            data = pv.redact(json.loads(body), pv.names_to_hide(app.state.agent.state, settings))
            response = JSONResponse(data, status_code=200)
        if response.status_code == 200 and request.url.path != "/stream":
            response.headers["Cache-Control"] = f"public, max-age={pv.CACHE_SECONDS}"
        return response

    @app.get("/mode")
    def mode(request: Request):
        return {"public": request.state.public, "version": settings.version, "revision": settings.revision}

    @app.get("/stream")
    async def stream(request: Request, after_id: int | None = None):
        """Live events (SSE). Starts after `after_id`, the Last-Event-ID header (auto-reconnect), or now."""
        state = app.state.agent.state
        transform = None
        if request.state.public:
            if app.state.public_streams >= pv.MAX_PUBLIC_STREAMS:
                metrics.public_refused("too_many_streams")
                return JSONResponse({"detail": "Too many viewers right now"}, status_code=503)
            transform = pv.public_events(state, settings)
        if after_id is None:
            after_id = int(request.headers.get("last-event-id") or 0) or \
                       next((e["id"] for e in state.events(limit=1)), 0)
        async def frames():
            counted = request.state.public
            app.state.public_streams += counted
            try:
                async for frame in event_stream(state, after_id, request.is_disconnected, transform=transform):
                    yield frame
            finally:
                app.state.public_streams -= counted
        return StreamingResponse(frames(),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/healthz")
    def healthz(request: Request):
        """Up (`ok`, a 200 whenever the process answers), and thinking: `status` is "overdue" once a tick is late (app/health.py)."""
        r = health.safe_report(getattr(app.state, "world", None), time.time(), settings.tick_overdue_seconds)
        return health.public(r) if request.state.public else r

    @app.get("/metrics", include_in_schema=False)
    def get_metrics():
        """Prometheus's text format (app/metrics.py), for the owner's scraper: never public (not on the public view's list)."""
        body = metrics.render(getattr(app.state, "world", None), time.time(), settings.tick_overdue_seconds)
        return Response(body, media_type=metrics.CONTENT_TYPE)

    @app.get("/state")
    def get_state(request: Request):
        agent: Agent = app.state.agent
        who = agent.identity
        full = {
            "agent": agent.state.agent(),
            "identity": {"key": who.key, "name": who.name, "they": who.they, "kind": who.kind, "home": places.home_key(who)},
            "stats": [{**s, "good": stats_mod.declared(agent.s)[s["name"]].get("good", "high")} for s in world_view.stat_list(agent.state, agent.s)],
            "item_kinds": list(world_content.kinds()),
            "usage": agent.state.usage_today(),
            "pending_inbox": len(agent.state.pending_inbox()),
            "coins": agent.state.coins(),
            "ticks": agent.ticks,
            "backend": agent.backend.name,
            "model": settings.llm_model,
            "pacing": agent.pacing.name,
            "tools": list(agent.tools),
            "condition": stakes.condition(agent.state),             # a stat that ran out: knocked out, or weak (stakes.py)
            "session": dashboard.session(agent.state),
        }
        return pv.public_state(full) if request.state.public else full

    @app.get("/events")
    def get_events(request: Request, limit: int = 50, before_id: int | None = None, after_id: int | None = None):
        events = app.state.agent.state.events(min(limit, 500), before_id, after_id)
        if request.state.public:
            shown = pv.public_events(app.state.agent.state, settings)
            return [e for e in map(shown, events) if e]
        return events

    @app.get("/notes")
    def get_notes(limit: int = 50, status: str | None = None):
        """status=archived shows archived entries; otherwise they're hidden."""
        st = app.state.agent.state
        return {sec: st.memories(sec, status=status, limit=min(limit, 500)) for sec in SECTIONS}

    @app.get("/items")
    def get_items():
        return app.state.agent.state.items()

    @app.get("/emotions")
    def get_emotions(limit: int = 50):
        st = app.state.agent.state
        return {"mode": settings.emotions, **emo.snapshot(st), "log": st.emotion_log(min(limit, 500))}

    @app.get("/happenings")
    def get_happenings(request: Request, limit: int = 20):
        rows = app.state.agent.state.happenings(min(limit, 100))
        return [happenings.public_row(h) for h in rows] if request.state.public else rows

    @app.get("/standing")
    def get_standing():
        """What live modules show the agent every time (the garden's plots, say): [{title, lines, ready, next_at?, module}]."""
        return modules.standing(app.state.agent.state)

    @app.get("/published")
    def get_published():
        """What each live module publishes ({module: {name: value}}): a pack's page reads its modules' data here (the crafting
        module's projects, the reading module's bookmarks), with no route of their own."""
        return {m["name"]: m["facts"] for m in app.state.agent.state.modules("live") if m["facts"]}

    @app.get("/abilities")
    def get_abilities():
        """What the agent has practised (minutes) and the level that makes."""
        return {a: {"xp": xp, "level": proj.level(xp)} for a, xp in app.state.agent.state.abilities().items()}

    @app.get("/characters")
    def get_characters():
        """Everyone the agent knows of, whatever role a module gave them: who they are to the agent, never their persona."""
        from . import neighbors as nb
        return [{**{k: c[k] for k in ("name", "kind", "about", "life", "place")},
                 "next_chatter_at": c["next_chatter_at"] if c["next_chatter_at"] < nb.NOT_YET else None}   # None: when a module asks
                for c in app.state.agent.state.characters()]

    @app.get("/creations")
    def get_creations():
        st = app.state.agent.state
        now = time.time()
        chars = {ch["creation_id"]: ch["name"] for ch in st.characters() if ch["kind"] == "creation"}
        out = []
        for c in st.creations():
            extra = {"running": cr.running(c, now), "summary": cr.describe(c, now)[2:], "character": chars.get(c["id"])}
            if "timekeeper" in c["spec"]["capabilities"]:
                shown, off = cr.clock_reading(c, now)
                extra["clock"] = {"reads": shown, "minutes_off": round(off, 1)}
            out.append({**c, **extra})
        return out

    @app.post("/items")
    def give_item(g: Gift):
        """A visitor gives the agent something: it joins the inventory and the agent is told (so it can react)."""
        agent: Agent = app.state.agent
        try:
            item = agent.state.add_item(g.name, g.qty, g.kind, g.description, g.attrs)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        text = f"{g.sender} gave you {g.qty} x {item['name']} ({item['kind']})" \
               + (f": {item['description']}" if item["description"] else "") + "." + (f" {g.message}" if g.message else "")
        wishes = agent.state.matching_wishes(item["name"])
        if wishes:
            ids = ", ".join(f"#{m['id']}" for m in wishes)
            text += (f" (This may be something you wished for: {ids}. Cross it off with resolve_note if it is "
                     "fully met, or use edit_note to trim the wish down to what's still missing.)")
        sender = clean_sender(g.sender)
        inbox_id = agent.state.add_inbox(text, sender, gift=True)
        agent.state.log("gift", sender=sender, item=item["name"], qty=g.qty, item_kind=item["kind"])
        agent.state.log("inbox", id=inbox_id, text=text, gift=True, sender=sender)
        agent.request_wake()
        return {"queued": True, "id": inbox_id, "item": item}

    @app.get("/works")
    def get_works(kind: str | None = None, limit: int = 50):
        return app.state.agent.state.works(kind if kind in ("drawing", "writing", "tune") else None, min(limit, 200))

    # A drawing is served only as the sanitised SVG stored at creation, with a policy that lets it paint and nothing else.
    SVG_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                   "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}

    @app.get("/works/{work_id}.svg")
    def get_work_svg(work_id: int):
        w = app.state.agent.state.work(work_id)
        if not w or w["kind"] != "drawing":
            raise HTTPException(status_code=404, detail="no such drawing")
        return Response(w["body"], media_type="image/svg+xml", headers=SVG_HEADERS)

    @app.get("/works/{work_id}.png")
    def get_work_png(work_id: int, width: int = 800):
        w = app.state.agent.state.work(work_id)
        if not w or w["kind"] != "drawing":
            raise HTTPException(status_code=404, detail="no such drawing")
        try:
            return Response(art.render_png(w["body"], max(100, min(width, 1600))), media_type="image/png", headers=SVG_HEADERS)
        except Exception:
            raise HTTPException(status_code=422, detail="that drawing can't be rendered") from None

    @app.get("/works/{work_id}")
    def get_work(work_id: int):
        w = app.state.agent.state.work(work_id)
        if not w:
            raise HTTPException(status_code=404, detail="no such work")
        return {**w, "notes": tunes.notes(w["body"])} if w["kind"] == "tune" else w       # a tune, with what to play

    @app.post("/inbox")
    def post_inbox(item: InboxItem):
        agent: Agent = app.state.agent
        inbox_id = agent.receive(item.text, item.sender)
        return {"queued": True, "id": inbox_id}

    @app.get("/outreach")
    def get_outreach(limit: int = 50):
        o = app.state.agent.outreach
        return {"mode": settings.outreach, "channels": o.status(), "allowance": o.allowance(),
                "items": o.state.outreach_rows(min(limit, 200))}

    @app.get("/memory")
    def get_memory(request: Request):
        st = app.state.agent.state
        full = {"self": st.meta("self_portrait"), "people": st.people(),
                "days": st.reflections("day", limit=30), "insights": st.reflections("insight", limit=50, by_importance=True),
                "portraits": st.reflections("portrait", limit=20), "changes": st.reflections("change", limit=20),
                "stats": [{"day": d, **v} for d, v in st.day_stats(14)],
                "expectations": st.expectations(limit=50),
                "capabilities": (st.capability_snapshots(1) or [(None, None)])[0][1],
                "night_decisions": st.decisions(20), "focus": st.focus(None, 20),
                "turning": st.reflections("turning", limit=20), "turning_candidates": st.turning_points(20),
                "on_mind": next((e["data"] for e in st.events(200) if e["kind"] == "reminded"), None),
                "last_reflection_ts": float(st.meta("last_reflection_ts") or 0) or None}
        return {k: v for k, v in full.items() if k not in ("people", "on_mind")} if request.state.public else full

    @app.get("/recall")
    def get_recall(q: str, limit: int = 5):
        return app.state.agent.state.recall(q, min(limit, 20))

    @app.post("/reflect")
    async def post_reflect():
        """Reflect now instead of waiting for the night (covers everything since the last reflection)."""
        return {"reflection": await app.state.agent.reflect()}

    @app.get("/letters")
    def get_letters(limit: int = 50):
        """Letters between the agent and anyone, oldest first (who they are: /characters)."""
        return {"letters": app.state.agent.state.letters(limit=min(limit, 500))}

    @app.get("/map")
    def get_map():
        """The agent's map: every place with its spot, and where the agent is (see worldmap.py)."""
        agent: Agent = app.state.agent
        return worldmap.snapshot(agent.state, settings, agent.library)

    @app.get("/world/map")
    def get_world_map():
        """Everything the parchment map draws from (see world_view.py and DESIGN-world-view.md)."""
        agent: Agent = app.state.agent
        return world_view.map_view(agent.state, settings, agent.library)

    @app.get("/world/scene")
    def get_world_scene(place: str | None = None):
        """Everything a place's scene draws from (where the agent is, unless `place` says otherwise)."""
        agent: Agent = app.state.agent
        got = world_view.scene_view(agent.state, settings, agent.library, place)
        if got is None:
            raise HTTPException(status_code=404, detail=f"no place called {place!r}")
        return got

    @app.get("/places")
    def get_places():
        """Places characters told the agent about (heard-of, real, removed), with who mentioned them and who lives there;
        and the built-ins."""
        agent: Agent = app.state.agent
        st = agent.state
        built = [k for k, p in places.registry(st, settings, agent.library).items() if not p.invented]
        residents = [c for c in st.characters() if c["kind"] != "creation"]            # whoever lives at one of them, of any role
        return {"places": [{**r, "residents": [{k: c[k] for k in ("name", "about", "life")} for c in residents
                                               if c["place"] == r["key"]]} for r in st.place_rows()],
                "built_in": built}

    @app.patch("/places/{key}")
    def patch_place(key: str, changes: dict):
        try:
            rec = invented.patch(app.state.agent.state, key, changes)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not rec:
            raise HTTPException(status_code=404, detail=f"no place called {key!r}")
        return rec

    @app.delete("/places/{key}")
    def delete_place(key: str):
        rec = invented.remove(app.state.agent.state, key)
        if not rec:
            raise HTTPException(status_code=404, detail=f"no place called {key!r}")
        return rec

    @app.get("/library/search")
    def library_search(q: str = "", limit: int = 10):
        agent: Agent = app.state.agent
        if not agent.library:
            raise HTTPException(status_code=404, detail="no library mounted")
        return [{k: b[k] for k in ("id", "title", "authors", "tags", "series", "description", "formats", "format")}
                for b in agent.library.search(q, min(limit, 50))]

    # --- modules (docs/DESIGN-modules.md): anyone sees what's live; only the owner sees proposals and decides ---------------------
    @app.get("/modules")
    def get_modules(request: Request):
        rows = app.state.agent.state.modules()
        if request.state.public:
            return [modules.public_row(m) for m in rows if m["status"] in ("live", "disabled")]
        return [modules.public_row(m, full=True) for m in rows]

    @app.get("/modules/{module_id}")
    def get_module(module_id: int, request: Request, calls: int = 30):
        st = app.state.agent.state
        m = st.module(module_id)
        if not m or (request.state.public and m["status"] not in ("live", "disabled")):
            raise HTTPException(status_code=404, detail=f"no module #{module_id}")
        return {**modules.public_row(m, full=not request.state.public), "calls": st.module_calls(module_id, min(calls, 200))}

    class Decision(BaseModel):
        note: str = Field("", max_length=500)

    async def _decide(module_id: int, what: str, note: str):
        agent = app.state.agent
        if what == "approve":
            r = await modules.approve(agent.state, settings, agent.runner, module_id, note)
        elif what == "reject":
            r = modules.reject(agent.state, module_id, note)
        else:
            r = modules.disable(agent.state, module_id, note or "switched off by the owner")
        if "error" in r:
            raise HTTPException(status_code=409, detail=r["error"])
        agent.request_wake()
        return r

    @app.post("/modules/{module_id}/approve")
    async def approve_module(module_id: int, body: Decision | None = None):
        return await _decide(module_id, "approve", body.note if body else "")

    @app.post("/modules/{module_id}/reject")
    async def reject_module(module_id: int, body: Decision | None = None):
        return await _decide(module_id, "reject", body.note if body else "")

    @app.post("/modules/{module_id}/disable")
    async def disable_module(module_id: int, body: Decision | None = None):
        return await _decide(module_id, "disable", body.note if body else "")

    @app.post("/tick")
    def post_tick():
        app.state.agent.request_wake(force=True)
        return {"requested": True}

    web_dir = Path(os.environ.get("WEB_DIR") or Path(__file__).resolve().parent.parent / "web")
    if web_dir.is_dir():
        page = world_pack.load(settings).dir / "web"
        if not (page / "dashboard.json").is_file():

            @app.get("/ui/pack/dashboard.json", include_in_schema=False)
            def no_pack_config():
                """A pack without its own config has the engine's dashboard: an empty config, not a 404 (2026-12-04)."""
                return {}
        if page.is_dir():
            app.mount("/ui/pack", NoCacheStaticFiles(directory=page), name="pack")
        app.mount("/ui", PageFiles([web_dir, web_dir / "dashboard"]), name="ui")

        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse("/ui/")

    app.add_middleware(SecurityHeaders)                 # added last, so outermost: every response gets them, a refusal too
    return app


app = create_app()
