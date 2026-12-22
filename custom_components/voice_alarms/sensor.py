"""A sensor with the time of the next alarm."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .calendar import device_info
from .engine.speech import DAY_NAMES
from .manager import AlarmManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the next alarm sensor."""
    async_add_entities([NextAlarmSensor(entry, entry.runtime_data)])


class NextAlarmSensor(SensorEntity):
    """The time of the next alarm, with every alarm as an attribute."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "next_alarm"
    _unrecorded_attributes = frozenset({"alarms"})

    def __init__(self, entry: ConfigEntry, manager: AlarmManager) -> None:
        """Set up the sensor."""
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_next_alarm"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Update when the alarms change."""
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | None:
        """Return when the next alarm rings."""
        return min((a.at for a in self._manager.alarms), default=None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return every alarm, soonest first."""
        return {
            "alarms": [
                {
                    "id": a.id,
                    "at": a.at.isoformat(),
                    "description": self._manager.describe(a),
                    "days": [DAY_NAMES[d] for d in a.days],
                    "skip": [d.isoformat() for d in a.skip],
                    "label": a.label,
                    "room": self._manager.area_name(a.area_id) if a.area_id else None,
                    "satellite": a.satellite,
                }
                for a in sorted(self._manager.alarms, key=lambda a: a.at)
            ]
        }
