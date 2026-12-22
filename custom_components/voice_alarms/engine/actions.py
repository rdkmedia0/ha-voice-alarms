"""Setting, cancelling and listing alarms, and what to say back."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from .alarms import Alarm, first_ring, new_id, request_day, skip_day
from .speech import day_words, describe, from_now_words, join_and, next_day_words
from .timeparse import Request

LIST_LIMIT = 5


@dataclass
class Where:
    """Where the request came from, and the room it is for."""

    area_id: str | None = None
    device_id: str | None = None
    satellite: str | None = None
    room_said: str = ""
    """A room the person named."""
    room_found: bool = True


@dataclass
class Outcome:
    """The result of a request: the reply and the changes to make."""

    code: str
    speech: str
    add: list[Alarm] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Return whether the request did what was asked."""
        return self.code in ("set", "exists", "cancelled", "skipped", "list", "stopped")


class _Speaker:
    """Describes alarms, naming rooms when that helps."""

    def __init__(
        self,
        alarms: list[Alarm],
        where: Where,
        now: datetime,
        area_name: Callable[[str], str | None],
    ) -> None:
        self.now = now
        self.area_name = area_name
        self.show_room = bool(where.room_said) or len({a.area_id for a in alarms}) > 1

    def __call__(self, alarm: Alarm) -> str:
        return describe(
            alarm, self.now, show_room=self.show_room, area_name=self.area_name
        )


def _fits(alarm: Alarm, req: Request, day: date | None, tz) -> bool:
    """Return whether an alarm fits the time, repeat and day that were said."""
    local = alarm.local_at(tz)
    if req.has_time and not (local.minute == req.minute and local.hour in req.hours):
        return False
    if req.days and sorted(alarm.days) != req.days:
        return False
    if day is not None and not alarm.rings_on(day, tz):
        return False
    return True


def _in_room(alarms: list[Alarm], where: Where) -> list[Alarm]:
    """Return the alarms in a named room, or all of them."""
    if where.room_said:
        return [a for a in alarms if a.area_id == where.area_id]
    return alarms


def _prefer_here(alarms: list[Alarm], where: Where) -> list[Alarm]:
    """Return the alarms in the room spoken from, if any are, else all of them."""
    here = [a for a in alarms if where.area_id and a.area_id == where.area_id]
    return here or alarms


def _unknown_room(where: Where) -> Outcome | None:
    if where.room_said and not where.room_found:
        return Outcome("unknown_room", f"I don't know a room called {where.room_said}.")
    return None


def set_alarm(
    alarms: list[Alarm],
    req: Request,
    where: Where,
    now: datetime,
    *,
    label: str = "",
    area_name: Callable[[str], str | None] = lambda _: None,
) -> Outcome:
    """Set an alarm."""
    if unknown := _unknown_room(where):
        return unknown
    if not (req.has_time or req.minutes_from_now is not None):
        return Outcome(
            "no_time",
            "What time should it ring? You can say, set an alarm for 7 in the morning.",
        )
    at = first_ring(req, now)
    if at is None:
        return Outcome("past", "That time has already passed. Try another time or day.")
    alarm = Alarm(
        id=new_id(),
        at=at,
        days=list(req.days),
        label=(label or req.label).strip(),
        area_id=where.area_id,
        device_id=where.device_id,
        satellite=where.satellite,
    )
    tz = now.tzinfo
    say = _Speaker([*alarms, alarm], where, now, area_name)
    for other in alarms:
        same_room = other.area_id == alarm.area_id
        same_ring = other.at == alarm.at
        same_repeat = (
            other.repeating
            and other.days == alarm.days
            and other.clock(tz) == alarm.clock(tz)
        )
        if same_room and (same_ring or same_repeat):
            return Outcome("exists", f"You already have an alarm for {say(other)}.")
    speech = f"Alarm set for {say(alarm)}"
    if req.minutes_from_now is not None:
        speech += f", {from_now_words(req.minutes_from_now)} from now"
    return Outcome("set", speech + ".", add=[alarm])


