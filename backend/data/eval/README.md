# Matching evaluation set

Scope: **Lebanon only for now** (every case has `"country": "Lebanon"`). Non-Lebanese cases
are kept in `matching_eval_other_countries.json` for later.

`matching_eval.json` checks that a user message is linked to the right food: dish,
USDA food, family, or "not in the database".

- **dev**: use it while building and tuning (aliases, thresholds, prompts).
- **test**: run it only for final numbers. Never tune on it.
- All cases of one `group` (the same target dish, e.g. every "fajita" spelling) stay in
  the same split, so aliases learned on dev cannot leak into test.

## Case format

```json
{
  "id": "m001", "split": "dev", "group": "fajita",
  "source": "missing_dishes.json | chat_log <date> | user",
  "query": "Fahita Sandwich", "country": "Lebanon",
  "language": "en | ar | arabizi | mixed",
  "tags": ["spelling", "typo", "generic", "family", "multi", "modification",
           "quantity", "not_in_db", "near_miss", "exact", "country_label", "ingredient"],
  "items": [
    {"label": "fajita sandwich", "outcome": "match",
     "accept": ["dish:chicken fajita wrap|Lebanon"],
     "modifications": [{"action": "add", "label": "fries", "accept": ["usda:170698"]}],
     "grams": [250, 350]}
  ],
  "status": "draft | confirmed",
  "notes": ""
}
```

- `outcome`: `match` (any entry in `accept` is correct), `family` (resolved through the
  family: its default, or a question when the variants differ a lot), `estimated` (not in
  the database: recipe fallback).
- `accept`: `dish:<name>|<country>` or `usda:<fdc_id>`. Names, not database ids, because ids
  change when the database is rebuilt.
- `grams` (optional): accepted range for the portion, only when the user gave grams or a standard
  measure (USDA tablespoon, egg); other units (ladle, plate, skewer) wait for the portions step.
- `quantity` (optional): what the user stated, `{"amount": 0.5, "unit": "sandwich"}`.
- `alt_items` (optional): other item lists that are also correct (e.g. "foul w hommos" as
  2 items or one mixed plate).
- `meal` (optional): the meal stated in the text (e.g. "tghadet" = lunch).
- `expected_text`: for `source: user`, your own words from `my_queries.csv`.

## Adding your own queries

Write them in `my_queries.csv` (one row per query); Claude turns each row into a JSON case
with the exact targets, and you confirm it.

| column | what to write |
|---|---|
| query | exactly what a user would type |
| expected | what you meant, in your own words (e.g. "2 pieces of fried kibbeh") |
| notes | anything else (optional) |

Example row: `"man2oushe jebne w 2 laymoun hamed","one cheese manoushe and 2 lemons",""`

What the real Lebanese queries do not cover yet:

- Arabic script (e.g. كبة، شاورما دجاج، منقوشة زعتر)
- Arabizi with numbers (man2oushe, 3arayes, ka3ke, mloukhiye)
- Quantities and units (2 kebbe, nos sandwich shawarma, 3 ma3la2it zeit)
- Several foods joined with "w" / "and"
- Modifications (without fries, bala toum, extra chicken)
- Typos in common Lebanese dishes (tabouli, fatoush, hommos)
- Plain ingredients (tomato, 1 egg, labneh)

## Running the evaluation

```bash
# from the repo root; GIT_COMMIT is recorded with the result (the container has no .git)
docker compose exec -e GIT_COMMIT=$(git rev-parse --short HEAD) backend \
    python -m app.evaluation.run_matching --system current --split dev
docker compose exec backend python -m app.evaluation.run_matching --system vector --split dev
# options: --provider openai|deepseek, --limit N (smoke test), --ids u001 u002, --verbose
```

Systems:

- `current`: the existing chat pipeline (`services/chat_service.py`), one LLM call per query.
- `vector`: no LLM; nearest dish or USDA food to the lowercased raw query. A retrieval floor.

Each case runs in a database transaction that is rolled back, so a run never writes sessions,
history or missing dishes. Results: `results/<run>.json` (every case: predicted items, LLM
output, top-5 candidates) and one row per run in `results/summary.csv` (provider, model,
date, git commit, split, metrics).

Metrics:

- `case_accuracy`: every expected item matched and no extra items (any `alt_items` list counts).
- `item_accuracy`: share of expected items matched (one-to-one).
- `item_count_accuracy`: the system returned the right number of items.
- `recall_at_5`: single-item `match` cases only; an accepted target is in the top 5
  retrieval candidates (for `current`: the embedding search on the LLM's dish name).

Scoring rules: `family` counts as correct if the system asks about that family or returns any
member of it (lenient until the family defaults are filled in); `estimated` needs the system to
say it is not in the database. Modifications and grams are not scored yet.

Don't edit files under `backend/app` while a run is going: `uvicorn --reload` restarts the
server and reloads the embedding model, which slows everything down a lot.
