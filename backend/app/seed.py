"""Load all reference data into PostgreSQL. Safe to run any number of times.

    python -m app.seed                     # load everything
    python -m app.seed --overwrite-dishes  # also replace dishes already in the DB with dishes.xlsx
    python -m app.seed --reembed           # recompute every embedding (after changing the model)

With Docker: docker compose exec backend python -m app.seed

Steps:
1. Apply database migrations (alembic upgrade head).
2. USDA foods: read the two USDA JSON files (rule in DATA_SOURCES.md) and upsert by
   fdc_id. Reports of skipped foods and Atwater mismatches go to backend/data/.
3. Dishes from dishes.xlsx: insert dishes that are not in the DB yet (matched by name
   and country). Existing dishes are kept unless --overwrite-dishes is given, so edits
   made in the admin panel are never replaced without asking.
4. Missing dishes from missing_dishes.json (if present): insert the ones not in the DB.
5. USDA portions (foodPortions in the USDA JSON): synced with the JSON.
6. Dish families and per-country defaults from data/review/dish_families.csv: synced
   (rows marked in_family = no are left out; a row marked x is the default for its
   dish's country, with that row's proposed_ask_first as ask_first).
7. Aliases from data/dish_aliases.csv (source reviewed_csv or llm_generated), data/usda_aliases.csv and
   data/family_aliases.csv (family, alias), and dish
   portions from data/dish_portions.csv, if those files exist: synced (aliases from
   other sources, e.g. pending user queries, are never touched).

Normalized names (dishes.name_norm, usda_foods.description_norm) are filled for every row.

Embeddings are computed only for new rows, rows whose text changed, or rows without
one, so a second run does no work and does not load the embedding model.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openpyxl
from loguru import logger
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import BASE_DIR, settings
from app.core.usda_nutrients import FoodNutrition, SkippedFood, load_usda
from app.matching.normalize import normalize

DATA_DIR = BASE_DIR / "data"
DISHES_PATH = DATA_DIR / "dishes.xlsx"
MISSING_DISHES_PATH = DATA_DIR / "missing_dishes.json"
SKIPPED_REPORT = DATA_DIR / "usda_skipped.csv"
ATWATER_REPORT = DATA_DIR / "usda_atwater_warnings.csv"
FAMILIES_PATH = DATA_DIR / "review" / "dish_families.csv"
DISH_ALIASES_PATH = DATA_DIR / "dish_aliases.csv"  # built by scripts/build_dish_aliases.py
FILE_ALIAS_SOURCES = ("reviewed_csv", "llm_generated")
USDA_ALIASES_PATH = DATA_DIR / "usda_aliases.csv"
DISH_PORTIONS_PATH = DATA_DIR / "dish_portions.csv"
FAMILY_ALIASES_PATH = DATA_DIR / "family_aliases.csv"

INSERT_CHUNK = 500


# --------------------------------------------------------------------------- helpers


def run_migrations() -> None:
    """alembic upgrade head (runs its own event loop, so call it before asyncio.run)."""
    from alembic.config import Config

    from alembic import command

    command.upgrade(Config(str(BASE_DIR / "alembic.ini")), "head")


def _embedder() -> Callable[[list[str]], list[list[float]]]:
    """Load the embedding model only when something needs embedding."""
    from app.services.embedding import embedding_service

    def encode(texts: list[str]) -> list[list[float]]:
        return embedding_service.encode_batch(texts, batch_size=settings.migration_batch_size)

    return encode


def _chunks(items: Sequence[Any], size: int = INSERT_CHUNK):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _read_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _parse_dt(value: Any) -> datetime | None:
    """ISO string -> timezone-aware datetime (naive values are taken as UTC)."""
    if value is None:
        return None
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# --------------------------------------------------------------------------- USDA


def _write_usda_reports(foods: dict[int, FoodNutrition], skipped: list[SkippedFood]) -> int:
    with open(SKIPPED_REPORT, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["fdc_id", "source", "description", "missing"])
        for s in skipped:
            writer.writerow([s.fdc_id, s.source, s.description, "|".join(s.missing)])

    warnings = sorted((f for f in foods.values() if f.atwater_mismatch), key=lambda f: f.fdc_id)
    with open(ATWATER_REPORT, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["fdc_id", "source", "description", "kcal", "atwater_kcal", "protein", "carbs", "fat"]
        )
        for f in warnings:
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
    return len(warnings)


async def seed_usda(
    db: AsyncSession, reembed: bool
) -> tuple[dict[str, int], dict[int, FoodNutrition]]:
    from app.models.database import USDAFood

    logger.info("USDA: reading JSON files...")
    foods, skipped = await asyncio.to_thread(load_usda, DATA_DIR)
    n_warnings = _write_usda_reports(foods, skipped)
    logger.info(
        f"USDA: {len(foods)} usable foods, {len(skipped)} skipped (missing nutrients) "
        f"-> {SKIPPED_REPORT.name}; {n_warnings} Atwater warnings -> {ATWATER_REPORT.name}"
    )

    result = await db.execute(
        select(
            USDAFood.fdc_id,
            USDAFood.description,
            USDAFood.calories,
            USDAFood.protein,
            USDAFood.carbs,
            USDAFood.fat,
            USDAFood.source,
            USDAFood.embedding.is_not(None),
            USDAFood.description_norm,
        )
    )
    existing = {row[0]: row[1:] for row in result.all()}

    write_ids: set[int] = set()
    needs_embedding: set[int] = set()
    for f in foods.values():
        old = existing.get(f.fdc_id)
        values = (f.description, f.calories, f.protein, f.carbs, f.fat, f.source)
        if old is None or tuple(old[:6]) != values or old[7] != normalize(f.description):
            write_ids.add(f.fdc_id)
        if old is None or reembed or not old[6] or old[0] != f.description:
            needs_embedding.add(f.fdc_id)
            write_ids.add(f.fdc_id)
    to_write = [foods[i] for i in sorted(write_ids)]

    embeddings: dict[int, list[float]] = {}
    if needs_embedding:
        logger.info(f"USDA: computing {len(needs_embedding)} embeddings...")
        ids = sorted(needs_embedding)
        vectors = _embedder()([foods[i].description for i in ids])  # normalized by the service
        embeddings = dict(zip(ids, vectors, strict=True))

    for chunk in _chunks(to_write):
        rows = []
        for f in chunk:
            row = {
                "fdc_id": f.fdc_id,
                "description": f.description,
                "description_lower": f.description.lower(),
                "description_norm": normalize(f.description),
                "calories": f.calories,
                "protein": f.protein,
                "carbs": f.carbs,
                "fat": f.fat,
                "source": f.source,
            }
            if f.fdc_id in embeddings:
                row["embedding"] = embeddings[f.fdc_id]
            rows.append(row)
        # Rows with and without a new embedding need different UPDATE column lists.
        for with_emb in (True, False):
            group = [r for r in rows if ("embedding" in r) == with_emb]
            if not group:
                continue
            stmt = pg_insert(USDAFood).values(group)
            update_cols = {c: stmt.excluded[c] for c in group[0] if c != "fdc_id"}
            await db.execute(
                stmt.on_conflict_do_update(index_elements=["fdc_id"], set_=update_cols)
            )
    await db.commit()

    stale = sorted(set(existing) - set(foods))
    if stale:
        logger.warning(
            f"USDA: {len(stale)} foods in the DB are not in the JSON files (kept): {stale[:10]}..."
        )
    inserted = sum(1 for f in to_write if f.fdc_id not in existing)
    counts = {
        "inserted": inserted,
        "updated": len(to_write) - inserted,
        "unchanged": len(foods) - len(to_write),
    }
    return counts, foods


async def seed_usda_portions(db: AsyncSession, foods: dict[int, FoodNutrition]) -> dict[str, int]:
    """Replace usda_portions with the JSON's foodPortions when they differ."""
    from sqlalchemy import delete

    from app.models.database import USDAPortion

    wanted = {
        (fdc, p.amount, p.unit, p.modifier, p.description, p.gram_weight, p.sequence)
        for fdc, f in foods.items()
        for p in f.portions
    }
    rows = await db.execute(
        select(
            USDAPortion.fdc_id,
            USDAPortion.amount,
            USDAPortion.unit,
            USDAPortion.modifier,
            USDAPortion.description,
            USDAPortion.gram_weight,
            USDAPortion.sequence,
        )
    )
    if set(rows.all()) == wanted:
        return {"portions": len(wanted), "changed": 0}
    await db.execute(delete(USDAPortion))
    keys = ("fdc_id", "amount", "unit", "modifier", "description", "gram_weight", "sequence")
    for chunk in _chunks(sorted(wanted, key=lambda r: (r[0], r[6] or 0, r[5]))):
        await db.execute(
            pg_insert(USDAPortion).values([dict(zip(keys, r, strict=True)) for r in chunk])
        )
    await db.commit()
    return {"portions": len(wanted), "changed": 1}


