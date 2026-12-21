# Needs your decision (data)

Things Claude found while working on code. Nothing here was changed; code keeps working
with the current data and the eval numbers improve as these get fixed.

## 1. Alias draft: `dish_aliases_draft.csv` (21 Dec 2026)

853 aliases for 220 of the 223 Lebanese dishes (858 drafted, 5 removed: see below), drafted by openai/gpt-4o with
`scripts/draft_dish_aliases.py --country Lebanon` (the LLM saw only dish names and main
ingredients, never the eval queries). Fill `keep (yes/no)`, then copy the kept rows
(dish_name, country, alias, language) to `backend/data/dish_aliases.csv` and run
`python -m app.seed`. Not imported until you do.

Flags in the `notes` column:

- **equals eval query (6 rows, all DEV)**: real names that also appear as dev queries;
  fine to keep (dev is for tuning).
- **Removed for now (21 Dec 2026, your decision): the 5 aliases equal to a TEST query.**
  Add them back to `dish_aliases.csv` after the final test run:

  | dish | alias | test case |
  |---|---|---|
  | eggplant dip | baba ghanouj | u098 |
  | fatteh with chickpeas | fattet hummus | u054 |
  | tabbouleh | tabouleh | u067 |
  | tabbouleh | تبولة | u072 |
  | zaatar manoushe | man2oushe zaatar | u002 |

- **is the name of another dish (11)**: e.g. `eggplant dip | baba ghanouj`. Usually drop.
- **also given for (25)**: the same alias for two dishes (e.g. `بامية باللحم` for both
  `bamia with beef` and `okra stew with meat`). Keep it for one dish at most, or drop it.
- **is a family name (2)**: generic names belong to the family, not to one dish.
- Not flagged but worth a look: some generic names slipped through, e.g.
  `molokhia with chicken | mloukhieh` (that is the molokhia family name in Arabizi).

## 2. `bamia with beef` (Lebanon, 275 kcal)

Its recipe has no beef (see `recipe_issues.csv`), it is not in the bamieh family, and it
looks like a duplicate of `okra stew with meat` (491 kcal). Decide: fix the recipe, add it
to the bamieh family, or list it in `possible_duplicates.csv`.

## 3. Families after the new pipeline (step 5, 21 Dec 2026)

The v2 pipeline detects a family from the user's own words (exact family name, or the same
Arabizi consonant skeleton: kebbe / kibi -> kibbeh, mlo5eye -> molokhia). With no
`family_defaults` row for the user's country it **asks**. Families with no Lebanon default
that showed up in dev:

| family | dev cases that ask | expected in the eval |
|---|---|---|
| kafta | u157 `ot3et kafta` | kafta mishwiye (your earlier answer) |
| hummus | u086 `humus` (test) | dish hummus (match, not family) |
| mjadara, kibbeh, molokhia, manakish, mahshi | lenient (ask is accepted) | |

Decide per family: a default (and ask_first yes/no) in `dish_families.csv`, or keep asking.

**Optional new file `data/family_aliases.csv`** (columns `family,alias`): extra spellings or
Arabic names of a family name (e.g. `kibbeh,كبة`). The seed loads it if it exists. Arabic
spellings only match a family through this file.

Known limitation: "feta" has the same skeleton as "fatteh" (f-t), so a message that is only
"feta" is treated as the fatteh family. Rare; tell me if you want a "never a family" list.

## 4. Still open from before

- `dish_families.csv`: defaults for the other 18 families (only warak enab and bamieh have
  one). Without a default the bot asks.
- `possible_duplicates.csv`, `recipe_issues.csv`, `dishes_to_add.csv`: unchanged.
