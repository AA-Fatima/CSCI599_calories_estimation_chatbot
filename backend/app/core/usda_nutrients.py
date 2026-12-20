"""Extract calories and macros from USDA FoodData Central JSON records.

Nutrients are matched by USDA nutrient id, never by name: a name match such as
"fat" also hits fatty-acid subtypes ("Fatty acids, total saturated", ...), which
was the cause of wrong fat values for about a third of the foods.

Values are per 100 g of food. This module has no third-party dependencies so
scripts can use it without the app's environment.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

# USDA FoodData Central nutrient ids (nutrient.id in the JSON downloads).
ENERGY_KCAL = 1008
ENERGY_ATWATER_SPECIFIC = 2048  # kcal, Foundation foods often only have these
ENERGY_ATWATER_GENERAL = 2047  # kcal
PROTEIN = 1003
TOTAL_FAT = 1004
CARBS_BY_DIFFERENCE = 1005
CARBS_BY_SUMMATION = 1050

# Order of preference when a food has more than one value.
ENERGY_IDS = (ENERGY_KCAL, ENERGY_ATWATER_SPECIFIC, ENERGY_ATWATER_GENERAL)
CARB_IDS = (CARBS_BY_DIFFERENCE, CARBS_BY_SUMMATION)

# Atwater consistency check: flag when 4P + 4C + 9F differs from kcal by more
# than this fraction. The absolute floor keeps near-zero foods (water, coffee,
# spices in tiny amounts) from being flagged for a 1-2 kcal difference.
ATWATER_REL_TOLERANCE = 0.25
ATWATER_ABS_FLOOR_KCAL = 5.0

# Top-level keys of the two USDA download files.
_FOOD_LIST_KEYS = ("FoundationFoods", "SRLegacyFoods", "foods")


@dataclass(frozen=True)
class Portion:
    """One foodPortions entry: ``amount`` x ``unit``/``modifier`` weighs ``gram_weight`` g.

    SR Legacy puts the unit text in ``modifier`` (measureUnit is "undetermined");
    Foundation uses measureUnit (e.g. "tablespoon") and sometimes portionDescription.
    """

    amount: float | None
    unit: str | None
    modifier: str | None
    description: str | None
    gram_weight: float
    sequence: int | None


def extract_portions(food: dict) -> tuple[Portion, ...]:
    portions = []
    for p in food.get("foodPortions") or []:
        grams = p.get("gramWeight")
        if not grams or grams <= 0:
            continue
        unit = ((p.get("measureUnit") or {}).get("name") or "").strip() or None
        if unit == "undetermined":
            unit = None
        portions.append(
            Portion(
                amount=p.get("amount") if p.get("amount") is not None else p.get("value"),
                unit=unit,
                modifier=(p.get("modifier") or "").strip() or None,
                description=(p.get("portionDescription") or "").strip() or None,
                gram_weight=float(grams),
                sequence=p.get("sequenceNumber"),
            )
        )
    return tuple(portions)


@dataclass(frozen=True)
class FoodNutrition:
    """Calories and macros per 100 g for one USDA food."""

    fdc_id: int
    description: str
    source: str
    calories: float
    protein: float
    carbs: float
    fat: float
    energy_nutrient_id: int
    carb_nutrient_id: int
    # Household measures from foodPortions (see Portion); not part of equality.
    portions: tuple[Portion, ...] = field(default=(), compare=False)

    @property
    def atwater_kcal(self) -> float:
        return 4 * self.protein + 4 * self.carbs + 9 * self.fat

    @property
    def atwater_mismatch(self) -> bool:
        """True when macros and calories disagree beyond the tolerance."""
        diff = abs(self.atwater_kcal - self.calories)
        if diff <= ATWATER_ABS_FLOOR_KCAL:
            return False
        if self.calories == 0:
            return True
        return diff / self.calories > ATWATER_REL_TOLERANCE

    def scaled(self, weight_g: float) -> dict[str, float]:
        """Calories and macros for ``weight_g`` grams of this food."""
        factor = weight_g / 100.0
        return {
            "calories": self.calories * factor,
            "protein": self.protein * factor,
            "carbs": self.carbs * factor,
            "fat": self.fat * factor,
        }


@dataclass(frozen=True)
class SkippedFood:
    """A food left out because a required nutrient is missing."""

    fdc_id: int
    description: str
    source: str
    missing: tuple[str, ...]


def _amounts_by_id(food: dict) -> dict[int, float]:
    amounts: dict[int, float] = {}
    for item in food.get("foodNutrients", []):
        nutrient = item.get("nutrient") or {}
        nutrient_id = nutrient.get("id")
        amount = item.get("amount")
        if nutrient_id is None or amount is None:
            continue
        amounts[int(nutrient_id)] = float(amount)
    return amounts


def _first(amounts: dict[int, float], ids: Iterable[int]) -> tuple[int, float] | None:
    for nutrient_id in ids:
        if nutrient_id in amounts:
            return nutrient_id, amounts[nutrient_id]
    return None


def extract(food: dict, source: str) -> FoodNutrition | SkippedFood:
    """Read energy, protein, fat and carbs from one USDA food record.

    Returns ``SkippedFood`` when any of the four is missing: a missing value is
    unknown, not zero, and storing it as zero under-counts calories.
    """
    fdc_id = int(food.get("fdcId", 0))
    description = (food.get("description") or "").strip()
    amounts = _amounts_by_id(food)

    energy = _first(amounts, ENERGY_IDS)
    carbs = _first(amounts, CARB_IDS)
    protein = amounts.get(PROTEIN)
    fat = amounts.get(TOTAL_FAT)

    missing = tuple(
        name
        for name, value in (
            ("energy", energy),
            ("protein", protein),
            ("fat", fat),
            ("carbs", carbs),
        )
        if value is None
    )
    if missing:
        return SkippedFood(fdc_id, description, source, missing)

    assert energy is not None and carbs is not None
    assert protein is not None and fat is not None
    # Carbs "by difference" can be slightly negative for meats (e.g. -0.25 g);
    # negative amounts are measurement noise, so clamp them at zero.
    return FoodNutrition(
        fdc_id=fdc_id,
        description=description,
        source=source,
        calories=max(energy[1], 0.0),
        protein=max(protein, 0.0),
        carbs=max(carbs[1], 0.0),
        fat=max(fat, 0.0),
        energy_nutrient_id=energy[0],
        carb_nutrient_id=carbs[0],
        portions=extract_portions(food),
    )


def iter_usda_file(path: Path, source: str) -> Iterator[FoodNutrition | SkippedFood]:
    """Yield the extraction result for every food with a description in a file."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    foods: list[dict] = []
    for key in _FOOD_LIST_KEYS:
        if data.get(key):
            foods = data[key]
            break
    for food in foods:
        if (food.get("description") or "").strip():
            yield extract(food, source)


def load_usda(
    data_dir: Path,
) -> tuple[dict[int, FoodNutrition], list[SkippedFood]]:
    """Load both USDA files from ``data_dir``.

    Returns the usable foods keyed by fdc_id and the list of skipped foods.
    """
    files = (
        ("USDA_foundation.json", "foundation"),
        ("USDA_sr_legacy.json", "sr_legacy"),
    )
    foods: dict[int, FoodNutrition] = {}
    skipped: list[SkippedFood] = []
    for filename, source in files:
        path = data_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"USDA file not found: {path}")
        for result in iter_usda_file(path, source):
            if isinstance(result, SkippedFood):
                skipped.append(result)
            else:
                foods[result.fdc_id] = result
    return foods, skipped
