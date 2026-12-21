"""Daily targets from a profile: BMI, energy (Mifflin-St Jeor x activity, goal) and macros.

Pure functions, no database: targets are computed when read, never stored, so a formula
change needs no migration. Adults only (the equations were validated on adults).
Every number below carries its source; the defaults were decided on 21 Dec 2026.

Sources:
- BMI categories: WHO, "Obesity: preventing and managing the global epidemic", Technical
  Report Series 894 (2000).
- BMR: Mifflin MD, St Jeor ST et al., "A new predictive equation for resting energy
  expenditure in healthy individuals", Am J Clin Nutr 51(2):241-247 (1990).
- Activity factors 1.2 / 1.375 / 1.55 / 1.725 / 1.9: the widely used physical-activity
  multipliers applied to BMR (e.g. McArdle, Katch & Katch, Exercise Physiology). They are
  conventions, not measurements: the result is an estimate.
- Goal +/-500 kcal/day (about 0.5 kg/week): NHLBI, "Clinical Guidelines on the
  Identification, Evaluation, and Treatment of Overweight and Obesity in Adults" (1998),
  which recommends a 500-1000 kcal/day deficit.
- Minimum 1200 kcal (women) / 1500 kcal (men) when losing weight: commonly used floors
  for unsupervised diets, consistent with NHLBI (1998) low-calorie diets of 1000-1200
  kcal/day for women and 1200-1600 for men.
- Protein 1.2 g/kg: above the RDA of 0.8 g/kg (Institute of Medicine, Dietary Reference
  Intakes for Energy, Carbohydrate, Fiber, Fat, Fatty Acids, Cholesterol, Protein, and
  Amino Acids, 2005) and at the low end of 1.2-2.0 g/kg for active adults (Thomas, Erdman
  & Burke, ACSM / Academy of Nutrition and Dietetics / Dietitians of Canada joint position,
  Med Sci Sports Exerc 48(3):543-568, 2016).
- Fat 30% of energy: inside the AMDR of 20-35% (IOM 2005) and at the WHO upper guide of
  30% (WHO Healthy diet fact sheet).
- Carbohydrate: the rest of the energy; checked against the AMDR of 45-65% (IOM 2005).
  Protein's AMDR is 10-35%.
- Energy per gram: 4 kcal protein, 4 kcal carbohydrate, 9 kcal fat (Atwater factors).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

ACTIVITY_FACTORS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}
GOAL_KCAL = {"lose": -500, "maintain": 0, "gain": 500}
MIN_KCAL = {"female": 1200, "male": 1500}  # floors when losing weight
PROTEIN_G_PER_KG = 1.2
FAT_ENERGY_SHARE = 0.30
KCAL_PER_G = {"protein": 4, "carbs": 4, "fat": 9}
AMDR = {"protein": (0.10, 0.35), "carbs": (0.45, 0.65), "fat": (0.20, 0.35)}
MIN_AGE = 18


@dataclass
class Targets:
    age: int
    bmi: float
    bmi_category: str
    bmr: float
    tdee: float  # BMR x activity: maintenance energy
    calories: float  # daily target after the goal (and the floor)
    protein_g: float
    fat_g: float
    carbs_g: float
    notes: list[str] = field(default_factory=list)  # adjustments and warnings, for the user


def age_on(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def bmi(weight_kg: float, height_cm: float) -> float:
    return weight_kg / (height_cm / 100) ** 2


def bmi_category(value: float) -> str:
    if value < 18.5:
        return "underweight"
    if value < 25:
        return "normal"
    if value < 30:
        return "overweight"
    return "obese"


def mifflin_st_jeor(sex: str, weight_kg: float, height_cm: float, age: int) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + (5 if sex == "male" else -161)


def compute(
    sex: str,
    birth_date: date,
    height_cm: float,
    weight_kg: float,
    activity_level: str,
    goal: str,
    today: date,
) -> Targets:
    age = age_on(birth_date, today)
    if age < MIN_AGE:
        raise ValueError(f"targets are for adults ({MIN_AGE}+) only")
    notes: list[str] = []
    b = bmi(weight_kg, height_cm)
    bmr = mifflin_st_jeor(sex, weight_kg, height_cm, age)
    tdee = bmr * ACTIVITY_FACTORS[activity_level]
    kcal = tdee + GOAL_KCAL[goal]
    if GOAL_KCAL[goal] < 0 and kcal < MIN_KCAL[sex]:
        if tdee <= MIN_KCAL[sex]:  # never a target above maintenance for weight loss
            kcal = tdee
            notes.append(
                f"your maintenance energy is at or below {MIN_KCAL[sex]} kcal: no deficit applied"
            )
        else:
            kcal = MIN_KCAL[sex]
            notes.append(f"raised to the minimum of {MIN_KCAL[sex]} kcal for weight loss")

    protein = PROTEIN_G_PER_KG * weight_kg
    fat = FAT_ENERGY_SHARE * kcal / KCAL_PER_G["fat"]
    carbs = max(0.0, (kcal - protein * KCAL_PER_G["protein"] - fat * KCAL_PER_G["fat"]))
    carbs /= KCAL_PER_G["carbs"]
    shares = {
        "protein": protein * KCAL_PER_G["protein"] / kcal,
        "carbs": carbs * KCAL_PER_G["carbs"] / kcal,
        "fat": fat * KCAL_PER_G["fat"] / kcal,
    }
    for macro, (lo, hi) in AMDR.items():
        if not lo <= round(shares[macro], 3) <= hi:
            notes.append(
                f"{macro} is {shares[macro]:.0%} of energy, outside the usual "
                f"{lo:.0%}-{hi:.0%} range"
            )
    return Targets(
        age=age,
        bmi=round(b, 1),
        bmi_category=bmi_category(b),
        bmr=round(bmr),
        tdee=round(tdee),
        calories=round(kcal),
        protein_g=round(protein),
        fat_g=round(fat),
        carbs_g=round(carbs),
        notes=notes,
    )
