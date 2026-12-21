"""Constants for the ATA Garage integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.const import Platform

DOMAIN = "ata_garage"
LOGGER = logging.getLogger(__package__)

CONF_CREDENTIALS = "credentials"
CONF_ACTIVATION_CODE = "activation_code"
CONF_OPEN_TOO_LONG = "open_too_long"

DEFAULT_OPEN_TOO_LONG = 15
"""Minutes a door may stay open before "Open too long" turns on. 0 turns it off."""
MAX_OPEN_TOO_LONG = 720

POLL_INTERVAL = timedelta(seconds=30)
"""Full read of every door."""
EVENT_INTERVAL = timedelta(seconds=2)
"""Drain of the hub's change queue, so wall-button and remote presses show fast."""
HUB_INFO_INTERVAL = 600.0
"""Seconds between reads of the hub's name, firmware and Wi-Fi signal."""
REDISCOVER_AFTER_FAILURES = 3
"""Failed polls before looking for the hub at a new address."""

PARAMETERS = ("light_time", "auto_close_time", "pe_auto_close_time", "aux_output_time")
"""The opener's timing settings, in seconds (write only: the hub can't read them)."""

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.COVER,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
]
