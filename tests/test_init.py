"""Setup, polling, the change queue and failures."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from aioatagarage import (
    Activity,
    AtaAuthError,
    AtaCertificateError,
    AtaConnectionError,
    DiscoveredHub,
    HubIdentity,
)
from freezegun.api import FrozenDateTimeFactory
import pytest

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

from custom_components.ata_garage.const import (
    CERTIFICATE_CHANGED,
    CONF_CREDENTIALS,
    CONF_HUB_FINGERPRINT,
    DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_state_change_event

from .conftest import CREDS, DOOR, HOST, HUB_ID, PIN, FakeHub, make_door

INTEGRATION = "custom_components.ata_garage"
NEW_HOST = "192.0.2.99"


@pytest.fixture
def moved() -> Generator[AsyncMock]:
    """A discovery answer from NEW_HOST; yields what its certificate says."""
    answer = DiscoveredHub(hub_id=HUB_ID, name="Home", ip=NEW_HOST)
    with (
        patch(f"{INTEGRATION}.coordinator.find", return_value=answer),
        patch(
            f"{INTEGRATION}.coordinator.read_hub_identity",
            AsyncMock(return_value=HubIdentity(hub_id=HUB_ID, fingerprint=PIN)),
        ) as identity,
    ):
        yield identity


def reauth_steps(hass: HomeAssistant) -> list[str]:
    return [f["step_id"] for f in hass.config_entries.flow.async_progress()]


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
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    moved.side_effect = AtaConnectionError("down")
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
    moved: AsyncMock,
) -> None:
    fake_hub.fail = AtaConnectionError("down")
    moved.side_effect = AtaConnectionError("still starting")
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        for _ in range(3):
            freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
        assert loaded.data[CONF_HOST] == HOST
        # It keeps looking: the hub may take a while to come back.
        moved.side_effect = None
        for _ in range(3):
            freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == STATE_UNAVAILABLE
    assert loaded.data[CONF_HOST] == NEW_HOST
    reload.assert_called_once()


async def test_rediscovery_ignores_an_impostor(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    moved: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    assert not await loaded.runtime_data._rediscover()
    assert loaded.data[CONF_HOST] == HOST
    assert "claims to be the hub" in caplog.text


async def test_rediscovery_during_setup(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    fake_hub.fail = AtaConnectionError("down")
    original = fake_hub.doors

    async def doors() -> dict[str, object]:
        if entry.data[CONF_HOST] == NEW_HOST:
            fake_hub.fail = None
        return await original()  # type: ignore[return-value]

    fake_hub.doors = doors  # type: ignore[method-assign, assignment]
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data[CONF_HOST] == NEW_HOST
    assert entry.state is ConfigEntryState.LOADED


@pytest.fixture
def unpinned(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Paired by a version that didn't pin the certificate."""
    creds = CREDS.as_dict()
    del creds[CONF_HUB_FINGERPRINT]
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_CREDENTIALS: creds}
    )
    return entry


