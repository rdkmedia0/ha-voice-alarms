"""Read an alarm's time, day and repeat out of what was said.

Handles speech-to-text output such as "7:30 a.m.", "6.45am" or "0700", and
words such as "half past six", "quarter to seven", "seven forty five",
"in 20 minutes", "tomorrow", "on Friday", "every weekday" or "January 9th".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re

UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = [
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
]
_MO = "(" + "|".join(MONTHS) + ")"


@dataclass
class Request:
    """What was said about when an alarm rings."""

    minutes_from_now: int | None = None
    hour: int | None = None
    """0 to 23 when am or pm is known, else the hour as said."""
    minute: int = 0
    known: bool = False
    """Whether am or pm is known."""
    days: list[int] = field(default_factory=list)
    """Weekdays of a repeating alarm, 0 = Monday."""
    offset: int | None = None
    """0 for today, 1 for tomorrow, 2 for the day after."""
    weekday: int | None = None
    """The weekday of a one-off alarm."""
    date: date | None = None
    bad_date: bool = False
    """A date was said that does not exist."""
    label: str = ""
    all: bool = False
    next: bool = False

    @property
    def has_time(self) -> bool:
        """Return whether a clock time was said."""
        return self.hour is not None

    @property
    def has_day(self) -> bool:
        """Return whether a day for a one-off alarm was said."""
        return (
            self.date is not None
            or self.bad_date
            or self.weekday is not None
            or self.offset is not None
        )

    @property
    def hours(self) -> list[int]:
        """Return the hours that fit: one, or the morning and evening one."""
        if self.hour is None:
            return []
        if self.known:
            return [self.hour]
        h12 = self.hour % 12
        return [h12, h12 + 12]

    @property
    def likely_hour(self) -> int | None:
        """Return the likelier hour for another day: 5 to 11 morning, 1 to 4 afternoon."""
        if self.hour is None:
            return None
        if self.known:
            return self.hour
        h12 = self.hour % 12
        if h12 == 0:
            return 12
        return h12 + 12 if h12 <= 4 else h12


def _words_to_digits(text: str) -> str:
    """Turn number words into digits: "seven forty five" is "7 45", "six oh five" is "6 05"."""
    out: list[str] = []
    after_tens = False
    after_oh = False
    for word in text.split():
        if word in TENS:
            out.append(str(TENS[word]))
            after_tens, after_oh = True, False
        elif word in UNITS and after_tens and 0 < UNITS[word] < 10:
            out[-1] = str(int(out[-1]) + UNITS[word])
            after_tens = False
        elif word in ("oh", "o"):
            after_oh, after_tens = True, False
        elif word in UNITS:
            value = UNITS[word]
            out.append(f"0{value}" if after_oh and value < 10 else str(value))
            after_tens = after_oh = False
        else:
            out.append(word)
            after_tens = after_oh = False
    return " " + " ".join(out) + " "


def _spoken_date(s: str, today: date) -> tuple[date | None, bool]:
    """Find "january 9th", "the 24th of december" or "on the 3rd"."""
    md = re.search(r"\b" + _MO + r" (?:the )?(\d{1,2})(?:st|nd|rd|th)?\b", s)
    dm = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + _MO + r"\b", s)
    th = re.search(r"\bthe (\d{1,2})(?:st|nd|rd|th)\b", s)
    if not (md or dm or th):
        return None, False
    year = today.year
    if md:
        month, day = MONTHS.index(md.group(1)) + 1, int(md.group(2))
    elif dm:
        month, day = MONTHS.index(dm.group(2)) + 1, int(dm.group(1))
    else:
        month, day = today.month, int(th.group(1))
        if day < today.day:
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if (md or dm) and (month, day) < (today.month, today.day):
        year += 1
    try:
        return date(year, month, day), False
    except ValueError:
        return None, True


def _minutes_from_now(s: str) -> int | None:
    """Find "in 20 minutes", "in an hour and a half" and the like."""
    if m := re.search(r"\bin (\d+) and a half (?:hours?|hrs?)\b", s):
        mins = int(m.group(1)) * 60 + 30
    elif re.search(r"\bin (?:an|1) hour and a half\b", s):
        mins = 90
    elif m := re.search(
        r"\bin (\d+) (?:hours?|hrs?)(?: and (\d+) (?:minutes?|mins?))?\b", s
    ):
        mins = int(m.group(1)) * 60 + int(m.group(2) or 0)
    elif m := re.search(r"\bin (\d+) (?:minutes?|mins?)\b", s):
        mins = int(m.group(1))
    elif re.search(r"\bin half an hour\b", s):
        mins = 30
    elif re.search(r"\bin an hour\b", s):
        mins = 60
    else:
        return None
    return mins if 0 < mins <= 1440 else None


def _clock_time(s: str) -> tuple[int | None, int, bool]:
    """Find a clock time. Return the hour, the minute and whether am or pm is known."""
    hour: int | None = None
    minute = 0
    known = False
    if re.search(r"\b(noon|midday)\b", s):
        return 12, 0, True
    if re.search(r"\bmidnight\b", s):
        return 0, 0, True
    if m := re.search(r"\b(\d{1,2})[:.](\d{2})\b", s):
        hour, minute = int(m.group(1)), int(m.group(2))
        known = m.group(1).startswith("0")
    elif m := re.search(r"\bhalf (?:past|after) (\d{1,2})\b", s):
        hour, minute = int(m.group(1)), 30
    elif m := re.search(r"\bquarter (?:past|after) (\d{1,2})\b", s):
        hour, minute = int(m.group(1)), 15
    elif m := re.search(r"\bquarter (?:to|till|before|of) (\d{1,2})\b", s):
        hour, minute = (int(m.group(1)) - 1) or 12, 45
    elif m := re.search(r"\b(\d{1,2}) (?:minutes? )?(?:to|till|before|of) (\d{1,2})\b", s):
        hour, minute = (int(m.group(2)) - 1) or 12, 60 - int(m.group(1))
    elif m := re.search(r"\b(\d{1,2}) (?:minutes? )?(?:past|after) (\d{1,2})\b", s):
        hour, minute = int(m.group(2)), int(m.group(1))
    elif m := re.search(r"\bhalf (\d{1,2})\b", s):
        hour, minute = int(m.group(1)), 30
    elif m := re.search(r"\b(\d{1,2}) (\d{2})\b", s):
        hour, minute = int(m.group(1)), int(m.group(2))
    elif m := re.search(r"\b(\d{3,4})\b", s):
        number = int(m.group(1))
        hour, minute = number // 100, number % 100
        known = m.group(1).startswith("0")
    elif m := re.search(r"\b(\d{1,2})\b", s):
        hour = int(m.group(1))
    if hour is None:
        return None, 0, False
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None, 0, False
    if hour == 0 or hour > 12:
        known = True
    if not known:
        night = re.search(r"\bnight\b", s) is not None
        if re.search(r"\b(pm|afternoon|evening|tonight)\b", s) or (night and 6 <= hour <= 11):
            hour, known = hour % 12 + 12, True
        elif re.search(r"\b(am|morning)\b", s) or (night and (hour <= 5 or hour == 12)):
            hour, known = hour % 12, True
    return hour, minute, known


def compose(
    time: str | None = None, day: str | None = None, every: str | None = None
) -> str:
    """Join the separate fields an AI agent fills in into one sentence."""
    parts = [str(time or "").strip(), str(day or "").strip()]
    if every := str(every or "").strip():
        parts.append(every if every.lower().startswith("every") else f"every {every}")
    return " ".join(p for p in parts if p)


def parse(text: str, today: date) -> Request:
    """Read what was said into a Request."""
    req = Request()
    s = " " + text.lower() + " "

    if m := re.search(r"\b(?:called|named|labell?ed) (.+?) *$", s):
        req.label = m.group(1).strip().strip(".,!?;:\"' ").strip()
        s = s[: m.start()] + " "

    if m := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s):
        try:
            req.date = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            req.bad_date = True
        s = s[: m.start()] + " " + s[m.end():]

    s = re.sub(r"o'? ?clock", " ", s)
    s = re.sub(r"""[,!?;:"]+(?=\s|$)""", " ", s)
    s = re.sub(r"\.+(?=\s|$)", " ", s)
    s = s.replace("-", " ")
    s = _words_to_digits(s)
    s = re.sub(r"(\d) ?a\.? ?m\b\.?", r"\1 am ", s)
    s = re.sub(r"(\d) ?p\.? ?m\b\.?", r"\1 pm ", s)

    if req.date is None and not req.bad_date:
        req.date, req.bad_date = _spoken_date(s, today)
    s = re.sub(r"\b" + _MO + r" (?:the )?\d{1,2}(?:st|nd|rd|th)?\b", " ", s)
    s = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)? (?:of )?" + _MO + r"\b", " ", s)
    s = re.sub(r"\bthe \d{1,2}(?:st|nd|rd|th)\b", " ", s)

    # Repeating days.
    named = [i for i, day in enumerate(WEEKDAYS) if re.search(rf"\b{day}s?\b", s)]
    plural = any(re.search(rf"\b{day}s\b", s) for day in WEEKDAYS)
    every_day = re.search(r"\b(every ?day|daily|each day|every (morning|night|evening|afternoon))\b", s)
    weekdays = re.search(
        r"\b(weekdays?|workdays?|work days|working days|monday (to|through|thru|till|until) friday)\b", s
    )
    weekends = re.search(r"\bweekends?\b", s)
    repeating = bool(
        every_day or weekdays or weekends
        or (named and (re.search(r"\b(every|each)\b", s) or plural))
    )
    if every_day:
        req.days = list(range(7))
    elif repeating:
        days = set(named)
        if weekdays:
            days |= {0, 1, 2, 3, 4}
        if weekends:
            days |= {5, 6}
        req.days = sorted(days)
    elif named:
        req.weekday = named[0]

    # A day for a one-off alarm.
    if re.search(r"\bday after tomorrow\b", s):
        req.offset = 2
    elif re.search(r"\btomorrow\b", s):
        req.offset = 1
    elif re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", s):
        req.offset = 0

    req.minutes_from_now = _minutes_from_now(s)
    if req.minutes_from_now is None:
        req.hour, req.minute, req.known = _clock_time(s)

    req.all = re.search(r"\b(all|every alarm|everything)\b", s) is not None
    req.next = re.search(r"\bnext\b", s) is not None and not named
    return req