# --------------------------------------------------------------------------- dishes


def _read_dishes() -> list[dict[str, Any]]:
    ws = openpyxl.load_workbook(DISHES_PATH, read_only=True)["dishes"]
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() for h in next(rows)]
    dishes = []
    for values in rows:
        row = dict(zip(header, values, strict=False))
        name = str(row.get("dish_name") or "").strip()
        if not name:
            continue
        ingredients = json.loads(row.get("ingredients") or "[]")

        def total(key: str, items: list[dict] = ingredients) -> float:
            return round(sum(float(i.get(key) or 0) for i in items), 1)

        dishes.append(
            {
                "dish_name": name,
                "country": str(row.get("country") or "").strip(),
                "ingredients": ingredients,
                "total_calories": total("calories"),
                "total_protein": total("protein"),
                "total_carbs": total("carbs"),
                "total_fat": total("fat"),
            }
        )
    return dishes


def _dish_key(name: str, country: str) -> tuple[str, str]:
    return name.strip().lower(), country.strip().lower()


async def seed_dishes(db: AsyncSession, overwrite: bool, reembed: bool) -> dict[str, int]:
    from app.models.database import Dish

    dishes = await asyncio.to_thread(_read_dishes)
    logger.info(f"Dishes: {len(dishes)} in {DISHES_PATH.name}")

    existing = {
        _dish_key(d.dish_name, d.country): d for d in (await db.execute(select(Dish))).scalars()
    }
    fields = ("ingredients", "total_calories", "total_protein", "total_carbs", "total_fat")

    new, changed, differing, need_emb = [], [], 0, []
    for d in dishes:
        old = existing.get(_dish_key(d["dish_name"], d["country"]))
        if old is None:
            new.append(d)
            need_emb.append(d)
            continue
        differs = any(getattr(old, f) != d[f] for f in fields)
        if differs and overwrite:
            changed.append((old, d))
        elif differs:
            differing += 1
        if reembed or old.embedding is None:
            need_emb.append(d)

    vectors: dict[tuple[str, str], list[float]] = {}
    if need_emb:
        logger.info(f"Dishes: computing {len(need_emb)} embeddings...")
        encoded = _embedder()([d["dish_name"] for d in need_emb])  # normalized by the service
        vectors = {
            _dish_key(d["dish_name"], d["country"]): v
            for d, v in zip(need_emb, encoded, strict=True)
        }

    for d in new:
        db.add(Dish(**d, embedding=vectors[_dish_key(d["dish_name"], d["country"])]))
    for old, d in changed:
        for f in fields:
            setattr(old, f, d[f])
    for key, vector in vectors.items():
        if key in existing:
            existing[key].embedding = vector
    for old in existing.values():
        if old.name_norm != normalize(old.dish_name):
            old.name_norm = normalize(old.dish_name)
    await db.commit()

    if differing:
        logger.warning(
            f"Dishes: {differing} dishes in the DB differ from {DISHES_PATH.name} and were kept "
            "(edited in the admin panel?). Run with --overwrite-dishes to replace them."
        )
    return {
        "inserted": len(new),
        "updated": len(changed),
        "kept_different": differing,
        "unchanged": len(dishes) - len(new) - len(changed) - differing,
    }


