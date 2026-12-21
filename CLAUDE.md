# NutriArab — Arabic Food Calorie Estimation Chatbot

Context file for Claude Code. Read this first before working on the project.

## About the user and how to talk to them

- CS student with a master's, working toward a published paper and then a PhD.
- Prefers explanations in a mix of English and Lebanese Franco/Arabizi, short and practical.
- When suggesting messages to their supervisor, keep them honest about what is done vs planned.

## Project

Master's thesis project (CSCI599). A chatbot that estimates calories and macros for Arabic / Lebanese dishes from free text (English, Arabic, Arabizi).

Research motivation (already done by the user):
1. A survey in Lebanon on how people use AI for nutrition and calorie tracking.
2. An evaluation showing ChatGPT and DeepSeek are inaccurate on complex Lebanese dishes (kebbe, kousa mehshi, ...) compared to USDA-based values.
3. This system fixes that: the LLM only understands the text; calories come from a database (USDA + a custom Arabic dishes table).

## Plan: product goal, how we work, ordered stages

**Goal:** a production-ready app that real users can use daily, not a prototype. Every decision should fit this goal.

**How we work:** step by step, one thing at a time: plan → build → test → measure → commit. Explain the plan before building anything big.

**Principles:** the paper has not been written yet, so any step (data, evaluation) can be redone. Priority is a clean, professional base, not patches. Keep the parts that are sound (FastAPI layers: api → services → repositories → models; PostgreSQL + pgvector; Angular) and rebuild everything around them properly. Rewrite any module that is easier to redo than to fix. Work on feature branches; `thesis-v1` marks the version behind the paper results.

Status as of 21 Dec 2026: Stage 0 mostly done; Stage 1 started: eval set (201 cases, dev 110 / test 91) and runner done (`python -m app.evaluation.run_matching`, see `backend/data/eval/README.md`). Dev results (`case_accuracy_strict`): current pipeline + gpt-4o baseline 0.446 → after shared `normalize()` 0.543 (three runs of the same code: 0.543 / 0.522 / 0.533, so single-run differences under ~0.03 are LLM noise); hybrid retrieval: raw query, no LLM 0.380 (vector 0.207); gpt-4o name + hybrid top-1 (`llm_hybrid`) 0.674. Full history: `backend/data/eval/results/summary.csv`. Done (21 Dec 2026): normalize, Alembic 0002 (aliases, families + family_defaults, usda/dish portions; seed loads them), alias draft for review (`data/review/dish_aliases_draft.csv`, not imported), hybrid retrieval (`app/matching/link.py`). DeepSeek baseline pending (no `DEEPSEEK_API_KEY` yet). Step 5 (new pipeline, `app/matching/` + `services/chat_v2.py`, behind `CHAT_PIPELINE=v2`; Alembic 0003 `selection_log` + `family_aliases`) done. Dev `case_accuracy_strict` (v2, gpt-4o): 0.702 (prompt tuning on dev, now frozen) → not-food override 0.702 → Lebanon family defaults 0.713 (all runs re-scored on the new data: earlier v2 0.553, current 0.446, llm_hybrid 0.511) → 811 LLM-generated aliases (`source = llm_generated`) 0.734, Recall@5 0.672. Then (no eval possible: OpenAI credits ran out, 21 Dec 2026): portions (`data/dish_portions.csv` draft, Alembic 0004 `unit_portions`), modifications applied (`app/matching/modify.py`), GitHub Actions CI (blocked: GitHub account billing lock), frontend for the v2 answer. Provider fallback done (no eval needed): SDK retries off, own retries only for timeout / connection / 5xx / rate-limit 429; quota, 401/403 and 400 fail at once and mark the provider down for `LLM_DOWN_SECONDS`; live chat uses a per-message `ProviderChain` (`LLM_PROVIDER` → `LLM_FALLBACK_PROVIDER` if its key is set → database only) within `LLM_MESSAGE_BUDGET_SECONDS`; the answering provider is in `selection_log` and `ChatResponse.provider`; evaluation runs use one provider. Embedding comparison script done (`python -m app.evaluation.compare_embeddings`, one model per process, own `emb_cmp_*` table, live embeddings untouched); dev MiniLM (current): hybrid top-1 0.426, hybrid Recall@5 0.607, vector-only Recall@5 0.443 (`data/eval/results/embedding_comparison.csv`). **Pending: e5-small / e5-base runs, postponed until the connection is better (Hugging Face download ~0.1 MB/s; e5-small partly downloaded as a resumable `.part` file in the HF cache volume; do not download big files on a slow connection).** Stage 2 (a)–(c) plan approved 21 Dec 2026 (decisions below). **Next: when credits are back, dev eval of portions + modifications.** No more prompt tuning on dev for now. Data decisions waiting: `backend/data/review/NEEDS_REVIEW.md`. **Data (review files, recipes, family defaults) is fixed by the user; Claude works on code against the current data and never waits on data decisions; data problems go to `backend/data/review/recipe_issues.csv`.**

