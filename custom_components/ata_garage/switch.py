"""Auxiliary output and the two lockouts."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from aioatagarage import AtaHub, DoorStatus, Toggle

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity

# A command queued here would not count its age, see cover.py.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AtaSwitchDescription(SwitchEntityDescription):
    """How to read and set one toggle."""

    get: Callable[[DoorStatus], Toggle | None]
    set: Callable[[AtaHub, str, bool], Awaitable[None]]


SWITCHES = (
    AtaSwitchDescription(
        key="auxiliary",
        translation_key="auxiliary",
        get=lambda d: d.auxiliary,
        set=lambda hub, i, on: hub.set_auxiliary(i, on),
    ),
    AtaSwitchDescription(
        key="remote_lockout",
        translation_key="remote_lockout",
        entity_category=EntityCategory.CONFIG,
        get=lambda d: d.remote_lockout,
        set=lambda hub, i, on: hub.set_remote_lockout(i, on),
    ),
    AtaSwitchDescription(
        key="phone_lockout",
        translation_key="phone_lockout",
        entity_category=EntityCategory.CONFIG,
        get=lambda d: d.phone_lockout,
        set=lambda hub, i, on: hub.set_phone_lockout(i, on),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The toggles each door offers."""
    coordinator = entry.runtime_data
    async_add_entities(
        AtaSwitch(coordinator, device_id, description)
        for device_id, door in coordinator.data.doors.items()
        for description in SWITCHES
        if description.get(door) is not None
    )


class AtaSwitch(AtaDoorEntity, SwitchEntity):
    """One toggle."""

    entity_description: AtaSwitchDescription

    def __init__(
        self,
        coordinator: AtaCoordinator,
        device_id: str,
        description: AtaSwitchDescription,
    ) -> None:
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """On or off."""
        toggle = self.entity_description.get(self.door)
        return None if toggle is None else toggle.is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._set(False)

    async def _set(self, on: bool) -> None:
        hub = self.coordinator.hub
        await self.coordinator.async_run(
            self.entity_description.set(hub, self.device_id, on)
        )
