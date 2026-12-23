"""Door state, last activity and hub Wi-Fi."""

from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from aioatagarage import DoorState

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity, AtaHubEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensors for each door and the hub."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [AtaWifiSensor(coordinator)]
    for device_id in coordinator.data.doors:
        entities += [
            AtaStateSensor(coordinator, device_id),
            AtaActivitySensor(coordinator, device_id),
        ]
    async_add_entities(entities)


class AtaStateSensor(AtaDoorEntity, SensorEntity):
    """Open, closed, opening, closing, partly open."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [s.value for s in DoorState]
    _attr_translation_key = "door_state"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "door_state")

    @property
    def native_value(self) -> str:
        """The state."""
        return self.door.state.value


class AtaActivitySensor(AtaDoorEntity, SensorEntity):
    """The hub's own wording of the last thing that happened."""

    _attr_translation_key = "last_activity"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "last_activity")

    @property
    def native_value(self) -> str | None:
        """For example "Closed by Remote control"."""
        activity = self.door.activity
        return activity.text[:255] if activity else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """When, from what, and whether the hub flagged it."""
        activity = self.door.activity
        if activity is None:
            return None
        when = None
        if activity.time_ms:
            with suppress(OSError, OverflowError, ValueError):  # no such date
                when = datetime.fromtimestamp(activity.time_ms / 1000, UTC).isoformat()
        return {
            "time": when,
            "source": activity.source,
            "alert": activity.is_alert,
        }


class AtaWifiSensor(AtaHubEntity, SensorEntity):
    """The hub's Wi-Fi signal, as the hub words it."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "wifi_signal"

    def __init__(self, coordinator: AtaCoordinator) -> None:
        super().__init__(coordinator, "wifi_signal")

    @property
    def native_value(self) -> str | None:
        """For example "Excellent"."""
        hub = self.coordinator.data.hub
        return hub.wifi_signal or None if hub else None