def cancel_alarm(
    alarms: list[Alarm],
    req: Request,
    where: Where,
    now: datetime,
    *,
    cancel_all: bool = False,
    area_name: Callable[[str], str | None] = lambda _: None,
) -> Outcome:
    """Cancel alarms, or skip a day of a repeating one."""
    if unknown := _unknown_room(where):
        return unknown
    tz = now.tzinfo
    alarms = sorted(alarms, key=lambda a: a.at)
    say = _Speaker(alarms, where, now, area_name)
    pool = _in_room(alarms, where)
    if not alarms:
        return Outcome("no_alarms", "You don't have any alarms set.")
    if not pool:
        return Outcome("no_alarms", f"You don't have any alarms in the {where.room_said.lower()}.")

    removes: list[Alarm] = []
    skips: list[tuple[Alarm, Alarm]] = []
    day = request_day(req, now)
    filtered = req.has_time or bool(req.days) or day is not None

    if req.all or cancel_all:
        removes = pool
    elif filtered:
        fits = _prefer_here([a for a in pool if _fits(a, req, day, tz)], where)
        if day is not None:
            removes = [a for a in fits if not a.repeating]
            skips = [(a, skip_day(a, day, now)) for a in fits if a.repeating]
        else:
            removes = fits
        if not removes and not skips:
            listed = [say(a) for a in pool]
            have = f"one, for {listed[0]}" if len(listed) == 1 else (
                f"{len(listed)}: {join_and(listed, LIST_LIMIT)}"
            )
            return Outcome(
                "not_found", f"I couldn't find that alarm. You have {have}.", listed=listed
            )
    elif req.next:
        # The next ring: a repeating alarm skips it rather than going for good.
        soonest = pool[0]
        if soonest.repeating:
            day = soonest.local_at(tz).date()
            skips = [(soonest, skip_day(soonest, day, now))]
        else:
            removes = [soonest]
    elif len(pool) == 1:
        removes = pool
    else:
        here = [a for a in pool if where.area_id and a.area_id == where.area_id]
        if len(here) == 1:
            removes = here
        else:
            listed = [say(a) for a in pool]
            return Outcome(
                "which",
                f"You have {len(listed)} alarms: {join_and(listed, LIST_LIMIT)}. "
                "Which one should I cancel?",
                listed=listed,
            )

    remove_ids = [a.id for a in removes] + [old.id for old, _ in skips]
    add = [new for _, new in skips]
    if skips:
        assert day is not None
        count = len(removes) + len(skips)
        speech = f"Okay, no {'alarm' if count == 1 else 'alarms'} {day_words(day, now.date())}."
        if len(skips) == 1:
            old, new = skips[0]
            again = "rings again" if old.at != new.at else "still rings"
            speech += f" Your alarm for {say(old)} {again} {next_day_words(new, now)}."
        return Outcome("skipped", speech, add=add, remove=remove_ids)
    if len(removes) == 1:
        speech = f"Okay, I've cancelled your alarm for {say(removes[0])}."
    elif len(removes) == len(alarms):
        speech = "Okay, I've cancelled " + (
            "both your alarms." if len(removes) == 2 else f"all {len(removes)} alarms."
        )
    else:
        speech = (
            f"Okay, I've cancelled {len(removes)} alarms: "
            f"{join_and([say(a) for a in removes], LIST_LIMIT)}."
        )
    return Outcome("cancelled", speech, remove=remove_ids)


def list_alarms(
    alarms: list[Alarm],
    req: Request,
    where: Where,
    now: datetime,
    *,
    area_name: Callable[[str], str | None] = lambda _: None,
) -> Outcome:
    """Say which alarms are set."""
    if unknown := _unknown_room(where):
        return unknown
    tz = now.tzinfo
    alarms = sorted(alarms, key=lambda a: a.at)
    say = _Speaker(alarms, where, now, area_name)
    pool = _in_room(alarms, where)
    day = request_day(req, now)
    filtered = req.has_time or bool(req.days) or day is not None
    subject = [a for a in pool if _fits(a, req, day, tz)] if filtered else pool
    listed = [say(a) for a in subject]
    if not listed:
        if filtered:
            speech = "You don't have any alarms then."
        elif where.room_said:
            speech = f"You don't have any alarms in the {where.room_said.lower()}."
        else:
            speech = "You don't have any alarms set."
    elif req.next and not filtered:
        speech = f"Your next alarm is {listed[0]}."
    elif len(listed) == 1:
        speech = f"You have one alarm, for {listed[0]}."
    else:
        speech = f"You have {len(listed)} alarms: {join_and(listed, LIST_LIMIT)}."
    return Outcome("list", speech, listed=listed)
