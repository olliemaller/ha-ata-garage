"""Partial-open presets, named in the ATA app (for example Pet or Parcel)."""

from __future__ import annotations

from aioatagarage import Preset

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity

# A command queued here would not count its age, see cover.py.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One button per preset."""
    coordinator = entry.runtime_data
    async_add_entities(
        AtaPresetButton(coordinator, device_id, preset)
        for device_id, door in coordinator.data.doors.items()
        for preset in door.presets
    )


class AtaPresetButton(AtaDoorEntity, ButtonEntity):
    """Move the door to a preset."""

    def __init__(
        self, coordinator: AtaCoordinator, device_id: str, preset: Preset
    ) -> None:
        super().__init__(coordinator, device_id, f"preset_{preset.command}")
        self._command = preset.command
        self._attr_name = preset.label or f"Preset {preset.command - 4}"

    async def async_press(self) -> None:
        """Run the preset."""
        await self.coordinator.async_run(
            self.coordinator.hub.command(self.device_id, self._command)
        )
