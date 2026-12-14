"""Writable things (docs/DESIGN-logbooks.md): an item whose attrs say `writable` holds pages (entries: text, who wrote it, when) in its
attrs, so they go wherever the item goes (handed over, posted, left somewhere, picked up). Its holder writes in it and reads it with
use_item. Entries are kept short and only the newest pages are kept, so a well-used book stays a small thing."""
from . import world_pack
from .memory import ago

ENTRY_CHARS = 300          # how long one entry may be
PAGES_KEPT = 50            # the newest entries a thing keeps (the oldest are worn away)
PAGES_SHOWN = 10           # how many reading it shows, newest last
HOW = ' You can write in it (use_item with write="...") and read it (purpose="read").'


def writable(item: dict) -> bool:
    return bool((item.get("attrs") or {}).get("writable"))


def pages(item: dict) -> list[dict]:
    return list((item.get("attrs") or {}).get("pages") or [])


def _kept(attrs: dict, entries: list[dict]) -> dict:
    """attrs holding `entries` in the order they were written, the newest PAGES_KEPT (and whether older ones were worn away)."""
    entries = sorted(entries, key=lambda p: p.get("at", 0))
    worn = attrs.get("worn") or len(entries) > PAGES_KEPT
    return {**attrs, "pages": entries[-PAGES_KEPT:], **({"worn": True} if worn else {})}


def merged(attrs: dict, incoming: dict) -> dict:
    """A stack's attrs when more of the same thing joins it: if what comes is writable, it stays writable and both sets of pages are
    kept."""
    if not incoming.get("writable"):
        return attrs
    both = pages({"attrs": attrs}) + pages({"attrs": incoming})
    out = {**attrs, "writable": True, **({"worn": True} if incoming.get("worn") else {})}
    return _kept(out, both) if both else out


def write(state, item: dict, text: str, now: float) -> tuple[str, bool]:
    """The acting agent writes `text` in `item`: (the tool's answer, refused?)."""
    if not writable(item):
        return f"error: your {item['name']} isn't something you can write in", True
    text = " ".join(str(text or "").split())
    if not text:
        return "error: write what? (nothing was written)", True
    from . import precedents
    me = world_pack.active().agent.name
    knows = precedents.written(state, text)                 # something the writer learned that the page is about travels with it
    entry = {"text": text[:ENTRY_CHARS], "by": me, "at": now, **({"knows": {**knows, "from": me}} if knows else {})}
    attrs = _kept(item["attrs"], pages(item) + [entry])
    state.set_item_attrs(item["id"], attrs)
    n = len(attrs["pages"])
    return (f"you write in your {item['name']} ({n} entr{'y' if n == 1 else 'ies'} in it now"
            + (f"; cut to {ENTRY_CHARS} characters)" if len(text) > ENTRY_CHARS else ")")
            + (f". It carries what you learned: {precedents.carried(knows)}." if knows else "")), False


def take_in(state, item: dict, now: float) -> str:
    """Reading a thing, the reader takes in what others' pages (those a reading shows) carry: precedents of its own, as told. What to
    add to the reading, or ""."""
    from . import precedents
    got = precedents.learn(state, pages(item)[-PAGES_SHOWN:], world_pack.active().agent.name, now)
    by = {}
    for who, p in got:
        by.setdefault(who, []).append(precedents.carried(p))
    return "".join(f"\nYou take in what {who} learned: {'; '.join(what)}." for who, what in by.items())


def read(item: dict, now: float) -> str:
    """What reading it shows: the newest entries, oldest first."""
    entries = pages(item)
    if not entries:
        return f'your {item["name"]} is blank: write in it with use_item(item="{item["name"]}", write="...")'
    shown, n = entries[-PAGES_SHOWN:], len(entries)
    head = f"the last {len(shown)} of {n} entries" if len(shown) < n else f"{n} entr{'y' if n == 1 else 'ies'}"
    worn = "; the oldest pages are worn away" if item["attrs"].get("worn") else ""
    return f"your {item['name']} ({head}, oldest first{worn}):\n" + "\n".join(
        f"- {p.get('by') or 'someone'}, {ago(p.get('at', now), now)}: {p.get('text', '')}" for p in shown)


def hint(item: dict) -> str:
    """For belongings: that it can be written in, and how full it is."""
    n = len(pages(item))
    return f" (you can write in it; {n} entr{'y' if n == 1 else 'ies'})" if n else " (you can write in it; blank)"
