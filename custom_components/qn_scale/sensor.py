"""Weight, impedance, last weigh-in and battery. Values are kept across restarts: the scale sleeps between weigh-ins."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfMass
from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .device import QnScaleDevice


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    device: QnScaleDevice = entry.runtime_data
    async_add_entities([Weight(device), Impedance(device), LastWeighIn(device), Battery(device)])


class QnScaleSensor(RestoreSensor):
    _attr_has_entity_name = True
    _attr_should_poll = False
    key = ""

    def __init__(self, device: QnScaleDevice) -> None:
        self.device = device
        self._attr_unique_id = f"{device.address}_{self.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            name=device.name,
            manufacturer="QN (Yolanda)",
            model="QN-Scale body scale",
        )

    def current(self):
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._attr_native_value = last.native_value
        self.async_on_remove(self.device.async_add_listener(self._update))

    @callback
    def _update(self) -> None:
        value = self.current()
        if value is not None:
            self._attr_native_value = value
            self.async_write_ha_state()


class Weight(QnScaleSensor):
    key = "weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 2

    def current(self):
        return self.device.measurement.weight_kg if self.device.measurement else None


class Impedance(QnScaleSensor):
    key = "impedance"
    _attr_translation_key = "impedance"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Ω"

    def current(self):
        return self.device.measurement.impedance_ohm if self.device.measurement else None


class LastWeighIn(QnScaleSensor):
    key = "last_weigh_in"
    _attr_translation_key = "last_weigh_in"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def current(self) -> datetime | None:
        return self.device.measured_at

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if isinstance(self._attr_native_value, str):  # restored timestamps come back as text
            self._attr_native_value = dt_util.parse_datetime(self._attr_native_value)


class Battery(QnScaleSensor):
    key = "battery"
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def current(self):
        return self.device.battery
