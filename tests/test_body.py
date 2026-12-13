"""Body estimate tests. Run: python3 -m pytest tests/"""
from __future__ import annotations

from pathlib import Path
import importlib.util

_spec = importlib.util.spec_from_file_location("qn_body", Path(__file__).parents[1] / "custom_components/qn_scale/body.py")
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)

REC = {"weight_kg": 66.0, "impedance_ohm": 500}
ADULT_M = {"height_cm": 172, "birth_year": 1990, "sex": "male"}


def test_reference_values():
    assert b.bmi(66.0, 172) == 22.3
    assert b.bmr_kcal(66.0, 172, 36, "male") == 1560  # 660 + 1075 - 180 + 5
    assert b.bmr_kcal(58.0, 160, 30, "female") == 1269  # 580 + 1000 - 150 - 161
    # Sun 2003, male: -10.68 + 0.65*(172²/500) + 0.26*66 + 0.02*500 = 54.94
    assert b.fat_free_mass_kg(66.0, 172, 500, "male") == 54.9


def test_estimate_full_adult():
    e = b.estimate(REC, ADULT_M, 2026)
    assert e["bmi"] == 22.3 and e["bmr_kcal"] == 1560
    assert e["fat_free_mass_kg"] == 54.9 and e["body_fat_pct"] == 16.8


def test_estimate_needs_inputs():
    assert b.estimate(REC, None, 2026) == {"bmi": None, "bmr_kcal": None, "fat_free_mass_kg": None, "body_fat_pct": None}
    only_height = b.estimate(REC, {"height_cm": 172}, 2026)
    assert only_height["bmi"] == 22.3 and only_height["body_fat_pct"] is None and only_height["bmr_kcal"] is None
    no_age = b.estimate(REC, {"height_cm": 172, "sex": "male"}, 2026)  # assumed adult
    assert no_age["body_fat_pct"] == 16.8 and no_age["bmr_kcal"] is None
    no_impedance = b.estimate({"weight_kg": 66.0, "impedance_ohm": None}, ADULT_M, 2026)
    assert no_impedance["bmr_kcal"] == 1560 and no_impedance["body_fat_pct"] is None
    assert b.estimate(None, ADULT_M, 2026)["bmi"] is None


def test_age_limits_and_implausible_results():
    child = {"height_cm": 100, "birth_year": 2021, "sex": "female"}  # 5 years old
    e = b.estimate({"weight_kg": 15.0, "impedance_ohm": 600}, child, 2026)
    assert e["bmi"] == 15.0 and e["bmr_kcal"] is None and e["body_fat_pct"] is None
    # an object on the scale (or a wrong height) can give fat-free mass above body weight: not shown
    e = b.estimate({"weight_kg": 13.85, "impedance_ohm": 500}, ADULT_M, 2026)
    assert e["body_fat_pct"] is None
