"""When each alert fires.

Pure Python: no Qt and no I/O, so the rules can be read and tested on their own.
Every time here is the match clock in seconds (the clock at the top of the Dota 2
screen, as sent by Game State Integration).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields

FEATURES = ("stack", "power", "wisdom", "tormentor", "drag")

# An alert that is this many seconds old is dropped instead of spoken late.
MAX_LATE = 3


@dataclass(frozen=True)
class Alert:
    time: int      # match clock second when the voice speaks
    feature: str   # which switch controls it (one of FEATURES)
    text: str      # what the voice says
    label: str     # short name for the "coming up" list
    rate: int = 0  # speech speed: -2 slow ... 2 fast


@dataclass
class Timings:
    """Numbers a player may need to change after a game patch."""

    stack_warn: int = 43       # second of each minute: "Prepare to stack"
    stack_go: int = 51         # second of each minute: "Stack now"
    power_first: int = 6       # minute of the first power rune
    power_every: int = 2       # minutes between power runes
    power_lead: int = 30       # seconds of warning before each rune
    wisdom_first: int = 7      # minute the wisdom shrines first activate
    wisdom_every: int = 7      # minutes between activations
    wisdom_lead: int = 30
    tormentor_first: int = 15  # minute of the first Tormentor (15:00 since patch 7.42)
    tormentor_lead: int = 30

    LIMITS = {
        "stack_warn": (0, 59), "stack_go": (0, 59),
        "power_first": (1, 60), "power_every": (1, 30), "power_lead": (0, 59),
        "wisdom_first": (1, 60), "wisdom_every": (1, 30), "wisdom_lead": (0, 59),
        "tormentor_first": (1, 90), "tormentor_lead": (0, 59),
    }

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, values: dict) -> "Timings":
        """Build from saved settings, ignoring anything missing or out of range."""
        timings = cls()
        for field in fields(cls):
            try:
                value = int(values[field.name])
            except (KeyError, TypeError, ValueError):
                continue
            low, high = cls.LIMITS[field.name]
            setattr(timings, field.name, min(max(value, low), high))
        return timings


def clip_name(text: str) -> str:
    """File name of the recorded voice clip for a phrase: 'Stack now' -> 'stack-now.wav'."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") + ".wav"


def all_phrases(timings: Timings | None = None) -> list[str]:
    """Every phrase the voice can say, for recording the clips."""
    alerts = alerts_between(-1, 2 * 3600, timings or Timings(), FEATURES)
    return sorted({alert.text for alert in alerts})


def format_clock(seconds: int) -> str:
    """75 -> '1:15', -45 -> '-0:45' (the clock is negative before the horn)."""
    sign = "-" if seconds < 0 else ""
    minutes, secs = divmod(abs(int(seconds)), 60)
    return f"{sign}{minutes}:{secs:02d}"


def _repeating(first: int, every: int, after: int, until: int) -> list[int]:
    """Times first, first+every, ... that fall in the window (after, until]."""
    if every <= 0:
        return [first] if after < first <= until else []
    steps = max(0, -((first - after - 1) // every))  # first k with first + k*every > after
    return list(range(first + steps * every, until + 1, every))


def alerts_between(after: int, until: int, timings: Timings, enabled) -> list[Alert]:
    """Every enabled alert with after < time <= until, in the order it is spoken."""
    found: list[Alert] = []

    def add(times, feature, text, label, rate):
        found.extend(Alert(t, feature, text, label, rate) for t in times)

    if "stack" in enabled:
        # Neutral camps first spawn at 1:00, so there is nothing to stack in minute 0.
        add(_repeating(60 + timings.stack_warn, 60, after, until),
            "stack", "Prepare to stack", "Prepare to stack", 2)
        add(_repeating(60 + timings.stack_go, 60, after, until),
            "stack", "Stack now", "Stack now", 2)

    if "power" in enabled:
        add(_repeating(timings.power_first * 60 - timings.power_lead,
                       timings.power_every * 60, after, until),
            "power", "Power rune spawning", "Power rune warning", 1)

    if "wisdom" in enabled:
        first, every = timings.wisdom_first * 60, timings.wisdom_every * 60
        if timings.wisdom_lead:
            add(_repeating(first - timings.wisdom_lead, every, after, until),
                "wisdom", "Prepare for wisdom shrine", "Wisdom shrine warning", 0)
        add(_repeating(first, every, after, until),
            "wisdom", "Wisdom shrine is active", "Wisdom shrine active", 0)

    if "tormentor" in enabled:
        first = timings.tormentor_first * 60
        if timings.tormentor_lead:
            add(_repeating(first - timings.tormentor_lead, 0, after, until),
                "tormentor", "Prepare for Tormentor", "Tormentor warning", -2)
        add(_repeating(first, 0, after, until),
            "tormentor", "Tormentor has spawned", "Tormentor spawned", -2)

    if "drag" in enabled:
        # Lane reminder for the first minutes only: 0:10, 0:40, ... 5:40.
        add([t for minute in range(6) for t in (minute * 60 + 10, minute * 60 + 40)
             if after < t <= until],
            "drag", "Prepare to drag creeps", "Drag creeps", -1)

    order = {name: index for index, name in enumerate(FEATURES)}
    found.sort(key=lambda alert: (alert.time, order[alert.feature]))
    return found


def upcoming(clock: int, timings: Timings, enabled, count: int = 4) -> list[Alert]:
    """The next `count` alerts after `clock`."""
    found: list[Alert] = []
    for horizon in (120, 900, 3 * 3600):
        found = alerts_between(clock, clock + horizon, timings, enabled)
        if len(found) >= count:
            break
    return found[:count]


class AlertEngine:
    """Turns a stream of clock readings into the alerts that are due.

    Readings arrive about once a second but can skip or repeat, so an alert fires
    when the clock *passes* its time rather than when it equals it. Each alert
    fires once, and nothing fires for time that was jumped over: joining a match
    late, seeking in a replay, or a new match starting.
    """

    def __init__(self) -> None:
        self._last: int | None = None

    def reset(self) -> None:
        self._last = None

    def advance(self, clock: int, timings: Timings, enabled) -> list[Alert]:
        last, self._last = self._last, clock
        if last is None or clock <= last:
            return []  # first reading, a pause, or the clock went back
        return alerts_between(max(last, clock - MAX_LATE), clock, timings, enabled)
