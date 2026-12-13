# OpenLoop dashboard

A React (Vite + TypeScript + Tailwind) frontend for the OpenLoop API
(`src/openloop/api/app.py`).

## Running it

1. Start the backend (needs the `api` extra: `pip install -e '.[api]'`):
   ```bash
   uvicorn openloop.api.app:app --reload
   ```
   Defaults to `http://127.0.0.1:8000`.

2. Start the dashboard:
   ```bash
   npm install
   npm run dev
   ```
   Opens on `http://localhost:5173`. Requests to `/api/*` are proxied to the
   backend (see `vite.config.ts`) - the frontend never needs CORS config or a
   hardcoded backend URL.

## Pages

- **Applications** (`/`) - every tracked application, its stage, open loop,
  and next action (same data as `openloop status`).
- **Job Search Tracker** (`/tracker`) - discovered postings. Click a contact
  email cell to fill it in - this only works when
  `OPENLOOP_JOB_SEARCH__SHEETS_PROVIDER=database` (see the main README).
- **Run** (`/run`) - trigger `discover`/`run`/`outreach`, and review/approve/
  edit/reject/defer any drafts the run produces, right in the browser.
- **Log & Brief** (`/log`) - the latest finished run's brief, and the
  full audit log.
- **Settings** (`/settings`) - candidate name/email/pitch, Anthropic/Firecrawl
  API keys, and the candidate profile markdown, all editable here instead of
  by hand-editing `.env`.

## Login

No login is required by default - fine for your own machine. Set
`OPENLOOP_AUTH__USERNAME` and `OPENLOOP_AUTH__PASSWORD` in the backend's `.env`
the moment the dashboard is reachable from anywhere else (a shared network, a
public URL). The dashboard shows a login screen automatically once those are
set, and a session cookie keeps you signed in for 30 days.
