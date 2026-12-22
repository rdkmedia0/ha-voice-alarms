"""Voice alarms: set, cancel and list alarms by voice, and ring them on satellites."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SENTENCES_MARKER, SERVICE_STOP, STORAGE_KEY, STORAGE_VERSION
from .intent import async_register_intents, async_remove_intents
from .manager import AlarmManager

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.CALENDAR, Platform.SENSOR]

SENTENCES = Path(__file__).parent / "sentences" / "en" / "voice_alarms.yaml"

type VoiceAlarmsConfigEntry = ConfigEntry[AlarmManager]


def _sentences_path(hass: HomeAssistant) -> Path:
    return Path(hass.config.path("custom_sentences", "en", "voice_alarms.yaml"))


def _install_sentences(dest: Path) -> bool:
    """Copy the sentences for the local agent. Return whether the file changed."""
    new = SENTENCES.read_text(encoding="utf-8")
    if dest.exists():
        old = dest.read_text(encoding="utf-8")
        if old == new:
            return False
        if SENTENCES_MARKER not in old:
            _LOGGER.warning(
                "Not replacing %s: it was not installed by Voice alarms", dest
            )
            return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(new, encoding="utf-8")
    return True


def _remove_sentences(dest: Path) -> bool:
    """Delete the sentences file if this integration installed it."""
    if dest.exists() and SENTENCES_MARKER in dest.read_text(encoding="utf-8"):
        dest.unlink()
        return True
    return False


async def _async_reload_conversation(hass: HomeAssistant) -> None:
    """Make the local agent read the sentence files again."""
    if not hass.services.has_service("conversation", "reload"):
        return
    try:
        await hass.services.async_call("conversation", "reload", {}, blocking=True)
    except HomeAssistantError as err:
        _LOGGER.warning("Could not reload the conversation sentences: %s", err)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the stop action."""

    async def async_stop(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await entry.runtime_data.async_stop()

    hass.services.async_register(DOMAIN, SERVICE_STOP, async_stop)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VoiceAlarmsConfigEntry) -> bool:
    """Load the alarms, register the intents and add the entities."""
    manager = AlarmManager(hass)
    await manager.async_setup()
    manager.intent_handlers = async_register_intents(hass, manager)
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    try:
        changed = await hass.async_add_executor_job(
            _install_sentences, _sentences_path(hass)
        )
    except OSError as err:
        _LOGGER.warning("Could not install the alarm sentences: %s", err)
    else:
        if changed:
            await _async_reload_conversation(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VoiceAlarmsConfigEntry) -> bool:
    """Unload the entities, remove the intents and stop the timer."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    async_remove_intents(hass)
    await entry.runtime_data.async_unload()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: VoiceAlarmsConfigEntry) -> None:
    """Delete the alarms and the sentences file when the integration is deleted."""
    try:
        removed = await hass.async_add_executor_job(
            _remove_sentences, _sentences_path(hass)
        )
    except OSError as err:
        _LOGGER.warning("Could not delete the alarm sentences: %s", err)
    else:
        if removed:
            await _async_reload_conversation(hass)
    await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_remove()
