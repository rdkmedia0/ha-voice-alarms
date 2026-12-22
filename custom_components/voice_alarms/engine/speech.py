"""Alarms the way people say them: "half past 7 in the morning on weekdays"."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

from .alarms import Alarm

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def ordinal(n: int) -> str:
    """Return 1st, 2nd, 3rd, 4th."""
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def day_words(day: date, today: date, evening: bool = False) -> str:
    """Return today, tonight, tomorrow, on Friday or on January 9th."""
    diff = (day - today).days
    if diff == 0:
        return "tonight" if evening else "today"
    if diff == 1:
        return "tomorrow"
    if 1 < diff < 7:
        return f"on {DAY_NAMES[day.weekday()]}"
    return f"on {day.strftime('%B')} {ordinal(day.day)}"


def clock_words(hour: int, minute: int) -> str:
    """Return 7, half past 7, quarter to 8, 20 past 6, 10 to 7 or 7:23."""
    if hour == 12 and minute == 0:
        return "noon"
    if hour == 0 and minute == 0:
        return "midnight"
    h12 = hour % 12 or 12
    nxt = (hour + 1) % 12 or 12
    if minute == 0:
        return str(h12)
    if minute == 15:
        return f"quarter past {h12}"
    if minute == 30:
        return f"half past {h12}"
    if minute == 45:
        return f"quarter to {nxt}"
    if minute < 10 or (minute < 30 and minute % 5 == 0):
        return f"{minute} past {h12}"
    if minute > 30 and minute % 5 == 0:
        return f"{60 - minute} to {nxt}"
    return f"{h12}:{minute:02d}"


def part_of_day(hour: int) -> str:
    """Return in the morning, in the afternoon, in the evening or at night."""
    if hour < 12:
        return "in the morning"
    if hour < 18:
        return "in the afternoon"
    if hour < 22:
        return "in the evening"
    return "at night"


def repeat_words(days: list[int]) -> str:
    """Return every day, on weekdays, at weekends or every Monday and Thursday."""
    days = sorted(days)
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "on weekdays"
    if days == [5, 6]:
        return "at weekends"
    return "every " + join_and([DAY_NAMES[d] for d in days])


def join_and(items: list[str], limit: int | None = None) -> str:
    """Return a, b and c, cut to limit items with "and 2 more"."""
    if limit is not None and len(items) > limit:
        items = items[:limit] + [f"{len(items) - limit} more"]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def next_day_words(alarm: Alarm, now: datetime) -> str:
    """Return the day of an alarm's next ring: tomorrow, on Thursday."""
    local = alarm.local_at(now.tzinfo)
    return day_words(local.date(), now.date(), local.hour >= 18)


def describe(
    alarm: Alarm,
    now: datetime,
    *,
    show_room: bool = False,
    area_name: Callable[[str], str | None] = lambda _: None,
) -> str:
    """Return an alarm as said aloud."""
    local = alarm.local_at(now.tzinfo)
    hour, minute = local.hour, local.minute
    if alarm.repeating:
        when = repeat_words(alarm.days)
        coming = sorted(d for d in alarm.skip if d >= now.date())
        if coming:
            when += ", except " + join_and([day_words(d, now.date()) for d in coming])
    else:
        when = day_words(local.date(), now.date(), hour >= 18)
    clock = clock_words(hour, minute)
    if clock not in ("noon", "midnight") and when != "tonight":
        clock = f"{clock} {part_of_day(hour)}"
    text = f"{clock} {when}"
    if show_room and alarm.area_id and (name := area_name(alarm.area_id)):
        text += f" in the {name.lower()}"
    if alarm.label:
        text += f", called {alarm.label}"
    return text


def from_now_words(minutes: int) -> str:
    """Return 20 minutes, an hour, an hour and a half or 2 hours and 15 minutes."""
    if minutes < 60:
        return "a minute" if minutes == 1 else f"{minutes} minutes"
    hours, rest = divmod(minutes, 60)
    text = "an hour" if hours == 1 else f"{hours} hours"
    if rest == 30:
        return text + " and a half"
    if rest:
        return text + f" and {rest} minutes"
    return text
