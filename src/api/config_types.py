"""The shapes an app_config entry is declared with (ConfigKey) and the
structured values some entries hold. See docs/agents/config-registry.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PositiveInt,
    TypeAdapter,
)


class ColumnState(BaseModel):
    # Additional grid state survives writes, so new frontend columns and state
    # properties do not require a synchronized backend release.
    model_config = ConfigDict(extra="allow", strict=True)

    colId: str = Field(min_length=1)
    hide: bool | None = None
    pinned: Literal["left", "right"] | None = None
    width: PositiveInt | None = None


class SortKey(BaseModel):
    """One term of the board's ordering. `key` must be a column the board
    knows how to sort by; the board refuses an unknown one rather than
    ordering by something else, which is why this is validated here and not
    at the point it is read."""

    model_config = ConfigDict(strict=True)

    key: str = Field(min_length=1)
    dir: Literal["asc", "desc"] = "desc"


# What a number counts, so the page can say "24 hours" or "$20" rather than a
# bare figure. hour_of_day is an hour on the clock (0 to 23), not a duration.
Unit = Literal[
    "seconds",
    "minutes",
    "hours",
    "days",
    "hour_of_day",
    "usd",
    "tokens",
    "megabytes",
    "characters",
    "per_hour",
    "per_minute",
]


@dataclass(frozen=True)
class ConfigKey:
    default: JsonValue
    value_type: Any
    help: str
    # Which group of settings the admin page files this key under. The
    # registry is the only place that knows; a page grouping twenty keys
    # by guessing at their names guesses wrong the first time one is
    # renamed.
    section: str = "General"
    choices: tuple[str, ...] = ()
    kind: Literal["value", "text", "groups", "hosts", "columns", "json", "policy"] = "value"
    # Meaningful only where several workers share the queue (api.fleet_mode).
    # The admin config page leaves the key out until fleet mode is on; a value
    # already stored is honoured either way.
    fleet: bool = False
    # Basic keys are what a person running one instance turns; advanced ones
    # tune how much work a cycle does or how spend is routed, and a default
    # sized for one machine needs no turning. The admin page files advanced
    # keys apart; both are read and written the same way.
    # Advanced unless declared basic: a key added without saying otherwise
    # is filed with the tuning, not among the handful most admins turn.
    tier: Literal["basic", "advanced"] = "advanced"
    # The name a person reads on the page. Empty: the page is served the key
    # itself made readable, so a key declared without one still renders.
    label: str = ""
    unit: Unit | None = None
    # A heading within the section for keys that belong together (sign-in,
    # spend, board pulls). None files the key under the section alone.
    group: str | None = None
    _adapter: TypeAdapter = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_adapter", TypeAdapter(self.value_type))
        self.validate(self.default)

    @property
    def type(self) -> type:
        return type(self.default)

    def bounds(self) -> tuple[int | float | None, int | float | None]:
        """The smallest and largest number the value type accepts, read from
        the type itself (PositiveInt, Field(ge=, le=)) so a bound is declared
        once and the page's number box says what a save would refuse."""
        if self.type not in (int, float):
            return None, None
        schema = self._adapter.json_schema()
        low = schema.get("minimum")
        if low is None and "exclusiveMinimum" in schema:
            low = schema["exclusiveMinimum"] + 1 if self.type is int else None
        high = schema.get("maximum")
        if high is None and "exclusiveMaximum" in schema:
            high = schema["exclusiveMaximum"] - 1 if self.type is int else None
        return low, high

    def options(self) -> tuple[str | int, ...]:
        """Every value the key takes when that is a short closed set: the
        declared choices, or the members of a Literal value type."""
        if self.choices:
            return self.choices
        enum = self._adapter.json_schema().get("enum")
        return tuple(enum) if isinstance(enum, list) else ()

    def validate(self, value: JsonValue) -> JsonValue:
        parsed = self._adapter.validate_python(value, strict=True)
        if self.choices and parsed not in self.choices:
            raise ValueError(f"takes one of {', '.join(self.choices)}")
        if self.kind == "groups" and any(not group.strip() for group in parsed):
            raise ValueError("takes nonempty group names")
        if self.kind == "hosts":
            normalized = {}
            for host, rate in parsed.items():
                name = host.strip().lower()
                if not name or name in normalized:
                    raise ValueError("takes distinct nonempty host names")
                normalized[name] = rate
            return normalized
        if self.kind == "columns":
            if len({column.colId for column in parsed}) != len(parsed):
                raise ValueError("takes distinct column identifiers")
            return [column.model_dump(exclude_unset=True) for column in parsed]
        return self._adapter.dump_python(parsed, mode="json")
