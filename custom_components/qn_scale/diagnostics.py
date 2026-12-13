"""Diagnostics download (Settings → Devices & services → QN Smart Scale → ⋮ → Download diagnostics)."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    device = entry.runtime_data
    return {
        "address": "<redacted>",
        "stats": device.stats,
        "battery": device.battery,
        "measurement": asdict(device.measurement) if device.measurement else None,
        "measured_at": device.measured_at.isoformat() if device.measured_at else None,
        "last_packet": device.last_packet,
    }
