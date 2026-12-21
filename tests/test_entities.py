"""Entities and commands."""

from __future__ import annotations

from datetime import timedelta

from aioatagarage import AtaCommandError, AtaConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest

try:  # Home Assistant's own test harness, 2026.11 and later
    from pytest_homeassistant.common import MockConfigEntry
except ImportError:  # older Home Assistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ata_garage.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import DOOR, FakeHub, make_door


async def call(
    hass: HomeAssistant, domain: str, service: str, entity: str, **data: object
) -> None:
    await hass.services.async_call(
        domain, service, {"entity_id": entity, **data}, blocking=True
    )


async def test_commands(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    await call(hass, "cover", "open_cover", "cover.garage")
    await call(hass, "cover", "close_cover", "cover.garage")
    await call(hass, "cover", "stop_cover", "cover.garage")
    await call(hass, "cover", "set_cover_position", "cover.garage", position=52)
    await call(hass, "light", "turn_on", "light.garage_light")
    await call(hass, "light", "turn_off", "light.garage_light")
    await call(hass, "switch", "turn_on", "switch.garage_auxiliary_output")
    await call(hass, "switch", "turn_off", "switch.garage_remote_lockout")
    await call(hass, "switch", "turn_on", "switch.garage_phone_lockout")
    await call(hass, "button", "press", "button.garage_pet")
    await call(hass, "button", "press", "button.garage_preset_2")
    await call(
        hass, DOMAIN, "set_timing", "cover.garage", auto_close_time=60, light_time=120
    )
    assert fake_hub.calls == [
        ("open", (DOOR,)),
        ("close", (DOOR,)),
        ("stop", (DOOR,)),
        ("set_position", (DOOR, 50)),
        ("set_light", (DOOR, True)),
        ("set_light", (DOOR, False)),
        ("set_auxiliary", (DOOR, True)),
        ("set_remote_lockout", (DOOR, False)),
        ("set_phone_lockout", (DOOR, True)),
        ("command", (DOOR, 5)),
        ("command", (DOOR, 6)),
        ("set_parameter", (DOOR, "auto_close_time", 60)),
        ("set_parameter", (DOOR, "light_time", 120)),
    ]


async def test_set_timing_needs_a_value(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    with pytest.raises(ServiceValidationError):
        await call(hass, DOMAIN, "set_timing", "cover.garage")


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (AtaCommandError(5, "locked"), "command_refused"),
        (AtaConnectionError("down"), "command_failed"),
    ],
)
async def test_command_errors(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    error: Exception,
    key: str,
) -> None:
    fake_hub.fail_command = error
    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "cover", "open_cover", "cover.garage")
    assert raised.value.translation_key == key


async def test_states(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    assert hass.states.get("sensor.garage_door_state").state == "closed"
    assert hass.states.get("sensor.garage_last_activity").attributes["source"] == 0
    assert hass.states.get("binary_sensor.garage_problem").state == "off"
    assert hass.states.get("sensor.home_wi_fi_signal").state == "Excellent"

    fake_hub.door = make_door(position=40, status_messages=("Battery low",))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    cover = hass.states.get("cover.garage")
    assert cover.state == "open"
    assert cover.attributes["current_position"] == 40
    problem = hass.states.get("binary_sensor.garage_problem")
    assert problem.state == "on"
    assert problem.attributes["messages"] == ["Battery low"]

    fake_hub.door = make_door(position=40, rate=-10)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").state == "closing"

    fake_hub.door = make_door(position=-1, light=None)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    cover = hass.states.get("cover.garage")
    assert cover.state == "unknown"
    assert "current_position" not in cover.attributes
    assert hass.states.get("light.garage_light").state == "unknown"


async def test_no_position_support(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub
) -> None:
    fake_hub.door = make_door(
        percent_supported=False,
        light=None,
        auxiliary=None,
        remote_lockout=None,
        phone_lockout=None,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("cover.garage").attributes["supported_features"] == 11
    assert hass.states.get("light.garage_light") is None
    assert hass.states.get("switch.garage_phone_lockout") is None


async def test_open_too_long(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    freezer: FrozenDateTimeFactory,
) -> None:
    coordinator = loaded.runtime_data
    fake_hub.door = make_door(position=100)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    sensor = hass.states.get("binary_sensor.garage_open_too_long")
    assert sensor.state == "off"
    assert sensor.attributes["open_since"] is not None

    freezer.tick(timedelta(minutes=16))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.garage_open_too_long").state == "on"

    hass.config_entries.async_update_entry(loaded, options={"open_too_long": 0})
    await hass.async_block_till_done()
    coordinator = loaded.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.garage_open_too_long").state == "off"

    fake_hub.door = make_door(position=0)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    sensor = hass.states.get("binary_sensor.garage_open_too_long")
    assert sensor.attributes["open_since"] is None


async def test_moving_position_extrapolates(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    coordinator = loaded.runtime_data
    fake_hub.door = make_door(position=20, rate=10)
    await coordinator.async_refresh()
    seen = coordinator.data.seen_at[DOOR]
    coordinator.data.seen_at[DOOR] = seen - 3
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    position = hass.states.get("cover.garage").attributes["current_position"]
    assert 49 <= position <= 51


async def test_diagnostics(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    from custom_components.ata_garage.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    data = await async_get_config_entry_diagnostics(hass, loaded)
    assert data["entry"]["credentials"] == "**REDACTED**"
    assert data["hub"]["mac_address"] == "**REDACTED**"
    assert data["doors"]["door_0"] == {"deviceId": DOOR}
