"""'Assigned to': who the last weigh-in belongs to. Changing it moves the reading between profiles."""
from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError

from .device import QnScaleDevice
from .people import UNASSIGNED
from .sensor import scale_device_info


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    device: QnScaleDevice = entry.runtime_data
    if device.profiles:
        async_add_entities([AssignedTo(device)])


class AssignedTo(SelectEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "assigned_to"

    def __init__(self, device: QnScaleDevice) -> None:
        self.device = device
        self._attr_unique_id = f"{device.address}_assigned_to"
        self._attr_device_info = scale_device_info(device)
        self._by_name = {name: pid for pid, name in device.profiles.items()}
        self._attr_options = [UNASSIGNED, *self._by_name]

    @property
    def available(self) -> bool:
        return self.device.assignments.pending is not None

    @property
    def current_option(self) -> str | None:
        pending = self.device.assignments.pending
        if pending is None:
            return None
        return self.device.profiles.get(pending.get("assigned_to"), UNASSIGNED)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        pending = self.device.assignments.pending or {}
        return {"weight_kg": pending.get("weight_kg"), "measured_at": pending.get("at")}

    async def async_select_option(self, option: str) -> None:
        pid = None if option == UNASSIGNED else self._by_name.get(option)
        if option != UNASSIGNED and pid is None or not self.device.async_assign(pid):
            raise HomeAssistantError(f"Cannot assign the last weigh-in to {option}")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.device.async_add_listener(self._update))

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()
