"""One QN scale: connect when it wakes, run a weigh-in session, keep the last measurement, assign it to a profile."""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta
import logging
import time
from typing import Any

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .body import estimate
from .const import ACTION_PREFIX, CONF_AUTO_ASSIGN, CONF_DETAILS, CONF_DISPLAY_UNIT, CONF_PROFILES, CONF_TOLERANCE, DEFAULT_TOLERANCE, DOMAIN, EVENT_WEIGH_IN
from .people import Assignments
from .protocol import (
    BATTERY_UUID,
    FIRMWARE_UUID,
    MANUFACTURER_UUID,
    NOTIFY_UUID,
    UNIT_KG,
    UNIT_LB,
    WRITE_UUID,
    Measurement,
    Session,
    config_command,
    time_command,
)

_LOGGER = logging.getLogger(__name__)

COOLDOWN_S = 10  # after a session ends the scale keeps advertising briefly while it powers down
SESSION_MAX_S = 180  # never hold the scale longer than this
POLL_S = 2  # Bluetooth callbacks only fire when the advert *changes*; a repeat weigh-in sends the same advert
ADVERT_MAX_AGE_S = 5
STORE_VERSION = 1
RAW_PACKETS_KEPT = 600  # last session's raw notifications, for the diagnostics download


class QnScaleDevice:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, address: str) -> None:
        self.hass = hass
        self.entry = entry
        self.address = address
        self.name = entry.title
        self.measurement: Measurement | None = None
        self.measured_at: datetime | None = None
        self.battery: int | None = None
        self.status = "waiting for a weigh-in"
        self.stats: dict = {"sessions": 0, "measurements": 0, "connect_errors": 0, "last_error": None, "last_rssi": None}
        self.profiles: dict[str, str] = dict(entry.options.get(CONF_PROFILES, {}))
        self.details: dict[str, dict] = dict(entry.options.get(CONF_DETAILS, {}))
        self.auto_assign: bool = entry.options.get(CONF_AUTO_ASSIGN, False)
        self.tolerance: float = entry.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE)
        self.unit_byte = UNIT_LB if entry.options.get(CONF_DISPLAY_UNIT) == "lb" else UNIT_KG
        self.assignments = Assignments(None, list(self.profiles))
        self._store: Store = Store(hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._client: BleakClientWithServiceCache | None = None
        self._session: Session | None = None
        self._busy = False
        self._info_read = False
        self._cooldown_until = 0.0
        self._last_advert = 0.0
        self._last_config_write = 0.0
        self._timeout: asyncio.TimerHandle | None = None
        self._listeners: list[Callable[[], None]] = []
        self.device_id: str | None = None  # the scale in the device registry, set at setup
        # Raw capture of the last session: GATT layout, advert and every notification. Lets someone with a
        # different scale send the data needed to support it (debug log or diagnostics download).
        self.gatt_table: list[str] = []
        self.advert: dict[str, Any] = {}
        self.raw_packets: deque[str] = deque(maxlen=RAW_PACKETS_KEPT)
        self._session_t0 = 0.0

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.address)},
            connections={(CONNECTION_BLUETOOTH, self.address)},
            name=self.name,
            manufacturer="QN (Yolanda)",
            model="QN-Scale body scale",
        )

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
    async def async_load(self) -> None:
        self.assignments = Assignments(await self._store.async_load(), list(self.profiles))

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        if info := bluetooth.async_last_service_info(self.hass, self.address, connectable=True):
            self._last_advert = info.time  # never connect on an advert from before start-up
        unsubs = [
            bluetooth.async_register_callback(
                self.hass,
                self._on_advertisement,
                bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
                bluetooth.BluetoothScanningMode.ACTIVE,
                replay=bluetooth.BluetoothCallbackReplay.DISABLED,  # a cached advert is not a scale that is awake
            ),
            async_track_time_interval(self.hass, self._poll, timedelta(seconds=POLL_S)),
            self.hass.bus.async_listen("mobile_app_notification_action", self._on_notification_action),
        ]

        def _unsub() -> None:
            for unsub in unsubs:
                unsub()

        return _unsub

    async def async_stop(self) -> None:
        if self._timeout:
            self._timeout.cancel()
            self._timeout = None
        if self._client and self._client.is_connected:
            try:
                await self._client.disconnect()
            except BleakError:
                pass
        self._client = None

    async def async_unload(self) -> None:
        await self.async_stop()
        await self._store.async_save(self.assignments.as_state())

    # ---- wake-up detection ---------------------------------------------------------------------
    @callback
    def _on_advertisement(self, info: bluetooth.BluetoothServiceInfoBleak, _change: bluetooth.BluetoothChange) -> None:
        self._maybe_start(info)

    @callback
    def _poll(self, _now: datetime) -> None:
        if self._busy or self._client:
            return
        info = bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        if info and info.time > self._last_advert and time.monotonic() - info.time < ADVERT_MAX_AGE_S:
            self._maybe_start(info)

    @callback
    def _maybe_start(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        self._last_advert = max(self._last_advert, info.time)
        if time.monotonic() - info.time > ADVERT_MAX_AGE_S:
            return  # stale: the scale has gone back to sleep
        if self._busy or self._client or time.monotonic() < self._cooldown_until:
            return
        self._busy = True
        self.stats["last_rssi"] = info.rssi
        self._set_status("connecting")
        self.entry.async_create_background_task(self.hass, self._run_session(info), f"qn_scale {self.address}")

    # ---- session -------------------------------------------------------------------------------
    async def _run_session(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        try:
            await self._connect_and_configure(info)
        except Exception as err:  # noqa: BLE001 - a stuck _busy would silently stop all future weigh-ins
            self.stats["last_error"] = f"{type(err).__name__}: {err}"
            _LOGGER.warning("%s: session failed: %s", self.address, err)
            self._set_status(f"failed: {err}")
            self._cooldown_until = time.monotonic() + 3
            await self.async_stop()
        finally:
            self._busy = False

    async def _connect_and_configure(self, info: bluetooth.BluetoothServiceInfoBleak) -> None:
        ble_device = bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True) or info.device
        self._session = Session()
        self.stats["sessions"] += 1
        self.raw_packets.clear()
        self._session_t0 = time.monotonic()
        self.advert = {
            "name": info.name,
            "rssi": info.rssi,
            "manufacturer_data": {str(k): v.hex(" ") for k, v in info.manufacturer_data.items()},
            "service_data": {k: v.hex(" ") for k, v in info.service_data.items()},
            "service_uuids": list(info.service_uuids),
        }
        _LOGGER.debug("%s: woke up, advert %s", self.address, self.advert)
        try:
            client = await establish_connection(
                BleakClientWithServiceCache, ble_device, self.name,
                disconnected_callback=self._on_disconnect, max_attempts=4,
            )
        except (BleakError, TimeoutError) as err:
            self.stats["connect_errors"] += 1
            self.stats["last_error"] = f"connect: {err}"
            _LOGGER.warning("%s: could not connect (RSSI %s): %s", self.address, info.rssi, err)
            self._set_status(f"connect failed (RSSI {info.rssi})")
            self._cooldown_until = time.monotonic() + 3
            return
        self._client = client
        self._timeout = self.hass.loop.call_later(SESSION_MAX_S, lambda: self.hass.async_create_task(self.async_stop()))
        self._set_status("connected, weighing")
        try:
            self._record_gatt(client)
            if not client.services.get_characteristic(NOTIFY_UUID):
                await self._capture_unknown_variant(client)
                return
            await self._read_battery(client)
            await client.start_notify(NOTIFY_UUID, self._on_notify)
            await self._write(config_command(self.unit_byte))
            await self._write(time_command())
            if not self._info_read:
                await self._read_device_info(client)
            _LOGGER.debug("%s: session started", self.address)
        except BleakError as err:
            self.stats["last_error"] = f"setup: {err}"
            _LOGGER.warning("%s: session setup failed: %s", self.address, err)
            self._set_status(f"setup failed: {err}")
            await self.async_stop()

    def _record_gatt(self, client) -> None:
        self.gatt_table = [
            f"{service.uuid} {char.uuid} [{','.join(char.properties)}]"
            for service in client.services
            for char in service.characteristics
        ]
        _LOGGER.debug("%s: GATT layout:\n  %s", self.address, "\n  ".join(self.gatt_table))

    async def _capture_unknown_variant(self, client) -> None:
        """Not the FFF0 layout this integration speaks: listen to everything the scale notifies, write nothing."""
        _LOGGER.warning(
            "%s: unknown scale layout (no %s); recording its raw notifications for this session. "
            "Download diagnostics or enable debug logging to share them", self.address, NOTIFY_UUID,
        )
        self._set_status("unknown scale layout: raw data recorded (see diagnostics)")
        for service in client.services:
            for char in service.characteristics:
                if {"notify", "indicate"} & set(char.properties):
                    try:
                        await client.start_notify(char, self._on_raw)
                    except BleakError as err:
                        _LOGGER.debug("%s: cannot subscribe to %s: %s", self.address, char.uuid, err)

    @callback
    def _record_raw(self, char, data: bytes) -> None:
        uuid = getattr(char, "uuid", str(char))
        line = f"{time.monotonic() - self._session_t0:7.3f} {uuid[4:8] if len(uuid) == 36 else uuid} {data.hex(' ')}"
        self.raw_packets.append(line)
        _LOGGER.debug("%s: rx %s", self.address, line)

    @callback
    def _on_raw(self, char, data: bytearray) -> None:
        self._record_raw(char, bytes(data))

    async def _read_battery(self, client) -> None:
        try:
            if client.services.get_characteristic(BATTERY_UUID):
                value = (await client.read_gatt_char(BATTERY_UUID))[0]
                if 0 <= value <= 100:
                    self.battery = value
        except (BleakError, IndexError) as err:
            _LOGGER.debug("%s: battery read failed: %s", self.address, err)

    async def _read_device_info(self, client) -> None:
        """Firmware and manufacturer from the Device Information service, onto the device page."""
        values: dict[str, str] = {}
        for key, uuid in (("sw_version", FIRMWARE_UUID), ("manufacturer", MANUFACTURER_UUID)):
            try:
                if client.services.get_characteristic(uuid):
                    text = bytes(await client.read_gatt_char(uuid)).decode("utf-8", "ignore").strip("\x00 ")
                    if text:
                        values[key] = text
            except BleakError as err:
                _LOGGER.debug("%s: reading %s failed: %s", self.address, key, err)
        self._info_read = True
        if values and self.device_id:
            dr.async_get(self.hass).async_update_device(self.device_id, **values)

    async def _write(self, data: bytes) -> None:
        if self._client and self._client.is_connected:
            await self._client.write_gatt_char(WRITE_UUID, data, response=False)
            if data[0] == 0x13:
                self._last_config_write = time.monotonic()

    @callback
    def _on_notify(self, char, data: bytearray) -> None:
        session = self._session
        if session is None:
            return
        pkt = bytes(data)
        self._record_raw(char, pkt)
        if session.needs_config(pkt) and time.monotonic() - self._last_config_write > 1.0:
            self.hass.async_create_task(self._write(config_command(self.unit_byte)))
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
        elif self._session and self._session.published is None:
            self._set_status("disconnected without a reading")
        _LOGGER.debug("%s: disconnected", self.address)

    @callback
    def _set_status(self, status: str) -> None:
        self.status = status
        self._notify_listeners()

    # ---- weigh-ins and profiles ----------------------------------------------------------------
    @callback
    def _publish(self, measurement: Measurement) -> None:
        self.measurement = measurement
        self.measured_at = dt_util.utcnow()
        self.stats["measurements"] += 1
        self.status = f"weighed {measurement.weight_kg:.2f} kg"
        _LOGGER.debug("%s: %s", self.address, measurement)
        record = {**asdict(measurement), "at": self.measured_at.isoformat()}
        assigned, candidates = self.assignments.new_weigh_in(record, self.auto_assign, self.tolerance)
        self._save()
        self._notify_listeners()
        # Ready-made notification buttons: likely people first, at most 3 (phone limit).
        order = candidates + [pid for pid in self.profiles if pid not in candidates]
        self.hass.bus.async_fire(EVENT_WEIGH_IN, {
            "entry_id": self.entry.entry_id,
            "scale": self.name,
            "weight_kg": measurement.weight_kg,
            "impedance_ohm": measurement.impedance_ohm,
            "impedance1_ohm": measurement.impedance1_ohm,
            "impedance2_ohm": measurement.impedance2_ohm,
            "assigned_to": self.profiles.get(assigned) if assigned else None,
            "candidates": [self.profiles[pid] for pid in candidates],
            "actions": [{"action": f"{ACTION_PREFIX}{pid}", "title": self.profiles[pid]} for pid in order[:3]],
        })

    @callback
    def async_assign(self, profile_id: str | None) -> bool:
        if not self.assignments.assign(profile_id):
            return False
        self._save()
        self._notify_listeners()
        return True

    @callback
    def _on_notification_action(self, event: Event) -> None:
        action = event.data.get("action", "")
        if action.startswith(ACTION_PREFIX) and (pid := action[len(ACTION_PREFIX):]) in self.profiles:
            self.async_assign(pid)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self.assignments.as_state, 1)

    def profile_record(self, profile_id: str) -> dict[str, Any] | None:
        return self.assignments.profiles.get(profile_id, {}).get("current")

    def profile_estimates(self, profile_id: str) -> dict[str, Any]:
        return estimate(self.profile_record(profile_id), self.details.get(profile_id), dt_util.now().year)

    @property
    def last_packet(self) -> str:
        return self._session.last_packet_hex if self._session else ""
