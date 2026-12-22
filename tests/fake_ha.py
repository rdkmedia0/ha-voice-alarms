"""A stand-in for the parts of Home Assistant the integration uses.

Home Assistant does not run on Windows, so this stands in for it, to drive
the integration's own code: storage, timer, ringing, intents, calendar,
sensor and the sentence file. It checks that code, not Home Assistant's.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, IntFlag
import sys
import types
from typing import Any

from central_europe import TZ


def _module(name: str, **attrs: Any) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    parent, _, child = name.rpartition(".")
    if parent:
        setattr(sys.modules[parent], child, mod)
    return mod


# --- clock -------------------------------------------------------------------
class Clock:
    now = datetime(2026, 12, 22, 21, 0, tzinfo=TZ)


def _now() -> datetime:
    return Clock.now


# --- core --------------------------------------------------------------------
class HomeAssistantError(Exception):
    pass


def callback(func):
    return func


@dataclass
class State:
    entity_id: str
    state: str
    attributes: dict = field(default_factory=dict)


@dataclass
class Event:
    data: dict


@dataclass
class ServiceCall:
    domain: str
    service: str
    data: dict


class States:
    def __init__(self, hass):
        self._hass = hass
        self._states: dict[str, State] = {}

    def get(self, entity_id):
        return self._states.get(entity_id)

    def set(self, entity_id, state, attributes=None):
        new = State(entity_id, state, attributes or {})
        self._states[entity_id] = new
        for ids, action in list(self._hass.state_listeners):
            if entity_id in ids:
                action(Event({"entity_id": entity_id, "new_state": new}))


class Services:
    def __init__(self, hass):
        self._hass = hass
        self.calls: list[tuple[str, str, dict]] = []
        self._registered = {("conversation", "reload")}
        self.handlers = {}

    def has_service(self, domain, service):
        return (domain, service) in self._registered

    def async_register(self, domain, service, handler, *args, **kwargs):
        self._registered.add((domain, service))
        self.handlers[(domain, service)] = handler

    async def async_call(self, domain, service, data=None, blocking=False, **kwargs):
        data = data or {}
        self.calls.append((domain, service, data))
        if (domain, service) in self.handlers:
            await self.handlers[(domain, service)](ServiceCall(domain, service, data))
            return
        if domain == "switch":
            ids = data["entity_id"]
            for e in [ids] if isinstance(ids, str) else ids:
                self._hass.states.set(e, "on" if service == "turn_on" else "off")
        if domain == "assist_satellite" and self._hass.announce_delay:
            await asyncio.sleep(self._hass.announce_delay)


class Bus:
    def __init__(self):
        self.events = []

    def async_fire(self, event_type, data=None):
        self.events.append((event_type, data))


class Config:
    def __init__(self, config_dir):
        self.config_dir = config_dir

    def path(self, *parts):
        import os

        return os.path.join(self.config_dir, *parts)


class ConfigEntries:
    def __init__(self):
        self.entries = []

    def async_loaded_entries(self, domain):
        return [e for e in self.entries if e.domain == domain]

    async def async_forward_entry_setups(self, entry, platforms):
        for platform in platforms:
            mod = sys.modules[f"custom_components.voice_alarms.{platform.value}"]
            added = []
            await mod.async_setup_entry(entry.hass, entry, added.extend)
            for entity in added:
                entity.hass = entry.hass
                await entity.async_added_to_hass()
            entry.entities.extend(added)

    async def async_unload_platforms(self, entry, platforms):
        for entity in entry.entities:
            for remove in entity._on_remove:
                remove()
        return True


class HomeAssistant:
    def __init__(self, config_dir):
        self.states = States(self)
        self.services = Services(self)
        self.bus = Bus()
        self.config = Config(config_dir)
        self.config_entries = ConfigEntries()
        self.state_listeners: list = []
        self.timers: list[datetime] = []
        self.timer_actions: list = []
        self.started_callbacks = []
        self.stores: dict[str, Any] = {}
        self.announce_delay = 0.0

    def async_create_background_task(self, coro, name, *args, **kwargs):
        return asyncio.get_running_loop().create_task(coro, name=name)

    async def async_add_executor_job(self, func, *args):
        return func(*args)


core = _module(
    "homeassistant",
)
_module(
    "homeassistant.core",
    CALLBACK_TYPE=Any,
    Event=Event,
    HomeAssistant=HomeAssistant,
    ServiceCall=ServiceCall,
    callback=callback,
)
_module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)


class Platform(Enum):
    CALENDAR = "calendar"
    SENSOR = "sensor"


_module(
    "homeassistant.const",
    STATE_UNAVAILABLE="unavailable",
    STATE_UNKNOWN="unknown",
    Platform=Platform,
)

# --- probatio -----------------------------------------------------------------
class _Marker(str):
    def __new__(cls, key, description=None, default=None):
        obj = str.__new__(cls, key)
        obj.description = description
        return obj


class Optional(_Marker):
    pass


class Required(_Marker):
    pass


_module("probatio", Optional=Optional, Required=Required, Schema=lambda s, **k: s)

# --- helpers --------------------------------------------------------------------
_module("homeassistant.helpers")


def _string(value):
    if value is None:
        raise ValueError("string value is None")
    return str(value)


def _boolean(value):
    if isinstance(value, str):
        return value.lower() in ("1", "true", "yes", "on")
    return bool(value)


_module(
    "homeassistant.helpers.config_validation",
    string=_string,
    boolean=_boolean,
    config_entry_only_config_schema=lambda domain: None,
)
_module("homeassistant.helpers.typing", ConfigType=dict)
_module("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=Any)


@dataclass
class AreaEntry:
    id: str
    name: str
    aliases: set = field(default_factory=set)


class AreaRegistry:
    def __init__(self):
        self.areas: dict[str, AreaEntry] = {}

    def async_get_area(self, area_id):
        return self.areas.get(area_id)

    def async_list_areas(self):
        return list(self.areas.values())


AREAS = AreaRegistry()
_module("homeassistant.helpers.area_registry", async_get=lambda hass: AREAS, AreaEntry=AreaEntry)


@dataclass
class DeviceEntry:
    id: str
    area_id: str | None = None


class DeviceRegistry:
    def __init__(self):
        self.devices: dict[str, DeviceEntry] = {}

    def async_get(self, device_id):
        return self.devices.get(device_id)


DEVICES = DeviceRegistry()


class DeviceEntryType(Enum):
    SERVICE = "service"


_module(
    "homeassistant.helpers.device_registry",
    async_get=lambda hass: DEVICES,
    async_get_effective_area_id=lambda hass, device: device.area_id,
    DeviceEntryType=DeviceEntryType,
    DeviceInfo=dict,
)


@dataclass
class RegistryEntry:
    entity_id: str
    unique_id: str
    device_id: str | None = None
    area_id: str | None = None
    original_name: str | None = None
    disabled_by: str | None = None

    @property
    def domain(self):
        return self.entity_id.split(".")[0]


class EntityRegistry:
    def __init__(self):
        self.entities: dict[str, RegistryEntry] = {}

    def async_get(self, entity_id):
        return self.entities.get(entity_id)


ENTITIES = EntityRegistry()
_module(
    "homeassistant.helpers.entity_registry",
    async_get=lambda hass: ENTITIES,
    async_entries_for_device=lambda reg, device_id: [
        e for e in reg.entities.values() if e.device_id == device_id
    ],
    RegistryEntry=RegistryEntry,
)


def async_track_point_in_time(hass, action, point_in_time):
    hass.timers.append(point_in_time)
    hass.timer_actions.append(action)

    def unsub():
        if action in hass.timer_actions:
            hass.timer_actions.remove(action)

    return unsub


def async_track_state_change_event(hass, entity_ids, action, job_type=None):
    item = (set([entity_ids] if isinstance(entity_ids, str) else entity_ids), action)
    hass.state_listeners.append(item)
    return lambda: hass.state_listeners.remove(item)


_module(
    "homeassistant.helpers.event",
    async_track_point_in_time=async_track_point_in_time,
    async_track_state_change_event=async_track_state_change_event,
)


def async_at_started(hass, cb):
    hass.started_callbacks.append(cb)
    return lambda: None


_module("homeassistant.helpers.start", async_at_started=async_at_started)


class Store:
    def __init__(self, hass, version, key, *args, **kwargs):
        self.hass, self.key = hass, key

    def __class_getitem__(cls, item):
        return cls

    async def async_load(self):
        import json

        raw = self.hass.stores.get(self.key)
        return None if raw is None else json.loads(raw)

    async def async_save(self, data):
        import json

        if self.hass.stores.get("fail"):
            raise HomeAssistantError("disk full")
        self.hass.stores[self.key] = json.dumps(data)

    async def async_remove(self):
        self.hass.stores.pop(self.key, None)


_module("homeassistant.helpers.storage", Store=Store)


# --- intent -------------------------------------------------------------------
class IntentResponseType(Enum):
    ACTION_DONE = "action_done"
    QUERY_ANSWER = "query_answer"


class IntentResponse:
    def __init__(self, language="en"):
        self.language = language
        self.speech = {}
        self.speech_slots = {}
        self.response_type = IntentResponseType.ACTION_DONE

    def async_set_speech(self, speech, speech_type="plain", extra_data=None):
        self.speech[speech_type] = {"speech": speech, "extra_data": extra_data}

    def async_set_speech_slots(self, slots):
        self.speech_slots = slots


@dataclass
class Intent:
    hass: Any
    platform: str
    intent_type: str
    slots: dict
    text_input: str | None
    language: str = "en"
    device_id: str | None = None
    satellite_id: str | None = None

    def create_response(self):
        return IntentResponse(self.language)


INTENTS: dict[str, Any] = {}


class IntentHandler:
    intent_type: str
    platforms = None
    description = None

    @property
    def slot_schema(self):
        return None

    def async_validate_slots(self, slots):
        schema = self.slot_schema or {}
        out = dict(slots)
        for key, validator in schema.items():
            if key in slots:
                out[key] = {**slots[key], "value": validator(slots[key]["value"])}
        return out


def async_register(hass, handler):
    assert handler.intent_type not in INTENTS, handler.intent_type
    INTENTS[handler.intent_type] = handler


def async_remove(hass, intent_type):
    INTENTS.pop(intent_type, None)


_module(
    "homeassistant.helpers.intent",
    Intent=Intent,
    IntentHandler=IntentHandler,
    IntentResponse=IntentResponse,
    IntentResponseType=IntentResponseType,
    async_register=async_register,
    async_remove=async_remove,
)


# --- llm ----------------------------------------------------------------------
@dataclass
class ToolAnnotations:
    read_only: bool = False
    destructive: bool = True
    idempotent: bool = False
    open_world: bool = True


class IntentTool:
    """Calls the handler the way Home Assistant's IntentTool does."""

    def __init__(self, name, intent_handler, *, title=None, integration=None, annotations=None):
        self.name, self.title, self.integration = name, title, integration
        self.annotations = annotations
        self.handler = intent_handler
        self.description = intent_handler.description
        schema = dict(intent_handler.slot_schema or {})
        schema.pop("preferred_area_id", None)
        self.parameters = schema

    async def async_call(self, hass, tool_args, device_id=None):
        for key in tool_args:
            assert key in self.parameters, f"{self.name} has no parameter {key}"
        slots = {
            k: {"value": v}
            for k, v in tool_args.items()
            if v is not None and not (isinstance(v, str) and not v.strip())
        }
        intent_obj = Intent(hass, "openai_conversation", self.handler.intent_type, slots, None,
                            device_id=device_id)
        return await self.handler.async_handle(intent_obj)


