# Data sources

Where the nutrition data comes from, how it is extracted, and every place where the
stored values differ from the raw USDA data.

## Datasets

| Dataset | Release | File | Foods in file | Foods used |
|---|---|---|---|---|
| USDA FoodData Central: Foundation Foods | 2025-04-24 | `backend/data/USDA_foundation.json` | 340 | 299 |
| USDA FoodData Central: SR Legacy | 2018-04 | `backend/data/USDA_sr_legacy.json` | 7793 | 7793 |
| Custom Arabic / Lebanese dishes | in-house | `backend/data/dishes.xlsx` | 301 dishes, 1608 ingredients | all |

Source: https://fdc.nal.usda.gov/download-datasets (JSON downloads).
FDC shows a per-food `publicationDate` of 4/1/2019 for every SR Legacy food. That is
when the data was loaded into FDC; the SR Legacy release itself is April 2018.

SHA-256 of the files used:

```
908c3821d2589d87960b167216ae23c8857877ccf5e170d25295e2e73391e27a  USDA_foundation.json
70d4235ae3a2bdf48a7b9eaa1286a83fa67b6f3270436c9ce8b008213f500129  USDA_sr_legacy.json
```

## Extraction rule

All values are per 100 g of food. Nutrients are matched by FDC nutrient id
(`foodNutrients[].nutrient.id`), never by name. Matching by name caused the earlier
fat bug: "fat" also matches fatty-acid subtypes. Code:
`backend/app/core/usda_nutrients.py`.

| Value | FDC nutrient id (legacy number) | Name in USDA |
|---|---|---|
| Energy | **1008** (208), else **2048** (958), else **2047** (957) | Energy (kcal); Energy (Atwater Specific Factors); Energy (Atwater General Factors) |
| Protein | 1003 (203) | Protein |
| Fat | 1004 (204) | Total lipid (fat) |
| Carbohydrate | 1005 (205), else 1050 (205.2) | Carbohydrate, by difference; Carbohydrate, by summation |

Energy rule: SR Legacy foods all have 1008. Most Foundation foods do not; they report
Atwater energy instead. Specific factors (2048) are used before general factors (2047)
because SR Legacy energy (1008) is also computed with specific factors, so the whole
database uses the same method.

Energy source in the data used:

| Source | 1008 | 2048 | 2047 |
|---|---|---|---|
| SR Legacy | 7793 | 0 | 0 |
| Foundation | 97 | 199 | 3 |

The carbohydrate fallback (1050) is part of the rule but no food in these releases
needs it: every food kept has 1005.

## Deviations from the raw data

### 1. Negative carbohydrate set to 0

"Carbohydrate, by difference" is computed as 100 − (water + protein + fat + ash) and
comes out slightly negative for some raw meats. A negative amount is measurement noise,
so it is stored as 0. Energy is not changed. This affects 8 Foundation foods:

| fdc_id | Food | Raw carbs (g/100 g) |
|---|---|---|
| 2727566 | Chicken, drumstick, meat and skin, raw | −0.475 |
| 2727567 | Chicken, thigh, meat and skin, raw | −0.173 |
| 2727568 | Chicken, wing, meat and skin, raw | −0.459 |
| 2727569 | Chicken, breast, meat and skin, raw | −0.428 |
| 2727570 | Lamb, ground, raw | −0.251 |
| 2727571 | Bison, ground, raw | −0.150 |
| 2727575 | Pork, chop, center cut, raw | −0.562 |
| 2727576 | Pork, belly, with skin, raw | −0.705 |

No food has a negative energy, protein or fat value.

### 2. Foods skipped for missing nutrients (41, all Foundation)

A food is left out when energy, protein, fat or carbohydrate is missing. A missing value
is unknown, not zero, and storing it as 0 would under-count calories. The list is
also written to `backend/data/usda_skipped.csv` each time the data is built.

32 of the 41 have a close SR Legacy equivalent, which stays available for search.
The 9 marked "none" have no close SR Legacy match. None of the 41 is used by a dish.

