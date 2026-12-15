# A paper (docs/DESIGN-modules.md, "News and posting"): once a week the world gathers what was public (what modules' events let the
# public see, of everyone, and what was written on the things that stand at places) into one page, posted on a fixture the world's
# data names. Nothing is made up and no model is asked: it is the week's `news`, newest last, under a title and a date.
from datetime import date

DAY, HOUR, EPOCH = 86400, 3600, 719163
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
ROOM = 1200                                               # what a posted page holds


def local_day(ts, offset):
    return int((ts + offset) // DAY)


def next_issue(now, offset, weekday, hour):
    """The next time it is `hour` o'clock on that day of the week, where the world is."""
    want = DAYS.index(weekday) if weekday in DAYS else 6
    today = local_day(now, offset)
    for d in range(today, today + 8):
        at = d * DAY - offset + hour * HOUR
        if date.fromordinal(EPOCH + d).weekday() == want and at > now:
            return at
    return now + 7 * DAY


def line(n):
    return n["who"] + ": " + n["text"] + (" (on the " + n["on"] + ", " + n["where"] + ")" if n.get("on") else "")


def page(title, day, news, most):
    """The page: its title and date, then the latest `most` things, oldest first, as many as fit."""
    d = date.fromordinal(EPOCH + day)
    head = title[:1].upper() + title[1:] + ", " + str(d.day) + " " + MONTHS[d.month - 1] + ". "
    lines = [line(n) for n in news[-most:]] if most > 0 else []
    while lines and len(head + " | ".join(lines)) > ROOM:
        lines = lines[1:]
    return head + " | ".join(lines), len(lines)


def due(ctx):
    p = ctx["params"]
    return next_issue(ctx["now"], ctx["time"]["utc_offset"], str(p["day"]).lower(), int(p["hour"]))


def on_install(ctx):
    return {"schedule": due(ctx)}


def on_time(ctx):
    p, out = ctx["params"], {"schedule": due(ctx)}
    text, n = page(str(p["title"]), local_day(ctx["now"], ctx["time"]["utc_offset"]), ctx["news"], int(p["most"]))
    if n:
        out["post"] = {"on": str(p["on"]), "at": str(p["at"]), "text": text, "by": str(p["title"])}
        said = str(p["title"]) + " came out: " + str(n) + (" thing" if n == 1 else " things") + " from the week"
        out["event"] = {"kind": "issue", "data": {"items": n}, "read": {"line": said, "public": said}}
    return out
