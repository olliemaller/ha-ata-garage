"""Problems: warnings from the hub, and a door left open too long."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_OPEN_TOO_LONG, DEFAULT_OPEN_TOO_LONG
from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Two problem sensors per door."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = []
    for device_id in coordinator.data.doors:
        entities += [
            AtaProblemSensor(coordinator, device_id),
            AtaOpenTooLongSensor(coordinator, device_id),
        ]
    async_add_entities(entities)


class AtaProblemSensor(AtaDoorEntity, BinarySensorEntity):
    """On while the hub lists a warning for the door (battery, beam, fault).

    The hub's wording is passed through in the `messages` attribute; its
    exact codes aren't published, so nothing is guessed.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "problem"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "problem")

    @property
    def is_on(self) -> bool:
        """Any warning."""
        return bool(self.door.status_messages)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The warnings as the hub words them."""
        return {"messages": list(self.door.status_messages)}


class AtaOpenTooLongSensor(AtaDoorEntity, BinarySensorEntity):
    """On once the door has been open longer than the configured minutes."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "open_too_long"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "open_too_long")

    @property
    def is_on(self) -> bool:
        """Open past the limit (checked on every poll, so within 30 s)."""
        minutes = int(
            self.coordinator.config_entry.options.get(
                CONF_OPEN_TOO_LONG, DEFAULT_OPEN_TOO_LONG
            )
        )
        since = self.coordinator.data.open_since.get(self.device_id)
        if not minutes or since is None:
            return False
        return dt_util.utcnow() - since >= timedelta(minutes=minutes)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """When the door opened."""
        since = self.coordinator.data.open_since.get(self.device_id)
        return {"open_since": since.isoformat() if since else None}
