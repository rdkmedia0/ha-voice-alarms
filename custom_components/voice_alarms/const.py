"""Constants for Voice alarms."""

DOMAIN = "voice_alarms"

STORAGE_KEY = "voice_alarms.alarms"
STORAGE_VERSION = 1

EVENT_RINGING = "voice_alarms_ringing"
"""Fired when an alarm rings, for automations such as turning on lights."""

INTENT_SET = "VoiceAlarmSet"
INTENT_CANCEL = "VoiceAlarmCancel"
INTENT_LIST = "VoiceAlarmList"
INTENT_STOP = "VoiceAlarmStop"

SERVICE_STOP = "stop"

RING_SWITCH_SUFFIX = "timer_ringing"
"""The reSpeaker firmware's "Timer ringing" switch: on rings the device, its
wake word or "stop" ends it, and its own snooze works on it."""

FALLBACK_REPEATS = 3
FALLBACK_GAP = 20
"""A satellite with no ring switch hears the alarm spoken this many times,
this many seconds apart, or until someone wakes it."""

AVAILABLE_WAIT = 60
"""Seconds to wait for a ring switch that is unavailable, say just after a restart."""

SENTENCES_MARKER = "# Installed by the Voice alarms integration."
