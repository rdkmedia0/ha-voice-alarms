"""Check which intent the installed sentences send phrases to.

A small stand-in for hassil, the matcher Home Assistant uses: it turns each
template into a regular expression. Run from this folder:
python test_sentences.py
"""

from pathlib import Path
import re
import sys

import yaml

FILE = (
    Path(__file__).parents[1]
    / "custom_components" / "voice_alarms" / "sentences" / "en" / "voice_alarms.yaml"
)
data = yaml.safe_load(FILE.read_text(encoding="utf-8"))
rules = data.get("expansion_rules", {})


def to_regex(template: str) -> str:
    """Turn a hassil template into a regular expression."""
    for _ in range(5):
        template = re.sub(r"<(\w+)>", lambda m: f"({rules[m.group(1)]})", template)
    out = []
    for ch in template:
        if ch == "[":
            out.append("(?:")
        elif ch == "]":
            out.append(")?")
        elif ch == "(":
            out.append("(?:")
        elif ch == ")":
            out.append(")")
        elif ch == "|":
            out.append("|")
        elif ch == " ":
            out.append(" *")
        else:
            out.append(re.escape(ch))
    regex = "".join(out)
    regex = re.sub(r"\\\{\w+\\\}", "(.+)", regex)
    return "^" + regex + "$"


matchers = [
    (name, re.compile(to_regex(s), re.IGNORECASE))
    for name, intent in data["intents"].items()
    for block in intent["data"]
    for s in block["sentences"]
]


def normalize(text: str) -> str:
    """Lower case, punctuation off the ends and between words, as hassil does."""
    text = text.lower().strip()
    text = re.sub(r"[.,!?;]+(\s|$)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def intent_of(text: str) -> str | None:
    norm = normalize(text)
    for name, regex in matchers:
        if regex.match(norm):
            return name
    return None


CASES = {
    "VoiceAlarmSet": [
        "set an alarm for 7 am", "Set an alarm for 6.45am.", "set alarm for 0700",
        "wake me up at half past six", "Wake me up at 6:30 tomorrow morning.",
        "set an alarm in 20 minutes", "set a 7am alarm", "set an alarm",
        "set an alarm for 7 every weekday", "create an alarm for tomorrow at 5",
        "set an alarm for 7 called gym", "wake me in half an hour",
        "set an alarm for 7 in the kitchen", "set me an alarm for 6",
        "I need to wake up at 6 tomorrow", "alarm for 7:30", "set a wake up call for 6",
        "set an alarm clock for 8 on saturday", "set an alarm on weekdays at 6:30",
    ],
    "VoiceAlarmCancel": [
        "cancel my alarm", "cancel all alarms", "cancel all my alarms", "delete the alarm",
        "turn off my alarm", "cancel my next alarm", "cancel the 9:30 alarm",
        "cancel my alarm for 8", "turn off my weekday alarm", "don't wake me up tomorrow",
        "Don't wake me up tomorrow.", "do not wake me on saturday", "dont wake me up tomorrow",
        "cancel my alarms on thursday", "skip my next alarm", "skip my alarm tomorrow",
        "no alarm tomorrow", "remove the alarm in the kitchen", "get rid of my alarms",
        "cancel my 7 am alarm", "don't set an alarm for tomorrow",
    ],
    "VoiceAlarmList": [
        "what alarms do I have", "what alarms do I have tomorrow", "when is my next alarm",
        "list my alarms", "do I have any alarms on saturday", "do I have an alarm for 7",
        "what time is my alarm", "what time is my alarm set for", "what are my alarms",
        "show me my alarms", "is there an alarm tomorrow", "what alarms are set",
        "when does my alarm go off", "are there any alarms set for tomorrow",
        "do I have any alarms", "have I got any alarms tomorrow",
    ],
    "VoiceAlarmStop": ["stop the alarm", "stop alarm", "silence the alarm", "dismiss alarm"],
    None: [
        "stop", "stop the music", "what time is it", "set a timer for 5 minutes",
        "turn off the kitchen light", "start a timer", "cancel the timer",
    ],
}

fails = 0
for want, sentences in CASES.items():
    for sentence in sentences:
        got = intent_of(sentence)
        ok = got == want
        fails += not ok
        if not ok:
            print(f"FAIL {sentence!r}: {got}  wanted {want}")
total = sum(len(v) for v in CASES.values())
print(f"{total - fails} of {total} sentences go to the right intent")
sys.exit(1 if fails else 0)
