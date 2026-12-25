"""Entities and commands."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from aioatagarage import (
    AtaAuthError,
    AtaCertificateError,
    AtaCommandError,
    AtaCommandExpiredError,
    AtaConnectionError,
    AtaNotConfirmedError,
)
from freezegun.api import FrozenDateTimeFactory
import pytest

try:  # Home Assistant's own test harness, 2026.11 and later
    from pytest_homeassistant.common import MockConfigEntry, MockUser
except ImportError:  # older Home Assistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.ata_garage.const import DOMAIN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)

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


async def test_set_timing_needs_an_admin(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    hass_admin_user: MockUser,
) -> None:
    async def set_timing(context: Context) -> None:
        await hass.services.async_call(
            DOMAIN,
            "set_timing",
            {"entity_id": "cover.garage", "auto_close_time": 0},
            blocking=True,
            context=context,
        )

    user = MockUser(groups=[await hass.auth.async_get_group("system-users")])
    user.add_to_hass(hass)
    with pytest.raises(Unauthorized):
        await set_timing(Context(user_id=user.id))
    with pytest.raises(UnknownUser):
        await set_timing(Context(user_id="gone"))
    assert fake_hub.calls == []
    await set_timing(Context(user_id=hass_admin_user.id))
    await set_timing(Context())  # an automation
    assert fake_hub.calls == [("set_parameter", (DOOR, "auto_close_time", 0))] * 2


@pytest.mark.parametrize(
    ("method", "domain", "service", "entity"),
    [
        ("command", "button", "press", "button.garage_pet"),
        ("set_auxiliary", "switch", "turn_on", "switch.garage_auxiliary_output"),
    ],
)
async def test_commands_reach_the_library_at_once(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_hub: FakeHub,
    method: str,
    domain: str,
    service: str,
    entity: str,
) -> None:
    """The library limits how long a command waits, so none may queue before it."""
    release = asyncio.Event()
    started: list[str] = []

    async def slow(*_: Any) -> None:
        started.append(method)
        await release.wait()

    setattr(fake_hub, method, slow)
    tasks = [asyncio.create_task(call(hass, domain, service, entity)) for _ in range(2)]
    await asyncio.sleep(0.05)
    assert started == [method] * 2
    release.set()
    await asyncio.gather(*tasks)


async def test_stop_does_not_wait_for_open(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    opened = asyncio.Event()

    async def slow_open(*_: Any) -> None:
        await opened.wait()

    fake_hub.open = slow_open  # type: ignore[attr-defined]
    opening = asyncio.create_task(call(hass, "cover", "open_cover", "cover.garage"))
    await asyncio.sleep(0)
    async with asyncio.timeout(1):
        await call(hass, "cover", "stop_cover", "cover.garage")
    assert fake_hub.calls == [("stop", (DOOR,))]
    opened.set()
    await opening


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (AtaCommandError(5, "locked"), "command_refused"),
        (AtaConnectionError("down"), "command_failed"),
        (AtaCommandExpiredError("late"), "command_expired"),
        (AtaNotConfirmedError("no result"), "command_unconfirmed"),
        (AtaAuthError("no"), "auth_failed"),
        (AtaCertificateError("other"), "certificate_changed"),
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


async def test_diagnostics(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    from custom_components.ata_garage.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    fake_hub.door = make_door(
        raw={
            "deviceId": DOOR,
            "name": "Sam's garage",
            "device": {"position": 0},
            "aux": [{"title": "Sam's cat", "action": {"cmd": 5}}],
            "status": ["Battery low"],
            "log": {"text": "Opened by Sam", "logId": 2},
        }
    )
    await loaded.runtime_data.async_refresh()
    data = await async_get_config_entry_diagnostics(hass, loaded)
    assert data["entry"]["credentials"] == "**REDACTED**"
    assert data["hub"]["mac_address"] == "**REDACTED**"
    assert data["hub"]["name"] == "**REDACTED**"
    assert "Sam" not in str(data)
    door = data["doors"]["door_0"]
    assert door["device"] == {"position": 0}
    assert door["aux"][0]["action"] == {"cmd": 5}
    assert door["status"] == ["Battery low"]
