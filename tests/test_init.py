"""Setup, polling, the change queue and failures."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from aioatagarage import Activity, AtaAuthError, AtaConnectionError, DiscoveredHub
from freezegun.api import FrozenDateTimeFactory

try:  # Home Assistant's own test harness, 2026.11 and later
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )
except ImportError:  # older Home Assistant
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )

from custom_components.ata_garage.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .conftest import HUB_ID, FakeHub, make_door


async def test_setup_and_unload(
    hass: HomeAssistant, loaded: MockConfigEntry, device_registry: dr.DeviceRegistry
) -> None:
    hub = next(
        d
        for d in dr.async_entries_for_config_entry(device_registry, loaded.entry_id)
        if (DOMAIN, HUB_ID) in d.identifiers
    )
    assert hub.sw_version == "FW101-123"
    assert hass.states.get("cover.garage").state == "closed"
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED


async def test_setup_without_hub_info(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.info = None
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("sensor.home_wi_fi_signal") is None
    assert hass.states.get("sensor.garage_wi_fi_signal").state == "unknown"


async def test_not_ready(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.fail = AtaConnectionError("down")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_auth_failure_starts_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.fail = AtaAuthError("no")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert flows[0]["context"]["source"] == "reauth"


async def test_change_queue_updates_fast(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_hub.queue = [make_door(position=10, rate=20)]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == "opening"
    assert hass.states.get("sensor.garage_door_state").state == "opening"


async def test_change_queue_errors_are_quiet(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_hub.fail_events = AtaConnectionError("blip")
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == "closed"


async def test_drain_skipped_while_running(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    coordinator._draining = True
    fake_hub.queue = [make_door(position=100)]
    await coordinator.async_drain()
    assert fake_hub.queue


async def test_poll_failure_then_rediscovery(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_hub.fail = AtaConnectionError("down")
    moved = DiscoveredHub(hub_id=HUB_ID, name="Home", ip="192.0.2.99")
    with (
        patch("custom_components.ata_garage.coordinator.find", return_value=moved),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        for _ in range(3):
            freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == STATE_UNAVAILABLE
    assert loaded.data[CONF_HOST] == "192.0.2.99"
    reload.assert_called_once()


async def test_rediscovery_finds_nothing_new(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    with patch(
        "custom_components.ata_garage.coordinator.find", side_effect=OSError("x")
    ):
        await coordinator._rediscover()
    with patch("custom_components.ata_garage.coordinator.find", return_value=None):
        await coordinator._rediscover()
    assert loaded.data[CONF_HOST] == "192.0.2.10"


async def test_hub_info_failure_keeps_doors(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    coordinator._hub_info_at = -10_000.0

    async def broken() -> None:
        raise AtaConnectionError("x")

    fake_hub.hub_info = broken  # type: ignore[method-assign]
    await coordinator.async_refresh()
    assert coordinator.last_update_success


async def test_activity_event(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    fake_hub.door = make_door(
        position=100,
        activity=Activity(text="Beam blocked", log_id=2, time_ms=0, alert=1),
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("event.garage_activity")
    assert state.attributes["event_type"] == "alert"
    assert state.attributes["text"] == "Beam blocked"
    fake_hub.door = make_door(
        position=0, activity=Activity(text="Closed", log_id=3, time_ms=0)
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("event.garage_activity").attributes["event_type"] == (
        "activity"
    )
    activity = hass.states.get("sensor.garage_last_activity")
    assert activity.state == "Closed"
    assert activity.attributes["time"] is None


async def test_door_removed(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data

    async def none() -> dict[str, object]:
        return {}

    fake_hub.doors = none  # type: ignore[method-assign]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == STATE_UNAVAILABLE
