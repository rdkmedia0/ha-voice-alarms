"""The alarms as a calendar: see them, add them and delete them in the app."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine.alarms import Alarm, new_id, next_ring
from .manager import AlarmManager

DAY_CODES = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
LENGTH = timedelta(minutes=1)


def device_info(entry: ConfigEntry) -> DeviceInfo:
    """Return the device the alarm entities belong to."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Voice alarms",
        entry_type=DeviceEntryType.SERVICE,
    )


def days_from_rrule(rrule: str | None, start: datetime) -> list[int]:
    """Return the weekdays a recurrence rule rings on: daily or weekly, with no end."""
    if not rrule:
        return []
    parts = dict(
        p.split("=", 1) for p in rrule.upper().removeprefix("RRULE:").split(";") if "=" in p
    )
    freq = parts.pop("FREQ", "")
    parts.pop("WKST", None)
    if parts.get("INTERVAL", "1") == "1":
        parts.pop("INTERVAL", None)
    byday = parts.pop("BYDAY", "")
    codes = [c.strip() for c in byday.split(",") if c.strip()]
    if parts or freq not in ("DAILY", "WEEKLY") or any(c not in DAY_CODES for c in codes):
        raise HomeAssistantError(
            "An alarm can repeat every day or on chosen weekdays, with no end date."
        )
    if codes:
        return sorted({DAY_CODES.index(c) for c in codes})
    return list(range(7)) if freq == "DAILY" else [start.weekday()]


def rrule_for(days: list[int]) -> str:
    """Return the recurrence rule of a repeating alarm."""
    if len(days) == 7:
        return "FREQ=DAILY"
    return "FREQ=WEEKLY;BYDAY=" + ",".join(DAY_CODES[d] for d in days)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the alarms calendar."""
    async_add_entities([AlarmsCalendar(entry, entry.runtime_data)])


class AlarmsCalendar(CalendarEntity):
    """Every alarm as a one-minute event."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT | CalendarEntityFeature.DELETE_EVENT
    )

    def __init__(self, entry: ConfigEntry, manager: AlarmManager) -> None:
        """Set up the calendar."""
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_calendar"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Update when the alarms change."""
        await super().async_added_to_hass()
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    def _event(self, alarm: Alarm, start: datetime) -> CalendarEvent:
        start = dt_util.as_local(start)
        return CalendarEvent(
            start=start,
            end=start + LENGTH,
            summary=alarm.label or "Alarm",
            description=self._manager.describe(alarm),
            location=self._manager.area_name(alarm.area_id) if alarm.area_id else None,
            uid=alarm.id,
            recurrence_id=start.strftime("%Y%m%d") if alarm.repeating else None,
            rrule=rrule_for(alarm.days) if alarm.repeating else None,
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the next alarm."""
        alarms = sorted(self._manager.alarms, key=lambda a: a.at)
        return self._event(alarms[0], alarms[0].at) if alarms else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the rings between two times."""
        tz = dt_util.get_default_time_zone()
        events: list[CalendarEvent] = []
        for alarm in self._manager.alarms:
            if not alarm.repeating:
                if alarm.at < end_date and alarm.at + LENGTH > start_date:
                    events.append(self._event(alarm, alarm.at))
                continue
            first = alarm.local_at(tz)
            clock = alarm.clock(tz)
            day = max(first.date(), dt_util.as_local(start_date).date() - timedelta(days=1))
            last = dt_util.as_local(end_date).date()
            while day <= last:
                if day.weekday() in alarm.days and day not in alarm.skip:
                    ring = datetime.combine(day, clock, tzinfo=tz)
                    if first <= ring < end_date and ring + LENGTH > start_date:
                        events.append(self._event(alarm, ring))
                day += timedelta(days=1)
        return sorted(events, key=lambda e: e.start)

    async def async_create_event(self, **kwargs: Any) -> None:
        """Add an alarm from the calendar."""
        start = kwargs["dtstart"]
        if not isinstance(start, datetime):
            raise HomeAssistantError("An alarm needs a time. Turn off All day.")
        start = dt_util.as_local(start).replace(second=0, microsecond=0)
        days = days_from_rrule(kwargs.get("rrule"), start)
        now = dt_util.now()
        if days:
            at = next_ring(
                days,
                time(start.hour, start.minute),
                max(now, start - timedelta(seconds=1)),
            )
        else:
            at = start
        if at is None or at <= now:
            raise HomeAssistantError("That time has already passed.")
        area_id = None
        if location := (kwargs.get("location") or "").strip():
            area = self._manager.find_area(location)
            if area is None:
                raise HomeAssistantError(
                    f"There is no room called {location}. Leave Location empty to "
                    "ring everywhere."
                )
            area_id = area.id
        summary = (kwargs.get("summary") or "").strip()
        await self._manager.async_add(
            Alarm(
                id=new_id(),
                at=at,
                days=days,
                label="" if summary.lower() in ("", "alarm") else summary,
                area_id=area_id,
            )
        )

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Delete an alarm, or one day of a repeating alarm."""
        alarm = self._manager.get(uid)
        if alarm is None:
            raise HomeAssistantError("That alarm no longer exists.")
        if not alarm.repeating or not recurrence_id:
            await self._manager.async_remove(uid)
            return
        try:
            day = datetime.strptime(recurrence_id[:8], "%Y%m%d").date()
        except ValueError as err:
            raise HomeAssistantError(f"Unknown day {recurrence_id}") from err
        if recurrence_range == "THISANDFUTURE":
            if day <= alarm.local_at(dt_util.get_default_time_zone()).date():
                await self._manager.async_remove(uid)
                return
            raise HomeAssistantError(
                "An alarm can't stop repeating on a date. Delete it from its next "
                "ring, or delete only this day."
            )
        await self._manager.async_skip(uid, day)
