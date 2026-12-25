"""Base entities."""

from __future__ import annotations

import inspect
from typing import Any

from aioatagarage import DoorStatus

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AtaCoordinator

# Home Assistant 2026.10 added via_device_id and deprecated via_device;
# older versions only accept via_device.
SUPPORTS_VIA_DEVICE_ID = (
    "via_device_id"
    in inspect.signature(dr.DeviceRegistry.async_get_or_create).parameters
)


class AtaDoorEntity(CoordinatorEntity[AtaCoordinator]):
    """Something belonging to one door."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AtaCoordinator, device_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.device_id = device_id
        hub_id = coordinator.hub_id
        self._attr_unique_id = f"{hub_id}_{device_id}_{key}"
        parent: dict[str, Any]
        if SUPPORTS_VIA_DEVICE_ID:
            parent = {"via_device_id": coordinator.hub_device_id}
        else:  # pragma: no cover - Home Assistant before 2026.10
            parent = {"via_device": (DOMAIN, hub_id)}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub_id}_{device_id}")},
            name=coordinator.data.doors[device_id].name or "Garage door",
            manufacturer="ATA",
            model="Garage door opener",
            **parent,  # type: ignore[typeddict-item,unused-ignore]
        )

    @property
    def door(self) -> DoorStatus:
        """This door's latest status."""
        return self.coordinator.data.doors.get(
            self.device_id, DoorStatus(device_id=self.device_id)
        )

    @property
    def available(self) -> bool:
        """Available while the hub answers and still lists this door."""
        return super().available and self.device_id in self.coordinator.data.doors


class AtaHubEntity(CoordinatorEntity[AtaCoordinator]):
    """Something belonging to the hub itself."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AtaCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.hub_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, coordinator.hub_id)})
