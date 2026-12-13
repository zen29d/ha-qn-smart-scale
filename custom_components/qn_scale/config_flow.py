"""Set up from Bluetooth discovery (automatic) or by picking a discovered scale."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv

from .const import CONF_AUTO_ASSIGN, CONF_PROFILES, CONF_TOLERANCE, DEFAULT_TOLERANCE, DOMAIN, LOCAL_NAME
from .people import UNASSIGNED


def _title(address: str) -> str:
    return f"Smart Scale {address[-5:].replace(':', '')}"


class QnScaleConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> QnScaleOptionsFlow:
        return QnScaleOptionsFlow()

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._found: dict[str, str] = {}

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": _title(discovery_info.address)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._discovery is not None
        title = _title(self._discovery.address)
        if user_input is not None:
            return self.async_create_entry(title=title, data={CONF_ADDRESS: self._discovery.address.upper()})
        self._set_confirm_only()
        return self.async_show_form(step_id="bluetooth_confirm", description_placeholders={"name": title})

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=_title(address), data={CONF_ADDRESS: address})
        configured = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            address = info.address.upper()
            if info.name == LOCAL_NAME and address not in configured:
                self._found[address] = f"{_title(address)} ({address})"
        if not self._found:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(self._found)}))


class QnScaleOptionsFlow(OptionsFlow):
    """Profiles (people who use the scale) and auto-assignment."""

    def _options(self, **changes: Any) -> dict[str, Any]:
        return {**self.config_entry.options, **changes}

    @property
    def _profiles(self) -> dict[str, str]:
        return dict(self.config_entry.options.get(CONF_PROFILES, {}))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = ["add_profile", "settings"]
        if self._profiles:
            menu.insert(1, "remove_profile")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_add_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            taken = {n.casefold() for n in self._profiles.values()} | {UNASSIGNED.casefold()}
            if not name:
                errors[CONF_NAME] = "empty_name"
            elif name.casefold() in taken:
                errors[CONF_NAME] = "name_exists"
            else:
                profiles = {**self._profiles, uuid4().hex[:8]: name}
                return self.async_create_entry(data=self._options(**{CONF_PROFILES: profiles}))
        return self.async_show_form(
            step_id="add_profile", data_schema=vol.Schema({vol.Required(CONF_NAME): str}), errors=errors,
        )

    async def async_step_remove_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        profiles = self._profiles
        if user_input is not None:
            remaining = {pid: n for pid, n in profiles.items() if pid not in user_input[CONF_PROFILES]}
            return self.async_create_entry(data=self._options(**{CONF_PROFILES: remaining}))
        return self.async_show_form(
            step_id="remove_profile",
            data_schema=vol.Schema({vol.Required(CONF_PROFILES): cv.multi_select(profiles)}),
        )

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=self._options(**user_input))
        opts = self.config_entry.options
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema({
                vol.Required(CONF_AUTO_ASSIGN, default=opts.get(CONF_AUTO_ASSIGN, False)): bool,
                vol.Required(CONF_TOLERANCE, default=opts.get(CONF_TOLERANCE, DEFAULT_TOLERANCE)):
                    vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10)),
            }),
        )
