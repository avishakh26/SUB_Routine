# Frontend

Next.js web app for the AI Academic Routine Generator. It talks to the FastAPI backend in `../backend`.

Setup, running and tests are in the [project README](../README.md).

```powershell
npm install; npm run dev -- -p 3010
```



Needs `frontend/.env.local` with `NEXT_PUBLIC_API_URL=http://localhost:8010/api` (git-ignored) and the backend running.
