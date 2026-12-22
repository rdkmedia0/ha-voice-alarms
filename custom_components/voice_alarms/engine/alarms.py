"""Alarms and when they ring."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
import secrets
from typing import Any

from .timeparse import Request

LATE_LIMIT = timedelta(minutes=15)
"""An alarm found later than this, for example after a restart, is skipped."""


@dataclass
class Alarm:
    """One alarm. A repeating alarm keeps the time of its next ring in at."""

    id: str
    at: datetime
    days: list[int] = field(default_factory=list)
    label: str = ""
    area_id: str | None = None
    device_id: str | None = None
    satellite: str | None = None
    skip: list[date] = field(default_factory=list)
    """Days a repeating alarm stays silent."""

    @property
    def repeating(self) -> bool:
        """Return whether the alarm repeats."""
        return bool(self.days)

    def local_at(self, tz: Any) -> datetime:
        """Return the next ring in the given time zone."""
        return self.at.astimezone(tz)

    def clock(self, tz: Any) -> time:
        """Return the clock time the alarm rings at."""
        local = self.local_at(tz)
        return time(local.hour, local.minute, local.second)

    def rings_on(self, day: date, tz: Any) -> bool:
        """Return whether the alarm rings on a day, from its next ring on."""
        if not self.repeating:
            return self.local_at(tz).date() == day
        return (
            day >= self.local_at(tz).date()
            and day.weekday() in self.days
            and day not in self.skip
        )

    def as_dict(self) -> dict[str, Any]:
        """Return the alarm for storage."""
        return {
            "id": self.id,
            "at": self.at.isoformat(),
            "days": list(self.days),
            "label": self.label,
            "area_id": self.area_id,
            "device_id": self.device_id,
            "satellite": self.satellite,
            "skip": [d.isoformat() for d in self.skip],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Alarm:
        """Read an alarm from storage."""
        return cls(
            id=data["id"],
            at=datetime.fromisoformat(data["at"]),
            days=sorted(int(d) for d in data.get("days", [])),
            label=data.get("label") or "",
            area_id=data.get("area_id"),
            device_id=data.get("device_id"),
            satellite=data.get("satellite"),
            skip=[date.fromisoformat(d) for d in data.get("skip", [])],
        )


def new_id() -> str:
    """Return a new alarm id."""
    return secrets.token_hex(6)


def next_ring(
    days: list[int], clock: time, after: datetime, skip: list[date] | tuple = ()
) -> datetime | None:
    """Return the first ring of a repeating alarm later than after."""
    tz = after.tzinfo
    for k in range(8 + len(skip)):
        day = after.date() + timedelta(days=k)
        if day.weekday() not in days or day in skip:
            continue
        candidate = datetime.combine(day, clock, tzinfo=tz)
        if candidate > after:
            return candidate
    return None


def first_ring(req: Request, now: datetime) -> datetime | None:
    """Return when a new alarm rings first, or None if that time is past or unclear."""
    tz = now.tzinfo
    if req.minutes_from_now is not None:
        return now.replace(microsecond=0) + timedelta(minutes=req.minutes_from_now)
    if not req.has_time:
        return None
    if req.days:
        return next_ring(req.days, time(req.likely_hour, req.minute), now)
    if req.bad_date:
        return None
    if req.date is not None or req.weekday is not None or req.offset not in (None, 0):
        if req.date is not None:
            day = req.date
            if (day - now.date()).days > 366:
                return None
        elif req.weekday is not None:
            day = now.date() + timedelta(days=(req.weekday - now.weekday()) % 7)
        else:
            day = now.date() + timedelta(days=req.offset)
        candidate = datetime.combine(day, time(req.likely_hour, req.minute), tzinfo=tz)
        if req.weekday is not None and candidate <= now:
            candidate = datetime.combine(
                day + timedelta(days=7), time(req.likely_hour, req.minute), tzinfo=tz
            )
        return candidate if candidate > now else None
    # No day, or today: the next time it comes round.
    best: datetime | None = None
    for hour in req.hours:
        candidate = datetime.combine(now.date(), time(hour, req.minute), tzinfo=tz)
        if candidate <= now and req.offset is None:
            candidate += timedelta(days=1)
        if candidate > now and (best is None or candidate < best):
            best = candidate
    return best


def request_day(req: Request, now: datetime) -> date | None:
    """Return the day a request names, for finding or skipping alarms."""
    if req.days:
        return None
    if req.date is not None:
        return req.date
    if req.bad_date:
        return date.min
    if req.weekday is not None:
        return now.date() + timedelta(days=(req.weekday - now.weekday()) % 7)
    if req.offset is not None:
        return now.date() + timedelta(days=req.offset)
    return None


def after_ring(alarm: Alarm, now: datetime) -> Alarm | None:
    """Return a repeating alarm moved on to its next ring, or None for a one-off."""
    if not alarm.repeating:
        return None
    tz = now.tzinfo
    local = alarm.local_at(tz)
    after = max(now, local)
    nxt = next_ring(alarm.days, alarm.clock(tz), after, alarm.skip)
    if nxt is None:
        return None
    return replace(alarm, at=nxt, skip=[d for d in alarm.skip if d > nxt.date()])


def skip_day(alarm: Alarm, day: date, now: datetime) -> Alarm:
    """Return a repeating alarm that stays silent on a day."""
    tz = now.tzinfo
    skip = sorted({*alarm.skip, day})
    if alarm.local_at(tz).date() == day:
        after = datetime.combine(day, time(23, 59, 59), tzinfo=tz)
        nxt = next_ring(alarm.days, alarm.clock(tz), after, skip)
        if nxt is not None:
            return replace(alarm, at=nxt, skip=[d for d in skip if d > nxt.date()])
    return replace(alarm, skip=skip)


def pick_switches(
    alarm: Alarm,
    on_device: list[str],
    in_area: list[str],
    everywhere: list[str],
) -> list[str]:
    """Return the "Timer ringing" switches to ring for an alarm.

    The one on the satellite it was set on, else those in its room. An alarm
    set with no room, typed in the app or made in the calendar without a
    location, rings all of them.
    """
    if on_device:
        return on_device
    if in_area:
        return in_area
    if alarm.area_id or alarm.device_id:
        return []
    return everywhere


def due(alarms: list[Alarm], now: datetime) -> tuple[list[Alarm], list[Alarm]]:
    """Return the alarms due now: those to ring, and all due ones.

    An alarm more than 15 minutes late (Home Assistant was off) is due but
    does not ring.
    """
    due_now = [a for a in alarms if a.at <= now + timedelta(seconds=30)]
    ring = [a for a in due_now if now - a.at < LATE_LIMIT]
    return ring, due_now