| fdc_id | Food | Missing | SR Legacy equivalent |
|---|---|---|---|
| 746775 | Salt, table, iodized | energy, protein, fat, carbs | Salt, table |
| 747430 | Beans, Dry, Medium Red (0% moisture) | energy, carbs | none |
| 747431 | Beans, Dry, Red (0% moisture) | energy, carbs | Beans, kidney, red, mature seeds, raw |
| 747432 | Beans, Dry, Flor de Mayo (0% moisture) | energy, carbs | none |
| 747433 | Beans, Dry, Brown (0% moisture) | energy, carbs | none |
| 747434 | Beans, Dry, Tan (0% moisture) | energy, carbs | none |
| 747435 | Beans, Dry, Light Tan (0% moisture) | energy, carbs | none |
| 747436 | Beans, Dry, Carioca (0% moisture) | energy, carbs | none |
| 747437 | Beans, Dry, Cranberry (0% moisture) | energy, carbs | Beans, cranberry (roman), mature seeds, raw |
| 747438 | Beans, Dry, Light Red Kidney (0% moisture) | energy, carbs | none |
| 747439 | Beans, Dry, Pink (0% moisture) | energy, carbs | Beans, pink, mature seeds, raw |
| 747440 | Beans, Dry, Dark Red Kidney (0% moisture) | energy, carbs | Beans, kidney, red, mature seeds, raw |
| 747441 | Beans, Dry, Navy (0% moisture) | energy, carbs | Beans, navy, mature seeds, raw |
| 747442 | Beans, Dry, Small White (0% moisture) | energy, carbs | Beans, small white, mature seeds, raw |
| 747443 | Beans, Dry, Small Red (0% moisture) | energy, carbs | none |
| 747444 | Beans, Dry, Black (0% moisture) | energy, carbs | Beans, black, mature seeds, raw |
| 747445 | Beans, Dry, Pinto (0% moisture) | energy, carbs | Beans, pinto, mature seeds, raw |
| 747446 | Beans, Dry, Great Northern (0% moisture) | energy, carbs | Beans, great northern, mature seeds, raw |
| 748278 | Oil, canola | energy, protein, fat, carbs | Oil, canola |
| 748323 | Oil, corn | energy, protein, fat, carbs | Oil, corn, industrial and retail, all purpose salad or cooking |
| 748366 | Oil, soybean | energy, protein, fat, carbs | Oil, soybean, salad or cooking |
| 748608 | Oil, olive, extra virgin | energy, protein, fat, carbs | Oil, olive, salad or cooking |
| 789828 | Butter, stick, unsalted | energy, protein, carbs | Butter, without salt |
| 790508 | Butter, stick, salted | energy, protein, carbs | Butter, salted |
| 1750348 | Oil, peanut | energy, protein, fat, carbs | Oil, peanut, salad or cooking |
| 1750349 | Oil, sunflower | energy, protein, fat, carbs | Oil, sunflower (several types) |
| 1750350 | Oil, safflower | energy, protein, fat, carbs | Oil, safflower, salad or cooking (several types) |
| 1750351 | Oil, olive, extra light | energy, protein, fat, carbs | Oil, olive, salad or cooking |
| 2727577 | Pawpaw, peeled, seeded, raw | energy, fat, carbs | none |
| 2727578 | Squash, pie pumpkin, peeled, seeded, raw | energy, fat, carbs | Pumpkin, raw |
| 2727579 | Squash, spaghetti, peeled, seeded, raw | energy, fat, carbs | Squash, winter, spaghetti, raw |
| 2727580 | Rutabaga, peeled, raw | energy, fat, carbs | Rutabagas, raw |
| 2727581 | Blackberries, raw | energy, fat, carbs | Blackberries, raw |
| 2727582 | Tomatillos, dehusked, raw | energy, fat, carbs | Tomatillos, raw |
| 2727583 | Cabbage, napa, leaf, destemmed, raw | energy, fat, carbs | Cabbage, chinese (pe-tsai), raw |
| 2727584 | Leeks, bulb and greens, root removed, raw | energy, fat, carbs | Leeks, (bulb and lower leaf-portion), raw |
| 2727585 | Green onion, (scallion), bulb and greens, root removed, raw | energy, fat, carbs | Onions, spring or scallions (includes tops and bulb), raw |
| 2727586 | Shallots, bulb, peeled, root removed, raw | energy, fat, carbs | Shallots, raw |
| 2727587 | Juice, prune, shelf-stable | energy, fat, carbs | Prune juice, canned |
| 2727588 | Juice, pomegranate, from concentrate, shelf-stable | energy, fat, carbs | Pomegranate juice, bottled |
| 2727589 | Juice, tart cherry, from concentrate, shelf-stable | energy, fat, carbs | Cherry juice, tart |

The Foundation oils and butters have fatty-acid values but no "Total lipid (fat)" (1004)
entry. That is why the earlier name-based code stored a fatty-acid subtype as their fat.

## Consistency check (reported, not changed)

For every food, 4·protein + 4·carbs + 9·fat is compared with the stored energy. Foods
where they differ by more than 25% (and more than 5 kcal/100 g) are listed in
`backend/data/usda_atwater_warnings.csv`. In these releases there are 211, mostly
alcoholic drinks (alcohol gives 7 kcal/g and is not in the formula), high-fiber
vegetables and spices. These are the real USDA values and are kept as they are.

## Custom dishes (`dishes.xlsx`)

Each dish is a list of ingredients, each with a `usda_fdc_id` and a weight in grams.
An ingredient's calories, protein, carbs and fat are

    value per 100 g of the USDA food × weight_g / 100, rounded to 0.1

and a dish's calories are the sum of its ingredients. `backend/scripts/recompute_dish_macros.py`
applies this. Every change is recorded in `backend/data/reports/`:

- `dish_macro_recompute_2026-12-20.csv`: first recompute after the fat fix
  (719 ingredients, 70 dish totals).
- `dish_macro_recompute_2026-12-20_2.csv`: the two ingredients linked below.

Changes to ingredient links (recipes themselves are not changed):

| Dish | Ingredient before | Now linked to |
|---|---|---|
| halloumi cheese plate | Oil, olive, extra virgin (Foundation 748608, skipped: no fat or energy) | 171413 Oil, olive, salad or cooking (SR Legacy) |
| zucchini soup | Zucchini, raw (no fdc_id, stored as 0 kcal) | 2685568 Squash, summer, green, zucchini, includes skin, raw (Foundation) |
| snickers ice cream bar | Caramel, soft (no fdc_id, stored as 0 kcal) | 167974 Candies, caramels (SR Legacy) |

`backend/tests/test_usda_data.py` checks a random sample of foods against the raw JSON
(every value must match exactly), checks that only incomplete foods are skipped, and
checks that every dish ingredient equals the formula above.

## Recipes to review

Possible recipe problems. Not changed: they need a decision on the recipe, not a data fix.

| Dish | Issue |
|---|---|
| halloumi cheese plate | The cheese is 170855 "Cheese, pasteurized process, swiss" (150 g). USDA has no halloumi entry; a closer substitute or a label value for halloumi may be needed. |
