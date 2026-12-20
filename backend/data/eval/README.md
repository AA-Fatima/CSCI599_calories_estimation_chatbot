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
