"""Tests of the alarm rules, without Home Assistant.

Run from this folder:  python test_engine.py
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "voice_alarms"))

from engine.actions import Where, cancel_alarm, list_alarms, set_alarm  # noqa: E402
from engine.alarms import Alarm, after_ring, due, pick_switches  # noqa: E402
from engine.timeparse import compose, parse  # noqa: E402
from central_europe import at  # noqa: E402

AREAS = {"bedroom": "Bedroom", "kitchen": "Kitchen", "living_room": "Living Room"}
BEDROOM = Where("bedroom", "dev_respeaker", "assist_satellite.respeaker")
KITCHEN = Where("kitchen", "dev_echo", "assist_satellite.atom_echo")
NOWHERE = Where()
SWITCH = "switch.respeaker_xvf3800_assistant_timer_ringing"

fails = 0
passed = 0


def check(label, got, want):
    global fails, passed
    ok = (want in got) if isinstance(want, str) and isinstance(got, str) else got == want
    if ok:
        passed += 1
    else:
        fails += 1
    print(f"{'ok ' if ok else 'FAIL'} {label}: {got!r}" + ("" if ok else f"   wanted {want!r}"))


class Home:
    """Alarms kept the way the integration keeps them."""

    def __init__(self, now):
        self.now = now
        self.alarms: list[Alarm] = []

    def apply(self, outcome):
        self.alarms = [a for a in self.alarms if a.id not in outcome.remove] + outcome.add
        # Stored and read back, as on every change.
        self.alarms = [Alarm.from_dict(a.as_dict()) for a in self.alarms]

    def say(self, sentence, action="set", where=BEDROOM, **kw):
        req = parse(sentence, self.now.date())
        fn = {"set": set_alarm, "cancel": cancel_alarm, "list": list_alarms}[action]
        outcome = fn(self.alarms, req, where, self.now, area_name=AREAS.get, **kw)
        self.apply(outcome)
        return outcome.speech

    def agent(self, action="set", where=BEDROOM, time=None, day=None, every=None, **kw):
        return self.say(compose(time, day, every), action, where, **kw)

    def ring(self, now):
        """Fire the timer: return (alarm, switches) rung, move alarms on."""
        self.now = now
        ring, due_now = due(self.alarms, now)
        ids = {a.id for a in due_now}
        moved = [m for a in due_now if (m := after_ring(a, now)) is not None]
        self.alarms = [a for a in self.alarms if a.id not in ids] + moved
        out = []
        for a in ring:
            on_device = [SWITCH] if a.device_id == "dev_respeaker" else []
            in_area = [SWITCH] if a.area_id == "bedroom" else []
            out.append((a.label, a.satellite, pick_switches(a, on_device, in_area, [SWITCH])))
        return out

    @property
    def next(self):
        return min((a.at for a in self.alarms), default=None)


# --- setting, read back ------------------------------------------------------
NIGHT = at(2026, 12, 22, 21, 0)  # Tuesday 22 December 2026, 9 pm
cases = [
    ("set an alarm for 7 am", "Alarm set for 7 in the morning tomorrow."),
    ("set an alarm for 7", "Alarm set for 7 in the morning tomorrow."),
    ("set an alarm for 10", "Alarm set for 10 tonight."),
    ("set an alarm for 7:30 a.m.", "Alarm set for half past 7 in the morning tomorrow."),
    ("Set an alarm for 6.45am.", "Alarm set for quarter to 7 in the morning tomorrow."),
    ("wake me up at half past six", "Alarm set for half past 6 in the morning tomorrow."),
    ("wake me up at quarter to seven", "Alarm set for quarter to 7 in the morning tomorrow."),
    ("set an alarm for seven forty five", "Alarm set for quarter to 8 in the morning tomorrow."),
    ("set an alarm for six oh five", "Alarm set for 5 past 6 in the morning tomorrow."),
    ("set an alarm for 6:05", "Alarm set for 5 past 6 in the morning tomorrow."),
    ("set an alarm for 06:20", "Alarm set for 20 past 6 in the morning tomorrow."),
    ("set an alarm for 18:45", "Alarm set for quarter to 7 in the evening tomorrow."),
    ("set an alarm for 7 o'clock", "Alarm set for 7 in the morning tomorrow."),
    ("set an alarm for noon", "Alarm set for noon tomorrow."),
    ("set an alarm for midnight", "Alarm set for midnight tomorrow."),
    ("set an alarm for 11 pm", "Alarm set for 11 tonight."),
    ("set an alarm for 10 tonight", "Alarm set for 10 tonight."),
    ("set an alarm for 9 tonight", "That time has already passed."),
    ("set an alarm for tomorrow at 5", "Alarm set for 5 in the morning tomorrow."),
    ("set an alarm for tomorrow at 3", "Alarm set for 3 in the afternoon tomorrow."),
    ("wake me up tomorrow at 6 in the morning", "Alarm set for 6 in the morning tomorrow."),
    ("set an alarm for friday at 8", "Alarm set for 8 in the morning on Friday."),
    ("set an alarm for next monday at 9:15", "Alarm set for quarter past 9 in the morning on Monday."),
    ("set an alarm for january 9th at 8", "Alarm set for 8 in the morning on January 9th."),
    ("set an alarm for the 24th of december at 7:30", "Alarm set for half past 7 in the morning on Thursday."),
    ("set an alarm for december 1st at 7", "Alarm set for 7 in the morning on December 1st."),
    ("set an alarm on the 3rd at 6", "Alarm set for 6 in the morning on January 3rd."),
    ("set an alarm for february 30th at 6", "That time has already passed."),
    ("set an alarm in 20 minutes", "Alarm set for 20 past 9 tonight, 20 minutes from now."),
    ("wake me up in an hour and a half", "Alarm set for half past 10 tonight, an hour and a half from now."),
    ("set an alarm in 2 hours", "Alarm set for 11 tonight, 2 hours from now."),
    ("wake me in half an hour", "Alarm set for half past 9 tonight, 30 minutes from now."),
    ("set an alarm for 7 every weekday", "Alarm set for 7 in the morning on weekdays."),
    ("set an alarm on weekdays at 6:30", "Alarm set for half past 6 in the morning on weekdays."),
    ("set an alarm for 9 at weekends", "Alarm set for 9 in the morning at weekends."),
    ("set an alarm for 8 every day", "Alarm set for 8 in the morning every day."),
    ("set an alarm for 7 every monday and thursday", "Alarm set for 7 in the morning every Monday and Thursday."),
    ("set an alarm for 6 on mondays", "Alarm set for 6 in the morning every Monday."),
    ("set an alarm for 7 called gym", "Alarm set for 7 in the morning tomorrow, called gym."),
    ("set an alarm", "What time should it ring?"),
    ("set an alarm for today at 8", "That time has already passed."),
    ("set an alarm for 25:00", "What time should it ring?"),
    ("set an alarm for 10 to 7", "Alarm set for 10 to 7 in the morning tomorrow."),
    ("set an alarm for half seven", "Alarm set for half past 7 in the morning tomorrow."),
    ("set an alarm for 7:23", "Alarm set for 7:23 in the morning tomorrow."),
    ("set an alarm for 7:35", "Alarm set for 25 to 8 in the morning tomorrow."),
    ("set a 7am alarm", "Alarm set for 7 in the morning tomorrow."),
    ("Set an alarm for 7:00 AM.", "Alarm set for 7 in the morning tomorrow."),
    ("Wake me up at 6:30 tomorrow morning.", "Alarm set for half past 6 in the morning tomorrow."),
    ("Set an alarm for 5:45 a.m. on weekdays.", "Alarm set for quarter to 6 in the morning on weekdays."),
    ("set alarm for 0700", "Alarm set for 7 in the morning tomorrow."),
    ("set an alarm for twenty past seven", "Alarm set for 20 past 7 in the morning tomorrow."),
    ("set an alarm for 7 tomorrow evening", "Alarm set for 7 in the evening tomorrow."),
    ("set an alarm for 2 at night", "Alarm set for 2 in the morning tomorrow."),
    ("wake me up at 10 to 6 on saturday", "Alarm set for 10 to 6 in the morning on Saturday."),
]
for sentence, want in cases:
    check(sentence, Home(NIGHT).say(sentence), want)

# The separate fields the AI agent fills in.
home = Home(NIGHT)
check("agent 07:00 weekdays", home.agent(time="07:00", every="weekdays"), "Alarm set for 7 in the morning on weekdays.")
check("agent friday", home.agent(time="7:30 am", day="friday"), "Alarm set for half past 7 in the morning on Friday.")
check("agent date", home.agent(time="8 am", day="2027-01-05"), "Alarm set for 8 in the morning on January 5th.")
check("agent label", home.agent(time="6:15 am", label="flight"), "called flight")
check("agent every daily", home.agent(time="9:10", every="daily"), "Alarm set for 10 past 9 in the morning every day.")
check("agent every names", home.agent(time="6", every="monday, thursday"), "every Monday and Thursday")
kitchen_named = Where("kitchen", None, "assist_satellite.atom_echo", room_said="Kitchen")
check("agent room", Home(NIGHT).agent(time="10 pm", where=kitchen_named), "Alarm set for 10 tonight in the kitchen.")
check("agent unknown room", Home(NIGHT).agent(time="9 pm", where=Where(room_said="garage", room_found=False)),
      "I don't know a room called garage.")
check("agent past date", Home(NIGHT).agent(time="9 am", day="2026-12-01"), "That time has already passed.")
check("agent bad date", Home(NIGHT).agent(time="9 am", day="2026-02-30"), "That time has already passed.")

# The time of day decides an alarm without am or pm.
for now, sentence, want in [
    (at(2026, 12, 22, 14, 0), "set an alarm for 4", "4 in the afternoon today"),
    (at(2026, 12, 22, 1, 30), "set an alarm for 7", "7 in the morning today"),
    (at(2026, 12, 22, 9, 0), "set an alarm for 11", "11 in the morning today"),
    (at(2026, 12, 22, 23, 50), "set an alarm for 12", "midnight tomorrow"),
]:
    check(f"{now:%H:%M} {sentence}", Home(now).say(sentence), want)

# --- duplicates, list, cancel --------------------------------------------------
home = Home(NIGHT)
home.say("set an alarm for 7 every weekday")
home.say("set an alarm for 9:30 tomorrow")
check("duplicate", home.say("set an alarm for 9:30 am"), "You already have an alarm for half past 9 in the morning tomorrow.")
check("weekday at 7 tomorrow is the same ring", home.say("wake me at 7 tomorrow"), "already have an alarm for 7 in the morning on weekdays")
check("same repeat again", home.say("set an alarm for 7 on weekdays"), "already have")
check("count", len(home.alarms), 2)
check("next", home.next.isoformat(), "2026-12-23T07:00:00+01:00")
check("list", home.say("what alarms do I have", "list"),
      "You have 2 alarms: 7 in the morning on weekdays and half past 9 in the morning tomorrow.")
check("next alarm", home.say("when is my next alarm", "list"), "Your next alarm is 7 in the morning on weekdays.")
check("list filtered", home.say("do I have any alarms for tomorrow at 9:30", "list"), "You have one alarm, for half past 9")
check("list ambiguous hour", home.say("do I have an alarm for 7", "list"), "You have one alarm, for 7 in the morning on weekdays.")
check("list tomorrow", home.say("what alarms do I have tomorrow", "list"), "You have 2 alarms")
check("list friday", home.say("do I have any alarms on friday", "list"), "You have one alarm, for 7 in the morning on weekdays.")
check("list saturday", home.say("do I have any alarms on saturday", "list"), "You don't have any alarms then.")
check("cancel which", home.say("cancel my alarm", "cancel"),
      "You have 2 alarms: 7 in the morning on weekdays and half past 9 in the morning tomorrow. Which one should I cancel?")
check("cancel not found", home.say("cancel my alarm for 8", "cancel"), "I couldn't find that alarm. You have 2: ")
check("cancel by time", home.say("cancel the 9:30 alarm", "cancel"), "Okay, I've cancelled your alarm for half past 9 in the morning tomorrow.")
check("cancel by repeat", home.say("turn off my weekday alarm", "cancel"), "Okay, I've cancelled your alarm for 7 in the morning on weekdays.")
check("none left", home.say("cancel my alarm", "cancel"), "You don't have any alarms set.")
check("empty", home.next, None)
check("list empty", home.say("what alarms do I have", "list"), "You don't have any alarms set.")
home.say("set an alarm for 6")
check("cancel the only one", home.say("cancel my alarm", "cancel"), "Okay, I've cancelled your alarm for 6 in the morning tomorrow.")
home.say("set an alarm for 6")
home.say("set an alarm for 8 on saturday")
home.say("set an alarm in 10 minutes")
check("cancel next", home.say("cancel my next alarm", "cancel"), "Okay, I've cancelled your alarm for 10 past 9 tonight.")
check("don't wake me tomorrow", home.say("don't wake me up tomorrow", "cancel"), "Okay, I've cancelled your alarm for 6 in the morning tomorrow.")
home.say("set an alarm for 6")
check("cancel all", home.say("cancel all alarms", "cancel"), "Okay, I've cancelled both your alarms.")
check("all gone", home.alarms, [])
home.say("set an alarm for 6")
home.say("set an alarm for 7 on friday")
home.say("set an alarm for 8 on saturday")
check("cancel all three", home.agent("cancel", cancel_all=True), "Okay, I've cancelled all 3 alarms.")

# --- skipping days of a repeating alarm ----------------------------------------
home = Home(NIGHT)
home.say("set an alarm for 7 every weekday")
check("skip tomorrow", home.say("don't wake me up tomorrow", "cancel"),
      "Okay, no alarm tomorrow. Your alarm for 7 in the morning on weekdays rings again on Thursday.")
check("skipped next", home.next.isoformat(), "2026-12-24T07:00:00+01:00")
check("skip a later day", home.say("cancel my alarm on monday", "cancel"),
      "Okay, no alarm on Monday. Your alarm for 7 in the morning on weekdays still rings on Thursday.")
check("list shows skip", home.say("what alarms do I have", "list"),
      "You have one alarm, for 7 in the morning on weekdays, except on Monday.")
check("monday is off", home.say("do I have an alarm on monday", "list"), "You don't have any alarms then.")
home.say("set an alarm for 9:30 on thursday")
check("skip both", home.say("cancel my alarms on thursday", "cancel"),
      "Okay, no alarms on Thursday. Your alarm for 7 in the morning on weekdays, except on Monday rings again on Friday.")
check("left", [(a.at.isoformat(), a.days, a.skip) for a in home.alarms],
      [("2026-12-25T07:00:00+01:00", [0, 1, 2, 3, 4], [at(2026, 12, 28, 0, 0).date()])])
# Friday rings, Monday is skipped, Tuesday rings.
home.ring(at(2026, 12, 25, 7, 0, 0, 0))
check("monday skipped", home.next.isoformat(), "2026-12-29T07:00:00+01:00")
check("skip dropped after", home.alarms[0].skip, [])
check("skip the next ring", home.say("skip my next alarm", "cancel"),
      "Okay, no alarm on Tuesday. Your alarm for 7 in the morning on weekdays rings again on Wednesday.")
check("cancel weekday for good", home.say("cancel my 7 am alarm", "cancel"),
      "Okay, I've cancelled your alarm for 7 in the morning on weekdays.")

# --- rooms ---------------------------------------------------------------------
home = Home(NIGHT)
home.say("set an alarm for 7")
home.say("set an alarm for 8", where=KITCHEN)
check("list rooms", home.say("list my alarms", "list"),
      "7 in the morning tomorrow in the bedroom and 8 in the morning tomorrow in the kitchen")
check("same time other room is fine", home.say("set an alarm for 8", where=BEDROOM), "Alarm set for 8")
check("list one room", home.agent("list", where=Where("kitchen", room_said="kitchen")),
      "You have one alarm, for 8 in the morning tomorrow in the kitchen.")
check("cancel two at 8, here first", home.say("cancel the 8 o'clock alarm", "cancel"),
      "Okay, I've cancelled your alarm for 8 in the morning tomorrow in the bedroom.")
check("cancel here first", home.say("cancel my alarm", "cancel"), "Okay, I've cancelled your alarm for 7 in the morning tomorrow")
check("empty room", home.agent("list", where=Where("living_room", room_said="living room")),
      "You don't have any alarms in the living room.")

# --- ringing -------------------------------------------------------------------
home = Home(NIGHT)
home.say("set an alarm for 7 every weekday")
home.say("set an alarm for 8 tomorrow")
home.say("set an alarm for 8 tomorrow", where=KITCHEN)
check("ring 7", home.ring(at(2026, 12, 23, 7, 0, 0, 0)), [("", "assist_satellite.respeaker", [SWITCH])])
check("weekday moved on", sorted(a.at.isoformat() for a in home.alarms),
      ["2026-12-23T08:00:00+01:00", "2026-12-23T08:00:00+01:00", "2026-12-24T07:00:00+01:00"])
check("ring 8 both rooms", home.ring(at(2026, 12, 23, 8, 0, 0, 0)),
      [("", "assist_satellite.respeaker", [SWITCH]), ("", "assist_satellite.atom_echo", [])])
check("one-offs dropped", [a.at.isoformat() for a in home.alarms], ["2026-12-24T07:00:00+01:00"])
home.ring(at(2026, 12, 24, 7, 0, 0, 0))
home.ring(at(2026, 12, 25, 7, 0, 0, 0))
check("skips the weekend", home.next.isoformat(), "2026-12-28T07:00:00+01:00")
check("20 minutes late is skipped", home.ring(at(2026, 12, 28, 7, 20)), [])
check("then moved on", home.next.isoformat(), "2026-12-29T07:00:00+01:00")
check("10 minutes late rings", len(home.ring(at(2026, 12, 29, 7, 10))), 1)
home = Home(at(2026, 12, 29, 20, 0))
home.say("set an alarm in 5 minutes called pizza")
check("label kept", home.ring(at(2026, 12, 29, 20, 5, 0, 0)), [("pizza", "assist_satellite.respeaker", [SWITCH])])
home = Home(at(2026, 12, 29, 20, 0))
check("typed in the app", home.say("set an alarm for 9", where=NOWHERE), "Alarm set for 9 tonight.")
check("rings everywhere", home.ring(at(2026, 12, 29, 21, 0, 0, 0)), [("", None, [SWITCH])])
home = Home(at(2026, 12, 29, 20, 0))
home.say("set an alarm for 9 pm every day")
check("early timer rings nothing", home.ring(at(2026, 12, 29, 20, 59, 0)), [])
check("30 seconds early rings", len(home.ring(at(2026, 12, 29, 20, 59, 45))), 1)
check("and moves to tomorrow", home.next.isoformat(), "2026-12-30T21:00:00+01:00")

# Daylight saving: a daily alarm keeps its clock time across the change.
home = Home(at(2027, 3, 27, 7, 30))
home.say("set an alarm for 7 every day")
check("summer time", home.next.isoformat(), "2027-03-28T07:00:00+02:00")
home.ring(at(2027, 3, 28, 7, 0, 0, 0))
check("still 7", home.next.isoformat(), "2027-03-29T07:00:00+02:00")
home = Home(at(2027, 10, 30, 7, 30))
home.say("set an alarm for 7 every day")
home.ring(at(2027, 10, 31, 7, 0, 0, 0))
check("winter time", home.next.isoformat(), "2027-11-01T07:00:00+01:00")

# Parsing the separate fields.
check("compose", compose("7:30 am", "friday", "weekdays"), "7:30 am friday every weekdays")
check("compose every", compose("7", None, "every day"), "7 every day")

print(f"\n{passed} passed, {fails} failed")
sys.exit(1 if fails else 0)
