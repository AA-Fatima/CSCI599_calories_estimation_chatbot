"""Convert USDA JSON files to SQLite database (data/usda.db).

Nutrients are extracted by USDA nutrient id (see app/core/usda_nutrients.py).
Foods missing energy, protein, fat or carbs are left out instead of being
stored with zeros; they are listed in data/usda_skipped.csv.
"""

import csv
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.usda_nutrients import load_usda  # noqa: E402

DATA_DIR = BACKEND_DIR / "data"
DB_PATH = DATA_DIR / "usda.db"
SKIPPED_PATH = DATA_DIR / "usda_skipped.csv"
ATWATER_PATH = DATA_DIR / "usda_atwater_warnings.csv"


def create_database() -> None:
    foods, skipped = load_usda(DATA_DIR)

    if DB_PATH.exists():
        DB_PATH.unlink()
        print("Removed old database")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE foods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fdc_id INTEGER UNIQUE NOT NULL,
            description TEXT NOT NULL,
            description_lower TEXT NOT NULL,
            calories REAL NOT NULL,
            protein REAL NOT NULL,
            carbs REAL NOT NULL,
            fat REAL NOT NULL,
            source TEXT NOT NULL
        )
        """
    )
    cursor.execute("CREATE INDEX idx_description_lower ON foods(description_lower)")

    cursor.executemany(
        """
        INSERT INTO foods
            (fdc_id, description, description_lower, calories, protein, carbs, fat, source)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                f.fdc_id,
                f.description,
                f.description.lower(),
                f.calories,
                f.protein,
                f.carbs,
                f.fat,
                f.source,
            )
            for f in foods.values()
        ],
    )
    conn.commit()
    conn.close()

    with open(SKIPPED_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["fdc_id", "source", "description", "missing"])
        for s in skipped:
            writer.writerow([s.fdc_id, s.source, s.description, "|".join(s.missing)])

    warnings = [f for f in foods.values() if f.atwater_mismatch]
    with open(ATWATER_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["fdc_id", "source", "description", "kcal", "atwater_kcal", "protein", "carbs", "fat"]
        )
        for f in sorted(warnings, key=lambda f: f.fdc_id):
            writer.writerow(
                [
                    f.fdc_id,
                    f.source,
                    f.description,
                    f.calories,
                    round(f.atwater_kcal, 1),
                    f.protein,
                    f.carbs,
                    f.fat,
                ]
            )

    print(f"Inserted {len(foods)} foods into {DB_PATH}")
    print(f"Skipped {len(skipped)} foods with missing nutrients -> {SKIPPED_PATH.name}")
    print(
        f"Atwater check: {len(warnings)} foods where 4P+4C+9F differs from kcal "
        f"by >25% -> {ATWATER_PATH.name}"
    )


if __name__ == "__main__":
    create_database()
