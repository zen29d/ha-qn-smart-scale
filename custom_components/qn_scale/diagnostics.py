"""Diagnostics download (Settings → Devices & services → QN Smart Scale → ⋮ → Download diagnostics).

Includes the last session's raw data (advert, GATT layout, every notification) so a scale that doesn't work yet
can be added. The scale's MAC address is blanked out everywhere, also inside packets (QN info packets carry it).
"""
from __future__ import annotations

from dataclasses import asdict
import json
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


def _redactor(address: str):
    mac = bytes.fromhex(address.replace(":", ""))
    needles = {mac.hex(" "): "xx " * 5 + "xx", mac[::-1].hex(" "): "xx " * 5 + "xx", address: "<redacted>",
               address.lower(): "<redacted>"}

    def redact(value: Any) -> Any:
        text = json.dumps(value)
        for needle, blank in needles.items():
            text = text.replace(needle, blank)
        return json.loads(text)

    return redact


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    device = entry.runtime_data
    redact = _redactor(device.address)
    return redact({
        "address": "<redacted>",
        "status": device.status,
        "stats": device.stats,
        "profiles": len(device.profiles),
        "auto_assign": device.auto_assign,
        "battery": device.battery,
        "measurement": asdict(device.measurement) if device.measurement else None,
        "measured_at": device.measured_at.isoformat() if device.measured_at else None,
        "last_session": {
            "advert": device.advert,
            "gatt": device.gatt_table,
            "packets": list(device.raw_packets),  # "<seconds> <characteristic> <hex>"
        },
    })
