"""LOG_FORMAT (app/logs.py): plain text by default, or one JSON object per line for a log collector to parse."""
import json
import logging
import sys

import pytest

from app import logs
from app.config import Settings


def record(msg="hello %s", args=("there",), exc_info=None, **extra):
    r = logging.LogRecord("agent", logging.WARNING, __file__, 1, msg, args, exc_info)
    r.__dict__.update(extra)
    r.created = 1_700_000_000.25
    return r


def test_a_record_is_one_json_object_on_one_line():
    line = logs.JsonFormatter().format(record())
    assert "\n" not in line
    assert json.loads(line) == {"time": "2023-11-14T22:13:20.250Z", "level": "WARNING", "logger": "agent", "message": "hello there"}


def test_structured_extras_are_kept_and_anything_unserialisable_is_a_string():
    out = json.loads(logs.JsonFormatter().format(record(agent="a1", tokens=12, when=object)))
    assert out["agent"] == "a1" and out["tokens"] == 12 and out["when"] == str(object)


def test_an_exception_is_one_field_and_the_line_stays_one_line():
    try:
        raise ValueError("bad\nthing")
    except ValueError:
        line = logs.JsonFormatter().format(record("failed", (), exc_info=sys.exc_info()))
    assert "\n" not in line
    out = json.loads(line)
    assert out["message"] == "failed" and out["exception"].startswith("Traceback") and "ValueError: bad\nthing" in out["exception"]


def test_an_extra_never_overwrites_the_fixed_fields():
    out = json.loads(logs.JsonFormatter().format(record(level="x", logger="y", time="z")))
    assert (out["level"], out["logger"], out["time"]) == ("WARNING", "agent", "2023-11-14T22:13:20.250Z")


@pytest.mark.parametrize("fmt,formatter", [("json", logs.JsonFormatter), ("text", logging.Formatter)])
def test_setup_installs_one_handler_of_the_chosen_format(fmt, formatter):
    root = logging.getLogger()
    for _ in range(2):                                              # set up twice (a second app in the same process): still one
        logs.setup(fmt)
    mine = [h for h in root.handlers if getattr(h, logs.MARK, False)]
    assert len(mine) == 1 and type(mine[0].formatter) is formatter
    assert root.level == logging.INFO
    logs.setup("text")


def test_in_json_the_server_loggers_go_through_the_same_handler():
    server = logging.getLogger("uvicorn.access")
    server.addHandler(logging.StreamHandler())
    server.propagate = False
    logs.setup("json")
    assert server.handlers == [] and server.propagate is True
    logs.setup("text")


def test_the_format_comes_from_the_environment_and_defaults_to_text(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    assert Settings.from_env().log_format == "text" and Settings().log_format == "text"
    monkeypatch.setenv("LOG_FORMAT", "JSON")
    assert Settings.from_env().log_format == "json"
    monkeypatch.setenv("LOG_FORMAT", "xml")
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        Settings.from_env()


def test_text_outside_ascii_stays_readable_in_json():
    assert json.loads(line := logs.JsonFormatter().format(record("café %s", ("ünïcode",))))["message"] == "café ünïcode"
    assert "café" in line                                           # written as itself, not \u escapes


def test_setup_leaves_handlers_it_did_not_install():
    root = logging.getLogger()
    other = logging.NullHandler()
    root.addHandler(other)
    try:
        logs.setup("text")
        assert other in root.handlers
    finally:
        root.removeHandler(other)


def test_text_lines_carry_the_time_logger_and_level():
    logs.setup("text")
    mine = next(h for h in logging.getLogger().handlers if getattr(h, logs.MARK, False))
    assert mine.formatter.format(record()).endswith(" agent WARNING hello there")