### Stage 0 — Foundation (refactor)

**Safety** ✅
- Commit current work (never `.env`), tag it `thesis-v1` (the version behind the paper results), then branch `refactor/foundation`.

**Environment and tooling**
- ✅ `uv` with `pyproject.toml` + `uv.lock`, pinned dependencies, unused ones removed (python-jose/passlib dropped until auth is added; the old `backend/venv` is gone).
- ✅ ruff (lint + format), pytest, pre-commit. ✅ `frontend/package-lock.json` tracked.
- ✅ `.env.example` aligned with `config.py` (one embedding model everywhere: multilingual `paraphrase-multilingual-MiniLM-L12-v2`).
- ✅ Duplicate settings removed (`cors_origins` vs `allowed_origins`, `environment` vs `app_env`).
- ✅ Everything runs with Docker Compose (WSL2, hardware virtualization enabled).
- To do: GitHub Actions CI (lint + tests on every push), type checker (pyright or mypy), ESLint + Prettier for the frontend, Angular upgrade to latest stable.

**Database** ✅
- Alembic migrations instead of `create_all` (the DB was lost once and rebuilding was painful).
- One idempotent seed command (`python -m app.seed`) that loads USDA JSON → Postgres directly (no SQLite `usda.db` step), dishes.xlsx, missing_dishes.json, and builds embeddings.
- HNSW indexes (no training needed, fine for ~8k rows) instead of ivfflat.
- Timezone-aware timestamps (`datetime.now(UTC)`), not `datetime.utcnow`.
- SQL echo off in normal runs (separate `DB_ECHO` setting).

**Backend code quality**
- ✅ Async OpenAI client (`AsyncOpenAI`) with timeouts and retries; model names read from config; temperature 0; JSON output (`json_object` mode; a strict JSON schema is part of Stage 1 parsing).
- ✅ One LLM provider interface for OpenAI and DeepSeek.
- ✅ One `calculate_totals` (the duplicate in `core/calorie_calculator.py` is gone; kept in `services/nutrition.py`).
- ✅ `api/routes/chat.py` logs errors and returns a generic message instead of `str(e)`.
- To do (done as part of Stage 1): split `chat_service.process_message` into clear steps: parse → match (dish / USDA) → compute → respond; unit tests for the calculator, recipe modifier and parsing; integration test for `/api/chat`.

### Stage 1 — Core correctness

- Hybrid dish matching with aliases and retrieve-then-select, portions, several foods per message, evaluation set.

**Scope (decided 20 Dec 2026): Lebanon only for now, in testing and data, not in the code.** The user always picks Lebanon while testing, and data work (eval set, reviews, families, portions) covers Lebanon first; other countries come later.
- **Never hardcode Lebanon (or any country) in code, prompts, defaults or migrations.** The country always comes from the user's choice (request / profile) and is passed through every layer.
- Other countries' dishes stay in the DB and stay searchable (Lebanese users eat koshari, kabsa...). The country is a score boost, never a filter, and the code stays country-generic.
- Eval set: only `country = Lebanon` cases in `matching_eval.json`; non-Lebanese cases are kept in `matching_eval_other_countries.json` for later. Real Lebanese queries are few, so the user writes Lebanese queries in `backend/data/eval/my_queries.csv` (query, expected in their words, notes); Claude turns each row into a JSON case with targets and the user confirms.
- Review files cover what matters to a Lebanese user: `dish_families.csv` (Lebanese variants, plus non-Lebanese dishes whose name overlaps the family name; kcal range and ask-first computed over the Lebanese variants) and `possible_duplicates.csv` (pairs with at least one Lebanese dish). `country_labels.csv` is postponed.