@dataclass
class LLMContext:
    platform: str = "openai_conversation"
    device_id: str | None = None


@dataclass
class LLMTools:
    tools: list
    prompt: str | None = None


_module(
    "homeassistant.helpers.llm",
    LLM_API_ASSIST="assist",
    IntentTool=IntentTool,
    LLMContext=LLMContext,
    ToolAnnotations=ToolAnnotations,
)

# --- util -----------------------------------------------------------------------
_module("homeassistant.util")
_module(
    "homeassistant.util.dt",
    now=_now,
    utcnow=lambda: Clock.now.astimezone(timezone.utc),
    get_default_time_zone=lambda: TZ,
    as_local=lambda d: d.astimezone(TZ),
)


# --- entities -------------------------------------------------------------------
class Entity:
    hass = None
    _attr_name = None

    def __init__(self):
        pass

    @property
    def _on_remove(self):
        if not hasattr(self, "_removers"):
            self._removers = []
        return self._removers

    def async_on_remove(self, func):
        self._on_remove.append(func)

    def async_write_ha_state(self):
        self.writes = getattr(self, "writes", 0) + 1

    async def async_added_to_hass(self):
        pass


class CalendarEntityFeature(IntFlag):
    CREATE_EVENT = 1
    DELETE_EVENT = 2
    UPDATE_EVENT = 4


