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

## Product goal and roadmap

The goal is a production-ready app that real users can use daily, not a prototype. Every decision should fit this goal.

How we work: step by step, one thing at a time: plan → build → test → measure → commit. Explain the plan before building anything big.

Roadmap:
1. **Core correctness:** hybrid dish matching with aliases and retrieve-then-select, portions, several foods per message, evaluation set.
2. **User features:** accounts, profile, daily meal log with edit/delete, dashboard, end-of-day advice and recommendations.
3. **UX:** mobile-first PWA, Arabic (RTL) and English.
4. **Security and privacy:** argon2 passwords, HTTPS, user data deletion, rate limits, medical disclaimer.
5. **Deployment:** cloud hosting, HTTPS domain, automated database backups, error monitoring.
6. **Cost:** LLM response caching and per-user limits.
7. **Beta test** with 10–20 real users before launch.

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

## Next: the "prediction" / end-of-day advice part (for the paper)

Not implemented yet. Planned stages, in order:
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

## Refactor plan

The paper has not been written yet, so any step (data, evaluation) can be redone. Priority: a clean, professional base, not patches. Keep the parts that are sound (FastAPI layers: api → services → repositories → models; PostgreSQL + pgvector; Angular) and rebuild everything around them properly. Rewrite any module that is easier to redo than to fix. Work on a new branch; tag the current state first.

### Phase 0 — Safety
- Commit current work (never `.env`), tag it `thesis-v1` (the version behind the paper results), then branch `refactor/foundation`.

### Phase 1 — Environment and tooling
- Recreate `backend/venv` (or use `uv`), pin dependencies, remove unused ones (python-jose/passlib unless auth is added).
- Add ruff (lint + format), pytest, pre-commit. Commit `frontend/package-lock.json` (currently ignored in `.gitignore`; it should be tracked).
- Align `.env.example` with `config.py`: it still says `EMBEDDING_MODEL=all-MiniLM-L6-v2` (English-only) while config uses the multilingual `paraphrase-multilingual-MiniLM-L12-v2`. Embeddings must use one model everywhere.
- Remove duplicate settings (`cors_origins` vs `allowed_origins`, `environment` vs `app_env`).
- Run everything with Docker Compose (see Tooling decisions). Requires hardware virtualization enabled in the BIOS and WSL2.

### Phase 2 — Database
- Add Alembic migrations instead of `create_all` (the DB was lost once and rebuilding was painful).
- One idempotent seed command that loads USDA JSON → Postgres directly (drop the intermediate SQLite `usda.db` step), dishes.xlsx, missing_dishes.json, and builds embeddings.
- Use HNSW indexes (no training needed, fine for ~8k rows) instead of ivfflat.
- Use timezone-aware timestamps (`datetime.now(timezone.utc)`), not `datetime.utcnow`.
- Turn off SQL echo in normal runs (`echo=settings.debug` prints full vectors).

### Phase 3 — Backend code quality
- `gpt_client` uses the sync OpenAI client inside async handlers (blocks the event loop): switch to `AsyncOpenAI`, add timeouts and retries.
- Model name is hardcoded (`gpt-4o`) and ignores `settings.openai_model`; read it from config. Use temperature 0 and structured JSON output for reproducible parsing.
- One LLM provider interface for OpenAI and DeepSeek.
- `core/calorie_calculator.py` and `services/nutrition.py` duplicate `calculate_totals`; keep one.
- Split `chat_service.process_message` into clear steps: parse → match (dish / USDA) → compute → respond.
- `api/routes/chat.py` returns `str(e)` to the client on errors; log the error and return a generic message.
- Add unit tests for the calculator, recipe modifier, and parsing; integration test for `/api/chat`.

### Phase 4 — Reproducible evaluation
- One script that runs the test set against this system, GPT and DeepSeek, and writes MAE / RMSE / MAPE to CSV for the paper.

### Phase 5 — New features (the prediction part)
- Users and auth (needed for per-user logs), profile, meal logs, meal classifier, gap, recommender — as new modules and new Alembic migrations, following the plan above.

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
14. The embedding model is loaded at import time and `encode()` is synchronous CPU work inside async handlers (blocks the event loop). Load it in the app lifespan and run encode in a thread pool (`asyncio.to_thread`) or batch.
15. Rate limiting is not active: `main.py` creates a slowapi `Limiter` but never adds `SlowAPIMiddleware` or decorators.
16. Admin auth is one shared password sent in a header and kept in the browser's sessionStorage. Replace with real users + JWT when auth is added.
17. `debug=True` by default turns on SQL echo (prints full vectors). `secret_key` has a default value.
18. `app/evaluation/metrics.py` is not used by anything; `scripts/evaluate_system.py` is separate. No tests exist.
19. The LLM prompt asks the model to output exact USDA names, which it cannot know; keep it asking for plain ingredient names + grams and let the embedding search map them to USDA.
