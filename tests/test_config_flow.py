"""Config, reauth, reconfigure and options flows."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

from aioatagarage import (
    AtaAuthError,
    AtaConnectionError,
    AtaPairingError,
    DiscoveredHub,
)
import pytest

try:  # Home Assistant's own test harness, 2026.11 and later
    from pytest_homeassistant.common import MockConfigEntry
except ImportError:  # older Home Assistant
    from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ata_garage.const import CONF_CREDENTIALS, DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import CREDS, HOST, HUB_ID, FakeHub

FLOW = "custom_components.ata_garage.config_flow"
CODE = {"activation_code": "123456", "password": "secret"}


@pytest.fixture
def flow_mocks() -> Generator[dict[str, AsyncMock]]:
    with (
        patch(f"{FLOW}.read_hub_id", AsyncMock(return_value=HUB_ID)) as hub_id,
        patch(f"{FLOW}.pair", AsyncMock(return_value=CREDS)) as pair,
        patch(
            f"{FLOW}.discover",
            AsyncMock(
                return_value=[DiscoveredHub(hub_id=HUB_ID, name="Home", ip=HOST)]
            ),
        ) as discover,
        patch("custom_components.ata_garage.async_setup_entry", return_value=True),
    ):
        yield {"hub_id": hub_id, "pair": pair, "discover": discover}


async def test_user_flow(hass: HomeAssistant, flow_mocks: dict[str, AsyncMock]) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"].schema
    host_key = next(k for k in schema if k == CONF_HOST)
    assert host_key.default() == HOST
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: f" {HOST} ", **CODE}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == HUB_ID
    assert result["data"][CONF_CREDENTIALS]["phone_id"] == "phone"
    flow_mocks["pair"].assert_awaited_once()


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (AtaAuthError("x"), "invalid_auth"),
        (AtaConnectionError("x"), "cannot_connect"),
        (AtaPairingError("x"), "pairing_failed"),
        (RuntimeError("x"), "unknown"),
    ],
)
async def test_user_flow_pair_errors(
    hass: HomeAssistant,
    flow_mocks: dict[str, AsyncMock],
    error: Exception,
    key: str,
) -> None:
    flow_mocks["pair"].side_effect = error
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, **CODE}
    )
    assert result["errors"] == {"base": key}


async def test_user_flow_unreachable(
    hass: HomeAssistant, flow_mocks: dict[str, AsyncMock]
) -> None:
    flow_mocks["hub_id"].side_effect = AtaConnectionError("x")
    flow_mocks["discover"].side_effect = OSError("no broadcast")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, **CODE}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    flow_mocks["pair"].assert_not_awaited()


async def test_user_flow_already_configured(
    hass: HomeAssistant, entry: MockConfigEntry, flow_mocks: dict[str, AsyncMock]
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    # The configured hub isn't suggested again.
    host_key = next(k for k in result["data_schema"].schema if k == CONF_HOST)
    assert host_key.default() == ""
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.20", **CODE}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.0.2.20"
    flow_mocks["pair"].assert_not_awaited()


async def test_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, flow_mocks: dict[str, AsyncMock]
) -> None:
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    flow_mocks["pair"].side_effect = AtaAuthError("x")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CODE)
    assert result["errors"] == {"base": "invalid_auth"}
    flow_mocks["pair"].side_effect = None
    flow_mocks["pair"].return_value = CREDS.__class__(
        **{**CREDS.as_dict(), "hub_id": "OTHER", "devices": ()}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CODE)
    assert result["errors"] == {"base": "wrong_hub"}
    flow_mocks["pair"].return_value = CREDS
    result = await hass.config_entries.flow.async_configure(result["flow_id"], CODE)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, flow_mocks: dict[str, AsyncMock]
) -> None:
    result = await entry.start_reconfigure_flow(hass)
    flow_mocks["hub_id"].side_effect = AtaConnectionError("x")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30"}
    )
    assert result["errors"] == {"base": "cannot_connect"}
    flow_mocks["hub_id"].side_effect = None
    flow_mocks["hub_id"].return_value = "OTHER"
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30"}
    )
    assert result2["reason"] == "wrong_hub"
    result = await entry.start_reconfigure_flow(hass)
    flow_mocks["hub_id"].return_value = HUB_ID
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.30"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "192.0.2.30"


async def test_options(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_hub: FakeHub
) -> None:
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"open_too_long": 30}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.options == {"open_too_long": 30}