# --------------------------------------------------------------------------- missing dishes


async def seed_missing_dishes(db: AsyncSession) -> dict[str, int]:
    from app.models.database import MissingDish

    if not MISSING_DISHES_PATH.exists():
        logger.info(f"Missing dishes: {MISSING_DISHES_PATH.name} not found, skipping")
        return {"inserted": 0}

    items = await asyncio.to_thread(_read_json, MISSING_DISHES_PATH)
    result = await db.execute(select(MissingDish.dish_name, MissingDish.country))
    existing = {_dish_key(n, c) for n, c in result.all()}

    inserted = 0
    for item in items:
        key = _dish_key(item["dish_name"], item["country"])
        if key in existing:
            continue
        existing.add(key)
        now = datetime.now(UTC)
        db.add(
            MissingDish(
                dish_name=item["dish_name"],
                dish_name_arabic=item.get("dish_name_arabic"),
                country=item["country"],
                query_text=item["query_text"],
                gpt_response=item.get("gpt_response"),
                ingredients=item.get("ingredients"),
                query_count=item.get("query_count", 1),
                first_queried=_parse_dt(item.get("first_queried")) or now,
                last_queried=_parse_dt(item.get("last_queried")) or now,
                status="pending",
            )
        )
        inserted += 1
    await db.commit()
    return {"inserted": inserted, "already_present": len(items) - inserted}


