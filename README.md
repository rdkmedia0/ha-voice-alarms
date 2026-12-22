<p align="center">
  <img src="https://raw.githubusercontent.com/rdkmedia0/ha-voice-alarms/main/custom_components/voice_alarms/brand/icon.png" alt="Voice alarms logo: an alarm clock with a voice waveform for a face" width="128">
</p>

# Voice alarms for Home Assistant

Assist has timers but no alarms. This integration adds them. You can set, cancel
and list alarms by voice with the local Assist agent or with an AI agent such as
OpenAI. Each alarm rings on the voice satellite you set it on.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=rdkmedia0&repository=ha-voice-alarms&category=integration)

- "Set an alarm for 7", "wake me up at half past six tomorrow", "set an alarm for
  6:45 on weekdays", "wake me up in 20 minutes", "set an alarm for January 9th at 8",
  "set an alarm for 7 called gym", "set an alarm for 7 in the kitchen"
- "What alarms do I have?", "When is my next alarm?", "Do I have an alarm tomorrow?"
- "Cancel my alarm", "cancel the 9:30 alarm", "turn off my weekday alarm", "cancel all alarms"
- "Don't wake me up tomorrow", "skip my next alarm": a repeating alarm skips that day only
- "Stop the alarm"

Alarms are kept by Home Assistant, survive restarts, and appear in a calendar and
a "Next alarm" sensor.

## Requirements

- Home Assistant 2026.12 or later.
- English. The sentences and replies are English only.
- A voice satellite. Best is one whose ESPHome firmware has a **Timer ringing**
  switch, as the reSpeaker XVF3800 ESPHome firmware does. Turning that switch on
  rings the device, the wake word or "stop" ends the ring, and the device's own
  snooze works. Any other satellite that supports announcements speaks the alarm
  instead.

## Install

### HACS

1. HACS > the three-dot menu > **Custom repositories**. Add
   `https://github.com/rdkmedia0/ha-voice-alarms` with type **Integration**.
   The button above does the same.
2. Find **Voice alarms** in HACS, download it, and restart Home Assistant.
3. Settings > Devices & services > **Add integration** > **Voice alarms**.

### By hand

Copy `custom_components/voice_alarms` into `/config/custom_components/`, restart
Home Assistant, then add the integration as in step 3.

### After adding it

- **Local agent:** nothing to do. The integration writes
  `/config/custom_sentences/en/voice_alarms.yaml` and reloads the sentences. The
  file is replaced on updates. To keep your own version, delete its first line.
- **AI agent:** in the agent's options, **Control Home Assistant** must include
  **Assist**. The agent then gets the tools `voice_alarms__set_alarm`,
  `voice_alarms__cancel_alarm`, `voice_alarms__list_alarms` and
  `voice_alarms__stop_alarm`, with a short note telling it when to use them.
- **Satellite firmware with its own alarm clock:** keep that alarm switched off,
  or both ring.

## How it reads times

- An hour with no am or pm is the next time it comes round: at 9 pm, "7" means
  7 tomorrow morning.
- For another day, or a repeating alarm, 5 to 11 means morning and 1 to 4 means
  afternoon.
- It understands "7:30 a.m.", "6.45am", "0700", "18:45", "half past six",
  "quarter to seven", "seven forty five", "noon", "midnight", "in an hour and a
  half", "tonight", weekdays, "every Monday and Thursday", "weekends" and dates.

## Where it rings

- Set on a satellite with a Timer ringing switch: that device rings.
- Set on a satellite without one: a ring switch in the same area rings. If there is
  none, the satellite says "It's 7. This is your alarm." three times, 20 seconds
  apart, and stops when you wake it.
- An area named ("in the kitchen"): the ring switches in that area, else its satellites.
- Set from the app, or from the calendar with no location: every ring switch.
- An alarm with a label is announced first: "Alarm, gym."
- If Home Assistant was off when an alarm was due, the alarm still rings when it
  starts, up to 15 minutes late. After that it is skipped, and repeating alarms
  carry on as normal.

## Entities and actions

| | |
|---|---|
| `calendar.voice_alarms` | Every alarm as a one-minute event. Add an event to add an alarm: Location is the area, the title is the label, Repeat can be daily or weekly with no end date. Deleting one occurrence skips that day. |
| `sensor.voice_alarms_next_alarm` | When the next alarm rings. The `alarms` attribute lists them all. |
| Event `voice_alarms_ringing` | Fired as an alarm rings, for automations such as turning on the lights. Data: `id`, `at`, `label`, `area_id`, `device_id`, `satellite`, `repeating`. |
| Action `voice_alarms.stop` | Stops every alarm that is ringing now. |

Example automation:

```yaml
triggers:
  - trigger: event
    event_type: voice_alarms_ringing
    event_data:
      area_id: bedroom
actions:
  - action: light.turn_on
    target:
      area_id: bedroom
    data:
      brightness_pct: 40
```

## Troubleshooting

To see what it does, add this to `configuration.yaml` and restart:

```yaml
logger:
  logs:
    custom_components.voice_alarms: debug
```

Settings > Voice assistants > your assistant > **Debug** shows which intent a
sentence matched: `VoiceAlarmSet`, `VoiceAlarmCancel`, `VoiceAlarmList` or
`VoiceAlarmStop`.

Deleting the integration deletes its alarms and its sentences file.

## Development

The tests need only Python and PyYAML. Home Assistant is not needed:

```
cd tests
python test_engine.py        # times, days, replies, skipping, ringing rules
python test_sentences.py     # which intent each phrase reaches
python test_integration.py   # the integration's code on a stand-in Home Assistant
```

`custom_components/voice_alarms/engine` holds the parsing and alarm rules, with no
Home Assistant imports.

The logo is drawn by `python scripts/make_brand.py`, which writes the PNGs in
`custom_components/voice_alarms/brand` (Home Assistant shows them from 2026.12)
and `images/icon.svg`. It needs only Python.

## Licence

MIT
