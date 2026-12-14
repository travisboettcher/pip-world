"""Model tiers (docs/DESIGN-model-tiers.md): a call names its purpose, and the router says which tier's backend answers it. A tier is
just a configured backend; the router is itself an LLMBackend with its small tier's face, so code that only wants "the backend" still
works. The large tier takes the few purposes that happen once and are lived with afterwards (LLM_LARGE_FOR)."""
from datetime import date

# What a model call is for. The engine's list; a module never names a model, only (at most) that its question is a heavy one.
PURPOSES = ("turn", "talk", "narrate", "judge", "reflect", "night_pass", "verify", "builder", "review", "design", "program")
LARGE_DEFAULT = ("reflect", "night_pass", "builder", "review", "design")
MODES = ("on", "alternate", "off")

# The narrator's own labels for its calls (gm.ask's `purpose`, which also names them in the log), as purposes. Any other is `narrate`.
LABELS = {"reflect": "reflect", "night_pass": "night_pass", "verify_insights": "verify", "builder": "builder", "builder check": "builder",
          "builder fix": "builder", "design_place": "design", "design_creation": "design", "module_review": "review",
          "module_structured": "judge"}


def purpose_of(label: str) -> str:
    return LABELS.get(label, "narrate")


class Router:
    def __init__(self, small, large=None, large_for=LARGE_DEFAULT, mode: str = "on"):
        self.small, self.large = small, large
        self.large_for = tuple(large_for)
        self.mode = mode if mode in MODES else "on"

    @property
    def name(self) -> str:
        return self.small.name

    @property
    def model(self) -> str:
        return getattr(self.small, "model", "")

    @property
    def large_model(self) -> str:
        return getattr(self.large, "model", "") if self.large is not None else ""

    @property
    def vision(self) -> bool:
        return bool(getattr(self.small, "vision", False))

    def tier(self, purpose: str, tier: str | None = None, today: date | None = None) -> str:
        """`large` or `small` for a call: the tier the caller named, else the purpose's. Never large without a large tier, when the
        tiers are off, or on an odd day of an alternating trial (so the same nights can be compared, a fortnight through)."""
        if self.large is None or self.mode == "off":
            return "small"
        if self.mode == "alternate" and (today or date.today()).toordinal() % 2:
            return "small"
        if tier:
            return "large" if tier == "large" else "small"
        return "large" if purpose in self.large_for else "small"

    async def complete(self, system, messages, tools, max_tokens):
        return await self.small.complete(system, messages, tools, max_tokens)


def pick(backend, purpose: str = "", tier: str | None = None, today: date | None = None) -> tuple:
    """(the backend that answers, its tier's name). A backend that isn't a router is its own small tier."""
    if not isinstance(backend, Router):
        return backend, "small"
    name = backend.tier(purpose, tier, today)
    return (backend.large if name == "large" else backend.small), name


def small_of(backend):
    return backend.small if isinstance(backend, Router) else backend