# --------------------------------------------------------------------------- families


def _read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [
            {k.strip(): (v or "").strip() for k, v in row.items() if k}
            for row in csv.DictReader(fh)
        ]


def _col(row: dict[str, str], prefix: str) -> str:
    """Value of the first column whose header starts with ``prefix`` (headers carry hints)."""
    for k, v in row.items():
        if k.startswith(prefix):
            return v
    return ""


async def _dishes_by_key(db: AsyncSession) -> dict[tuple[str, str], Any]:
    from app.models.database import Dish

    return {
        _dish_key(d.dish_name, d.country): d for d in (await db.execute(select(Dish))).scalars()
    }


async def seed_families(db: AsyncSession) -> dict[str, int]:
    """Sync dish_families, dishes.family_id and family_defaults with the families CSV."""
    from sqlalchemy import delete, update

    from app.models.database import Dish, DishFamily, FamilyDefault

    if not FAMILIES_PATH.exists():
        logger.info(f"Families: {FAMILIES_PATH.name} not found, skipping")
        return {"families": 0}
    rows = await asyncio.to_thread(_read_csv, FAMILIES_PATH)
    dishes = await _dishes_by_key(db)

    members: dict[str, list[Any]] = {}
    defaults: dict[tuple[str, str], tuple[int, bool]] = {}
    unknown, conflicts = [], []
    for row in rows:
        if _col(row, "in_family").lower() == "no":
            continue
        dish = dishes.get(_dish_key(row["dish_name"], row["country"]))
        if dish is None:
            unknown.append(f"{row['dish_name']}|{row['country']}")
            continue
        members.setdefault(row["family"], []).append(dish)
        if _col(row, "default").lower() == "x":
            key = (row["family"], dish.country)
            if key in defaults:
                conflicts.append(f"{row['family']}|{dish.country}")
            ask = _col(row, "proposed_ask_first").lower() == "yes"
            defaults[key] = (dish.id, ask)
    in_two = sorted(
        {
            d.dish_name
            for fam, ds in members.items()
            for d in ds
            if sum(d in other for other in members.values()) > 1
        }
    )

    families = {f.name: f for f in (await db.execute(select(DishFamily))).scalars()}
    for name in members:
        if name not in families:
            families[name] = DishFamily(name=name)
            db.add(families[name])
    for name in set(families) - set(members):
        await db.delete(families.pop(name))
    await db.flush()

    await db.execute(update(Dish).values(family_id=None))
    await db.execute(delete(FamilyDefault))
    for name, ds in members.items():
        for d in ds:
            d.family_id = families[name].id
    for (name, country), (dish_id, ask) in defaults.items():
        db.add(
            FamilyDefault(
                family_id=families[name].id, country=country, default_dish_id=dish_id, ask_first=ask
            )
        )
    await db.commit()

    for msg, items in (
        ("not in the DB", unknown),
        ("in two families (last one wins)", in_two),
        ("with two defaults for one country (last one wins)", conflicts),
    ):
        if items:
            logger.warning(f"Families: {len(items)} rows {msg}: {items[:10]}")
    return {
        "families": len(members),
        "members": sum(len(v) for v in members.values()),
        "defaults": len(defaults),
    }