async def test_old_pairing_learns_the_certificate(
    hass: HomeAssistant, unpinned: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    with patch(
        f"{INTEGRATION}.read_hub_identity",
        AsyncMock(side_effect=AtaConnectionError("down")),
    ) as identity:
        # Unreachable, or not accepted: nothing is learnt and no answer followed.
        await hass.config_entries.async_setup(unpinned.entry_id)
        assert unpinned.state is ConfigEntryState.SETUP_RETRY
        identity.side_effect = None
        identity.return_value = HubIdentity(hub_id="OTHER", fingerprint=PIN)
        await hass.config_entries.async_reload(unpinned.entry_id)
        assert unpinned.state is ConfigEntryState.SETUP_RETRY
        assert fake_hub.reads == []
        identity.return_value = HubIdentity(hub_id=HUB_ID, fingerprint=PIN)
        fake_hub.fail = AtaConnectionError("down")
        await hass.config_entries.async_reload(unpinned.entry_id)
        assert unpinned.state is ConfigEntryState.SETUP_RETRY
        assert CONF_HUB_FINGERPRINT not in unpinned.data[CONF_CREDENTIALS]
        assert unpinned.data[CONF_HOST] == HOST

        fake_hub.fail = None
        await hass.config_entries.async_reload(unpinned.entry_id)
        await hass.async_block_till_done()
    assert unpinned.state is ConfigEntryState.LOADED
    identity.assert_awaited_with(HOST)
    assert unpinned.data[CONF_CREDENTIALS] == CREDS.as_dict()


async def test_changed_certificate_asks_the_user(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    fake_hub.fail = AtaCertificateError("other")
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["certificate"]
    assert hass.states.get("cover.garage").state == STATE_UNAVAILABLE
    # Polling goes on, so it recovers if the hub's own certificate returns.
    fake_hub.fail = None
    await loaded.runtime_data.async_refresh()
    assert hass.states.get("cover.garage").state == "closed"


async def test_certificate_question_goes_when_the_hub_is_back(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    """It would trust whatever has the old address, long after the hub was found."""
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    fake_hub.fail = AtaCertificateError("other")
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["certificate"]
    fake_hub.fail = None
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == []


async def test_certificate_question_makes_way_for_pairing_again(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    """Only the hub with the pinned certificate is asked, so a refusal is its own."""
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    fake_hub.fail = AtaCertificateError("other")
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["certificate"]
    fake_hub.fail = AtaAuthError("no")
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["reauth_confirm"]


@pytest.mark.parametrize("source", ["reauth", "reconfigure"])
async def test_hub_answers_while_a_certificate_is_being_trusted(
    hass: HomeAssistant, loaded: MockConfigEntry, source: str
) -> None:
    other = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    before = dict(loaded.data)

    async def read(_host: str) -> HubIdentity:
        await loaded.runtime_data.async_refresh()
        return other

    flows = hass.config_entries.flow
    with patch(
        "custom_components.ata_garage.config_flow.read_hub_identity",
        AsyncMock(return_value=other),
    ) as identity:
        if source == "reauth":
            flow = await loaded.start_reauth_flow(
                hass, data={CERTIFICATE_CHANGED: True}
            )
        else:
            flow = await loaded.start_reconfigure_flow(hass)
            flow = await flows.async_configure(flow["flow_id"], {CONF_HOST: NEW_HOST})
        assert flow["step_id"] == "certificate"
        identity.side_effect = read
        result = await flows.async_configure(flow["flow_id"], {})
    assert result["reason"] == "certificate_not_needed"
    assert dict(loaded.data) == before


async def test_change_address_asks_the_hub_before_trusting_another(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    before = dict(loaded.data)
    flows = hass.config_entries.flow
    with patch(
        "custom_components.ata_garage.config_flow.read_hub_identity",
        AsyncMock(return_value=HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)),
    ):
        flow = await loaded.start_reconfigure_flow(hass)
        flow = await flows.async_configure(flow["flow_id"], {CONF_HOST: NEW_HOST})
        assert flow["step_id"] == "certificate"
        result = await flows.async_configure(flow["flow_id"], {})
    assert result["reason"] == "certificate_not_needed"
    assert dict(loaded.data) == before


async def test_change_address_of_a_replaced_hub(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.fail = AtaConnectionError("gone")
    flows = hass.config_entries.flow
    with (
        patch(f"{INTEGRATION}.coordinator.find", return_value=None),
        patch(
            "custom_components.ata_garage.config_flow.read_hub_identity",
            AsyncMock(return_value=HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)),
        ),
    ):
        flow = await loaded.start_reconfigure_flow(hass)
        flow = await flows.async_configure(flow["flow_id"], {CONF_HOST: NEW_HOST})
        result = await flows.async_configure(flow["flow_id"], {})
    assert result["reason"] == "certificate_trusted"
    assert loaded.data[CONF_HOST] == NEW_HOST


async def test_certificate_question_goes_when_the_hub_is_found(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint="cd" * 32)
    fake_hub.fail = AtaCertificateError("other")
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["certificate"]
    moved.return_value = HubIdentity(hub_id=HUB_ID, fingerprint=PIN)
    with patch.object(hass.config_entries, "async_schedule_reload"):
        await loaded.runtime_data.async_refresh()
    assert loaded.data[CONF_HOST] == NEW_HOST
    assert reauth_steps(hass) == []


async def test_good_read_leaves_pairing_alone(
    hass: HomeAssistant, loaded: MockConfigEntry
) -> None:
    loaded.async_start_reauth(hass)
    await hass.async_block_till_done()
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["reauth_confirm"]


async def test_other_device_took_the_old_address(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, moved: AsyncMock
) -> None:
    fake_hub.fail = AtaCertificateError("other")
    with patch.object(hass.config_entries, "async_schedule_reload"):
        await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert loaded.data[CONF_HOST] == NEW_HOST
    assert reauth_steps(hass) == []


@pytest.mark.parametrize("source", ["queue", "command"])
async def test_refusal_outside_a_poll_starts_reauth(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub, source: str
) -> None:
    fake_hub.fail = fake_hub.fail_events = AtaAuthError("no")
    fake_hub.fail_command = AtaAuthError("no")
    if source == "queue":
        await loaded.runtime_data.async_drain()
    else:
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "cover", "open_cover", {"entity_id": "cover.garage"}, blocking=True
            )
    await hass.async_block_till_done()
    assert reauth_steps(hass) == ["reauth_confirm"]


async def test_poll_reads_doors_last(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    """An event queued before the full read can't replace what it says."""
    coordinator = loaded.runtime_data
    coordinator._hub_info_at = -10_000.0
    fake_hub.reads.clear()
    fake_hub.queue = [make_door(position=20, rate=10)]
    fake_hub.door = make_door(position=100)
    await coordinator.async_refresh()
    assert fake_hub.reads == ["events", "hub_info", "doors"]
    await coordinator.async_drain()
    assert coordinator.data.doors[DOOR].position == 100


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
    assert loaded.data[CONF_HOST] == HOST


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


async def test_activity_with_an_impossible_time(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.door = make_door(
        position=100, activity=Activity(text="Opened", log_id=2, time_ms=10**18)
    )
    await loaded.runtime_data.async_refresh()
    await hass.async_block_till_done()
    activity = hass.states.get("sensor.garage_last_activity")
    assert activity.state == "Opened"
    assert activity.attributes["time"] is None


async def test_old_activity_does_not_fire_again(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fired: list[str] = []
    async_unsub = async_track_state_change_event(
        hass,
        "event.garage_activity",
        lambda event: fired.append(event.data["new_state"].attributes.get("text")),
    )
    opened = Activity(text="Opened", log_id=2, time_ms=0)
    closed = replace(opened, text="Closed", log_id=3)
    for activity in (opened, closed, opened, closed):
        fake_hub.door = make_door(activity=activity)
        await loaded.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert fired == ["Opened", "Closed"]
    async_unsub()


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
