"""The garage door."""

from __future__ import annotations

import time
from typing import Any

from aioatagarage import DoorState

try:  # Home Assistant 2026.10 moved its schemas to probatio.
    import probatio as vol
except ImportError:  # pragma: no cover - older Home Assistant
    import voluptuous as vol  # type: ignore[no-redef]

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import (
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, PARAMETERS
from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity

# Not one at a time: Stop must not wait for Open to finish, and a command queued
# here would not count its age. The library sends them one by one, in order.
PARALLEL_UPDATES = 0
SERVICE_SET_TIMING = "set_timing"
SECONDS = vol.All(vol.Coerce(int), vol.Range(min=0, max=65535))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One cover per door."""
    coordinator = entry.runtime_data
    async_add_entities(AtaDoor(coordinator, d) for d in coordinator.data.doors)
    entity_platform.async_get_current_platform().async_register_entity_service(
        SERVICE_SET_TIMING,
        {vol.Optional(name): SECONDS for name in PARAMETERS},
        _async_set_timing,
    )


async def _async_set_timing(door: AtaDoor, call: ServiceCall) -> None:
    """Auto-close moves the door unattended, so a user must be an administrator.

    Automations have no user and may always do it.
    """
    if call.context.user_id:
        user = await door.hass.auth.async_get_user(call.context.user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=call.context)
    await door.async_set_timing(
        **{name: s for name, s in call.data.items() if name in PARAMETERS}
    )


class AtaDoor(AtaDoorEntity, CoverEntity):
    """A garage door. Position is shown while it moves, from the hub's rate."""

    _attr_device_class = CoverDeviceClass.GARAGE
    _attr_name = None

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "door")
        features = (
            CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
        )
        if coordinator.data.doors[device_id].percent_supported:
            features |= CoverEntityFeature.SET_POSITION
        self._attr_supported_features = features

    @property
    def current_cover_position(self) -> int | None:
        """Position now, moved on from the last report by the travel rate."""
        door = self.door
        if door.position < 0:
            return None
        if not door.moving:
            return door.position
        # shortcut: extrapolated only when HA writes state (every change and
        # poll), not on a timer; good enough for a dashboard.
        seen = self.coordinator.data.seen_at.get(self.device_id, time.monotonic())
        moved = door.rate * (time.monotonic() - seen)
        return max(0, min(100, round(door.position + moved)))

    @property
    def is_closed(self) -> bool | None:
        """Closed only when fully down."""
        state = self.door.state
        return None if state is DoorState.UNKNOWN else state is DoorState.CLOSED

    @property
    def is_opening(self) -> bool:
        """Travelling up."""
        return self.door.state is DoorState.OPENING

    @property
    def is_closing(self) -> bool:
        """Travelling down."""
        return self.door.state is DoorState.CLOSING

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open fully."""
        await self.coordinator.async_run(self.coordinator.hub.open(self.device_id))

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close fully."""
        await self.coordinator.async_run(self.coordinator.hub.close(self.device_id))

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop."""
        await self.coordinator.async_run(self.coordinator.hub.stop(self.device_id))

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Go to a position. The opener moves in 5 % steps."""
        percent = 5 * round(int(kwargs[ATTR_POSITION]) / 5)
        await self.coordinator.async_run(
            self.coordinator.hub.set_position(self.device_id, percent)
        )

    async def async_set_timing(self, **kwargs: int) -> None:
        """Write the opener's timing settings (light, auto-close, beam, aux)."""
        if not kwargs:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_timing"
            )
        for name, seconds in kwargs.items():
            await self.coordinator.async_run(
                self.coordinator.hub.set_parameter(self.device_id, name, seconds)
            )
