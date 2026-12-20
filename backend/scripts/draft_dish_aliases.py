"""Draft aliases for the dishes of one country with an LLM, for human review.

    python scripts/draft_dish_aliases.py --country Lebanon            # -> data/review/dish_aliases_draft.csv
    python scripts/draft_dish_aliases.py --country Lebanon --provider openai --batch 10
    python scripts/draft_dish_aliases.py --country Lebanon --resume   # fill dishes left out

The draft is never imported. After review, copy the kept rows (dish_name, country, alias,
language) to data/dish_aliases.csv; `python -m app.seed` loads that file.

The LLM sees only the dish name, country and main ingredients, never the evaluation
queries. Aliases that equal an evaluation query (after normalize) are flagged in the
notes column, so the reviewer can decide (keeping one that equals a TEST query inflates
the test numbers).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.ai.llm import get_llm_client
from app.database import AsyncSessionLocal
from app.matching.normalize import normalize
from app.models.database import Dish, DishFamily

OUT = Path(__file__).resolve().parent.parent / "data" / "review" / "dish_aliases_draft.csv"
EVAL = Path(__file__).resolve().parent.parent / "data" / "eval" / "matching_eval.json"

SYSTEM = "You are an expert on Levantine and Arab cuisine and on how people type food names. Return only valid JSON."

PROMPT = """For each dish below (country: {country}), list the other names people in {country}
use or type for exactly that dish.

Include, when they exist:
- English names and common English spellings (e.g. "tabouli", "tabouleh")
- Arabizi / Franco-Arabic spellings as people in {country} type them on their phone, with the
  usual digits for Arabic letters (2 = hamza, 3 = ain, 5 = khaa, 7 = haa), several variants
- the name in Arabic script, with common spelling variants

Rules:
- Only names for THIS dish. Do not give the generic family name alone when the dish is one
  variant of a family (for "fried kibbeh" do not give "kibbeh"; for "chicken shawarma wrap"
  do not give "shawarma"): generic names are handled separately.
- No single ingredient names, no names of other dishes.
- 3 to 12 aliases per dish; fewer if the dish has no other names. Do not repeat the dish name.

Dishes (name | main ingredients):
{dishes}

Return JSON: {{"dishes": [{{"dish_name": "<exactly as given>", "aliases": [{{"alias": "...", "language": "en|arabizi|ar"}}]}}]}}"""


def _ingredients(d: Dish, n: int = 4) -> str:
    items = sorted(d.ingredients or [], key=lambda i: -float(i.get("weight_g") or 0))[:n]
    return ", ".join((i.get("name") or "").split(",")[0] for i in items)


async def main(country: str, provider: str, batch: int, resume: bool) -> None:
    client = get_llm_client(provider)
    async with AsyncSessionLocal() as db:
        all_dishes = list((await db.execute(select(Dish))).scalars())
        families = {f.name_norm for f in (await db.execute(select(DishFamily))).scalars()}
    dishes = sorted(
        (d for d in all_dishes if d.country.lower() == country.lower()), key=lambda d: d.dish_name
    )
    other_names = {d.name_norm: f"{d.dish_name}|{d.country}" for d in all_dishes}

    eval_queries: dict[str, list[str]] = defaultdict(list)
    for c in json.loads(EVAL.read_text(encoding="utf-8"))["cases"]:
        eval_queries[normalize(c["query"])].append(f"{c['id']}:{c['split']}")

    rows = []
    if resume and OUT.exists():  # keep the existing draft, ask only for dishes it lacks
        with open(OUT, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                rows.append(
                    [r["dish_name"], r["country"], r["alias"], r["language"], normalize(r["alias"])]
                )
        done = {r[0] for r in rows}
        dishes = [d for d in dishes if d.dish_name not in done]
        print(f"resume: {len(dishes)} dishes without aliases", file=sys.stderr)
    for i in range(0, len(dishes), batch):
        chunk = dishes[i : i + batch]
        listing = "\n".join(f"- {d.dish_name} | {_ingredients(d)}" for d in chunk)
        data = await client.provider.complete_json(
            SYSTEM, PROMPT.format(country=country, dishes=listing), max_tokens=4000
        )
        by_name = {
            (x.get("dish_name") or "").strip().lower(): x for x in (data or {}).get("dishes", [])
        }
        for d in chunk:
            got = by_name.get(d.dish_name.lower())
            if got is None:
                print(f"no answer for {d.dish_name}", file=sys.stderr)
                continue
            seen = {d.name_norm}
            for a in got.get("aliases", []):
                alias = (a.get("alias") or "").strip()
                norm = normalize(alias)
                if not norm or norm in seen:
                    continue
                seen.add(norm)
                rows.append([d.dish_name, d.country, alias, a.get("language", ""), norm])
        print(f"{min(i + batch, len(dishes))}/{len(dishes)} dishes", file=sys.stderr)

    # Flags for the reviewer.
    owners: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        owners[r[4]].add(r[0])
    out = []
    for dish_name, ctry, alias, lang, norm in rows:
        notes = []
        if norm in other_names and other_names[norm] != f"{dish_name}|{ctry}":
            notes.append(f"is the name of another dish ({other_names[norm]})")
        if norm in families:
            notes.append("is a family name (generic)")
        if len(owners[norm]) > 1:
            notes.append("also given for: " + ", ".join(sorted(owners[norm] - {dish_name})))
        if norm in eval_queries:
            notes.append("equals eval query " + " ".join(eval_queries[norm]))
        out.append([dish_name, ctry, alias, lang, "", "; ".join(notes)])

    model = f"{client.provider.name}/{client.provider.model}"
    with open(OUT, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["dish_name", "country", "alias", "language", "keep (yes/no)", "notes"])
        w.writerows(out)
    print(
        f"{len(out)} aliases for {len(dishes)} dishes -> {OUT} "
        f"({model}, {datetime.now(UTC):%Y-%m-%d})",
        file=sys.stderr,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--country", required=True, help="dishes of this country (from the DB)")
    p.add_argument("--provider", default="openai", choices=["openai", "deepseek"])
    p.add_argument("--batch", type=int, default=10)
    p.add_argument("--resume", action="store_true", help="only dishes missing from the draft")
    a = p.parse_args()
    asyncio.run(main(a.country, a.provider, a.batch, a.resume))
