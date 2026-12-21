"""Base entities."""

from __future__ import annotations

from aioatagarage import DoorStatus

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AtaCoordinator


class AtaDoorEntity(CoordinatorEntity[AtaCoordinator]):
    """Something belonging to one door."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AtaCoordinator, device_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.device_id = device_id
        hub_id = coordinator.hub_id
        self._attr_unique_id = f"{hub_id}_{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub_id}_{device_id}")},
            name=coordinator.data.doors[device_id].name or "Garage door",
            manufacturer="ATA",
            model="Garage door opener",
            via_device=(DOMAIN, hub_id),  # type: ignore[call-arg,typeddict-unknown-key,unused-ignore]  # renamed via_device_id in 2026, old key works until 2027.8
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
