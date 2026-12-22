"""Keeps the alarms, rings them on time, and finds rooms and satellites."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
import logging
import re
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    AVAILABLE_WAIT,
    EVENT_RINGING,
    FALLBACK_GAP,
    FALLBACK_REPEATS,
    RING_SWITCH_SUFFIX,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .engine.actions import Outcome, Where, cancel_alarm, list_alarms, set_alarm
from .engine.alarms import Alarm, after_ring, due, pick_switches, skip_day
from .engine.speech import clock_words, describe
from .engine.timeparse import parse

_LOGGER = logging.getLogger(__name__)

ANNOUNCE_FEATURE = 1
"""AssistSatelliteEntityFeature.ANNOUNCE."""


def _norm(name: str) -> str:
    """Return a room name for comparing: "The Living-Room" is "living room"."""
    name = re.sub(r"[^\w\s]", " ", name.lower()).strip()
    name = re.sub(r"^the\s+", "", name)
    return re.sub(r"\s+", " ", name)


class AlarmManager:
    """Keeps the alarms and rings them."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Set up the manager."""
        self.hass = hass
        self.alarms: list[Alarm] = []
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_started: CALLBACK_TYPE | None = None
        self._started = False
        self._ring_tasks: set[asyncio.Task] = set()
        self._stops: set[asyncio.Event] = set()
        self._rung_switches: set[str] = set()
        self.intent_handlers: dict[str, Any] = {}

    # --- life cycle ---------------------------------------------------------

    async def async_setup(self) -> None:
        """Read the stored alarms and start the timer once Home Assistant is up."""
        data = await self._store.async_load() or {}
        for item in data.get("alarms", []):
            try:
                self.alarms.append(Alarm.from_dict(item))
            except (KeyError, TypeError, ValueError):
                _LOGGER.warning("Dropped an alarm that could not be read: %s", item)
        self._unsub_started = async_at_started(self.hass, self._async_started)

    async def _async_started(self, _hass: HomeAssistant) -> None:
        self._unsub_started = None
        self._started = True
        await self._async_check()

    async def async_unload(self) -> None:
        """Stop the timer and any alarm ringing now."""
        if self._unsub_started:
            self._unsub_started()
            self._unsub_started = None
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        for stop in self._stops:
            stop.set()
        for task in list(self._ring_tasks):
            task.cancel()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener whenever the alarms change."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    # --- changes ------------------------------------------------------------

    async def _async_save(self, alarms: list[Alarm]) -> bool:
        """Store the alarms, then use them. Return False if storing failed."""
        try:
            await self._store.async_save({"alarms": [a.as_dict() for a in alarms]})
        except (HomeAssistantError, OSError, TypeError, ValueError):
            _LOGGER.exception("Could not store the alarms")
            return False
        self.alarms = alarms
        self._async_changed()
        return True

    @callback
    def _async_changed(self) -> None:
        self._async_schedule()
        for listener in list(self._listeners):
            listener()

    async def _async_commit(self, outcome: Outcome) -> Outcome:
        """Make the changes an outcome asks for. Call with the lock held."""
        if not outcome.add and not outcome.remove:
            return outcome
        alarms = [a for a in self.alarms if a.id not in outcome.remove] + outcome.add
        if not await self._async_save(alarms):
            return Outcome("save_failed", "Sorry, I couldn't save that. Please try again.")
        return outcome

    async def async_request(
        self,
        action: str,
        text: str,
        where: Where,
        *,
        label: str = "",
        cancel_all: bool = False,
    ) -> Outcome:
        """Set, cancel or list alarms from what was said."""
        now = dt_util.now()
        req = parse(text, now.date())
        vague = not (
            req.has_time
            or req.has_day
            or req.days
            or req.all
            or cancel_all
            or req.minutes_from_now is not None
            or where.room_said
        )
        if action == "cancel" and vague and self.ringing:
            # "Turn off the alarm" while one rings means stop it, not delete it.
            await self.async_stop()
            return Outcome("stopped", "Okay.")
        async with self._lock:
            if action == "set":
                outcome = set_alarm(
                    self.alarms, req, where, now, label=label, area_name=self.area_name
                )
            elif action == "cancel":
                outcome = cancel_alarm(
                    self.alarms,
                    req,
                    where,
                    now,
                    cancel_all=cancel_all,
                    area_name=self.area_name,
                )
            else:
                outcome = list_alarms(
                    self.alarms, req, where, now, area_name=self.area_name
                )
            _LOGGER.debug("%s %r from %s: %s", action, text, where, outcome.code)
            return await self._async_commit(outcome)

    async def async_add(self, alarm: Alarm) -> None:
        """Add an alarm made elsewhere, such as in the calendar."""
        async with self._lock:
            if not await self._async_save([*self.alarms, alarm]):
                raise HomeAssistantError("Could not store the alarm")

    async def async_remove(self, alarm_id: str) -> None:
        """Delete an alarm."""
        async with self._lock:
            alarms = [a for a in self.alarms if a.id != alarm_id]
            if len(alarms) == len(self.alarms):
                raise HomeAssistantError("That alarm no longer exists")
            if not await self._async_save(alarms):
                raise HomeAssistantError("Could not store the alarms")

    async def async_skip(self, alarm_id: str, day: date) -> None:
        """Keep a repeating alarm silent on one day, or delete a one-off alarm."""
        async with self._lock:
            alarm = self.get(alarm_id)
            if alarm is None:
                raise HomeAssistantError("That alarm no longer exists")
            if not alarm.repeating:
                alarms = [a for a in self.alarms if a.id != alarm_id]
            else:
                skipped = skip_day(alarm, day, dt_util.now())
                alarms = [skipped if a.id == alarm_id else a for a in self.alarms]
            if not await self._async_save(alarms):
                raise HomeAssistantError("Could not store the alarms")

    def get(self, alarm_id: str) -> Alarm | None:
        """Return an alarm by its id."""
        return next((a for a in self.alarms if a.id == alarm_id), None)

    # --- timer --------------------------------------------------------------

    @callback
    def _async_schedule(self) -> None:
        """Set the timer for the next alarm."""
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        if not self._started or not self.alarms:
            return
        nxt = min(a.at for a in self.alarms)
        self._unsub_timer = async_track_point_in_time(
            self.hass, self._async_timer, max(nxt, dt_util.utcnow())
        )

    async def _async_timer(self, _now: datetime) -> None:
        self._unsub_timer = None
        await self._async_check()

    async def _async_check(self) -> None:
        """Ring the alarms that are due, and move repeating ones on."""
        async with self._lock:
            now = dt_util.now()
            ring, due_now = due(self.alarms, now)
            if not due_now:
                self._async_schedule()
                return
            done = {a.id for a in due_now}
            moved = [m for a in due_now if (m := after_ring(a, now)) is not None]
            alarms = [a for a in self.alarms if a.id not in done] + moved
            if not await self._async_save(alarms):
                # Use them anyway, or the timer fires again at once.
                self.alarms = alarms
                self._async_changed()
        for alarm in due_now:
            if alarm not in ring:
                _LOGGER.warning(
                    "Skipped the alarm for %s: Home Assistant was not running then",
                    alarm.at.isoformat(),
                )
        for alarm in ring:
            task = self.hass.async_create_background_task(
                self._async_ring(alarm), f"voice_alarms ring {alarm.id}"
            )
            self._ring_tasks.add(task)
            task.add_done_callback(self._ring_tasks.discard)

    # --- ringing ------------------------------------------------------------

    @property
    def ringing(self) -> bool:
        """Return whether an alarm is ringing."""
        return bool(self._ring_tasks) or any(
            (state := self.hass.states.get(e)) is not None and state.state == "on"
            for e in self._rung_switches
        )

    async def async_stop(self) -> bool:
        """Stop every alarm ringing now. Return whether one was."""
        was = self.ringing
        for stop in self._stops:
            stop.set()
        on = [
            e
            for e in self._rung_switches
            if (state := self.hass.states.get(e)) is not None and state.state == "on"
        ]
        self._rung_switches.clear()
        if on:
            await self.hass.services.async_call(
                "switch", "turn_off", {"entity_id": on}, blocking=True
            )
        return was

    def _area_of(self, entry: er.RegistryEntry) -> str | None:
        if entry.area_id:
            return entry.area_id
        if entry.device_id and (
            device := dr.async_get(self.hass).async_get(entry.device_id)
        ):
            return dr.async_get_effective_area_id(self.hass, device)
        return None

    def _ring_targets(self, alarm: Alarm) -> tuple[list[str], list[str]]:
        """Return the ring switches, and the satellites to speak on if there are none."""
        registry = er.async_get(self.hass)
        switches: list[er.RegistryEntry] = []
        satellites: list[er.RegistryEntry] = []
        for entry in registry.entities.values():
            if entry.disabled_by:
                continue
            if entry.domain == "switch" and (
                entry.entity_id.endswith(RING_SWITCH_SUFFIX)
                or (entry.unique_id or "").endswith(RING_SWITCH_SUFFIX)
                or (entry.original_name or "").lower() == "timer ringing"
            ):
                switches.append(entry)
            elif entry.domain == "assist_satellite":
                state = self.hass.states.get(entry.entity_id)
                features = state.attributes.get("supported_features", 0) if state else 0
                if features & ANNOUNCE_FEATURE:
                    satellites.append(entry)

        def on_device(entries: list[er.RegistryEntry]) -> list[str]:
            if not alarm.device_id:
                return []
            return [e.entity_id for e in entries if e.device_id == alarm.device_id]

        def in_area(entries: list[er.RegistryEntry]) -> list[str]:
            if not alarm.area_id:
                return []
            return [e.entity_id for e in entries if self._area_of(e) == alarm.area_id]

        ring = pick_switches(
            alarm, on_device(switches), in_area(switches), [e.entity_id for e in switches]
        )
        speak = pick_switches(
            alarm,
            [alarm.satellite]
            if alarm.satellite in {e.entity_id for e in satellites}
            else on_device(satellites),
            in_area(satellites),
            [e.entity_id for e in satellites],
        )
        return ring, speak

    async def _async_wait_available(self, entity_ids: list[str]) -> list[str]:
        """Wait a while for entities that are unavailable, then return those that are not."""

        def ready() -> list[str]:
            return [
                e
                for e in entity_ids
                if (state := self.hass.states.get(e)) is not None
                and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            ]

        for _ in range(AVAILABLE_WAIT // 5):
            if len(ready()) == len(entity_ids):
                break
            await asyncio.sleep(5)
        return ready()

    async def _async_announce(self, satellites: list[str], message: str) -> None:
        try:
            async with asyncio.timeout(30):
                await self.hass.services.async_call(
                    "assist_satellite",
                    "announce",
                    {"entity_id": satellites, "message": message},
                    blocking=True,
                )
        except (TimeoutError, HomeAssistantError) as err:
            _LOGGER.warning("Could not announce the alarm on %s: %s", satellites, err)

    async def _async_ring(self, alarm: Alarm) -> None:
        """Ring one alarm."""
        local = alarm.local_at(dt_util.get_default_time_zone())
        self.hass.bus.async_fire(
            EVENT_RINGING,
            {
                "id": alarm.id,
                "at": alarm.at.isoformat(),
                "label": alarm.label,
                "area_id": alarm.area_id,
                "device_id": alarm.device_id,
                "satellite": alarm.satellite,
                "repeating": alarm.repeating,
            },
        )
        switches, satellites = self._ring_targets(alarm)
        _LOGGER.info(
            "Alarm for %s rings: switches %s, satellites %s",
            local.isoformat(),
            switches,
            satellites,
        )
        if switches:
            switches = await self._async_wait_available(switches)
        if switches:
            if alarm.label and satellites:
                await self._async_announce(satellites, f"Alarm, {alarm.label}.")
            self._rung_switches.update(switches)
            await self.hass.services.async_call(
                "switch", "turn_on", {"entity_id": switches}, blocking=True
            )
            return
        if not satellites:
            _LOGGER.warning("Nothing can ring the alarm for %s", local.isoformat())
            return

        # No ring switch: say it a few times, until someone wakes the satellite.
        stop = asyncio.Event()
        self._stops.add(stop)

        @callback
        def woken(event: Event) -> None:
            new = event.data.get("new_state")
            if new is not None and new.state == "listening":
                stop.set()

        unsub = async_track_state_change_event(self.hass, satellites, woken)
        message = f"It's {clock_words(local.hour, local.minute)}. This is your alarm"
        message += f", {alarm.label}." if alarm.label else "."
        try:
            for i in range(FALLBACK_REPEATS):
                if stop.is_set():
                    break
                await self._async_announce(satellites, message)
                if i < FALLBACK_REPEATS - 1:
                    try:
                        async with asyncio.timeout(FALLBACK_GAP):
                            await stop.wait()
                    except TimeoutError:
                        pass
        finally:
            unsub()
            self._stops.discard(stop)

    # --- rooms and satellites -----------------------------------------------

    def area_name(self, area_id: str) -> str | None:
        """Return a room's name."""
        area = ar.async_get(self.hass).async_get_area(area_id)
        return area.name if area else None

    def find_area(self, said: str) -> ar.AreaEntry | None:
        """Return the room with this name or alias."""
        key = _norm(said)
        for area in ar.async_get(self.hass).async_list_areas():
            if key in {_norm(n) for n in (area.name, *area.aliases)}:
                return area
        return None

    def split_room(self, text: str) -> tuple[str, str | None]:
        """Take "in the kitchen" out of a sentence: return the rest and the room."""
        names = [
            n
            for area in ar.async_get(self.hass).async_list_areas()
            for n in (area.name, *area.aliases)
            if n
        ]
        for name in sorted(names, key=len, reverse=True):
            words = r"\s+".join(re.escape(w) for w in _norm(name).split())
            if not words:
                continue
            pattern = rf"\b(?:in|for|on)\s+(?:the\s+)?{words}\b"
            if match := re.search(pattern, text, re.IGNORECASE):
                rest = (text[: match.start()] + " " + text[match.end():]).strip()
                return re.sub(r"\s+", " ", rest), name
        return text, None

    def satellite_for(self, device_id: str | None) -> str | None:
        """Return the Assist satellite entity of a device."""
        if not device_id:
            return None
        for entry in er.async_entries_for_device(er.async_get(self.hass), device_id):
            if entry.domain == "assist_satellite":
                return entry.entity_id
        return None

    def where(
        self,
        *,
        device_id: str | None,
        satellite_id: str | None,
        preferred_area_id: str | None,
        room: str | None,
    ) -> Where:
        """Return where a request came from and the room it is for."""
        satellite = satellite_id or self.satellite_for(device_id)
        area_id: str | None = None
        if device_id and (device := dr.async_get(self.hass).async_get(device_id)):
            area_id = dr.async_get_effective_area_id(self.hass, device)
        if area_id is None and satellite:
            if entry := er.async_get(self.hass).async_get(satellite):
                area_id = self._area_of(entry)
        area_id = area_id or preferred_area_id
        here = Where(area_id, device_id, satellite)
        if not room or not room.strip():
            return here
        area = self.find_area(room)
        if area is None:
            return Where(room_said=room.strip(), room_found=False)
        if area.id == area_id:
            return replace(here, room_said=area.name)
        return Where(area_id=area.id, room_said=area.name)

    # --- for entities -------------------------------------------------------

    def describe(self, alarm: Alarm) -> str:
        """Return an alarm as said aloud, with its room."""
        return describe(
            alarm, dt_util.now(), show_room=True, area_name=self.area_name
        )
