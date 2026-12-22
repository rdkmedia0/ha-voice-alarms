"""Drive the integration through the stand-in Home Assistant in fake_ha.py.

Run from this folder:  python test_integration.py
"""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile

import fake_ha  # noqa: F401  (must come first: installs the stand-in)
from fake_ha import (
    AREAS,
    DEVICES,
    ENTITIES,
    INTENTS,
    AreaEntry,
    Clock,
    ConfigEntry,
    DeviceEntry,
    HomeAssistant,
    Intent,
    LLMContext,
    RegistryEntry,
)
from central_europe import TZ

sys.path.insert(0, str(Path(__file__).parents[1]))

import custom_components.voice_alarms as va  # noqa: E402
from custom_components.voice_alarms import calendar as va_calendar  # noqa: E402,F401
from custom_components.voice_alarms import llm as va_llm  # noqa: E402
from custom_components.voice_alarms import sensor as va_sensor  # noqa: E402,F401
from custom_components.voice_alarms.config_flow import VoiceAlarmsConfigFlow  # noqa: E402
from custom_components.voice_alarms import const  # noqa: E402

RESPEAKER_SWITCH = "switch.respeaker_xvf3800_assistant_timer_ringing"
RESPEAKER_SAT = "assist_satellite.respeaker_xvf3800_assistant"
ECHO_SAT = "assist_satellite.atom_echo_assistant"

passed = fails = 0


def check(label, got, want):
    global passed, fails
    ok = (want in got) if isinstance(want, str) and isinstance(got, str) else got == want
    passed += ok
    fails += not ok
    print(f"{'ok ' if ok else 'FAIL'} {label}: {got!r}" + ("" if ok else f"   wanted {want!r}"))


def speech(response):
    return response.speech["plain"]["speech"]


def at(y, mo, d, h, mi, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=TZ)


async def say(hass, intent_type, text, device="dev_respeaker", satellite=None):
    """The local agent: a matched sentence, as conversation passes it."""
    slots = {"voice_alarms_when": {"value": text, "text": text}}
    device_entry = DEVICES.async_get(device) if device else None
    if device_entry and device_entry.area_id:
        slots["preferred_area_id"] = {"value": device_entry.area_id}
    handler = INTENTS[intent_type]
    return speech(await handler.async_handle(
        Intent(hass, "conversation", intent_type, slots, text, device_id=device, satellite_id=satellite)
    ))


def tool(hass, name):
    tools = va_llm.async_get_tools(hass, LLMContext(), "assist").tools
    return next(t for t in tools if t.name == name)


async def agent(hass, name, device="dev_respeaker", **args):
    """The OpenAI agent: a tool call with separate fields, no sentence."""
    return speech(await tool(hass, name).async_call(hass, args, device_id=device))