**Matching layer design (approved 20 Dec 2026).** New module `app/matching/`, one step per file: parse → link → portion → modify → compute → respond.
- Root causes found: query embedded with GPT's casing ("Shawarma") vs lowercased dish names in the seed; user country used as a hard first pass with a fixed threshold (fesenjan 0.667 beat exact "shawarma" in Egypt); only top-1 checked; the embedding model ranks partial names poorly (no "chicken shawarma wrap" in the top 6 for "shawarma"); USDA vector search has no notion of the plain form (red tomato 170457 not in the top 5 for "tomato").
- **Parse:** LLM returns a list of items (user text, normalized English name, quantity, unit, preparation, modifications, meal). Never USDA names. OpenAI can use strict json_schema; DeepSeek only supports json_object, so the parse is **validated with Pydantic for both providers**.
- **Link:** one shared `normalize()` for seed and query (lowercase, Arabic letter variants, diacritics). Hybrid retrieval: exact/alias → pg_trgm → vector top-k over names and aliases, fused (reciprocal rank fusion), user's country as a score boost, not a filter. **Family resolution comes before the "unique exact hit skips the LLM" shortcut** (for a Lebanese user, "shawarma" resolves to the shawarma family default, not the exact Egypt dish). Otherwise the LLM selects one candidate BY ID, or answers not_found / ambiguous. Same retrieval + select for USDA ingredients (prefer the plain raw form unless a preparation is given). **Every LLM selection is logged: candidates, chosen id, reason.**
- **Aliases:** `dish_aliases` (and `usda_aliases` for common ingredients). LLM-generated once for the 301 dishes → CSV reviewed by the user → `data/dish_aliases.csv` loaded by the seed. Confirmed user queries are saved as pending aliases and need admin approval.
- **Families:** `dish_families` (id, name) + `dishes.family_id`, and **defaults per (family, country)** in `family_defaults` (family_id, country, default_dish_id, ask_first; primary key (family_id, country)). The user's country picks the row; no row for that country = no default (ask). Default + "did you mean" choices, but **ask first when the variants differ a lot in calories** (e.g. kibbeh 183–911 kcal among the Lebanese variants); `ask_first` is stored per row so it can differ by country. For now only Lebanon rows are filled (from `data/review/dish_families.csv`, loaded by the seed). Adding a country later = adding rows to the data file, no code or schema change.
- **Portions:** `usda_portions` from the USDA JSON `foodPortions`; `dish_portions` for Lebanese units (1 kebbe, 1 man2oushe...). Drafted by Claude **with a source for each value**, reviewed by the user. Ingredients scale by grams / dish weight; an LLM gram estimate is marked estimated.
- **Not found:** LLM recipe, each ingredient linked to USDA with the same retrieval, marked estimated, logged for the admin with the user's original text.
- **Modifications:** matched against the dish's own ingredients first. "extra X" without a number = +50%, and **the response says it was assumed**.
- **Embeddings:** shared normalize, then compare the current model with multilingual-e5-small and multilingual-e5-base only (e5 needs the "query: " / "passage: " prefixes).
- **Evaluation:** `backend/data/eval/matching_eval.json`, built mainly from real queries (missing_dishes.json, chat logs) plus queries the user adds; split into **dev (tune) and test (final numbers only)**, by group. Metrics: top-1 accuracy, Recall@5, item count, ambiguity/not-found, grams in range. **Every result records provider, model and date.** Retrieval Recall@5 is a normal pytest test; the end-to-end LLM run is opt-in.
- **Data decisions stay with the user:** possible duplicate dishes (`data/review/possible_duplicates.csv`) and suspicious country labels (`data/review/country_labels.csv`) are listed, never merged or changed by Claude.
- Order: eval set + baseline → normalize → schema (aliases, families, portions) → aliases → hybrid retrieval → parser + select + new pipeline → portions → modifications → fallback → embedding comparison → frontend (after the backend numbers are measured).
- Fix the chat-pipeline bugs and infrastructure issues listed in "Code review findings" (items 4–19).
- **Reproducible evaluation:** one script that runs the test set against this system, GPT and DeepSeek, and writes MAE / RMSE / MAPE to CSV for the paper.
- **Provider fallback for the live app (plan, build after the new pipeline is done):** primary provider → fallback provider on error/timeout → if both fail, answer from the DB only (exact/alias match) or a clear "try again" message, **never a 500**. Log which provider answered each message. **Evaluation runs never use fallback: one provider per run.** Which provider is primary is decided from the dev results (GPT vs DeepSeek accuracy and cost).
- **After each Stage 1 step** (normalize, aliases, hybrid retrieval, ...) run the dev eval with `--note` so `results/summary.csv` shows what each change improved. Headline metric: `case_accuracy_strict` (cases with a not-in-DB item are scored leniently and reported separately).

