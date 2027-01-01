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

## Repository layout

This is a monorepo: the API and the web app live side by side and are started separately (or together with Docker).

```
SUB_Routine/
  backend/             FastAPI API, OR-Tools scheduler, tests      → http://localhost:8010
  frontend/            Next.js web app                             → http://localhost:3010
  docker-compose.yml   PostgreSQL + backend + frontend in one command
  README.md
```

Commands below run from the repository root unless they start with `cd`.

```powershell
git clone https://github.com/avishakh26/SUB_Routine.git
```

```powershell
cd SUB_Routine
```

## Quick start (Docker)

```powershell
docker compose up --build
```

Then open http://localhost:3010. The backend seeds demo data on first start.

## Local development

You need Python 3.12+ and Node.js 20+. Use two terminals, one for each app.

### 1. Database

PostgreSQL in Docker (the default, matches production):

```powershell
docker run -d --name routine-pg -e POSTGRES_USER=routine -e POSTGRES_PASSWORD=routine -e POSTGRES_DB=routine -p 55432:5432 postgres:16-alpine
```

No Docker? Use a SQLite file instead. Create `backend/.env` with this line:

```
DATABASE_URL=sqlite:///./routine.db
```

The backend reads `backend/.env` automatically; `backend/.env.example` lists every setting.

### 2. Backend (terminal 1)

```powershell
cd backend; python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
```

```powershell
cd backend; .venv\Scripts\python -m app.seed --reset; .venv\Scripts\uvicorn app.main:app --port 8010 --reload
```

`app.seed --reset` wipes and reloads the demo data; leave it out on later runs to keep your changes.
API docs: http://localhost:8010/docs

### 3. Frontend (terminal 2)

Point the web app at the API. This file is git-ignored, so each clone needs it once:

```powershell
Set-Content frontend\.env.local "NEXT_PUBLIC_API_URL=http://localhost:8010/api"
```

```powershell
cd frontend; npm install; npm run dev -- -p 3010
```

Open http://localhost:3010 and sign in with a demo account.

### Demo accounts

| Role | Email | Password |
|---|---|---|
| Admin | admin@routine.local | Admin@123 |
| Committee | committee@routine.local | Committee@123 |
| Viewer | viewer@routine.local | Viewer@123 |

These are development credentials. Change them and `JWT_SECRET` before any real deployment.

### Seed data

Demo university name: Stamford University Bangladesh (`UNIVERSITY_NAME`). Fall 2026, Sunday to Thursday, 08:30 to 17:00 in 30-minute slots, lunch and prayer break 13:00 to 14:00. 11 rooms and labs
(Room 403 under maintenance Wednesday morning), 11 faculty with availability windows, batches 881 to 884, 21 course
assignments (Batch 882 takes CSE 401 to 405).

### Optional 500-student demo

For a separate demo, run these commands from the project root in a new PowerShell window.
The seed skips databases that already contain users. Keep the same database setting when restarting the API.