async def fire(hass, when):
    """Move the clock and run due timers, as Home Assistant would."""
    Clock.now = when
    for action in list(hass.timer_actions):
        hass.timer_actions.remove(action)
        await action(when)
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def main():
    tmp = tempfile.mkdtemp()
    hass = HomeAssistant(tmp)
    AREAS.areas.update({
        "bedroom": AreaEntry("bedroom", "Bedroom", {"master bedroom"}),
        "kitchen": AreaEntry("kitchen", "Kitchen"),
        "living_room": AreaEntry("living_room", "Living Room"),
    })
    DEVICES.devices.update({
        "dev_respeaker": DeviceEntry("dev_respeaker", "bedroom"),
        "dev_echo": DeviceEntry("dev_echo", "kitchen"),
    })
    for e in [
        RegistryEntry(RESPEAKER_SWITCH, "aa:bb-switch-timer_ringing", "dev_respeaker",
                      original_name="Timer ringing"),
        RegistryEntry(RESPEAKER_SAT, "aa:bb-assist_satellite", "dev_respeaker"),
        RegistryEntry(ECHO_SAT, "cc:dd-assist_satellite", "dev_echo"),
        RegistryEntry("switch.respeaker_xvf3800_assistant_alarm_on", "aa:bb-switch-alarm_on",
                      "dev_respeaker", original_name="Alarm on"),
    ]:
        ENTITIES.entities[e.entity_id] = e
    hass.states.set(RESPEAKER_SWITCH, "off")
    hass.states.set(RESPEAKER_SAT, "idle", {"supported_features": 3})
    hass.states.set(ECHO_SAT, "idle", {"supported_features": 1})

    # --- config flow and setup ---------------------------------------------
    flow = VoiceAlarmsConfigFlow()
    check("flow shows a form", (await flow.async_step_user())["type"], "form")
    check("flow creates", (await flow.async_step_user({}))["title"], "Voice alarms")
    check("setup", await va.async_setup(hass, {}), True)
    entry = ConfigEntry(hass, const.DOMAIN)
    hass.config_entries.entries.append(entry)
    check("setup entry", await va.async_setup_entry(hass, entry), True)
    installed = Path(tmp, "custom_sentences", "en", "voice_alarms.yaml")
    check("sentences installed", installed.read_text(encoding="utf-8").startswith(const.SENTENCES_MARKER), True)
    check("conversation reloaded", ("conversation", "reload", {}) in hass.services.calls, True)
    check("intents", sorted(INTENTS), ["VoiceAlarmCancel", "VoiceAlarmList", "VoiceAlarmSet", "VoiceAlarmStop"])
    calendar, sensor = entry.entities
    manager = entry.runtime_data
    for cb in hass.started_callbacks:
        await cb(hass)
    check("no timer without alarms", hass.timer_actions, [])

    # --- tools for the AI agent ----------------------------------------------
    tools = va_llm.async_get_tools(hass, LLMContext(), "assist")
    check("tool names", [t.name for t in tools.tools],
          ["voice_alarms__set_alarm", "voice_alarms__cancel_alarm", "voice_alarms__list_alarms", "voice_alarms__stop_alarm"])
    check("tools tagged", {t.integration for t in tools.tools}, {"voice_alarms"})
    check("set params", sorted(tool(hass, "voice_alarms__set_alarm").parameters), ["day", "every", "label", "room", "time"])
    check("cancel params", sorted(tool(hass, "voice_alarms__cancel_alarm").parameters), ["all", "day", "every", "room", "time"])
    check("other APIs get none", va_llm.async_get_tools(hass, LLMContext(), "other"), None)
    check("prompt", tools.prompt, "Alarms ring at a clock time")

    # --- the local agent ---------------------------------------------------------
    Clock.now = at(2026, 12, 22, 21, 0)
    check("set", await say(hass, "VoiceAlarmSet", "Set an alarm for 7 a.m. tomorrow called gym."),
          "Alarm set for 7 in the morning tomorrow, called gym.")
    check("stored", len(manager.alarms), 1)
    check("stored on disk", '"label": "gym"' in hass.stores["voice_alarms.alarms"], True)
    check("label without the full stop", manager.alarms[0].label, "gym")
    check("alarm knows its satellite", (manager.alarms[0].device_id, manager.alarms[0].satellite, manager.alarms[0].area_id),
          ("dev_respeaker", RESPEAKER_SAT, "bedroom"))
    check("timer set", hass.timers[-1], at(2026, 12, 23, 7, 0))
    check("sensor", sensor.native_value, at(2026, 12, 23, 7, 0))
    check("sensor attrs", sensor.extra_state_attributes["alarms"][0]["description"],
          "7 in the morning tomorrow in the bedroom, called gym")
    check("room from sentence", await say(hass, "VoiceAlarmSet", "wake me up at 6:30 tomorrow in the kitchen"),
          "Alarm set for half past 6 in the morning tomorrow in the kitchen.")
    kitchen = next(a for a in manager.alarms if a.area_id == "kitchen")
    check("kitchen alarm has no satellite", (kitchen.device_id, kitchen.satellite), (None, None))
    check("alias", await say(hass, "VoiceAlarmList", "what alarms do I have in the master bedroom"),
          "You have one alarm, for 7 in the morning tomorrow in the bedroom, called gym.")
    check("list", await say(hass, "VoiceAlarmList", "what alarms do I have"),
          "You have 2 alarms: half past 6 in the morning tomorrow in the kitchen and 7 in the morning tomorrow in the bedroom, called gym.")

    # --- the AI agent ---------------------------------------------------------------
    check("agent set", await agent(hass, "voice_alarms__set_alarm", time="6:45 am", every="weekdays"),
          "Alarm set for quarter to 7 in the morning on weekdays in the bedroom.")
    check("agent blank fields ignored", await agent(hass, "voice_alarms__list_alarms", day="tomorrow", time=" "),
          "You have 3 alarms")
    check("agent unknown room", await agent(hass, "voice_alarms__set_alarm", time="8", room="garage"),
          "I don't know a room called garage.")
    check("agent skip", await agent(hass, "voice_alarms__cancel_alarm", day="tomorrow", room="bedroom"),
          "Okay, no alarms tomorrow.")
    check("after skip", sorted(a.at for a in manager.alarms), [at(2026, 12, 23, 6, 30), at(2026, 12, 24, 6, 45)])
    check("agent list", await agent(hass, "voice_alarms__list_alarms"),
          "You have 2 alarms: half past 6 in the morning tomorrow in the kitchen and quarter to 7 in the morning on weekdays in the bedroom.")
    check("agent from the kitchen", await agent(hass, "voice_alarms__set_alarm", device="dev_echo", time="7:15", day="friday"),
          "Alarm set for quarter past 7 in the morning on Friday in the kitchen.")
    echo = next(a for a in manager.alarms if a.device_id == "dev_echo")
    check("echo alarm", (echo.satellite, echo.area_id), (ECHO_SAT, "kitchen"))
    check("typed in the app", await agent(hass, "voice_alarms__set_alarm", device=None, time="11 pm"),
          "Alarm set for 11 tonight.")

    # --- ringing ---------------------------------------------------------------------
    check("timer is the soonest", hass.timers[-1], at(2026, 12, 22, 23, 0))
    hass.services.calls.clear()
    await fire(hass, at(2026, 12, 22, 23, 0))
    await settle()
    check("everywhere rings the switch", ("switch", "turn_on", {"entity_id": [RESPEAKER_SWITCH]}) in hass.services.calls, True)
    check("alarm-on switch left alone", any("alarm_on" in str(c) for c in hass.services.calls), False)
    check("ringing event", hass.bus.events[-1][0], "voice_alarms_ringing")
    check("one-off gone", len(manager.alarms), 3)
    check("stop intent", await say(hass, "VoiceAlarmStop", "stop the alarm"), "Okay.")
    check("switch off", hass.states.get(RESPEAKER_SWITCH).state, "off")
    check("stop again", await say(hass, "VoiceAlarmStop", "stop the alarm"), "No alarm is ringing.")

    # Kitchen alarm: no ring switch in the kitchen and no satellite stored, so the
    # kitchen satellite says it, three times.
    fake_ha.const_gap = None
    const.FALLBACK_GAP = 0.05
    import custom_components.voice_alarms.manager as mgr
    mgr.FALLBACK_GAP = 0.05
    hass.services.calls.clear()
    await fire(hass, at(2026, 12, 23, 6, 30))
    await asyncio.sleep(0.3)
    announces = [c for c in hass.services.calls if c[1] == "announce"]
    check("kitchen announced 3 times", len(announces), 3)
    check("kitchen announce text", announces[0][2], {"entity_id": [ECHO_SAT], "message": "It's half past 6. This is your alarm."})
    check("kitchen did not ring the bedroom", any(c[1] == "turn_on" for c in hass.services.calls), False)

    # Friday kitchen alarm from the Echo: woken after the first announce, so it stops.
    hass.services.calls.clear()
    Clock.now = at(2026, 12, 25, 7, 15)
    hass.announce_delay = 0.01
    ring = asyncio.create_task(fire(hass, at(2026, 12, 25, 7, 15)))
    await asyncio.sleep(0.03)
    hass.states.set(ECHO_SAT, "listening", {"supported_features": 1})
    await ring
    await asyncio.sleep(0.2)
    hass.announce_delay = 0
    check("waking the satellite stops it", len([c for c in hass.services.calls if c[1] == "announce"]), 1)
    hass.states.set(ECHO_SAT, "idle", {"supported_features": 1})

    # Weekday alarm: skipped on the 23rd; the clock jumped past the 24th and 25th.
    check("weekday next", [a.at for a in manager.alarms], [at(2026, 12, 28, 6, 45)])
    check("calendar next event", calendar.event.start, at(2026, 12, 28, 6, 45))

    # Restart after missing an alarm by 20 minutes: skipped, then moved on.
    Clock.now = at(2026, 12, 28, 7, 5)
    data = hass.stores["voice_alarms.alarms"]
    await va.async_unload_entry(hass, entry)
    check("intents removed", INTENTS, {})
    hass2 = HomeAssistant(tmp)
    hass2.states = hass.states
    hass2.stores["voice_alarms.alarms"] = data
    entry2 = ConfigEntry(hass2, const.DOMAIN)
    hass2.config_entries.entries.append(entry2)
    await va.async_setup_entry(hass2, entry2)
    check("sentences unchanged: no reload", ("conversation", "reload", {}) in hass2.services.calls, False)
    hass2.states.set(RESPEAKER_SWITCH, "off")
    Clock.now = at(2026, 12, 28, 7, 6)
    for cb in hass2.started_callbacks:
        await cb(hass2)
    await settle()
    m2 = entry2.runtime_data
    check("missed by 21 minutes: not rung", any(c[1] == "turn_on" for c in hass2.services.calls), False)
    check("moved to Tuesday", [a.at for a in m2.alarms], [at(2026, 12, 29, 6, 45)])
    Clock.now = at(2026, 12, 29, 6, 50)
    hass3 = HomeAssistant(tmp)
    hass3.states = hass.states
    hass3.stores["voice_alarms.alarms"] = hass2.stores["voice_alarms.alarms"]
    await va.async_unload_entry(hass2, entry2)
    entry3 = ConfigEntry(hass3, const.DOMAIN)
    hass3.config_entries.entries.append(entry3)
    await va.async_setup_entry(hass3, entry3)
    for cb in hass3.started_callbacks:
        await cb(hass3)
    await settle()
    check("missed by 5 minutes: rings at start", ("switch", "turn_on", {"entity_id": [RESPEAKER_SWITCH]}) in hass3.services.calls, True)
    m3 = entry3.runtime_data
    hass = hass3
    entry = entry3
    calendar, sensor = entry3.entities

    # --- calendar --------------------------------------------------------------------
    Clock.now = at(2026, 12, 29, 12, 0)
    week = await calendar.async_get_events(hass, at(2026, 12, 28, 0, 0), at(2027, 1, 4, 0, 0))
    check("week of weekday rings", [e.start for e in week],
          [at(2026, 12, 30, 6, 45), at(2026, 12, 31, 6, 45), at(2027, 1, 1, 6, 45)])
    check("event fields", (week[0].summary, week[0].location, week[0].rrule, week[0].recurrence_id),
          ("Alarm", "Bedroom", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "20261230"))
    await calendar.async_delete_event(week[1].uid, recurrence_id="20261231")
    week = await calendar.async_get_events(hass, at(2026, 12, 28, 0, 0), at(2027, 1, 4, 0, 0))
    check("one day deleted", [e.start.day for e in week], [30, 1])
    await calendar.async_create_event(dtstart=at(2027, 1, 2, 9, 0), dtend=at(2027, 1, 2, 9, 1),
                                      summary="Brunch", location="kitchen")
    await calendar.async_create_event(dtstart=at(2026, 12, 29, 20, 0), dtend=at(2026, 12, 29, 20, 1),
                                      summary="Alarm", rrule="FREQ=WEEKLY;BYDAY=SA,SU")
    week = await calendar.async_get_events(hass, at(2026, 12, 28, 0, 0), at(2027, 1, 4, 0, 0))
    check("created", [(e.start.day, e.start.hour, e.summary) for e in week],
          [(30, 6, "Alarm"), (1, 6, "Alarm"), (2, 9, "Brunch"), (2, 20, "Alarm"), (3, 20, "Alarm")])
    check("created alarms speak", await say(hass, "VoiceAlarmList", "what alarms do I have on saturday"),
          "You have 2 alarms: 9 in the morning on Saturday in the kitchen, called Brunch and 8 in the evening at weekends.")
    for bad, kwargs in [
        ("all day", dict(dtstart=at(2027, 1, 2, 0, 0).date(), dtend=at(2027, 1, 3, 0, 0).date(), summary="x")),
        ("monthly", dict(dtstart=at(2027, 1, 2, 9, 0), dtend=at(2027, 1, 2, 9, 1), summary="x", rrule="FREQ=MONTHLY")),
        ("until", dict(dtstart=at(2027, 1, 2, 9, 0), dtend=at(2027, 1, 2, 9, 1), summary="x", rrule="FREQ=DAILY;UNTIL=20270201")),
        ("past", dict(dtstart=at(2026, 12, 29, 9, 0), dtend=at(2026, 12, 29, 9, 1), summary="x")),
        ("no room", dict(dtstart=at(2027, 1, 2, 9, 0), dtend=at(2027, 1, 2, 9, 1), summary="x", location="attic")),
    ]:
        try:
            await calendar.async_create_event(**kwargs)
            check(f"refuses {bad}", "accepted", "refused")
        except fake_ha.HomeAssistantError as err:
            check(f"refuses {bad}", str(err)[:30], str(err)[:30])
    weekend = next(a for a in m3.alarms if a.days == [5, 6])
    try:
        await calendar.async_delete_event(weekend.id, recurrence_id="20270103", recurrence_range="THISANDFUTURE")
        check("refuses ending a repeat later", "accepted", "refused")
    except fake_ha.HomeAssistantError:
        check("refuses ending a repeat later", "refused", "refused")
    await calendar.async_delete_event(weekend.id, recurrence_id="20270102", recurrence_range="THISANDFUTURE")
    check("deleted from next ring", any(a.days == [5, 6] for a in m3.alarms), False)

    # --- cancelling, saving failure, removal ----------------------------------------
    check("vague cancel while ringing stops it", await say(hass, "VoiceAlarmCancel", "turn off my alarm"), "Okay.")
    check("ring switch off", hass.states.get(RESPEAKER_SWITCH).state, "off")
    check("alarms kept", len(m3.alarms), 2)
    check("which", await say(hass, "VoiceAlarmCancel", "cancel my alarm", device=None),
          "Which one should I cancel?")
    check("vague cancel from the bedroom picks the bedroom", await say(hass, "VoiceAlarmCancel", "cancel my alarm"),
          "Okay, I've cancelled your alarm for quarter to 7 in the morning on weekdays")
    hass.stores["fail"] = True
    check("save failure", await say(hass, "VoiceAlarmSet", "set an alarm for 8 tomorrow"),
          "Sorry, I couldn't save that.")
    check("nothing kept on failure", len(m3.alarms), 1)
    hass.stores["fail"] = False
    check("cancel all", await agent(hass, "voice_alarms__cancel_alarm", all=True),
          "Okay, I've cancelled your alarm for 9 in the morning on Saturday, called Brunch.")
    check("sensor empty", sensor.native_value, None)
    check("calendar empty", calendar.event, None)

    # Own sentences file is left alone.
    installed.write_text("language: en\nintents: {}\n", encoding="utf-8")
    check("own file kept", va._install_sentences(installed), False)
    installed.write_text(const.SENTENCES_MARKER + "\nold\n", encoding="utf-8")
    check("old copy updated", va._install_sentences(installed), True)
    await va.async_unload_entry(hass, entry)
    await va.async_remove_entry(hass, entry)
    check("removed: sentences", installed.exists(), False)
    check("removed: storage", "voice_alarms.alarms" in hass.stores, False)

    print(f"\n{passed} passed, {fails} failed")


asyncio.run(main())
sys.exit(1 if fails else 0)
