"""QN Smart Scale: local Bluetooth weigh-ins from QN ("QN-Scale") body scales, e.g. the HealthifyMe Smart Scale."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .device import QnScaleDevice

PLATFORMS = [Platform.SENSOR, Platform.SELECT]


def profile_identifier(address: str, profile_id: str) -> tuple[str, str]:
    return (DOMAIN, f"{address}_{profile_id}")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    device = QnScaleDevice(hass, entry, entry.data[CONF_ADDRESS])
    await device.async_load()
    entry.runtime_data = device
    # Registered before the platforms so profile devices can point at it (via_device_id).
    device.device_id = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **device.device_info.as_dict()).id
    _remove_stale_profile_devices(hass, entry, device)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(device.async_start())
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _remove_stale_profile_devices(hass: HomeAssistant, entry: ConfigEntry, device: QnScaleDevice) -> None:
    """A removed profile takes its device (and so its entities) with it."""
    registry = dr.async_get(hass)
    keep = {(DOMAIN, device.address)} | {profile_identifier(device.address, pid) for pid in device.profiles}
    for dev in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not dev.identifiers & keep:
            registry.async_remove_device(dev.id)

