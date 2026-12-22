"""Adds Voice alarms from Settings > Devices & services."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class VoiceAlarmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One step: confirm."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding Voice alarms."""
        if user_input is not None:
            return self.async_create_entry(title="Voice alarms", data={})
        return self.async_show_form(step_id="user")
