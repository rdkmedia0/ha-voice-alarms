"""Alarm tools for AI conversation agents, such as OpenAI, that use Assist."""

from __future__ import annotations

from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.llm import (
    LLM_API_ASSIST,
    IntentTool,
    LLMContext,
    ToolAnnotations,
)

from .const import DOMAIN

PROMPT = (
    "Alarms ring at a clock time and can repeat; timers count down a duration. "
    "When the user asks for an alarm or to be woken up, use the voice_alarms "
    "tools, even for 'in 20 minutes'. Pass times and days as the user said them. "
    "For 'don't wake me up tomorrow', cancel with day 'tomorrow'."
)

_TOOLS = {
    "set": (
        "set_alarm",
        "Set an alarm",
        ToolAnnotations(read_only=False, destructive=False, idempotent=False, open_world=False),
    ),
    "cancel": (
        "cancel_alarm",
        "Cancel alarms",
        ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False),
    ),
    "list": (
        "list_alarms",
        "List alarms",
        ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False),
    ),
    "stop": (
        "stop_alarm",
        "Stop a ringing alarm",
        ToolAnnotations(read_only=False, destructive=False, idempotent=True, open_world=False),
    ),
}


@callback
def async_get_tools(
    hass: HomeAssistant, llm_context: LLMContext, api_id: str
) -> LLMTools | None:
    """Return the alarm tools for the Assist API."""
    if api_id != LLM_API_ASSIST:
        return None
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        return None
    handlers = entries[0].runtime_data.intent_handlers
    tools = [
        IntentTool(
            f"{DOMAIN}__{name}",
            handlers[key],
            title=title,
            integration=DOMAIN,
            annotations=annotations,
        )
        for key, (name, title, annotations) in _TOOLS.items()
    ]
    return LLMTools(tools=tools, prompt=PROMPT)
