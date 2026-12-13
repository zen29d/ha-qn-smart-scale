"""Profiles and weigh-in assignment. Pure Python: no Home Assistant imports, state is a plain dict (persisted by HA).

Every weigh-in becomes the *pending* weigh-in. It is assigned to a profile manually (select entity, phone
notification) or automatically when exactly one profile's last weight is within the tolerance. Reassigning or
clearing gives the previous holder their earlier value back, so a wrong tap is never destructive.
"""
from __future__ import annotations

from typing import Any

UNASSIGNED = "Unassigned"


def suggest(weight_kg: float, profiles: dict[str, dict], tolerance_kg: float) -> tuple[str | None, list[str]]:
    """Return (the single matching profile or None, all profiles within tolerance)."""
    close = [
        pid for pid, p in profiles.items()
        if p.get("current") and abs(p["current"]["weight_kg"] - weight_kg) <= tolerance_kg
    ]
    return (close[0] if len(close) == 1 else None), close


class Assignments:
    """state = {"pending": {...measurement, "at": iso, "assigned_to": pid|None} | None,
                "profiles": {pid: {"current": rec|None, "previous": rec|None}}}"""

    def __init__(self, state: dict[str, Any] | None, profile_ids: list[str]) -> None:
        state = state or {}
        self.pending: dict | None = state.get("pending")
        stored = state.get("profiles", {})
        self.profiles: dict[str, dict] = {pid: stored.get(pid, {"current": None, "previous": None}) for pid in profile_ids}
        if self.pending and self.pending.get("assigned_to") not in self.profiles:
            self.pending["assigned_to"] = None  # its profile was removed

    def as_state(self) -> dict[str, Any]:
        return {"pending": self.pending, "profiles": self.profiles}

    def new_weigh_in(self, record: dict, auto: bool, tolerance_kg: float) -> tuple[str | None, list[str]]:
        """Store a new weigh-in as pending; auto-assign when enabled and unambiguous. Returns (assigned, candidates)."""
        self.pending = {**record, "assigned_to": None}
        match, candidates = suggest(record["weight_kg"], self.profiles, tolerance_kg)
        if auto and match:
            self.assign(match)
        return self.pending["assigned_to"], candidates

    def assign(self, pid: str | None) -> bool:
        """Assign the pending weigh-in to pid (None = unassign). False if there is nothing to assign or pid unknown."""
        if self.pending is None or (pid is not None and pid not in self.profiles):
            return False
        old = self.pending.get("assigned_to")
        if old == pid:
            return True
        record = {k: v for k, v in self.pending.items() if k != "assigned_to"}
        if old is not None:  # give the previous holder its earlier value back
            prof = self.profiles[old]
            prof["current"], prof["previous"] = prof["previous"], None
        if pid is not None:
            prof = self.profiles[pid]
            prof["previous"], prof["current"] = prof["current"], record
        self.pending["assigned_to"] = pid
        return True