async def seed_family_aliases(db: AsyncSession) -> dict[str, int]:
    """Sync family_aliases with data/family_aliases.csv (family, alias), if it exists."""
    from sqlalchemy import delete

    from app.models.database import DishFamily, FamilyAlias

    if not await asyncio.to_thread(FAMILY_ALIASES_PATH.exists):
        logger.info(f"Family aliases: {FAMILY_ALIASES_PATH.name} not found, skipping")
        return {"family_aliases": 0}
    rows = await asyncio.to_thread(_read_csv, FAMILY_ALIASES_PATH)
    families = {f.name: f.id for f in (await db.execute(select(DishFamily))).scalars()}
    await db.execute(delete(FamilyAlias))
    seen, unknown = set(), []
    for row in rows:
        fam_id = families.get(row.get("family", ""))
        key = (fam_id, normalize(row.get("alias", "")))
        if fam_id is None or not key[1]:
            unknown.append(row.get("family"))
            continue
        if key not in seen:
            seen.add(key)
            db.add(FamilyAlias(family_id=fam_id, alias=row["alias"]))
    await db.commit()
    if unknown:
        logger.warning(f"Family aliases: {len(unknown)} rows with an unknown family or no alias")
    return {"family_aliases": len(seen)}


# --------------------------------------------------------------------------- aliases, portions


async def _sync_aliases(db: AsyncSession, model, path: Path, target_of, reembed: bool) -> dict:
    """Sync file-managed aliases with a CSV; embed new ones.

    The optional ``source`` column says where an alias comes from: "reviewed_csv" (checked by
    the user, the default) or "llm_generated" (LLM draft imported without review). Aliases
    with other sources (e.g. confirmed user queries) are never touched here."""
    from sqlalchemy import delete

    if not await asyncio.to_thread(path.exists):
        logger.info(f"Aliases: {path.name} not found, skipping")
        return {"aliases": 0}
    rows = await asyncio.to_thread(_read_csv, path)
    wanted: dict[tuple[int, str], dict] = {}
    unknown = []
    for row in rows:
        target = await target_of(row)
        if target is None:
            unknown.append(row)
            continue
        alias = row["alias"]
        source = (row.get("source") or "reviewed_csv").strip()
        if source not in FILE_ALIAS_SOURCES:
            raise ValueError(f"{path.name}: unknown alias source {source!r}")
        wanted[(target, normalize(alias))] = {
            "alias": alias,
            "language": row.get("language") or None,
            "source": source,
        }
    fk = "dish_id" if hasattr(model, "dish_id") else "fdc_id"
    existing = {
        (getattr(a, fk), a.alias_norm): a
        for a in (
            await db.execute(select(model).where(model.source.in_(FILE_ALIAS_SOURCES)))
        ).scalars()
    }
    stale = [a.id for k, a in existing.items() if k not in wanted]
    if stale:
        await db.execute(delete(model).where(model.id.in_(stale)))
    new = [(k, v) for k, v in wanted.items() if k not in existing]
    need = new + ([(k, wanted[k]) for k in existing if k in wanted] if reembed else [])
    vectors = _embedder()([v["alias"] for _, v in need]) if need else []
    emb = {k: vec for (k, _), vec in zip(need, vectors, strict=True)}
    for k, v in new:
        db.add(
            model(
                **{fk: k[0]},
                alias=v["alias"],
                language=v["language"],
                status="approved",
                source=v["source"],
                embedding=emb[k],
            )
        )
    for k, a in existing.items():
        if k in wanted:
            a.source = wanted[k]["source"]
            if k in emb:
                a.embedding = emb[k]
    await db.commit()
    if unknown:
        logger.warning(f"Aliases ({path.name}): {len(unknown)} rows with an unknown target")
    return {"aliases": len(wanted), "added": len(new), "removed": len(stale)}


