# Needs your decision (data)

**Blocked, not data (21 Dec 2026):** (1) the OpenAI account has no credits (429), so no dev
eval since the alias import; the runner now refuses to start without a working provider.
(2) GitHub Actions did not start: "account is locked due to a billing issue".

Things Claude found while working on code. Nothing here was changed; code keeps working
with the current data and the eval numbers improve as these get fixed.

## 1. Alias draft: `dish_aliases_draft.csv` (21 Dec 2026)

853 aliases for 220 of the 223 Lebanese dishes (858 drafted, 5 removed: see below), drafted by openai/gpt-4o with
`scripts/draft_dish_aliases.py --country Lebanon` (the LLM saw only dish names and main
ingredients, never the eval queries).

**Imported (21 Dec 2026, your decision):** the 811 rows with no flag are in the DB as
approved, source `llm_generated` (not reviewed). `scripts/build_dish_aliases.py` builds
`data/dish_aliases.csv` from the draft. **What needs you: only the 42 flagged rows, in
`data/review/dish_aliases_flagged.csv`.** Set `keep (yes/no)`; rows with yes are imported
as `reviewed_csv` the next time you run `python scripts/build_dish_aliases.py` and
`python -m app.seed`. To drop an unflagged alias, set `keep = no` in the draft and rebuild.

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

Done (your decision, 21 Dec 2026): Lebanon defaults for kafta, hummus, molokhia, manakish,
mahshi and mjadara (ask_first = no); kibbeh keeps asking (no default row). Families still
without a Lebanon default: falafel, fatteh, ful, kaak, maamoul, mhalabiye, sambousek,
sfiha / fatayer, shuwa, tawook. A plain family name from these asks the user.

**Optional new file `data/family_aliases.csv`** (columns `family,alias`): extra spellings or
Arabic names of a family name (e.g. `kibbeh,كبة`). The seed loads it if it exists. Arabic
spellings only match a family through this file.

Known limitation: "feta" has the same skeleton as "fatteh" (f-t), so a message that is only
"feta" is treated as the fatteh family. Rare; tell me if you want a "never a family" list.

## 4. Portions draft: `data/dish_portions.csv` (21 Dec 2026)

25 rows, all `status = draft`, already used by the pipeline (the answer says "1 piece = 50 g
(estimated)" so users see it). 5 generic units (`dish_name = *`: cup, tablespoon,
teaspoon from the FDA labeling rule; ladle (kafkir) 150 g and bowl 250 g are my estimates)
and 20 dish rows (pita 60 g from USDA; the rest are estimates: 1 fried kibbeh 50 g,
sambousek 35 g, fatayer 50-60 g, sfiha 45 g, kafta / tawook skewer = serving / 3, kousa
mahshi 100 g, warak enab 20 g, maamoul 40 g). Rule: a dish with its own `piece` row
treats a bare number as pieces ("2 fried kibbeh" = 2 x 50 g); others count servings.
Please check the estimates (weighing one at home is the best source), change `grams` /
`source`, set `status` to `reviewed`, and run `python -m app.seed`.

## 5. Still open from before

- `dish_families.csv`: defaults for the other 18 families (only warak enab and bamieh have
  one). Without a default the bot asks.
- `possible_duplicates.csv`, `recipe_issues.csv`, `dishes_to_add.csv`: unchanged.

## 6. Meal detection data (21 Dec 2026)

- `data/meal_windows.csv`: your decisions (the `*` row and the Lebanon row), nothing to review.
- `data/weekend_days.csv` (**draft**): weekend days for the "weekend" feature of the meal
  classifier. `*` and Lebanon = Saturday + Sunday. Change or add countries as needed.
- `data/meals/synthetic_meal_labels.csv`: synthetic, a pipeline check only (see
  `data/meals/README.md`). Dev result on it (21 Dec 2026, 5 folds by user): time rule
  macro-F1 0.708, Logistic Regression 0.995: high by construction, not a real number.

## 7. Gap thresholds (21 Dec 2026, Claude's defaults in `app/services/gap.py`)

Code constants, not country data. Change them if you prefer other values:
- on target = within ±10% of the kcal target; above +10% = excess (no food suggestion that day);
- a meal below 50% of its expected share (share × kcal target) is "small", once its window has ended;
- activity offered on excess: brisk walking, 3.5 MET (2011 Compendium, code 17200), at most 60 min;
- past days use the current profile (no profile history is kept yet).
