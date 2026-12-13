"""QN ("Qingniu"/Yolanda) body scale protocol, FFF0 variant. Pure Python: no Home Assistant imports.

Verified on a HealthifyMe Smart Scale (advertises as "QN-Scale"):

  scale -> FFF1  12 11 ff <mac reversed x6> 0a 03 19 00 02 05 07 <sum>   info, repeated until configured
  host  -> FFF2  13 09 15 <unit> 10 00 00 00 <sum>                        config; unit 0x01 = kg
  scale -> FFF1  14 0b ff 00 00 01 00 00 00 00 <sum>                      config acknowledged
  host  -> FFF2  02 <seconds since 2000-01-01 (QN epoch), u32 little-endian>
  scale -> FFF1  10 0b ff <weight u16 BE, 0.01 kg> <state> <imp1 u16 BE> <imp2 u16 BE> <sum>
                 state 0x00 = settling, 0x11 = measuring impedance, 0x01 = final (stable, impedance valid)

Every packet ends with a checksum: the sum of all earlier bytes, & 0xFF.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
import struct
import time

SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000fff2-0000-1000-8000-00805f9b34fb"
BATTERY_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
MANUFACTURER_UUID = "00002a29-0000-1000-8000-00805f9b34fb"
FIRMWARE_UUID = "00002a26-0000-1000-8000-00805f9b34fb"

PKT_INFO = 0x12
PKT_ACK = 0x14
PKT_MEASURE = 0x10
STATE_FINAL = 0x01

UNIT_KG = 0x01
UNIT_LB = 0x02  # display only: measurement packets stay in 0.01 kg (to be confirmed per model)
QN_EPOCH = 946702800  # the QN apps' epoch constant (2000-01-01 05:00 UTC), kept as the scales expect it

STABLE_PACKETS_TO_PUBLISH = 8  # ~1.5 s of final packets: enough for a steady impedance median
MIN_WEIGHT_KG = 2.0  # ignore pets/objects/noise below this
MAX_WEIGHT_KG = 250.0


def checksum_ok(pkt: bytes) -> bool:
    return len(pkt) >= 2 and pkt[-1] == (sum(pkt[:-1]) & 0xFF)


def config_command(unit: int = UNIT_KG) -> bytes:
    cmd = bytearray([0x13, 0x09, 0x15, unit, 0x10, 0x00, 0x00, 0x00, 0x00])
    cmd[-1] = sum(cmd[:-1]) & 0xFF
    return bytes(cmd)


def time_command(now: float | None = None) -> bytes:
    seconds = int(now if now is not None else time.time()) - QN_EPOCH
    return b"\x02" + struct.pack("<I", seconds & 0xFFFFFFFF)


@dataclass
class Reading:
    weight_kg: float
    state: int
    impedance: tuple[int, int] | None


def parse_measurement(pkt: bytes) -> Reading | None:
    """Decode a 0x10 packet; None for anything else or a bad checksum."""
    if len(pkt) < 11 or pkt[0] != PKT_MEASURE or not checksum_ok(pkt):
        return None
    weight = int.from_bytes(pkt[3:5], "big") / 100.0
    state = pkt[5]
    imp = None
    if state == STATE_FINAL:
        imp = (int.from_bytes(pkt[6:8], "big"), int.from_bytes(pkt[8:10], "big"))
    return Reading(round(weight, 2), state, imp)


IMPEDANCE_AGREE = 0.2  # two values within 20 % of each other are two samples of the same path


def combine_impedance(imp1: int | None, imp2: int | None) -> int | None:
    """One impedance from the packet's two slots.

    On the HealthifyMe scale both slots read within a few ohms and swap order, so they are averaged. If they
    disagree (a scale that puts a different path or frequency in slot 2), only the first is used.
    """
    if imp1 is not None and imp2 is not None:
        mean = (imp1 + imp2) / 2
        return round(mean) if abs(imp1 - imp2) <= IMPEDANCE_AGREE * mean else imp1
    return imp1 if imp1 is not None else imp2


@dataclass
class Measurement:
    weight_kg: float
    impedance_ohm: int | None  # combined, see combine_impedance
    final: bool  # False when taken from a steady but never-final reading (scale gave no impedance)
    impedance1_ohm: int | None = None  # raw slots, median over the final packets
    impedance2_ohm: int | None = None


@dataclass
class Session:
    """One weigh-in: feed every notification, get a Measurement once (or None)."""

    configured: bool = False
    published: Measurement | None = None
    _final: list[Reading] = field(default_factory=list)
    _last: Reading | None = None
    _repeat: int = 0
    packets: int = 0
    last_packet_hex: str = ""

    def needs_config(self, pkt: bytes) -> bool:
        """True when the host should (re)send config: the scale repeats 0x12 until configured."""
        return bool(pkt) and pkt[0] == PKT_INFO and not self.configured

    def feed(self, pkt: bytes) -> Measurement | None:
        self.packets += 1
        self.last_packet_hex = pkt.hex(" ")
        if pkt and pkt[0] == PKT_ACK and checksum_ok(pkt):
            self.configured = True
            return None
        r = parse_measurement(pkt)
        if r is None or not (MIN_WEIGHT_KG <= r.weight_kg <= MAX_WEIGHT_KG):
            return None
        if self._last and r.weight_kg == self._last.weight_kg:
            self._repeat += 1
        else:
            self._repeat = 0
        self._last = r
        if r.state != STATE_FINAL:
            return None
        if self.published and abs(self.published.weight_kg - r.weight_kg) < 0.2:
            return None  # same person still standing: already reported
        if self._final and self._final[-1].weight_kg != r.weight_kg:
            self._final = []  # weight changed: start collecting again
        self._final.append(r)
        if len(self._final) < STABLE_PACKETS_TO_PUBLISH:
            return None
        imp1 = [x.impedance[0] for x in self._final if x.impedance and 100 <= x.impedance[0] <= 3000]
        imp2 = [x.impedance[1] for x in self._final if x.impedance and 100 <= x.impedance[1] <= 3000]
        i1 = int(median(imp1)) if imp1 else None
        i2 = int(median(imp2)) if imp2 else None
        self.published = Measurement(r.weight_kg, combine_impedance(i1, i2), True, i1, i2)
        self._final = []
        return self.published

    def flush(self) -> Measurement | None:
        """At disconnect: report a steady reading that never reached the final state (no impedance)."""
        if self.published is None and self._last and self._repeat >= 5:
            self.published = Measurement(self._last.weight_kg, None, False)
            return self.published
        return None
