"""Scale sensors (last weigh-in, whoever stood on it) and per-profile sensors (that person's last assigned weigh-in).

Scale values are kept across restarts by RestoreSensor: the scale sleeps between weigh-ins. Profile values come
from the integration's own store, so a reassignment also corrects them.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfMass
from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.util import dt as dt_util

from . import profile_identifier
from .const import DOMAIN
from .device import QnScaleDevice


def scale_device_info(device: QnScaleDevice) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, device.address)},
        connections={(CONNECTION_BLUETOOTH, device.address)},
        name=device.name,
        manufacturer="QN (Yolanda)",
        model="QN-Scale body scale",
    )


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    device: QnScaleDevice = entry.runtime_data
    entities: list[SensorEntity] = [
        Weight(device), Impedance(device), Impedance2(device), LastWeighIn(device), Battery(device), LastSession(device),
    ]
    for pid, name in device.profiles.items():
        entities += [cls(device, pid, name) for cls in (ProfileWeight, ProfileImpedance, ProfileLastWeighIn)]
    async_add_entities(entities)


# ---- the scale ---------------------------------------------------------------------------------
class QnScaleSensor(RestoreSensor):
    _attr_has_entity_name = True
    _attr_should_poll = False
    key = ""

    def __init__(self, device: QnScaleDevice) -> None:
        self.device = device
        self._attr_unique_id = f"{device.address}_{self.key}"
        self._attr_device_info = scale_device_info(device)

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
        if value is not None and value != self._attr_native_value:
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


class Impedance2(QnScaleSensor):
    key = "impedance2"
    _attr_translation_key = "impedance2"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Ω"

    def current(self):
        return self.device.measurement.impedance2_ohm if self.device.measurement else None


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


class LastSession(SensorEntity):
    """What happened when the scale last woke up: connecting, connect failed (RSSI), weighed X kg..."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "last_session"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, device: QnScaleDevice) -> None:
        self.device = device
        self._attr_unique_id = f"{device.address}_last_session"
        self._attr_device_info = scale_device_info(device)

    @property
    def native_value(self) -> str:
        return self.device.status[:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self.device.stats)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.device.async_add_listener(self.async_write_ha_state))


# ---- profiles ----------------------------------------------------------------------------------
class ProfileSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    key = ""
    field = ""

    def __init__(self, device: QnScaleDevice, profile_id: str, name: str) -> None:
        self.device = device
        self.profile_id = profile_id
        self._attr_unique_id = f"{device.address}_{profile_id}_{self.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={profile_identifier(device.address, profile_id)},
            name=name,
            manufacturer="QN Smart Scale",
            model="Profile",
            via_device=(DOMAIN, device.address),
        )

    @property
    def native_value(self):
        record = self.device.profile_record(self.profile_id)
        return record.get(self.field) if record else None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.device.async_add_listener(self.async_write_ha_state))


class ProfileWeight(ProfileSensor):
    key = "weight"
    field = "weight_kg"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_suggested_display_precision = 2


class ProfileImpedance(ProfileSensor):
    key = "impedance"
    field = "impedance_ohm"
    _attr_translation_key = "impedance"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Ω"


class ProfileLastWeighIn(ProfileSensor):
    key = "last_weigh_in"
    field = "at"
    _attr_translation_key = "last_weigh_in"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        value = super().native_value
        return dt_util.parse_datetime(value) if value else None
