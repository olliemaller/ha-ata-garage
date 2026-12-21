"""Diagnostics download, secrets removed."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_CREDENTIALS
from .coordinator import AtaConfigEntry

TO_REDACT = {CONF_HOST, CONF_CREDENTIALS, "mac_address", "ip_address", "serial_number"}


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
            f"door_{index}": door.raw for index, door in enumerate(data.doors.values())
        },
    }