```powershell
cd backend
$env:DATABASE_URL = "sqlite:///./demo81.db"
$env:CORS_ORIGINS = "http://localhost:3011,http://127.0.0.1:3011"
$env:LLM_ENABLED = "false"
.venv\Scripts\python -m app.seed --sections
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

In another PowerShell window from the project root, build and serve the demo frontend.
The API address is embedded at build time. Rebuild with your usual environment before serving a different API.

```powershell
cd frontend
$env:NEXT_PUBLIC_API_URL = "http://localhost:8011/api"
npm run build
npm run start -- --hostname 127.0.0.1 --port 3011
```

Open http://localhost:3011/generate with the demo admin account. Batches 81–88 have
32, 56, 99, 36, 75, 48, 90 and 64 students respectively. Each has sections A and B,
and 87 also has C. The demo has 20 instructors. Each batch takes four theory courses
with two lectures per week each. Batches 81, 82, 85 and 87 also take two lab courses.
The others take one lab course. Each section attends its own three-hour lab sessions.
Expect 90 classes across all batches, including 14 for batch 87. Batch 83 needs
the 100-seat lecture hall for shared classes.

## Sections and merged classes

A batch can be split into sections (A, B, …) under **Batches → Sections**, each with its own student count; the
batch's total then follows its sections. Under **Course Assignments**, the Sections field decides who attends:

- **none picked**: the whole batch together (every section merged into one class);
- **one section**: that section only, so sections can take the same course with different teachers at the same time;
- **several sections**: those sections merged into one class, in one room big enough for all of them.

The scheduler never gives a section two classes at once, sizes rooms by the real headcount, and the batch view,
PDF and Excel exports show one timetable per section (merged classes appear in each section's timetable).

## Continuous classes

No batch or section has more than 3 hours of classes in a row; after 3 hours it gets at least a 1.5-hour break
(the lunch break counts) before its next class. Both numbers are in **Settings → Academic sessions** ("Max classes in
a row" and "Break after that"; set the break to 0 to switch the rule off). The validator reports a routine that breaks
the rule as a conflict, and "Regenerate" re-places only the classes involved.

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

To check the live integration, set the key in the ignored `backend/.env` file, leave
`LLM_ENABLED` enabled, and run `python -m tests.live_claude` from `backend/` in the
project virtual environment. This makes billable Anthropic requests using only a
fresh in-memory demo catalog. Offline fallback fails the live checks. The normal
pytest suite uses simulated HTTP responses and does not require a key.

### Free local AI (no API key)

The assistant can use a model running on your own PC through [Ollama](https://ollama.com). Nothing is sent to an
outside service.

```powershell
ollama pull qwen2.5:3b
```

Add `LOCAL_LLM_MODEL=qwen2.5:3b` to `backend/.env` and restart the backend. The model is then used instead of Claude.
Because a small model can misread a request, every change it proposes waits for you to press **Apply** (or reply "yes").
If Ollama is not running, the set commands keep working.

### Editing records by prompt

The assistant can also list, create, change and delete records: departments, academic sessions, semesters, room types,
rooms, room availability, batches, sections, faculty, faculty availability, courses and course assignments. Edits use the
same validation and roles as the forms (departments and academic sessions need an admin).

These work with or without an API key:

- "List rooms", "List courses", "List course assignments"
- "Set room #1 capacity to 60"
- "Set course CSE 401 name to Data and Algorithms"
- "Create course CS101 named Programming"
- "Assign CSE 401 to <faculty code> for batch 882"
- "Delete course #12" (deleting always needs this exact form, with the `#ID` from a list)

Without an API key, change one field per message. With Claude enabled, other wording and several changes in one message
also work. Regenerate the routine afterwards to apply the changes to the timetable. Users and publishing are not
editable by chat.

## Tests

Backend (uses the `routine_test` Postgres database if it exists, otherwise in-memory SQLite):

```powershell
cd backend; .venv\Scripts\python -m pytest -q
```

Frontend type check, lint and production build:

```powershell
cd frontend; npx tsc --noEmit; npx eslint src; npm run build
```

43 backend tests. 20 cover the 15 required cases (faculty, room and batch double-booking; lab in a classroom; capacity;
availability; weekly hours; split labs; shared faculty; strategy comparison; impossible-request diagnostics; manual move
conflicts and suggestions; partial and full regeneration; adding a batch; export/import round trip) plus the parser, the
assistant, publish validation, RBAC, and maintenance and breaks. 14 add and edit every resource through the API and
check that reversed time ranges are rejected; 6 cover sections, merged classes, exports and the database upgrade; 3 cover the 3-hour / 1.5-hour-break rule.

## Code layout

```
backend/
  app/
    main.py            REST API
    models.py          normalized schema
    schemas.py         request validation
    scheduler/         problem, builder, solver, validator, diagnostics, metrics
    services/          routines (generate/edit/regenerate/publish), assistant, exporting, views
    seed.py            demo data
  tests/
frontend/
  src/app/(app)/       dashboard, generate, timetable, routines, assistant, published, resource pages
  src/components/      timetable grid, resource manager (add/edit forms), shadcn/ui
  src/lib/api.ts       API client
```
