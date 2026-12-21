"""The opener's light."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """A light for each door whose opener has one."""
    coordinator = entry.runtime_data
    async_add_entities(
        AtaLight(coordinator, device_id)
        for device_id, door in coordinator.data.doors.items()
        if door.light is not None
    )


class AtaLight(AtaDoorEntity, LightEntity):
    """The courtesy light on the opener."""

    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_translation_key = "light"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "light")

    @property
    def is_on(self) -> bool | None:
        """On or off."""
        light = self.door.light
        return None if light is None else light.is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self.coordinator.async_run(
            self.coordinator.hub.set_light(self.device_id, True)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.coordinator.async_run(
            self.coordinator.hub.set_light(self.device_id, False)
        )
