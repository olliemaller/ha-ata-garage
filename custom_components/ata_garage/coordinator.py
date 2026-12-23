"""Keeps every door on one hub up to date."""

from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass, field, replace
from datetime import datetime
import time

from aioatagarage import (
    AtaAuthError,
    AtaCertificateError,
    AtaCommandError,
    AtaCommandExpiredError,
    AtaGarageError,
    AtaHub,
    AtaNotConfirmedError,
    DoorState,
    DoorStatus,
    HubInfo,
    find,
    read_hub_identity,
)

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CERTIFICATE_CHANGED,
    CONF_CREDENTIALS,
    CONF_HUB_FINGERPRINT,
    DOMAIN,
    HUB_INFO_INTERVAL,
    LOGGER,
    POLL_INTERVAL,
    REDISCOVER_AFTER_FAILURES,
)

type AtaConfigEntry = ConfigEntry[AtaCoordinator]

COMMAND_ERRORS: tuple[tuple[type[AtaGarageError], str], ...] = (
    (AtaCommandError, "command_refused"),
    (AtaCommandExpiredError, "command_expired"),
    (AtaNotConfirmedError, "command_unconfirmed"),
    (AtaAuthError, "auth_failed"),
    (AtaCertificateError, "certificate_changed"),
    (AtaGarageError, "command_failed"),
)
"""What to tell the user, first match wins."""


@dataclass(frozen=True, slots=True)
class AtaData:
    """Everything known after an update."""

    doors: dict[str, DoorStatus]
    hub: HubInfo | None = None
    seen_at: dict[str, float] = field(default_factory=dict)
    """time.monotonic() when each door's status arrived (for moving doors)."""
    open_since: dict[str, datetime] = field(default_factory=dict)
    """When each door that isn't closed last left the closed position."""


class AtaCoordinator(DataUpdateCoordinator[AtaData]):
    """Reads every door every 30 s and the hub's change queue every 2 s.

    The hub allows one session per paired user, so this coordinator is the
    only thing that talks to it for this entry.
    """

    config_entry: AtaConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AtaConfigEntry, hub: AtaHub) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.unique_id}",
            update_interval=POLL_INTERVAL,
        )
        self.hub = hub
        self.hub_id = str(entry.unique_id)
        self._hub_info: HubInfo | None = None
        self._hub_info_at = -HUB_INFO_INTERVAL
        self._failures = 0
        self._draining = False

    async def _async_update_data(self) -> AtaData:
        # Doors last, so nothing older can be applied on top of them. What the queue
        # holds by now is in the full read too.
        try:
            await self.hub.events()
        except AtaGarageError as err:
            LOGGER.debug("Change queue unavailable: %s", err)
        try:
            await self._update_hub_info()
            doors = await self.hub.doors()
        except AtaAuthError as err:
            self._close_certificate_question()  # or it blocks pairing again
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except AtaCertificateError as err:
            # Nothing was sent. Something else may just have the hub's old address.
            if not await self._rediscover():
                self.config_entry.async_start_reauth(
                    self.hass, data={CERTIFICATE_CHANGED: True}
                )
            raise UpdateFailed(str(err)) from err
        except AtaGarageError as err:
            self._failures += 1
            # Setup makes a new coordinator for every try, so it can't count.
            if self.data is None or self._failures % REDISCOVER_AFTER_FAILURES == 0:
                await self._rediscover()
            raise UpdateFailed(str(err)) from err
        self._failures = 0
        self._close_certificate_question()
        return self._merge(doors, replace_all=True)

    def _close_certificate_question(self) -> None:
        """The pinned certificate answered, so there is no other one to trust."""
        flows = self.config_entry.async_get_active_flows(
            self.hass, {SOURCE_REAUTH, SOURCE_RECONFIGURE}
        )
        for flow in list(flows):
            if flow.get("step_id") == "certificate":
                self.hass.config_entries.flow.async_abort(flow["flow_id"])

    async def _update_hub_info(self) -> None:
        if time.monotonic() - self._hub_info_at >= HUB_INFO_INTERVAL:
            try:
                self._hub_info = await self.hub.hub_info()
            except AtaGarageError as err:
                LOGGER.debug("Hub info unavailable: %s", err)
            else:
                self._hub_info_at = time.monotonic()

    async def async_drain(self, _now: datetime | None = None) -> None:
        """Apply queued changes (button presses, remotes, door movement)."""
        if self._draining or not self.last_update_success or self.data is None:
            return
        self._draining = True
        try:
            events = await self.hub.events()
        except (AtaAuthError, AtaCertificateError):
            await self.async_request_refresh()  # a full read decides on reauth
            return
        except AtaGarageError as err:
            LOGGER.debug("Change queue unavailable: %s", err)
            return
        finally:
            self._draining = False
        if events:
            self.async_set_updated_data(
                self._merge({e.device_id: e for e in events}, replace_all=False)
            )

    def _merge(self, fresh: dict[str, DoorStatus], *, replace_all: bool) -> AtaData:
        old = self.data
        doors = {} if replace_all or old is None else dict(old.doors)
        seen = {} if old is None else dict(old.seen_at)
        open_since = {} if old is None else dict(old.open_since)
        now = time.monotonic()
        for device_id, door in fresh.items():
            doors[device_id] = door
            seen[device_id] = now
            if door.state is DoorState.CLOSED:
                open_since.pop(device_id, None)
            elif door.state is not DoorState.UNKNOWN:
                open_since.setdefault(device_id, dt_util.utcnow())
        if old is None:
            return AtaData(doors, self._hub_info, seen, open_since)
        return replace(
            old, doors=doors, hub=self._hub_info, seen_at=seen, open_since=open_since
        )

    async def _rediscover(self) -> bool:
        """The hub has no fixed address: look for it by ID and follow it.

        Anyone can answer for the hub, so only its pinned certificate counts.
        """
        entry = self.config_entry
        pin = entry.data[CONF_CREDENTIALS].get(CONF_HUB_FINGERPRINT)
        if not pin:
            return False
        try:
            found = await find(self.hub_id)
            if found is None or found.ip == entry.data[CONF_HOST]:
                return False
            identity = await read_hub_identity(found.ip)
        except (OSError, AtaGarageError) as err:
            LOGGER.debug("Discovery failed: %s", err)
            return False
        if identity.fingerprint != pin:
            LOGGER.warning(
                "Ignored a device at %s that claims to be the hub: "
                "its certificate is a different one",
                found.ip,
            )
            return False
        LOGGER.info("Hub %s moved to %s", self.hub_id, found.ip)
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: found.ip}
        )
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        self._close_certificate_question()
        return True

    async def async_run(self, call: Awaitable[None]) -> None:
        """Run a hub command, turning failures into errors HA can show."""
        try:
            await call
        except AtaGarageError as err:
            if isinstance(
                err, (AtaAuthError, AtaCertificateError, AtaNotConfirmedError)
            ):
                # Show where the door is now, or start reauth if still refused.
                await self.async_request_refresh()
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=next(
                    k for t, k in COMMAND_ERRORS if isinstance(err, t)
                ),
                translation_placeholders={
                    "error": err.message
                    if isinstance(err, AtaCommandError)
                    else str(err)
                },
            ) from err
        await self.async_request_refresh()