async def seed_aliases(db: AsyncSession, reembed: bool) -> dict:
    from app.models.database import DishAlias, USDAAlias, USDAFood

    dishes = await _dishes_by_key(db)

    async def dish_of(row):
        d = dishes.get(_dish_key(row["dish_name"], row["country"]))
        return d.id if d else None

    fdc_ids = set((await db.execute(select(USDAFood.fdc_id))).scalars())

    async def usda_of(row):
        fdc = int(row["fdc_id"]) if row.get("fdc_id", "").isdigit() else None
        return fdc if fdc in fdc_ids else None

    return {
        "dish": await _sync_aliases(db, DishAlias, DISH_ALIASES_PATH, dish_of, reembed),
        "usda": await _sync_aliases(db, USDAAlias, USDA_ALIASES_PATH, usda_of, reembed),
    }


async def seed_dish_portions(db: AsyncSession) -> dict:
    """Sync dish_portions and unit_portions with data/dish_portions.csv
    (dish_name, country, unit, grams, source, status, notes). Rows with dish_name "*" are
    generic units for any dish (unit_portions); the others belong to one dish."""
    from sqlalchemy import delete

    from app.models.database import DishPortion, UnitPortion

    if not DISH_PORTIONS_PATH.exists():
        logger.info(f"Dish portions: {DISH_PORTIONS_PATH.name} not found, skipping")
        return {"portions": 0}
    rows = await asyncio.to_thread(_read_csv, DISH_PORTIONS_PATH)
    dishes = await _dishes_by_key(db)
    await db.execute(delete(DishPortion))
    await db.execute(delete(UnitPortion))
    n, generic, bad = 0, 0, []
    for row in rows:
        if not row.get("grams") or not row.get("source"):
            bad.append(row.get("dish_name"))
            continue
        fields = {
            "unit": row["unit"],
            "grams": float(row["grams"]),
            "source": row["source"],
            "notes": row.get("notes") or None,
        }
        if row["dish_name"].strip() == "*":
            db.add(UnitPortion(**fields))
            generic += 1
            continue
        d = dishes.get(_dish_key(row["dish_name"], row["country"]))
        if d is None:
            bad.append(row.get("dish_name"))
            continue
        db.add(DishPortion(dish_id=d.id, **fields))
        n += 1
    await db.commit()
    if bad:
        logger.warning(
            f"Dish portions: {len(bad)} rows skipped (unknown dish, no grams or no source): {bad}"
        )
    return {"portions": n, "generic_units": generic}


# --------------------------------------------------------------------------- main


async def seed(overwrite_dishes: bool, reembed: bool) -> None:
    from app.database import AsyncSessionLocal, close_db

    try:
        async with AsyncSessionLocal() as db:
            usda, foods = await seed_usda(db, reembed)
            logger.success(f"USDA foods: {usda}")
            logger.success(f"USDA portions: {await seed_usda_portions(db, foods)}")
            del foods
            dishes = await seed_dishes(db, overwrite_dishes, reembed)
            logger.success(f"Dishes: {dishes}")
            missing = await seed_missing_dishes(db)
            logger.success(f"Missing dishes: {missing}")
            logger.success(f"Families: {await seed_families(db)}")
            logger.success(f"Family aliases: {await seed_family_aliases(db)}")
            logger.success(f"Aliases: {await seed_aliases(db, reembed)}")
            logger.success(f"Dish portions: {await seed_dish_portions(db)}")
    finally:
        await close_db()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description=__doc__.splitlines()[0])
    parser.add_argument(
        "--overwrite-dishes",
        action="store_true",
        help="replace dishes already in the DB with the version in dishes.xlsx",
    )
    parser.add_argument("--reembed", action="store_true", help="recompute every embedding")
    args = parser.parse_args()

    logger.info("Applying migrations...")
    run_migrations()
    asyncio.run(seed(args.overwrite_dishes, args.reembed))


if __name__ == "__main__":
    main()
