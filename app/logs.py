"""How the process logs (LOG_FORMAT): readable text by default, or one JSON object per line (`time`, `level`, `logger`, `message`,
`exception` when there is one, and any structured extras a call passes with `extra=`) for a log collector to parse
(docs/DESIGN-observability.md). Plain stdlib logging: one handler on the root logger, set up once per app."""
import json
import logging
from datetime import datetime, timezone

MARK = "_world_handler"                 # the handler this module installed, so a second setup replaces it instead of adding one
TEXT = "%(asctime)s %(name)s %(levelname)s %(message)s"
SERVER_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")      # the web server's own loggers, with handlers of their own
FIXED = ("time", "level", "logger", "message", "exception")
STANDARD = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
               "level": record.levelname, "logger": record.name, "message": record.getMessage()}
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        out.update({k: v for k, v in vars(record).items() if k not in STANDARD and k not in FIXED})
        return json.dumps(out, default=str, ensure_ascii=False)


def setup(fmt: str) -> None:
    """Root logging at INFO through one handler in the chosen format. In JSON, the web server's loggers send their lines through it too,
    so every line the process writes is one a collector can parse."""
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, MARK, False)]:
        root.removeHandler(h)
    handler = logging.StreamHandler()
    setattr(handler, MARK, True)
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    if fmt == "json":
        for name in SERVER_LOGGERS:
            server = logging.getLogger(name)
            server.handlers.clear()
            server.propagate = True
