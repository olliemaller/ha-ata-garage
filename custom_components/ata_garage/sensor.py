"""Door state, what the activity log says, and hub Wi-Fi."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aioatagarage import Activity, DoorState

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .activity import CLOSED, OPENED, OPENING, newest, parse, when
from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity, AtaHubEntity


def _time_of(activity: Activity | None) -> datetime | None:
    return when(activity) if activity else None


def _opened_today(log: tuple[Activity, ...]) -> int:
    midnight = dt_util.start_of_local_day()
    return sum(
        parse(a)[0] in (OPENED, OPENING)
        and (at := when(a)) is not None
        and at >= midnight
        for a in log
    )


@dataclass(frozen=True, kw_only=True)
class AtaLogDescription(SensorEntityDescription):
    """A sensor worked out from a door's activity log, newest entry first."""

    value: Callable[[tuple[Activity, ...]], str | int | datetime | None]


LOG_SENSORS = (
    AtaLogDescription(
        key="last_opened",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda log: _time_of(newest(log, OPENED, OPENING)),
    ),
    AtaLogDescription(
        key="last_closed",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda log: _time_of(newest(log, CLOSED)),
    ),
    AtaLogDescription(
        key="last_used_by",
        value=lambda log: next((by[:255] for a in log if (by := parse(a)[1])), None),
    ),
    AtaLogDescription(
        key="opened_today",
        state_class=SensorStateClass.TOTAL,
        value=_opened_today,
    ),
    AtaLogDescription(
        key="hub_alert",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda log: next((a.text[:255] for a in log if a.is_alert), None),
    ),
)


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
            AtaOpenForSensor(coordinator, device_id),
            *(AtaLogSensor(coordinator, device_id, d) for d in LOG_SENSORS),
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
        at = when(activity)
        return {
            "time": at.isoformat() if at else None,
            "source": activity.source,
            "alert": activity.is_alert,
        }


class AtaLogSensor(AtaDoorEntity, SensorEntity):
    """One reading from the door's activity log."""

    entity_description: AtaLogDescription

    def __init__(
        self,
        coordinator: AtaCoordinator,
        device_id: str,
        description: AtaLogDescription,
    ) -> None:
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def native_value(self) -> str | int | datetime | None:
        """Unknown until the log has been read."""
        log = self.coordinator.data.log.get(self.device_id)
        return None if log is None else self.entity_description.value(log)

    @property
    def last_reset(self) -> datetime | None:
        """Opened today starts again at midnight."""
        if self.entity_description.state_class is SensorStateClass.TOTAL:
            return dt_util.start_of_local_day()
        return None


class AtaOpenForSensor(AtaDoorEntity, SensorEntity):
    """Whole minutes since the door left the closed position, 0 while closed."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "open_for"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "open_for")

    @property
    def native_value(self) -> int | None:
        """Counted on every poll, so up to 30 s behind."""
        since = self.coordinator.data.open_since.get(self.device_id)
        if since is not None:
            return int((dt_util.utcnow() - since).total_seconds() // 60)
        return 0 if self.door.state is DoorState.CLOSED else None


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
