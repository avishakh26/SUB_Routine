# AI-Powered University Academic Routine Generator

A full-stack tool for a routine committee: manage rooms, labs, batches, courses and faculty; generate conflict-free weekly
timetables for many batches at once with **Google OR-Tools CP-SAT**; compare four strategies; edit by drag and drop
with immediate revalidation; give instructions in natural language; version, publish and export (PDF / Excel / JSON).

The schedule is always produced and checked by deterministic code. The LLM (Claude) is used only to *understand*
instructions and *explain* conflicts. It never places a class. Without an API key a rule-based parser does the same job.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind v4, shadcn/ui |
| Backend | FastAPI, SQLAlchemy 2, JWT auth with roles (viewer < committee < admin) |
| Engine | OR-Tools CP-SAT (`backend/app/scheduler/`), plus an independent validator |
| Database | PostgreSQL 16 |
| AI | Anthropic Claude (`claude-opus-5-5`), optional |

## Quick start (Docker)

```powershell
docker compose up --build
```

Then open http://localhost:3010. The backend seeds demo data on first start.

## Local development

```powershell
docker run -d --name routine-pg -e POSTGRES_USER=routine -e POSTGRES_PASSWORD=routine -e POSTGRES_DB=routine -p 55432:5432 postgres:16-alpine
```

Backend (Python 3.12+):

```powershell
cd backend; python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
```

```powershell
cd backend; .venv\Scripts\python -m app.seed --reset; .venv\Scripts\uvicorn app.main:app --port 8010 --reload
```

Frontend:

```powershell
cd frontend; npm install; npm run dev -- -p 3010
```

`frontend/.env.local` sets `NEXT_PUBLIC_API_URL=http://localhost:8010/api`. Backend settings are in `backend/.env.example`.
API docs: http://localhost:8010/docs

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Admin | admin@routine.local | Admin@123 |
| Committee | committee@routine.local | Committee@123 |
| Viewer | viewer@routine.local | Viewer@123 |

These are development credentials. Change them and `JWT_SECRET` before any real deployment.

### Seed data

Fall 2026, Sunday to Thursday, 08:30 to 17:00 in 30-minute slots, lunch and prayer break 13:00 to 14:00. 11 rooms and labs
(Room 403 under maintenance Wednesday morning), 11 faculty with availability windows, batches 881 to 884, 21 course
assignments (Batch 882 takes CSE 401 to 405).

## How scheduling works

1. **Build the problem** (`scheduler/builder.py`): every course assignment becomes weekly sessions (theory hours split
   into classes, labs as one block of consecutive slots). Faculty availability, room maintenance, breaks, caps and the
   committee's rules become constraint groups.
2. **Solve** (`scheduler/solver.py`): each session gets exactly one start and one compatible room. No-overlap intervals
   per faculty, batch and room enforce the hard rules. The soft objective depends on the strategy:
   - **A Balanced**: spreads classes evenly across days and faculty.
   - **B Minimum Gaps**: compact days for students and faculty.
   - **C Max Room Utilization**: uses fewer rooms and fits room size to batch size.
   - **D Faculty Preference**: honours preferred times and days.
3. **Validate** (`scheduler/validator.py`): a separate checker re-tests every hard constraint. A routine is labelled
   conflict-free only if this pass finds nothing.
4. **Diagnose** (`scheduler/diagnostics.py`): if no valid routine exists, static capacity checks plus an
   assumption-based infeasible core name the bottleneck and suggest fixes.

Edits, drag and drop moves, assistant commands and regeneration all produce a new **version**. Partial regeneration
keeps unaffected classes fixed. Publishing re-validates and refuses a routine with conflicts.

## Assistant examples

- `Generate a routine for Batch 881, 882, 883 and 884`
- `Faculty X is unavailable on Monday`
- `Batch 883 should not have classes after 3 PM`
- `Move CSE 403 lab to Tuesday`
- `Add a break for Batch 882`
- `Why is there a conflict?`

Set `ANTHROPIC_API_KEY` to let Claude parse free-form wording. Otherwise the rule-based parser handles these patterns.

## Tests

```powershell
cd backend; .venv\Scripts\python -m pytest -q
```

20 tests cover the 15 required cases (faculty, room and batch double-booking; lab in a classroom; capacity; availability;
weekly hours; split labs; shared faculty; strategy comparison; impossible-request diagnostics; manual move conflicts and
suggestions; partial and full regeneration; adding a batch; export/import round trip) plus the parser, the assistant,
publish validation, RBAC, and maintenance and breaks. Tests use the `routine_test` Postgres database if it exists,
otherwise SQLite.

## Layout

```
backend/app/
  main.py            REST API
  models.py          normalized schema
  scheduler/         problem, builder, solver, validator, diagnostics, metrics
  services/          routines (generate/edit/regenerate/publish), assistant, exporting, views
  seed.py
backend/tests/
frontend/src/app/(app)/   dashboard, generate, timetable, routines, assistant, published, resource pages
```
