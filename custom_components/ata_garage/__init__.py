"""The ATA Garage integration: ATA Syncro openers through their built-in hub."""

from __future__ import annotations

from dataclasses import replace

from aioatagarage import AtaGarageError, AtaHub, Credentials, read_hub_identity

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_CREDENTIALS, DOMAIN, EVENT_INTERVAL, PLATFORMS
from .coordinator import AtaConfigEntry, AtaCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: AtaConfigEntry) -> bool:
    """Set up one hub and its doors."""
    credentials = Credentials.from_dict(entry.data[CONF_CREDENTIALS])
    if learn := not credentials.hub_fingerprint:
        # Paired before certificates were pinned: pin the one at the configured
        # address, and keep it once the hub there has accepted the pairing.
        try:
            identity = await read_hub_identity(entry.data[CONF_HOST])
        except AtaGarageError as err:
            raise ConfigEntryNotReady(str(err)) from err
        if identity.hub_id != entry.unique_id:
            raise ConfigEntryNotReady("Another device answers at the hub's address")
        credentials = replace(credentials, hub_fingerprint=identity.fingerprint)
    hub = AtaHub(entry.data[CONF_HOST], credentials, async_get_clientsession(hass))
    coordinator = AtaCoordinator(hass, entry, hub)
    await coordinator.async_config_entry_first_refresh()
    if learn:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CREDENTIALS: credentials.as_dict()}
        )
    entry.runtime_data = coordinator

    info = coordinator.data.hub
    hub_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, coordinator.hub_id)},
        connections=(
            {(dr.CONNECTION_NETWORK_MAC, dr.format_mac(info.mac_address))}
            if info and info.mac_address
            else set()
        ),
        manufacturer="ATA",
        model="Smart hub",
        name=(info.name if info and info.name else entry.title),
        serial_number=info.serial_number if info and info.serial_number else None,
        sw_version=info.firmware if info and info.firmware else None,
        configuration_url=None,
    )
    coordinator.hub_device_id = hub_device.id

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(
        async_track_time_interval(
            hass, coordinator.async_drain, EVENT_INTERVAL, cancel_on_shutdown=True
        )
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AtaConfigEntry) -> bool:
    """Unload a hub."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
