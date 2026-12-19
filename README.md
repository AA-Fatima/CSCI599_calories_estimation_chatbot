# Arabic Food Calorie Estimation Chatbot

Master's Thesis Project - Calorie estimation for Arabic/Middle Eastern cuisine using AI-powered natural language understanding.

## Overview

This project implements an AI-powered chatbot system that calculates calories and provides nutritional information for Arabic and Middle Eastern dishes. It uses ChatGPT/DeepSeek APIs for natural language understanding while relying on local USDA datasets for accurate calorie calculations.

## Tech Stack

- **Frontend**: Angular 17+ (TypeScript, SCSS)
- **Backend**: Python FastAPI
- **AI Integration**: OpenAI GPT-4 / DeepSeek API
- **Data**: USDA Foundation JSON, USDA SR Legacy JSON, Custom Arabic dishes Excel

## Features

### 1. Landing Page
- Country selection dropdown (15+ Arab countries)
- Beautiful UI with Arabic food imagery/colors
- Supports country-specific dish variants

### 2. Chatbot Interface
- Multi-turn conversations
- Support for Arabic, English, and Arabizi
- Real-time calorie calculations
- Detailed nutritional breakdown (Calories, Carbs, Protein, Fats)
- Ingredient-by-ingredient breakdown table
- Modification support (add/remove/change ingredients)

### 3. Admin Panel
- Dashboard with statistics
- View and manage missing dishes
- Add/edit/delete dishes
- Link ingredients to USDA database

### 4. Comparison/Evaluation
- Compare accuracy with ChatGPT and DeepSeek
- Calculate MAE, RMSE, MAPE metrics
- Generate detailed comparison reports

## Quick Start

### Prerequisites
- Docker (Docker Desktop with WSL2 on Windows; keep the repo inside the WSL filesystem)
- The USDA JSON files in `backend/data/` (`USDA_foundation.json`, `USDA_sr_legacy.json`,
  from https://fdc.nal.usda.gov/download-datasets; not in git, the SR Legacy file is ~210 MB)
- OpenAI API key (DeepSeek key optional, for the comparison)

### Run

```bash
cp backend/.env.example backend/.env     # then add your API keys
docker compose up -d                     # db, backend, frontend (first run builds the images)
docker compose exec backend python -m app.seed   # load USDA foods, dishes, embeddings
```

- App: http://localhost:4200
- API: http://localhost:8000 (docs at http://localhost:8000/docs, health at /health)
- PostgreSQL: `localhost:5433`, user/password `postgres`/`postgres` (dev only; set
  `POSTGRES_PASSWORD` in a `.env` file next to `docker-compose.yml` to change it)

The backend applies database migrations (`alembic upgrade head`) every time it starts.
The seed command can be run any number of times: it only adds or updates what changed.
Dishes already in the database (for example edited in the admin panel) are kept; use
`python -m app.seed --overwrite-dishes` to replace them with `dishes.xlsx`.

Backend and frontend code is mounted into the containers, so edits reload automatically.
After changing `pyproject.toml` / `uv.lock`, rebuild with `docker compose up -d --build backend`.

Useful commands:

```bash
docker compose logs -f backend                 # backend logs
docker compose exec backend pytest             # tests
docker compose exec backend alembic revision --autogenerate -m "describe change"
docker compose down                            # stop (data stays in the postgres_data volume)
```

### Local Python environment (editor, linting)

The backend uses [uv](https://docs.astral.sh/uv/) with `backend/pyproject.toml` and
`backend/uv.lock` (Python 3.12):

```bash
cd backend
uv sync                         # creates backend/.venv
uv run ruff check . && uv run ruff format .
uv run pre-commit install       # run ruff and file checks on every commit
```

## Project Structure

```
├── backend/
│   ├── app/
│   │   ├── api/routes/         # API endpoints
│   │   ├── ai/                 # GPT & DeepSeek clients
│   │   ├── core/               # Core calculation logic
│   │   ├── data/               # Data handlers
│   │   ├── models/             # Pydantic schemas
│   │   ├── services/           # Business logic
│   │   ├── evaluation/         # Comparison module
│   │   └── main.py             # FastAPI app
│   ├── data/                   # Datasets
│   │   ├── USDA_foundation.json
│   │   ├── USDA_sr_legacy.json
│   │   ├── dishes.xlsx
│   │   └── test_queries.xlsx
│   └── Dockerfile
├── frontend/
│   ├── src/app/
│   │   ├── components/         # Angular components
│   │   ├── models/             # TypeScript interfaces
│   │   └── services/           # API services
│   └── Dockerfile
├── docker-compose.yml
└── README.md
```

## API Endpoints

### Chat
- `POST /api/chat` - Send message to chatbot
- `GET /api/chat/history/{session_id}` - Get conversation history

### Admin
- `GET /api/admin/stats` - Get dashboard statistics
- `GET /api/admin/missing-dishes` - List missing dishes
- `GET /api/admin/dishes` - List all dishes
- `POST /api/admin/dishes` - Create new dish
- `PUT /api/admin/dishes/{id}` - Update dish
- `DELETE /api/admin/dishes/{id}` - Delete dish

### Countries
- `GET /api/countries` - Get list of available countries

### Comparison
- `POST /api/comparison/run` - Run evaluation comparison
- `GET /api/comparison/test-queries` - Get test queries

## Sample Queries

The chatbot understands various query formats:

- **Arabic**: "كم سعرة في الشاورما"
- **English**: "how many calories in shawarma"
- **Arabizi**: "kam calorie bl kabse"
- **With modifications**: "falafel without tahini", "shawarma with extra chicken 200g"

## Data Sources

- **USDA FoodData Central**: Foundation Foods (2025-04-24) and SR Legacy (2018-04)
- **Custom Arabic / Lebanese dishes**: `backend/data/dishes.xlsx` (301 dishes, ingredients
  linked to USDA foods)

How nutrients are extracted and every deviation from the raw USDA data: [DATA_SOURCES.md](DATA_SOURCES.md).

## Development

### Backend tests
```bash
docker compose exec backend pytest
```

### Building the production frontend image
```bash
docker build -t nutriarab-frontend frontend   # nginx, frontend/Dockerfile
```

## Notes

- GPT is used for Natural Language Understanding ONLY - calorie calculations always use USDA data
- Missing dishes are automatically logged for admin review
- The system supports conversational context for follow-up questions
- All nutritional calculations are based on ingredient weights

## Branches

| Branch | Description |
|--------|-------------|
| `main` | Base branch |
| `powered-by-ai` | GPT/DeepSeek implementation (this branch) |
| `powered-by-models` | Local ML models implementation (future) |

## License

This is a research project for academic purposes.

## Contact

For questions or contributions, please open an issue on GitHub.
