"""Assignment tests. Run: python3 -m pytest tests/"""
from __future__ import annotations

from pathlib import Path
import importlib.util

_spec = importlib.util.spec_from_file_location("qn_people", Path(__file__).parents[1] / "custom_components/qn_scale/people.py")
pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pp)


def rec(w, at="t"):
    return {"weight_kg": w, "impedance_ohm": 500, "impedance2_ohm": 501, "at": at}


def test_manual_assign_and_reassign_restores_previous():
    a = pp.Assignments(None, ["zen", "guest"])
    a.new_weigh_in(rec(65.4, "t1"), auto=False, tolerance_kg=2)
    assert a.assign("zen") and a.profiles["zen"]["current"]["weight_kg"] == 65.4
    a.new_weigh_in(rec(58.1, "t2"), auto=False, tolerance_kg=2)
    a.assign("zen")  # wrong person tapped
    assert a.profiles["zen"]["current"]["weight_kg"] == 58.1
    a.assign("guest")  # fixed: zen gets 65.4 back
    assert a.profiles["zen"]["current"]["weight_kg"] == 65.4
    assert a.profiles["guest"]["current"]["weight_kg"] == 58.1
    a.assign(None)  # unassign entirely
    assert a.profiles["guest"]["current"] is None and a.pending["assigned_to"] is None


def test_auto_assigns_only_when_unambiguous():
    a = pp.Assignments(None, ["zen", "guest"])
    a.new_weigh_in(rec(65.4), auto=False, tolerance_kg=2)
    a.assign("zen")
    a.new_weigh_in(rec(58.1), auto=False, tolerance_kg=2)
    a.assign("guest")
    assigned, cands = a.new_weigh_in(rec(65.9), auto=True, tolerance_kg=2)
    assert assigned == "zen" and cands == ["zen"]
    assigned, cands = a.new_weigh_in(rec(62.0), auto=True, tolerance_kg=4)  # 3.9 kg from both
    assert assigned is None and sorted(cands) == ["guest", "zen"]
    assigned, _ = a.new_weigh_in(rec(80.0), auto=True, tolerance_kg=2)  # nobody close
    assert assigned is None


def test_auto_off_never_assigns_but_still_suggests():
    a = pp.Assignments(None, ["zen"])
    a.new_weigh_in(rec(65.4), auto=False, tolerance_kg=2)
    a.assign("zen")
    assigned, cands = a.new_weigh_in(rec(65.5), auto=False, tolerance_kg=2)
    assert assigned is None and cands == ["zen"]


def test_state_round_trip_and_removed_profile():
    a = pp.Assignments(None, ["zen", "guest"])
    a.new_weigh_in(rec(58.1), auto=False, tolerance_kg=2)
    a.assign("guest")
    b = pp.Assignments(a.as_state(), ["zen"])  # guest profile deleted
    assert "guest" not in b.profiles and b.pending["assigned_to"] is None
    assert not b.assign("guest") and b.assign("zen")
