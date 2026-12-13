"""Protocol tests, replaying a real HealthifyMe Smart Scale session. Run: python3 -m pytest tests/"""
from __future__ import annotations

from pathlib import Path
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location(
    "qn_protocol", Path(__file__).parents[1] / "custom_components/qn_scale/protocol.py")
p = importlib.util.module_from_spec(_spec)
sys.modules["qn_protocol"] = p
_spec.loader.exec_module(p)

FIXTURE = Path(__file__).parent / "fixtures/healthifyme_session.txt"


def packets():
    for line in FIXTURE.read_text().splitlines():
        if line and not line.startswith("#"):
            d, hx = line.split(" ", 1)
            yield d, bytes.fromhex(hx.replace(" ", ""))


def test_commands_match_the_real_session():
    host = [pkt for d, pkt in packets() if d == "H"]
    assert host[0] == p.config_command()  # 13 09 15 01 10 00 00 00 42, accepted by the scale
    assert p.config_command(p.UNIT_LB).hex(' ') == '13 09 15 02 10 00 00 00 43'
    assert host[1][0] == 0x02 and len(host[1]) == 5
    assert p.time_command(p.QN_EPOCH + 0x32B0DB47) == host[1]


def test_every_scale_packet_has_a_valid_checksum():
    assert all(p.checksum_ok(pkt) for d, pkt in packets() if d == "S")


def test_parse_final_and_settling():
    r = p.parse_measurement(bytes.fromhex("100bff199101 01fb 01fc be".replace(" ", "")))
    assert (r.weight_kg, r.state, r.impedance) == (65.45, 0x01, (507, 508))
    r = p.parse_measurement(bytes.fromhex("10 0b ff 19 91 00 00 00 00 00 c4".replace(" ", "")))
    assert r.state == 0x00 and r.impedance is None
    assert p.parse_measurement(bytes.fromhex("100bff199101 01fb 01fc bf".replace(" ", ""))) is None  # bad sum


def test_replay_publishes_exactly_once_per_weigh_in():
    s = p.Session()
    results, configs = [], 0
    for d, pkt in packets():
        if d != "S":
            continue
        if s.needs_config(pkt):
            configs += 1
        m = s.feed(pkt)
        if m:
            results.append(m)
    assert s.configured
    assert configs > 0
    # the person stood on, stepped off and on again: one report, the repeat is suppressed (same weight)
    assert len(results) == 1
    m = results[0]
    assert m.weight_kg == 65.45 and m.final
    assert 490 <= m.impedance_ohm <= 515
    assert 490 <= m.impedance2_ohm <= 515
    assert 490 <= m.impedance1_ohm <= 515
    assert m.impedance_ohm == round((m.impedance1_ohm + m.impedance2_ohm) / 2)
    assert s.flush() is None


def test_combine_impedance():
    assert p.combine_impedance(506, 499) == 502
    assert p.combine_impedance(500, None) == 500 and p.combine_impedance(None, 480) == 480
    assert p.combine_impedance(None, None) is None
    assert p.combine_impedance(500, 250) == 500  # disagree: different paths, keep the first


def test_flush_reports_a_steady_non_final_reading():
    s = p.Session()
    pkt = bytes.fromhex("10 0b ff 19 91 00 00 00 00 00 c4".replace(" ", ""))  # settling, never final
    for _ in range(6):
        s.feed(pkt)
    m = s.flush()
    assert m and m.weight_kg == 65.45 and m.impedance_ohm is None and not m.final


def test_ignores_light_objects():
    s = p.Session()
    pkt = bytearray.fromhex("10 0b ff 00 64 01 01 f4 01 f4 00".replace(" ", ""))  # 1.00 kg, final
    pkt[-1] = sum(pkt[:-1]) & 0xFF
    assert all(s.feed(bytes(pkt)) is None for _ in range(20))