### Stage 2 — User features

**Order (decided 20 Dec 2026):** right after Stage 1, start with (a) profile → BMI, daily kcal and macro targets, (b) meal detection (keywords, then Logistic Regression), (c) end-of-day gap. Only the minimal user identity and meal log these need are built with them (confirmed). **The `users` table is designed for auth from the start, so adding auth later needs no data migration:** `users.id` is a UUID generated by the server and never changes (meal logs, profile and feedback reference it); profile fields live on `users` / `user_profiles`; credentials go later in a separate `user_credentials` table (user_id → users.id, email unique, argon2 password hash), so auth is a new table plus a "claim this account" step for existing ids, with no rewrite of user data. Until auth exists the user id is kept on the device and works like a bearer token: fine for development and testing, not for real users (auth must be in place before the beta). **`X-User-Id` (the bare user id in a header) is for development only: real auth is required before any deployment, even a small one.** Then (d) the recommender. After that: account polish (JWT with argon2-hashed passwords, full account features), daily meal log edit/delete UI, dashboard. Built as new modules with new Alembic migrations.

**Stage 2 (a)–(c) decisions (21 Dec 2026):** targets: protein 1.2 g/kg, fat 30% of kcal, carbs the rest, goal ±500 kcal/day, minimum 1200 kcal (women) / 1500 (men), each with its source in code. Logging is explicit (the client sends "log it"), never automatic. Meal windows and shares live in a data file (`data/meal_windows.csv`), never in code: the user's country picks the row, `*` when there is none; `*` = breakfast 05–11, lunch 11–17, dinner 17–24, shares 25/35/30/10%; Lebanon (user's decision) = breakfast 05–11, lunch 12–17, dinner 18–24, shares 25/40/25/10% (lunch is the main meal). Synthetic meal labels: fixed seed, marked `synthetic`, a pipeline check only, never a paper number. Built in 4 commits, API only: identity + profile + targets → meal log → meal detection → gap. **Done (21 Dec 2026):** `/api/users` (+ `/me`, `/me/profile`, `/me/targets`, `/me/day`), `/api/meals` (log / day / PATCH / DELETE); Alembic 0005–0007 (`users`, `user_profiles`, `meal_entries`, `meal_entry_items`, `meal_labels`); `app/meals/` (keywords, data-file windows, `TimeRule` / `LogRegMeal`, `python -m app.meals.evaluate`); `services/gap.py`. Synthetic meal check (5 folds by user): time rule macro-F1 0.708, LR 0.995 (by construction, not a paper number). Live meal detection uses the time rule until `MEAL_MODEL_PATH` is set (after real labels exist). Frontend (21 Dec 2026): user created on the landing page (country + browser time zone, id in localStorage, sent as X-User-Id), Chat / Today / Profile tabs, "Log it" on chat answers with the meal pre-selected by `POST /api/meals/detect` (the meal is sent only when the user changed or confirmed it, so only real choices become labels).

Design of the prediction / end-of-day advice part (for the paper), in order (1–3 = a–c above, 4 = d):

