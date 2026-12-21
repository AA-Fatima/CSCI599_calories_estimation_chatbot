"""Meal time windows, energy shares and weekend days, from data files (never from code).

The user's country picks the rows; "*" is used when the country has none. Windows are
local hours [start, end); snacks have no window (any time).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
WINDOWS_PATH = DATA / "meal_windows.csv"
WEEKEND_PATH = DATA / "weekend_days.csv"
MEALS = ("breakfast", "lunch", "dinner", "snack")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # datetime.weekday() order


@dataclass(frozen=True)
class Window:
    meal: str
    start: float | None  # local hour, inclusive
    end: float | None  # local hour, exclusive (24 = midnight)
    share: float  # expected share of the day's energy

    def contains(self, hour: float) -> bool:
        return self.start is not None and self.start <= hour < self.end


def _country_key(country: str | None) -> str:
    return (country or "*").strip().lower() or "*"


@lru_cache
def _windows(path: Path = WINDOWS_PATH) -> dict[str, dict[str, Window]]:
    out: dict[str, dict[str, Window]] = {}
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["meal"] not in MEALS:
                raise ValueError(f"{path.name}: unknown meal {r['meal']!r}")
            w = Window(
                r["meal"],
                float(r["start_hour"]) if r["start_hour"] else None,
                float(r["end_hour"]) if r["end_hour"] else None,
                float(r["share"]),
            )
            out.setdefault(_country_key(r["country"]), {})[w.meal] = w
    for country, rows in out.items():
        if set(rows) != set(MEALS):
            raise ValueError(f"{path.name}: {country!r} must have a row for each meal")
    return out


@lru_cache
def _weekends(path: Path = WEEKEND_PATH) -> dict[str, frozenset[int]]:
    with path.open(encoding="utf-8") as f:
        return {
            _country_key(r["country"]): frozenset(DAYS.index(d.strip()) for d in r["days"].split(","))
            for r in csv.DictReader(f)
        }  # fmt: skip


def windows_for(country: str | None) -> dict[str, Window]:
    table = _windows()
    return table.get(_country_key(country), table["*"])


def weekend_for(country: str | None) -> frozenset[int]:
    table = _weekends()
    return table.get(_country_key(country), table["*"])


def meal_by_time(hour: float, country: str | None) -> str:
    """The time-only rule: the meal whose window holds the hour, else snack."""
    for w in windows_for(country).values():
        if w.contains(hour):
            return w.meal
    return "snack"
