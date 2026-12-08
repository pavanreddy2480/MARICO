"""Turns the retailer's own words ("call at 5", "in an hour", "kal subah") into a time. No LLM."""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta

_REL = re.compile(r"(\d+(?:\.\d+)?|an|a|one|half an|half)\s*(hours?|hrs?|ghante|ghanta|minutes?|mins?)\b")
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b")
_PARTS = {"morning": 9, "subah": 9, "afternoon": 14, "dopahar": 14, "lunch": 14,
          "evening": 17, "shaam": 17, "night": 19, "raat": 19}


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{w}\b", text) for w in words)


def resolve_when(text: str, now: datetime, default_time: time) -> tuple[datetime, bool]:
    """Returns (target, vague). `vague` means nothing usable was said and `default_time`
    (the retailer's preferred window start) was used at its next occurrence."""
    t = text.lower().strip()
    rel = _REL.search(t)
    if rel:
        q = rel.group(1)
        n = 0.5 if q.startswith("half") else 1.0 if q in ("an", "a", "one") else float(q)
        unit = rel.group(2)
        mins = n * (60 if unit.startswith(("h", "g")) else 1)
        return now + timedelta(minutes=mins), False

    tomorrow = _has(t, ("tomorrow", "kal"))
    today = _has(t, ("today", "aaj"))
    clock = _CLOCK.search(t)
    hour: int | None = None
    minute = 0
    if clock:
        h, minute, ap = int(clock.group(1)), int(clock.group(2) or 0), clock.group(3)
        if h <= 23 and minute < 60:
            if ap == "pm" and h < 12:
                h += 12
            elif ap == "am" and h == 12:
                h = 0
            elif ap is None and 1 <= h <= 8:
                h += 12          # "call at 5" in a shop means the evening
            hour = h
    if hour is None:
        for word, h in _PARTS.items():
            if _has(t, (word,)):
                hour = h
                break
    if hour is None:
        if tomorrow or today:
            hour, minute = default_time.hour, default_time.minute
        else:
            cand = datetime.combine(now.date(), default_time, now.tzinfo)
            if cand <= now:
                cand += timedelta(days=1)
            return cand, True
    base = now.date() + timedelta(days=1 if tomorrow else 0)
    target = datetime.combine(base, time(hour, minute), now.tzinfo)
    if target <= now:
        target = now if today else target + timedelta(days=1)
    return target, False
