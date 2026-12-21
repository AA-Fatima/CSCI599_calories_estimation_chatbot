"""Targets: BMI, Mifflin-St Jeor x activity, goal, floors and macros (pure, hand-checked)."""

from datetime import date

import pytest

from app.services import targets as t

TODAY = date(2026, 12, 21)


def test_age_counts_the_birthday():
    assert t.age_on(date(1996, 12, 21), TODAY) == 30
    assert t.age_on(date(1996, 12, 22), TODAY) == 29


def test_bmi_categories():
    assert t.bmi(70, 175) == pytest.approx(22.857, abs=1e-3)
    assert [t.bmi_category(x) for x in (18.4, 18.5, 24.9, 25, 29.9, 30)] == [
        "underweight", "normal", "normal", "overweight", "overweight", "obese",
    ]  # fmt: skip


def test_mifflin_st_jeor():
    # 10*70 + 6.25*175 - 5*30 + 5 = 1648.75 ; women: -161 instead of +5
    assert t.mifflin_st_jeor("male", 70, 175, 30) == pytest.approx(1648.75)
    assert t.mifflin_st_jeor("female", 70, 175, 30) == pytest.approx(1482.75)


def test_maintain_male_moderate():
    r = t.compute("male", date(1996, 1, 1), 175, 70, "moderate", "maintain", TODAY)
    assert (r.age, r.bmr, r.tdee, r.calories) == (30, 1649, 2556, 2556)  # 1648.75 * 1.55
    assert r.protein_g == 84  # 1.2 g/kg
    assert r.fat_g == 85  # 30% of 2555.6 kcal / 9
    assert r.carbs_g == 363  # (2555.6 - 336 - 766.7) / 4
    assert r.notes == []


def test_gain_adds_500():
    r = t.compute("male", date(1996, 1, 1), 175, 70, "moderate", "gain", TODAY)
    assert r.calories == 3056


def test_lose_is_raised_to_the_floor():
    # BMR 1270.25, TDEE 1524.3, -500 = 1024 < 1200 -> 1200
    r = t.compute("female", date(1986, 1, 1), 165, 60, "sedentary", "lose", TODAY)
    assert r.calories == 1200 and "minimum of 1200" in r.notes[0]


def test_lose_never_goes_above_maintenance():
    # BMR 876.5, TDEE 1051.8 <= 1200: no deficit, and not raised above maintenance
    r = t.compute("female", date(1956, 1, 1), 150, 45, "sedentary", "lose", TODAY)
    assert r.calories == r.tdee == 1052 and "no deficit" in r.notes[0]


def test_male_floor_is_1500():
    # BMR 10*55 + 6.25*165 - 5*60 + 5 = 1286.25, TDEE 1543.5, -500 = 1043.5 -> 1500
    r = t.compute("male", date(1966, 1, 1), 165, 55, "sedentary", "lose", TODAY)
    assert r.calories == 1500


def test_macro_shares_outside_amdr_are_flagged():
    # 200 kg -> 240 g protein = 960 kcal of 2352: 41% (> 35%), carbs then < 45%
    r = t.compute("female", date(1946, 1, 1), 150, 200, "sedentary", "lose", TODAY)
    assert any(n.startswith("protein is") for n in r.notes)
    assert any(n.startswith("carbs is") for n in r.notes)


def test_adults_only():
    with pytest.raises(ValueError):
        t.compute("male", date(2010, 1, 1), 160, 50, "light", "maintain", TODAY)
