# Routine Committee

University timetable generator: FastAPI + OR-Tools CP-SAT backend (`backend/`), Next.js 16 frontend (`frontend/`).
[README.md](README.md) covers setup, features, demo data and code layout.

## Commands (PowerShell, from the repository root)

```powershell
cd backend; .venv\Scripts\uvicorn app.main:app --port 8010 --reload
```

```powershell
cd frontend; npm run dev -- -p 3010
```

```powershell
cd backend; .venv\Scripts\python -m pytest -q
```

```powershell
cd frontend; npx tsc --noEmit; npx eslint src; npm run build
```

Tests drop and recreate every table in their database. Never point `TEST_DATABASE_URL` at data you want to keep.

Before writing frontend code, follow [frontend/AGENTS.md](frontend/AGENTS.md): this Next.js version differs from older ones.

## Rules

- The schedule is built and checked by deterministic code only. A language model may read instructions and explain
  conflicts, never place a class.
- Do not use the Claude API for the live site (owner's decision, January 2027). Do not add an `ANTHROPIC_API_KEY` there.

## Assistant parsing

- Default without a key or model: the rule-based parser.
- Local model: `LOCAL_LLM_MODEL=qwen2.5:3b` in `backend/.env` (needs Ollama). Its changes wait for the user to apply them.
- `LOCAL_LLM_MODEL` only replaces instruction parsing. Also set `LLM_ENABLED=false`, or conflict explanations still go
  to Claude when a key is present.

## Hosting

- Frontend: Vercel (root directory `frontend`), served at https://routine.avishakh.software.
- Backend: Render web service `routine-api` (Docker, free plan), https://routine-api-6u5e.onrender.com.
- Database: Render Postgres `routine-db` (free plan).
- `CORS_ORIGINS` on Render must list every frontend address, comma-separated, with no spaces or trailing slashes.
  A missing address shows on the login page as "Cannot reach the server".

### State on 2 January 2027 (check before relying on it)

- The live backend runs commit `358a50c`, behind `master`.
- The free database expires on 11 January 2027 and is deleted unless upgraded or its data is moved first.
- Under consideration, not set up: moving the backend, database and Ollama to an Oracle Cloud Always Free server.
