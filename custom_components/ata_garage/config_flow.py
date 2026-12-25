"""Config flow: pair with the hub using a code from the ATA app."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aioatagarage import (
    AtaAuthError,
    AtaCertificateError,
    AtaConnectionError,
    AtaGarageError,
    Credentials,
    discover,
    pair,
    read_hub_id,
    read_hub_identity,
)

try:  # Home Assistant 2026.10 moved its schemas to probatio.
    import probatio as vol
except ImportError:  # pragma: no cover - older Home Assistant
    import voluptuous as vol  # type: ignore[no-redef]

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CERTIFICATE_CHANGED,
    CONF_ACTIVATION_CODE,
    CONF_CREDENTIALS,
    CONF_HUB_FINGERPRINT,
    CONF_OPEN_TOO_LONG,
    DEFAULT_OPEN_TOO_LONG,
    DOMAIN,
    LOGGER,
    MAX_OPEN_TOO_LONG,
)
from .coordinator import AtaConfigEntry

PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
CODE_SCHEMA = {
    vol.Required(CONF_ACTIVATION_CODE): str,
    vol.Required(CONF_PASSWORD): PASSWORD,
}


class AtaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pair with a hub."""

    VERSION = 1

    _host: str
    """The address whose certificate the user is asked to trust."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the hub's address, the activation code and its password."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                hub_id = await read_hub_id(host)
            except AtaGarageError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(hub_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                creds, error = await self._pair(host, user_input)
                if creds is not None:
                    return self.async_create_entry(
                        title="Garage",
                        data={CONF_HOST: host, CONF_CREDENTIALS: creds.as_dict()},
                    )
                errors["base"] = error
        default = user_input[CONF_HOST] if user_input else await self._find_host()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=default): str, **CODE_SCHEMA}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The hub stopped accepting the stored pairing, or isn't the same hub."""
        if entry_data.get(CERTIFICATE_CHANGED):
            self._host = entry_data[CONF_HOST]
            return await self.async_step_certificate()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair again with a new code."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            creds, error = await self._pair(
                entry.data[CONF_HOST],
                user_input,
                entry.data[CONF_CREDENTIALS].get(CONF_HUB_FINGERPRINT, ""),
            )
            if error == CERTIFICATE_CHANGED:
                self._host = entry.data[CONF_HOST]
                return await self.async_step_certificate()
            if creds is not None and creds.hub_id != entry.unique_id:
                error = "wrong_hub"
            elif creds is not None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_CREDENTIALS: creds.as_dict()}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema(CODE_SCHEMA), errors=errors
        )

    async def async_step_certificate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The certificate isn't the pinned one: only the user can say it's fine."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entry = (
                self._get_reauth_entry()
                if self.source == SOURCE_REAUTH
                else self._get_reconfigure_entry()
            )
            try:
                identity = await read_hub_identity(self._host)
            except AtaGarageError:
                errors["base"] = "cannot_connect"
            else:
                # The coordinator closes this question when the hub answers with
                # its pinned certificate, now or during the read above.
                if entry.state is ConfigEntryState.LOADED:
                    await entry.runtime_data.async_refresh()
                flows = entry.async_get_active_flows(
                    self.hass, {SOURCE_REAUTH, SOURCE_RECONFIGURE}
                )
                if self.flow_id not in {flow["flow_id"] for flow in flows}:
                    return self.async_abort(reason="certificate_not_needed")
                if identity.hub_id != entry.unique_id:
                    return self.async_abort(reason="wrong_hub")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_HOST: self._host,
                        CONF_CREDENTIALS: {
                            **entry.data[CONF_CREDENTIALS],
                            CONF_HUB_FINGERPRINT: identity.fingerprint,
                        },
                    },
                    reason="certificate_trusted",
                )
        return self.async_show_form(
            step_id="certificate",
            description_placeholders={"host": self._host},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the hub's address."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                identity = await read_hub_identity(host)
            except AtaGarageError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(identity.hub_id)
                self._abort_if_unique_id_mismatch(reason="wrong_hub")
                pin = entry.data[CONF_CREDENTIALS].get(CONF_HUB_FINGERPRINT)
                if pin and identity.fingerprint != pin:
                    self._host = host
                    return await self.async_step_certificate()
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_HOST: host}
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
            ),
            errors=errors,
        )

    async def _pair(
        self, host: str, user_input: dict[str, Any], hub_fingerprint: str = ""
    ) -> tuple[Credentials | None, str]:
        try:
            creds = await pair(
                async_get_clientsession(self.hass),
                host,
                user_input[CONF_ACTIVATION_CODE],
                user_input[CONF_PASSWORD],
                hub_fingerprint=hub_fingerprint,
            )
        except AtaAuthError as err:
            LOGGER.warning("Pairing refused: %s", err)
            return None, "invalid_auth"
        except AtaCertificateError:
            return None, CERTIFICATE_CHANGED
        except AtaConnectionError as err:
            LOGGER.warning("Pairing couldn't connect: %s", err)
            return None, "cannot_connect"
        except AtaGarageError as err:
            LOGGER.warning("Pairing failed: %s", err)
            return None, "pairing_failed"
        except Exception:
            LOGGER.exception("Unexpected error while pairing")
            return None, "unknown"
        return creds, ""

    async def _find_host(self) -> str:
        """Suggest the first hub that answers a broadcast."""
        try:
            hubs = await discover()
        except OSError:
            return ""
        configured = {e.unique_id for e in self._async_current_entries()}
        return next((h.ip for h in hubs if h.hub_id not in configured), "")

    @staticmethod
    @callback
    def async_get_options_flow(entry: AtaConfigEntry) -> AtaOptionsFlow:
        """Options."""
        return AtaOptionsFlow()


class AtaOptionsFlow(OptionsFlowWithReload):
    """How long a door may stay open."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One option."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(
            CONF_OPEN_TOO_LONG, DEFAULT_OPEN_TOO_LONG
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_OPEN_TOO_LONG, default=current
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=MAX_OPEN_TOO_LONG,
                            step=1,
                            unit_of_measurement="min",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    )
                }
            ),
        )