1. **User profile screen**: weight, height, age, gender, activity level → BMI and daily calorie target (Mifflin-St Jeor × activity), plus protein/carbs/fat targets.
2. **Meal logging + meal detection**: each food assigned to breakfast / lunch / dinner / snack.
   - Explicit keywords in the text win (tghaddet, terwi2a, for dinner, ...).
   - Otherwise a Logistic Regression classifier (scikit-learn): TF-IDF char n-grams of the food name (handles Arabizi spelling variants), circular time features (sin/cos of hour), calories, weekend flag, and the user's usual time for each meal (personalization).
   - Low confidence → ask the user; their answer becomes a new label.
   - Evaluate vs a time-only rule baseline and Random Forest / LightGBM (accuracy, macro-F1, split by user).
3. **Gap**: at end of day, `gap = target − eaten` for kcal and macros; missing meals only after their time window has passed; also flag meals that are much smaller than expected. Over-eating: no food suggestion that day, optional activity suggestion (kcal = MET × kg × hours), gentle adjustment for the next days, and multi-day pattern detection (which meals/foods cause the excess). Keep the tone free of guilt (ethics section in the paper).
4. **Recommender**:
   - Content-based filtering on the user's history (ingredients/categories they like).
   - Contextual bandit (LinUCB) learning from accept/reject.
   - **Extension (the paper's contribution):** reward = α·accepted + (1−α)·gap_closure, where gap_closure ∈ [0,1] measures how well the food fills the calorie/macro gap without exceeding remaining calories. The allowed options change daily based on what was eaten. α can be dynamic (more weight on nutrition after several over-target days).
   - Integer Linear Programming (PuLP) to build 2–3 item meal combinations under calorie/macro constraints.
   - Baselines: random, popularity, nutrition-only, content-based, plain LinUCB (reward = acceptance only), LLM-only suggestions.
   - Start simple (data is small), keep models behind a common fit/predict interface, store all logs and accept/reject feedback as the future dataset.

### Stage 3 — UX
Mobile-first PWA, Arabic (RTL) and English.

### Stage 4 — Security and privacy
argon2 passwords, HTTPS, user data deletion, rate limits, medical disclaimer.

### Stage 5 — Deployment
Cloud hosting, HTTPS domain, automated database backups, error monitoring.

### Stage 6 — Cost
LLM response caching and per-user limits.

### Stage 7 — Beta test
10–20 real users before launch.

## This is the correct version

`E:\THESIS\CSCI599_ARABCAL_chatbot\599_chatbot_calories_estimation`
- Git remote: `AA-Fatima/CSCI599_calories_estimation_chatbot`. Active branch `refactor/foundation` (refactor work). Tag `thesis-v1` on `copilot/refactor-backend-architecture` marks the version behind the paper results (includes the admin panel). `main` stopped on 11 Jan 2026.
- Older folders in `E:\THESIS` (`599`, `5990`, `599_thesis`, `mini-gpt`, `599_calories_chatbot_leb`, `599_calories_estimation_chatbot`) are earlier prototypes. Do not use them.
- Never commit `backend/.env` (API keys, DB password). `backend/data/USDA_sr_legacy.json` is ~210 MB; do not commit it without Git LFS.

## Stack

- Frontend: Angular 17 (`frontend/`), landing page (country selection), chatbot, admin panel, dish editor.
- Backend: FastAPI (`backend/app`), async SQLAlchemy + asyncpg.
- Database: PostgreSQL 15 (local Windows install, DB name `nutriarab`) with pgvector 0.8.0 and pg_trgm.
- Embeddings: sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` (384 dims), cached in `C:\Users\hp\.cache\huggingface`.
- LLM: OpenAI GPT (intent detection, dish standardization, ingredient breakdown) and DeepSeek (comparison).
- Data: `backend/data/dishes.xlsx`, `USDA_foundation.json`, `USDA_sr_legacy.json`, `missing_dishes.json` (the seed loads the USDA JSON straight into Postgres; the old `usda.db` SQLite step is gone).

## How to run (WSL2 + Docker, since 20 Dec 2026)

Repo lives at `~/projects/nutriarab` in WSL (Ubuntu). From the repo root:
```bash
docker compose up -d                              # db (pgvector pg16), backend, frontend
docker compose exec backend python -m app.seed    # idempotent: USDA JSON -> Postgres, dishes.xlsx, missing_dishes.json, embeddings
```
- App http://localhost:4200, API http://localhost:8000/health, Postgres on host port **5433** (5432 may be taken by the old Windows PostgreSQL).
- Backend runs `alembic upgrade head` on start. Schema changes: edit `app/models/database.py`, then `docker compose exec backend alembic revision --autogenerate -m "..."`.
- Python deps: `backend/pyproject.toml` + `uv.lock` (uv, Python 3.12, CPU-only torch). After changing them: `docker compose up -d --build backend`.
- The embedding model is in the `nutriarab_hf_cache` Docker volume (copied from the Windows HF cache, so it is not downloaded again).
- Tests: `docker compose exec backend pytest`. Lint: ruff 0.17.8 (pinned in pyproject and `.pre-commit-config.yaml`).
- The old Windows setup (global Python 3.11, local PostgreSQL 15, `usda.db` SQLite step) is no longer used.

## What happened on 19 Dec 2026 (database rebuild)

The old PostgreSQL database was lost when PostgreSQL was reinstalled for an Odoo project. It was rebuilt:
1. Created database `nutriarab` in pgAdmin and updated `DB_PASSWORD` in `backend/.env`.
2. Installed pgvector for PG15 by copying files from `C:\Users\hp\Downloads\vector.v0.8.0-pg15.14` into `C:\Program Files\PostgreSQL\15` (needs an admin PowerShell).
3. `python scripts/create_usda_db.py` → builds `data/usda.db` (8133 foods).
4. `python scripts/migrate_data.py` → creates tables, loads dishes, USDA foods (with embeddings) and missing dishes.
5. `python scripts/create_vector_indexes.py`, then `REINDEX INDEX idx_dishes_embedding; REINDEX INDEX idx_usda_embedding;` because the ivfflat indexes were first built on empty tables.

Fixes made to `backend/scripts/migrate_data.py`:
- It referenced `settings.dishes_path` / `usda_db_path` / `missing_dishes_path`, which were removed from `config.py` in an earlier cleanup. It now builds the paths from `BASE_DIR / "data"`.
- Date strings in `missing_dishes.json` are now parsed to `datetime` (`_parse_dt`).
- Each step skips a table that already has rows, so the script can be re-run without duplicates.

Lost in the rebuild: old chat history, and any admin-panel dish edits that were not exported to `dishes.xlsx`.

## Tooling decisions (use these)

- **Dev environment:** WSL2 (Ubuntu) + Docker Desktop. Keep the repo inside the WSL filesystem (e.g. `~/projects/nutriarab`), open it from VS Code with the WSL extension.
- **Containers:** Docker Compose for `db` (pgvector/pgvector image), `backend`, `frontend`. One command to start: `docker compose up`. Stop relying on the local Windows PostgreSQL install.
- **Python:** `uv` for the environment and dependencies (`pyproject.toml` + `uv.lock`), Python 3.12. No more global Python or hand-made venvs.
- **Backend quality:** ruff (lint + format), pyright or mypy (types), pytest + pytest-asyncio + httpx for tests, pre-commit hooks.
- **Database:** Alembic migrations; idempotent seed command; HNSW vector indexes.
- **Auth (for per-user features):** JWT with argon2-hashed passwords.
- **LLM:** async SDK clients behind one provider interface, model names in config, temperature 0, structured JSON output, timeouts and retries.
- **Frontend:** Angular (latest stable), ESLint + Prettier, lockfile committed.
- **Git:** GitHub, feature branches, small commits, GitHub Actions CI running lint + tests on every push.
- **Large data:** keep USDA JSON out of git; a script downloads it (or Git LFS).
- **ML experiments:** scikit-learn, fixed random seeds, experiments as scripts that write results to CSV.

## Code review findings (19 Dec 2026) — fix these before new features

Ordered by priority. Each was verified by reading the code or the data.

### Critical: wrong nutrition data

Status (20 Dec 2026): 1 and 2 fixed. Extraction by nutrient id lives in `backend/app/core/usda_nutrients.py` (energy 1008 → 2048 → 2047, carbs 1005 → 1050, negative macros clamped to 0; foods missing any of the four are skipped: 41 Foundation foods, 32 with SR Legacy equivalents, none used by a dish). Full details and every deviation from raw USDA: `DATA_SOURCES.md`; checked by `backend/tests/test_usda_data.py`. `scripts/recompute_dish_macros.py` rewrote dishes.xlsx (719 ingredients, 70 dish totals; record in `data/reports/dish_macro_recompute_2026-12-20.csv`). The Atwater check is done (211 warnings, mostly alcohol/fiber, expected); the direct JSON → Postgres seed is part of Phase 2.
1. **Fat values are wrong for ~37% of USDA foods.** `scripts/create_usda_db.py → extract_nutrition` matches fat with `'lipid' in name or 'fat' in name` and keeps the *last* match, which is usually a fatty-acid subtype. Examples in `data/usda.db`: olive oil 13.8 g fat (should be 100), ghee 4.0 (≈99.5), egg 0.012 (≈9.5), almonds 0.012 (≈49.9). 3052 of 8133 rows have macros inconsistent with calories. Fix by matching USDA nutrient **numbers**, not names: energy kcal 1008 (Foundation foods often only have 2047/2048 Atwater energy — use those when 1008 is missing), protein 1003, total lipid (fat) 1004, carbohydrate by difference 1005. 78 foods have 0 calories for the same reason.
2. **`dishes.xlsx` inherits the bug:** 266 of 1608 ingredient rows have wrong fat (e.g. "Oil, olive, salad or cooking" 15 g → fat 2.1 g, 124 rows). Calories are correct. After fixing USDA, recompute every ingredient's macros from its `usda_fdc_id` × weight (2 ingredients have no fdc_id).
3. The seed should load USDA JSON → Postgres directly (drop the SQLite step) and include a validation check: flag foods where |4C + 4P + 9F − kcal| > 25%.

### Bugs in the chat pipeline (`services/chat_service.py`)
4. `_fallback_search` (used when the LLM fails or there is no API key) calls `search_with_country_priority(..., query_text=..., threshold=..., min_confidence=...)` and unpacks a tuple, but the repository takes `(query_embedding, user_country, threshold, enable_backoff)` and returns a `SearchResult` dataclass → TypeError, so the fallback never works.
5. In `_process_dish`, the word-overlap safety check rejects correct semantic matches with different spellings (e.g. "Kibbeh" vs "Kebbe", "Mjadra" vs "Mujaddara"), sending known dishes to the LLM-estimate path.
6. When a dish is found in the database, the user's quantity is ignored ("2 kebbe", "half a shawarma" return the default portion). The LLM output has no field for servings/quantity.
7. Only one dish per message: "man2oushe jebne w 2 laymoun hamed" returns one item. The LLM schema should return a list of food items, each with quantity and optional meal.
8. Ingredients the USDA search cannot find are silently skipped → calories are under-estimated with no warning to the user.
9. `USDARepository.search` keeps lowering the threshold down to 0.4 and `search_with_fallback` then accepts any text "contains one word" match with a fake 0.5 similarity → wrong foods can be used. Use a single clear threshold and return "not found" below it.
10. `RecipeModifier._ingredients_match` is too loose (substring of the first word): "remove pepper" removes both black pepper and bell pepper; "salt" matches "unsalted". Errors in modifications are re-raised → HTTP 500.
11. Missing dishes are logged with `query_text = gpt dish_name` instead of the user's original message.
12. Error responses use `dish_name="Error"` and `source="dataset"`; return a proper error type/status.
13. `_process_single_ingredient` and `_fallback_search` don't update session context / history consistently with `_process_dish`.

### Infrastructure
14. ✅ (fixed 21 Dec 2026: model loads on first encode, `tests/test_lazy_embedding.py`) The embedding model is loaded at import time and `encode()` is synchronous CPU work inside async handlers (blocks the event loop). Load it in the app lifespan and run encode in a thread pool (`asyncio.to_thread`) or batch.
15. Rate limiting is not active: `main.py` creates a slowapi `Limiter` but never adds `SlowAPIMiddleware` or decorators.
16. Admin auth is one shared password sent in a header and kept in the browser's sessionStorage. Replace with real users + JWT when auth is added.
17. `debug=True` by default turns on SQL echo (prints full vectors). `secret_key` has a default value.
18. `app/evaluation/metrics.py` is not used by anything; `scripts/evaluate_system.py` is separate. No tests exist.
19. The LLM prompt asks the model to output exact USDA names, which it cannot know; keep it asking for plain ingredient names + grams and let the embedding search map them to USDA.