@dataclass
class CalendarEvent:
    start: Any
    end: Any
    summary: str
    description: str | None = None
    location: str | None = None
    uid: str | None = None
    recurrence_id: str | None = None
    rrule: str | None = None


class CalendarEntity(Entity):
    pass


class SensorDeviceClass(Enum):
    TIMESTAMP = "timestamp"


class SensorEntity(Entity):
    pass


_module("homeassistant.components")
_module(
    "homeassistant.components.calendar",
    CalendarEntity=CalendarEntity,
    CalendarEntityFeature=CalendarEntityFeature,
    CalendarEvent=CalendarEvent,
)
_module("homeassistant.components.sensor", SensorDeviceClass=SensorDeviceClass, SensorEntity=SensorEntity)
_module("homeassistant.components.llm", LLMTools=LLMTools)


class ConfigEntry:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, domain):
        self.hass, self.domain = hass, domain
        self.entry_id = "entry1"
        self.runtime_data = None
        self.entities = []


class ConfigFlow:
    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)

    def async_create_entry(self, title, data):
        return {"type": "create_entry", "title": title, "data": data}

    def async_show_form(self, step_id, **kwargs):
        return {"type": "form", "step_id": step_id}


_module(
    "homeassistant.config_entries",
    ConfigEntry=ConfigEntry,
    ConfigFlow=ConfigFlow,
    ConfigFlowResult=dict,
)
