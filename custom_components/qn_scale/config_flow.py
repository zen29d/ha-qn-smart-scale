"""Set up from Bluetooth discovery (automatic) or by picking a discovered scale."""
from __future__ import annotations

from datetime import date
from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
)

from .body import SEXES
from .const import CONF_AUTO_ASSIGN, CONF_DETAILS, CONF_DISPLAY_UNIT, DISPLAY_UNITS, CONF_PROFILES, CONF_TOLERANCE, DEFAULT_TOLERANCE, DOMAIN, LOCAL_NAME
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
    """People who use the scale (name + optional height, birth year, sex) and auto-assignment."""

    def __init__(self) -> None:
        self._editing: str | None = None

    def _options(self, **changes: Any) -> dict[str, Any]:
        return {**self.config_entry.options, **changes}

    @property
    def _profiles(self) -> dict[str, str]:
        return dict(self.config_entry.options.get(CONF_PROFILES, {}))

    @property
    def _details(self) -> dict[str, dict]:
        return dict(self.config_entry.options.get(CONF_DETAILS, {}))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = ["add_profile", "settings"]
        if self._profiles:
            menu[1:1] = ["edit_profile", "remove_profile"]
        return self.async_show_menu(step_id="init", menu_options=menu)

    # ---- add / edit ----------------------------------------------------------------------------
    def _person_schema(self, name: str | None = None, details: dict | None = None) -> vol.Schema:
        details = details or {}

        def suggested(key: str) -> dict:
            return {"suggested_value": details.get(key)} if details.get(key) is not None else {}

        return vol.Schema({
            vol.Required(CONF_NAME, description={"suggested_value": name} if name else {}): str,
            vol.Optional("height_cm", description=suggested("height_cm")): NumberSelector(NumberSelectorConfig(
                min=50, max=250, step=0.5, unit_of_measurement="cm", mode=NumberSelectorMode.BOX)),
            vol.Optional("birth_year", description=suggested("birth_year")): NumberSelector(NumberSelectorConfig(
                min=1900, max=date.today().year, step=1, mode=NumberSelectorMode.BOX)),
            vol.Optional("sex", description=suggested("sex")): SelectSelector(SelectSelectorConfig(
                options=list(SEXES), translation_key="sex")),
        })

    def _save_person(self, pid: str, user_input: dict[str, Any]) -> ConfigFlowResult:
        details = {}
        if user_input.get("height_cm"):
            details["height_cm"] = float(user_input["height_cm"])
        if user_input.get("birth_year"):
            details["birth_year"] = int(user_input["birth_year"])
        if user_input.get("sex") in SEXES:
            details["sex"] = user_input["sex"]
        profiles = {**self._profiles, pid: user_input[CONF_NAME].strip()}
        all_details = {**self._details, pid: details}
        return self.async_create_entry(data=self._options(**{CONF_PROFILES: profiles, CONF_DETAILS: all_details}))

    def _name_error(self, name: str, pid: str | None) -> str | None:
        taken = {n.casefold() for p, n in self._profiles.items() if p != pid} | {UNASSIGNED.casefold()}
        if not name.strip():
            return "empty_name"
        return "name_exists" if name.strip().casefold() in taken else None

    async def async_step_add_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if err := self._name_error(user_input[CONF_NAME], None):
                errors[CONF_NAME] = err
            else:
                return self._save_person(uuid4().hex[:8], user_input)
        return self.async_show_form(step_id="add_profile", data_schema=self._person_schema(), errors=errors)

    async def async_step_edit_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._editing = user_input[CONF_PROFILES]
            return await self.async_step_edit_details()
        return self.async_show_form(
            step_id="edit_profile", data_schema=vol.Schema({vol.Required(CONF_PROFILES): vol.In(self._profiles)}),
        )

    async def async_step_edit_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        pid = self._editing
        assert pid is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            if err := self._name_error(user_input[CONF_NAME], pid):
                errors[CONF_NAME] = err
            else:
                return self._save_person(pid, user_input)
        return self.async_show_form(
            step_id="edit_details",
            data_schema=self._person_schema(self._profiles[pid], self._details.get(pid)),
            errors=errors,
            description_placeholders={"name": self._profiles[pid]},
        )

    # ---- remove / settings ---------------------------------------------------------------------
    async def async_step_remove_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        profiles = self._profiles
        if user_input is not None:
            gone = set(user_input[CONF_PROFILES])
            remaining = {pid: n for pid, n in profiles.items() if pid not in gone}
            details = {pid: d for pid, d in self._details.items() if pid not in gone}
            return self.async_create_entry(data=self._options(**{CONF_PROFILES: remaining, CONF_DETAILS: details}))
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
                vol.Required(CONF_DISPLAY_UNIT, default=opts.get(CONF_DISPLAY_UNIT, "kg")): SelectSelector(
                    SelectSelectorConfig(options=list(DISPLAY_UNITS), translation_key="display_unit")),
            }),
        )
