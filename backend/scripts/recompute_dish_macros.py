"""Recompute ingredient calories and macros in data/dishes.xlsx from USDA.

Each ingredient's calories, protein, carbs and fat become
USDA value per 100 g (by usda_fdc_id) x weight_g / 100, rounded to 0.1.
The dish's total calories become the sum of its ingredients. Ingredients with
no usda_fdc_id, or one that is not a usable USDA food, keep their old values
and are listed in the report.

Usage (from backend/):
    python scripts/recompute_dish_macros.py            # write the changes
    python scripts/recompute_dish_macros.py --dry-run  # report only
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

import openpyxl

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.usda_nutrients import load_usda  # noqa: E402

DATA_DIR = BACKEND_DIR / "data"
DISHES_PATH = DATA_DIR / "dishes.xlsx"
REPORTS_DIR = DATA_DIR / "reports"

MACROS = ("calories", "protein", "carbs", "fat")

# Ingredients pointing at a USDA food that cannot be used (a required nutrient
# is missing) are moved to an equivalent complete food: fdc_id -> (fdc_id, name).
# 748608 "Oil, olive, extra virgin" (Foundation) has no total-fat value.
REPLACEMENTS = {748608: (171413, "Oil, olive, salad or cooking")}

# Ingredients that had no usda_fdc_id, linked by name (chosen 20 Dec 2026).
LINKS = {
    "Zucchini, raw": (2685568, "Squash, summer, green, zucchini, includes skin, raw"),
    "Caramel, soft": (167974, "Candies, caramels"),
}


def _round(value: float) -> float:
    return round(value + 0.0, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="do not write dishes.xlsx")
    args = parser.parse_args()

    foods, _ = load_usda(DATA_DIR)

    wb = openpyxl.load_workbook(DISHES_PATH)
    ws = wb["dishes"]
    header = [c.value for c in ws[1]]
    col = {name: header.index(name) + 1 for name in header}

    report_rows: list[list] = []
    problems: list[str] = []
    n_ingredients = n_changed = n_dishes_changed = 0

    for row in range(2, ws.max_row + 1):
        dish_name = ws.cell(row, col["dish_name"]).value
        raw = ws.cell(row, col["ingredients"]).value
        if not dish_name or not raw:
            continue
        ingredients = json.loads(raw)

        for ing in ingredients:
            n_ingredients += 1
            fdc_id = ing.get("usda_fdc_id")
            if not fdc_id and ing.get("name") in LINKS:
                new_id, new_name = LINKS[ing["name"]]
                problems.append(
                    f"{dish_name}: {ing.get('name')!r} linked to {new_name!r} ({new_id})"
                )
                fdc_id, ing["usda_fdc_id"], ing["name"] = new_id, new_id, new_name
            if fdc_id and int(fdc_id) in REPLACEMENTS:
                new_id, new_name = REPLACEMENTS[int(fdc_id)]
                problems.append(
                    f"{dish_name}: {ing.get('name')!r} ({fdc_id}) replaced by {new_name!r} ({new_id})"
                )
                fdc_id, ing["usda_fdc_id"], ing["name"] = new_id, new_id, new_name
            food = foods.get(int(fdc_id)) if fdc_id else None
            if food is None:
                reason = "no usda_fdc_id" if not fdc_id else f"fdc_id {fdc_id} not usable"
                problems.append(f"{dish_name}: {ing.get('name')!r} kept as is ({reason})")
                continue

            new = {k: _round(v) for k, v in food.scaled(float(ing["weight_g"])).items()}
            old = {k: ing.get(k) for k in MACROS}
            if any(old[k] is None or abs(float(old[k]) - new[k]) > 0.05 for k in MACROS):
                n_changed += 1
                report_rows.append(
                    [dish_name, ing.get("name"), fdc_id, ing["weight_g"]]
                    + [old[k] for k in MACROS]
                    + [new[k] for k in MACROS]
                )
            if ing.get("name") != food.description:
                problems.append(
                    f"{dish_name}: name {ing.get('name')!r} differs from USDA "
                    f"{fdc_id} {food.description!r}"
                )
            ing.update(new)

        old_total = ws.cell(row, col["calories"]).value
        new_total = _round(sum(float(i.get("calories") or 0) for i in ingredients))
        if old_total is None or abs(float(old_total) - new_total) > 0.05:
            n_dishes_changed += 1
            report_rows.append(
                [
                    dish_name,
                    "== DISH TOTAL ==",
                    "",
                    ws.cell(row, col["weight (g)"]).value,
                    old_total,
                    "",
                    "",
                    "",
                    new_total,
                    "",
                    "",
                    "",
                ]
            )

        weight = ws.cell(row, col["weight (g)"]).value
        weight_sum = sum(float(i["weight_g"]) for i in ingredients)
        if weight is not None and abs(float(weight) - weight_sum) > 0.5:
            problems.append(
                f"{dish_name}: dish weight {weight} g != sum of ingredients {weight_sum} g"
            )

        if not args.dry_run:
            ws.cell(row, col["ingredients"]).value = json.dumps(ingredients, ensure_ascii=False)
            ws.cell(row, col["calories"]).value = new_total

    report_path = _write_report(report_rows) if report_rows else None

    if not args.dry_run:
        wb.save(DISHES_PATH)

    print(f"Ingredients: {n_ingredients}, changed: {n_changed}")
    print(f"Dishes whose total calories changed: {n_dishes_changed}")
    if report_path:
        print(f"Report: {report_path.relative_to(BACKEND_DIR)}")
    print(f"Notes ({len(problems)}):")
    for p in problems:
        print("  -", p)
    if args.dry_run:
        print("Dry run: dishes.xlsx not modified")


def _new_report_path() -> Path:
    """Dated path that never overwrites an earlier report (adds _2, _3, ...)."""
    stem = f"dish_macro_recompute_{date.today().isoformat()}"
    path = REPORTS_DIR / f"{stem}.csv"
    n = 2
    while path.exists():
        path = REPORTS_DIR / f"{stem}_{n}.csv"
        n += 1
    return path


def _write_report(report_rows: list[list]) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = _new_report_path()
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["dish", "ingredient", "usda_fdc_id", "weight_g"]
            + [f"old_{k}" for k in MACROS]
            + [f"new_{k}" for k in MACROS]
        )
        writer.writerows(report_rows)
    return path


if __name__ == "__main__":
    main()
