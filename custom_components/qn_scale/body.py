"""Body figures estimated from a weigh-in and the person's height, age and sex. Pure Python, no HA imports.

The scale measures only weight and impedance; everything here is a published population formula, so these are
estimates (as in the scale makers' apps), not measurements.

- BMI: weight / height².
- BMR (resting energy, kcal/day): Mifflin-St Jeor, Am J Clin Nutr 1990;51:241-7. Adults.
- Fat-free mass: Sun et al. (NHANES III), Am J Clin Nutr 2003;77:331-40, from height²/resistance, weight and
  resistance, ages 12-94. Developed with hand-to-foot impedance at 50 kHz; a foot-to-foot scale reads the legs
  more than the arms and trunk, so treat body fat as a trend, not an absolute.

Birth year is optional: only BMR uses age. Without it a person is assumed to be an adult (body fat is still given);
with it, the age limits of each formula apply.
"""
from __future__ import annotations

from typing import Any

MALE = "male"
FEMALE = "female"
SEXES = (MALE, FEMALE)

ADULT_AGE = 18
FFM_AGE_RANGE = (12, 94)
PLAUSIBLE_FAT_PCT = (2.0, 70.0)


def bmi(weight_kg: float, height_cm: float) -> float:
    h = height_cm / 100
    return round(weight_kg / (h * h), 1)


def bmr_kcal(weight_kg: float, height_cm: float, age: int, sex: str) -> int:
    """Mifflin-St Jeor."""
    return round(10 * weight_kg + 6.25 * height_cm - 5 * age + (5 if sex == MALE else -161))


def fat_free_mass_kg(weight_kg: float, height_cm: float, resistance_ohm: float, sex: str) -> float:
    """Sun et al. 2003 (NHANES III)."""
    ri = height_cm * height_cm / resistance_ohm  # resistance index, cm²/Ω
    if sex == MALE:
        ffm = -10.68 + 0.65 * ri + 0.26 * weight_kg + 0.02 * resistance_ohm
    else:
        ffm = -9.53 + 0.69 * ri + 0.17 * weight_kg + 0.02 * resistance_ohm
    return round(ffm, 1)


def estimate(record: dict[str, Any] | None, details: dict[str, Any] | None, year: int) -> dict[str, float | int | None]:
    """All figures for one weigh-in record ({"weight_kg", "impedance_ohm", ...}); None where an input is missing."""
    out: dict[str, float | int | None] = {"bmi": None, "bmr_kcal": None, "fat_free_mass_kg": None, "body_fat_pct": None}
    details = details or {}
    height, sex, birth_year = details.get("height_cm"), details.get("sex"), details.get("birth_year")
    if not record or not height:
        return out
    weight = record["weight_kg"]
    out["bmi"] = bmi(weight, height)
    age = year - birth_year if birth_year else None
    if sex not in SEXES:
        return out
    if age is not None and age >= ADULT_AGE:
        out["bmr_kcal"] = bmr_kcal(weight, height, age, sex)
    resistance = record.get("impedance_ohm")
    if resistance and (age is None or FFM_AGE_RANGE[0] <= age <= FFM_AGE_RANGE[1]):
        ffm = fat_free_mass_kg(weight, height, resistance, sex)
        fat_pct = round((weight - ffm) / weight * 100, 1)
        if PLAUSIBLE_FAT_PCT[0] <= fat_pct <= PLAUSIBLE_FAT_PCT[1] and ffm < weight:
            out["fat_free_mass_kg"] = ffm
            out["body_fat_pct"] = fat_pct
    return out
