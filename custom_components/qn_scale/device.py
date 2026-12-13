"""One QN scale: connect when it wakes, run a weigh-in session, keep the last measurement."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging
import time

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .protocol import (
    BATTERY_UUID,
    NOTIFY_UUID,
    WRITE_UUID,
    Measurement,
    Session,
    config_command,
    time_command,
)

_LOGGER = logging.getLogger(__name__)

COOLDOWN_S = 10  # after a session ends the scale keeps advertising briefly while it powers down
SESSION_MAX_S = 180  # never hold the scale longer than this


class QnScaleDevice:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, address: str) -> None:
        self.hass = hass
        self.entry = entry
        self.address = address
        self.name = entry.title
        self.measurement: Measurement | None = None
        self.measured_at: datetime | None = None
        self.battery: int | None = None
        self.stats: dict = {"sessions": 0, "measurements": 0, "connect_errors": 0, "last_error": None}
        self._client: BleakClientWithServiceCache | None = None
        self._session: Session | None = None
        self._busy = False
        self._cooldown_until = 0.0
        self._last_config_write = 0.0
        self._timeout: asyncio.TimerHandle | None = None
        self._listeners: list[Callable[[], None]] = []

    # ---- listeners (entities) ------------------------------------------------------------------
    @callback
    def async_add_listener(self, update: Callable[[], None]) -> CALLBACK_TYPE:
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify_listeners(self) -> None:
        for update in list(self._listeners):
            update()

    # ---- lifecycle -----------------------------------------------------------------------------
    @callback
    def async_start(self) -> CALLBACK_TYPE:
        return bluetooth.async_register_callback(
            self.hass,
            self._on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )

    async def async_stop(self) -> None:
        if self._timeout:
            self._timeout.cancel()
        if self._client and self._client.is_connected:
            try:
                await self._client.disconnect()
            except BleakError:
                pass
        self._client = None

    # ---- session -------------------------------------------------------------------------------
    @callback
    def _on_advertisement(self, info: bluetooth.BluetoothServiceInfoBleak, _change: bluetooth.BluetoothChange) -> None:
        if self._busy or self._client or time.monotonic() < self._cooldown_until:
            return
        self._busy = True
        self.entry.async_create_background_task(self.hass, self._run_session(info), f"qn_scale {self.address}")

    async def _run_session(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        ble_device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True) or info.device
        self._session = Session()
        self.stats["sessions"] += 1
        try:
            client = await establish_connection(
                BleakClientWithServiceCache, ble_device, self.name,
                disconnected_callback=self._on_disconnect, max_attempts=3,
            )
        except (BleakError, TimeoutError) as err:
            self.stats["connect_errors"] += 1
            self.stats["last_error"] = f"connect: {err}"
            _LOGGER.debug("%s: could not connect: %s", self.address, err)
            self._cooldown_until = time.monotonic() + 3
            self._busy = False
            return
        self._client = client
        self._busy = False
        self._timeout = self.hass.loop.call_later(SESSION_MAX_S, lambda: self.hass.async_create_task(self.async_stop()))
        try:
            await self._read_battery(client)
            await client.start_notify(NOTIFY_UUID, self._on_notify)
            await self._write(config_command())
            await self._write(time_command())
            _LOGGER.debug("%s: session started", self.address)
        except BleakError as err:
            self.stats["last_error"] = f"setup: {err}"
            _LOGGER.debug("%s: session setup failed: %s", self.address, err)
            await self.async_stop()

    async def _read_battery(self, client) -> None:
        try:
            if client.services.get_characteristic(BATTERY_UUID):
                value = (await client.read_gatt_char(BATTERY_UUID))[0]
                if 0 <= value <= 100:
                    self.battery = value
        except (BleakError, IndexError) as err:
            _LOGGER.debug("%s: battery read failed: %s", self.address, err)

    async def _write(self, data: bytes) -> None:
        if self._client and self._client.is_connected:
            await self._client.write_gatt_char(WRITE_UUID, data, response=False)
            if data[0] == 0x13:
                self._last_config_write = time.monotonic()

    @callback
    def _on_notify(self, _char, data: bytearray) -> None:
        session = self._session
        if session is None:
            return
        pkt = bytes(data)
        if session.needs_config(pkt) and time.monotonic() - self._last_config_write > 1.0:
            self.hass.async_create_task(self._write(config_command()))
        if measurement := session.feed(pkt):
            self._publish(measurement)

    @callback
    def _on_disconnect(self, _client) -> None:
        if self._timeout:
            self._timeout.cancel()
            self._timeout = None
        self._client = None
        self._cooldown_until = time.monotonic() + COOLDOWN_S
        if self._session and (measurement := self._session.flush()):
            self._publish(measurement)
        _LOGGER.debug("%s: disconnected", self.address)

    @callback
    def _publish(self, measurement: Measurement) -> None:
        self.measurement = measurement
        self.measured_at = dt_util.utcnow()
        self.stats["measurements"] += 1
        _LOGGER.debug("%s: %s", self.address, measurement)
        self._notify_listeners()

    @property
    def last_packet(self) -> str:
        return self._session.last_packet_hex if self._session else ""
