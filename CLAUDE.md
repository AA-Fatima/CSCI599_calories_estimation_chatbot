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

## This is the correct version

`E:\THESIS\CSCI599_ARABCAL_chatbot\599_chatbot_calories_estimation`
- Git remote: `AA-Fatima/599_chatbot_calories_estimation`, current branch `copilot/refactor-backend-architecture` (the latest work, includes the admin panel). `main` stopped on 11 Jan 2026.
- Older folders in `E:\THESIS` (`599`, `5990`, `599_thesis`, `mini-gpt`, `599_calories_chatbot_leb`, `599_calories_estimation_chatbot`) are earlier prototypes. Do not use them.
- There are uncommitted changes from Jan 2026 (chat_service, prompts, GPT/DeepSeek clients, chatbot component, dishes.xlsx). Review `git status` before committing.
- Never commit `backend/.env` (API keys, DB password). `backend/data/USDA_sr_legacy.json` is ~210 MB; do not commit it without Git LFS.

## Stack

- Frontend: Angular 17 (`frontend/`), landing page (country selection), chatbot, admin panel, dish editor.
- Backend: FastAPI (`backend/app`), async SQLAlchemy + asyncpg.
- Database: PostgreSQL 15 (local Windows install, DB name `nutriarab`) with pgvector 0.8.0 and pg_trgm.
- Embeddings: sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` (384 dims), cached in `C:\Users\hp\.cache\huggingface`.
- LLM: OpenAI GPT (intent detection, dish standardization, ingredient breakdown) and DeepSeek (comparison).
- Data: `backend/data/dishes.xlsx`, `USDA_foundation.json`, `USDA_sr_legacy.json`, `missing_dishes.json`, `usda.db` (SQLite built from the JSON files).

## How to run (Windows, PowerShell)

Backend (from `backend/`):
```powershell
python -m uvicorn app.main:app --reload
```
- `backend/venv` is broken (it was created when the project lived at `E:\CSCI599_ARABCAL_chatbot` and was then moved). Currently the global Python 3.11 is used, which has the packages. Recreating the venv is a pending cleanup task.
- Health check: http://localhost:8000/health

Frontend (from `frontend/`):
```powershell
npx ng serve
```
- App: http://localhost:4200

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
