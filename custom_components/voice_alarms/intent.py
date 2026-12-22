"""Intents to set, cancel, list and stop alarms.

The local agent matches the sentences this integration installs and passes
the whole sentence, which is read here. An AI agent calls the same intents as
tools (see llm.py) and fills in the separate fields instead.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, intent

from .const import INTENT_CANCEL, INTENT_LIST, INTENT_SET, INTENT_STOP
from .engine.timeparse import compose
from .manager import AlarmManager

try:
    import probatio as vol
except ImportError:  # Home Assistant before probatio
    import voluptuous as vol

TIME = (
    "When it rings, as the user said it: '7:30 am', '18:45', 'half past six', "
    "'noon', or a delay such as 'in 20 minutes'. Say am or pm when known."
)
DAY = (
    "For a one-off alarm: 'today', 'tonight', 'tomorrow', a weekday such as "
    "'friday', or a date as YYYY-MM-DD. Leave out for the next time it comes round."
)
EVERY = (
    "For a repeating alarm: 'every day', 'weekdays', 'weekends', or weekdays "
    "such as 'monday, thursday'. Leave out for a one-off alarm."
)
LABEL = "A name the user gave the alarm, such as 'gym'. Leave out if none."
ROOM = (
    "Only if the user named a room for the alarm, such as 'kitchen'. Leave out "
    "to use the room the user is in."
)


def _value(slots: dict[str, Any], key: str) -> Any:
    return (slots.get(key) or {}).get("value")


class _AlarmIntent(intent.IntentHandler):
    """Shared by the alarm intents."""

    action: str

    def __init__(self, manager: AlarmManager) -> None:
        """Set up the handler."""
        self.manager = manager

    @property
    def slot_schema(self) -> dict | None:
        """Return the fields an AI agent can fill in."""
        return {
            vol.Optional("time", description=TIME): cv.string,
            vol.Optional("day", description=DAY): cv.string,
            vol.Optional("every", description=EVERY): cv.string,
            vol.Optional("room", description=ROOM): cv.string,
            vol.Optional("preferred_area_id"): cv.string,
        }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Answer the request."""
        slots = self.async_validate_slots(intent_obj.slots)
        fields = {
            k: str(_value(slots, k) or "").strip()
            for k in ("time", "day", "every", "label", "room")
        }
        room = fields["room"] or None
        if intent_obj.text_input and not any(fields[k] for k in ("time", "day", "every")):
            # The local agent: read the whole sentence.
            text, room_in_text = self.manager.split_room(intent_obj.text_input)
            room = room or room_in_text
        else:
            text = compose(fields["time"], fields["day"], fields["every"])
        where = self.manager.where(
            device_id=intent_obj.device_id,
            satellite_id=intent_obj.satellite_id,
            preferred_area_id=_value(slots, "preferred_area_id"),
            room=room,
        )
        outcome = await self.manager.async_request(
            self.action,
            text,
            where,
            label=fields["label"],
            cancel_all=bool(_value(slots, "all")),
        )
        response = intent_obj.create_response()
        if self.action == "list":
            response.response_type = intent.IntentResponseType.QUERY_ANSWER
        response.async_set_speech(outcome.speech)
        response.async_set_speech_slots({"outcome": outcome.code, "alarms": outcome.listed})
        return response


class SetAlarmIntent(_AlarmIntent):
    """Set an alarm."""

    intent_type = INTENT_SET
    action = "set"
    description = (
        "Sets an alarm that rings at a clock time, today or on another day, once "
        "or repeating. Use for alarms and wake-up calls, not for timers. Read the "
        "speech in the result to the user."
    )

    @property
    def slot_schema(self) -> dict | None:
        """Return the fields an AI agent can fill in."""
        return {
            **super().slot_schema,
            vol.Optional("label", description=LABEL): cv.string,
        }


class CancelAlarmIntent(_AlarmIntent):
    """Cancel alarms or skip a day."""

    intent_type = INTENT_CANCEL
    action = "cancel"
    description = (
        "Cancels alarms. Give time, day or every to pick which; leave them all out "
        "to cancel the only alarm, or to hear which ones there are. For 'don't wake "
        "me up tomorrow' pass just day: a repeating alarm then skips that day and "
        "keeps ringing on the others. Read the speech in the result to the user."
    )

    @property
    def slot_schema(self) -> dict | None:
        """Return the fields an AI agent can fill in."""
        return {
            **super().slot_schema,
            vol.Optional("all", description="True to cancel every alarm."): cv.boolean,
        }


class ListAlarmsIntent(_AlarmIntent):
    """Say which alarms are set."""

    intent_type = INTENT_LIST
    action = "list"
    description = (
        "Says which alarms are set. Give day, time or every to ask about some only, "
        "such as day 'tomorrow'. Read the speech in the result to the user."
    )


class StopAlarmIntent(intent.IntentHandler):
    """Stop an alarm that is ringing now."""

    intent_type = INTENT_STOP
    description = "Stops an alarm that is ringing now. It does not cancel future alarms."

    def __init__(self, manager: AlarmManager) -> None:
        """Set up the handler."""
        self.manager = manager

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Stop the alarm."""
        was = await self.manager.async_stop()
        response = intent_obj.create_response()
        response.async_set_speech("Okay." if was else "No alarm is ringing.")
        return response


def async_register_intents(
    hass: HomeAssistant, manager: AlarmManager
) -> dict[str, intent.IntentHandler]:
    """Register the intents and return their handlers."""
    handlers: dict[str, intent.IntentHandler] = {
        "set": SetAlarmIntent(manager),
        "cancel": CancelAlarmIntent(manager),
        "list": ListAlarmsIntent(manager),
        "stop": StopAlarmIntent(manager),
    }
    for handler in handlers.values():
        intent.async_register(hass, handler)
    return handlers


def async_remove_intents(hass: HomeAssistant) -> None:
    """Remove the intents."""
    for intent_type in (INTENT_SET, INTENT_CANCEL, INTENT_LIST, INTENT_STOP):
        intent.async_remove(hass, intent_type)
