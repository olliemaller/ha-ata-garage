"""Diagnostics download, secrets and personal details removed."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_CREDENTIALS
from .coordinator import AtaConfigEntry

TO_REDACT = {CONF_HOST, CONF_CREDENTIALS, "mac_address", "ip_address", "serial_number"}
# What people typed in the app (hub, door and preset names) and the last activity,
# which can say who did it.
TO_REDACT |= {"name", "title", "log"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AtaConfigEntry
) -> dict[str, Any]:
    """The entry and what the hub last said about each door."""
    data = entry.runtime_data.data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "hub": async_redact_data(asdict(data.hub), TO_REDACT) if data.hub else None,
        "doors": {
            f"door_{index}": async_redact_data(door.raw, TO_REDACT)
            for index, door in enumerate(data.doors.values())
        },
    }
