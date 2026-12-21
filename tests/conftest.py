"""Fixtures: a fake hub in place of aioatagarage.AtaHub."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

from aioatagarage import (
    Activity,
    AtaGarageError,
    Credentials,
    DoorStatus,
    HubInfo,
    Preset,
    Toggle,
)
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ata_garage.const import CONF_CREDENTIALS, DOMAIN
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

HUB_ID = "TESTHUB01"
HOST = "192.0.2.10"
DOOR = "door1"

CREDS = Credentials(
    hub_id=HUB_ID,
    phone_id="phone",
    phone_password="pp",
    control_secret="cs",
    user_password="up",
    devices=(DOOR,),
)


def make_door(position: int = 0, rate: float = 0, **kw: Any) -> DoorStatus:
    base: dict[str, Any] = {
        "device_id": DOOR,
        "name": "Garage",
        "position": position,
        "rate": rate,
        "presets": (Preset(command=5, label="Pet"), Preset(command=6, label="")),
        "light": Toggle(command=16, is_on=False),
        "auxiliary": Toggle(command=18, is_on=False),
        "remote_lockout": Toggle(command=20, is_on=False),
        "phone_lockout": Toggle(command=258, is_on=False),
        "activity": Activity(
            text="Closed by Remote", log_id=1, time_ms=1_700_000_000_000
        ),
        "raw": {"deviceId": DOOR},
    }
    base.update(kw)
    return DoorStatus(**base)


class FakeHub:
    """Stands in for AtaHub."""

    def __init__(self) -> None:
        self.door = make_door()
        self.queue: list[DoorStatus] = []
        self.calls: list[tuple[str, Any]] = []
        self.fail: Exception | None = None
        self.fail_events: Exception | None = None
        self.fail_command: Exception | None = None
        self.info: HubInfo | None = HubInfo(
            name="Home",
            serial_number="51001C00",
            firmware="FW101-123",
            mac_address="02:00:00:00:00:01",
            wifi_signal="Excellent",
        )

    async def doors(self) -> dict[str, DoorStatus]:
        if self.fail:
            raise self.fail
        return {DOOR: self.door}

    async def hub_info(self) -> HubInfo | None:
        if isinstance(self.fail, AtaGarageError):
            raise self.fail
        return self.info

    async def events(self) -> list[DoorStatus]:
        if self.fail_events:
            raise self.fail_events
        out, self.queue = self.queue, []
        return out

    def _record(self, name: str, *args: Any) -> Any:
        async def run() -> None:
            if self.fail_command:
                raise self.fail_command
            self.calls.append((name, args))

        return run()

    def __getattr__(self, name: str) -> Any:
        if name in {
            "open",
            "close",
            "stop",
            "set_position",
            "set_light",
            "set_auxiliary",
            "set_remote_lockout",
            "set_phone_lockout",
            "set_parameter",
            "command",
        }:
            return lambda *args: self._record(name, *args)
        raise AttributeError(name)


try:
    import habluetooth.util as _habluetooth_util
except ImportError:  # pragma: no cover - older test harness without bluetooth
    _habluetooth_util = None
if _habluetooth_util is not None and not hasattr(
    _habluetooth_util, "recover_adapter"
):  # pragma: no cover - depends on the installed habluetooth
    # shortcut: the test harness patches recover_adapter, which newer habluetooth
    # dropped; remove once pytest-homeassistant-custom-component catches up.
    async def _recover_adapter(*_args: Any, **_kwargs: Any) -> bool:
        return True

    _habluetooth_util.recover_adapter = _recover_adapter  # type: ignore[attr-defined]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture
def fake_hub() -> Generator[FakeHub]:
    hub = FakeHub()
    with patch("custom_components.ata_garage.AtaHub", return_value=hub):
        yield hub


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=HUB_ID,
        title="Garage",
        data={CONF_HOST: HOST, CONF_CREDENTIALS: CREDS.as_dict()},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(
    hass: HomeAssistant, entry: MockConfigEntry, fake_hub: FakeHub
) -> MockConfigEntry:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
