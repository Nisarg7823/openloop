# Web UI for openloop — design

## Intent and why

openloop (a LangGraph job-search agent, CLI-only through Phase 8) is single-user and
local-only: your own SQLite file, your own Gmail OAuth token, no server, no other users.
The user wants a real screen instead of a terminal — something to glance at daily to
see what needs a decision, and something they can show other people without "see my
terminal." It's for their own use only; no one else will ever open it.

## Goals

- A single-page local dashboard replacing the interactive parts of the CLI:
  - A **review panel** when a run is paused: every draft with Approve / Edit / Reject /
    Defer, submitted together in one form (mirrors the single `Command(resume=...)`
    call the graph actually supports — see Constraints).
  - A **status table**: same columns as `openloop status` (company, role, stage, last
    contact, open loop, next action).
  - A **"Run now" button** that triggers one full cycle (hidden/replaced by a note when
    a run is already paused — the UI never offers the CLI's `--once` escape hatch).
  - The **last finished run's brief**.
- Reuses `build_graph`, `Deps`, `TrackerRepository`, and the policy functions exactly as
  they are. The web layer is one more presentation layer over the same state machine —
  consistent with "no node ever prints; nodes return state," which is what makes this
  possible without touching the graph at all.
- A new CLI command, `openloop serve`, starts it. Stays local (`127.0.0.1` by default).
- No new secrets, no new config beyond what already exists.

## Non-goals

- No accounts, no auth — single local user.
- No hosting/deployment story for this feature (not exposed in Docker, no multi-tenancy).
- No live auto-refresh — a manual action (click a button, reload) is enough for one
  person checking their own pipeline.
- Not a replacement for the CLI. Both exist; `openloop run`/`review`/`status`/`brief`/
  `log` are unchanged.

## Anti-goals

- No Node.js / JS build step. HTMX is loaded as a single script tag (no bundler); any
  interactivity beyond what plain HTML forms give us goes through it or through CSS.
- No path that skips review and sends real mail. The web "Approve" button goes through
  exactly the verdict the CLI would send; `dry_run` still gates what execute does with
  it. There is no "approve all" / auto-send control in the UI at all — if someone wants
  that, `openloop run --yes` already exists in the CLI.
- No duplicated business logic in route handlers. If a route needs to decide something
  the CLI already decides, that logic gets extracted once and both call it.

## Constraints that shape the design

- **One review pause resolves all its drafts in a single call.** The graph's `review`
  node makes exactly one `interrupt(payload)` call per run, and resuming it
  (`Command(resume=mapping)`) consumes that interrupt and moves the graph on to
  `execute`. There is no way to resolve drafts one at a time across separate requests —
  whoever resumes it must supply the full `{action_id: {verdict, edited_body}}` mapping
  at once. So the review panel is **one `<form>`** holding every draft's controls, with
  a single submit.
- **A paused run's state lives in the SQLite checkpointer file**, not in server memory.
  Each request can open its own short-lived connection to it (`sqlite_checkpointer`,
  already built this way in Phase 8) — the dashboard and the review submission can be
  two independent HTTP requests with no session/state held across them.
- **"Run now" runs synchronously in the request.** At this scale (one user, a handful of
  messages, the stub LLM today and a cheap model in Phase 9) there's no need for a
  background job queue. FastAPI runs a sync `def` route in a thread pool automatically.

## Approaches considered

Discussed and decided with the user:

| Approach | Trade-off |
|---|---|
| **Streamlit** | Fastest to build, Python-only, but reads as "used a dashboard framework" rather than a built thing — weaker fit for a repo that frames itself as a portfolio piece with specific engineering choices. |
| **FastAPI + Jinja2 + HTMX** (chosen) | More code than Streamlit, but it's a real small backend with its own HTML, consistent with the rest of the repo's story. Stays pure Python + plain HTML; HTMX is a single script tag, no build step. |

Chosen: **FastAPI + Jinja2 + HTMX.**

## Decided (not open to the builder)

- Local-only, no auth, no hosting.
- Page layout: review panel (conditional) → status table → "Run now" / paused notice →
  last brief, all on one page (`GET /`).
- `POST /run` starts a run and re-renders the page (review panel if it paused, brief if
  it finished straight through).
- `POST /review` parses one verdict (and, for `edit`, a body) per draft from form fields,
  builds the resume mapping, resumes the graph once, re-renders the page.
- No "approve all" shortcut in the web UI. No web equivalent of `--once`.
- Tech: FastAPI, Jinja2, HTMX (CDN script tag), Tailwind via CDN script tag for styling
  (no build step; fine for a local personal tool). New core dependencies (not an
  optional extra, same spirit as "runs with no credentials" — this doesn't need any
  either): `fastapi`, `uvicorn`, `jinja2`, `python-multipart` (FastAPI requires it to
  parse form posts).
- `openloop serve [--host 127.0.0.1] [--port 8765] [--open/--no-open]` — blocks like
  `uvicorn`/`jupyter notebook` do; `--open` launches the default browser.

## Minor calls (settled, not open)

A build-readiness check against the actual codebase (`cli.py`, `graph/builder.py`,
`graph/nodes/review.py`, `graph/checkpointer.py`, `store/repository.py`,
`tests/test_cli.py`) confirmed the design is buildable as written and raised nothing
that would change what gets built. A few implementation details it surfaced are settled
here rather than left loose:

- `POST /run` and `POST /review` respond with a 303 redirect back to `GET /`, not an
  inline HTML/HTMX swap — simplest, and survives a reload or the back button.
- `Deps`/`Settings` are rebuilt fresh on every request (`reload=True`), matching the
  CLI's own `_build_deps()` exactly rather than caching them at app startup.
- `GET /` builds the LangGraph graph object just to call
  `graph.get_state(config).interrupts` for the review panel, mirroring `cli.py`'s
  `review()` command — no cheaper path exists, since state only lives in the
  checkpointer.
- If `graph.invoke` raises mid-run (a provider error), a plain error message is enough;
  this is a single-user local tool, not a service that needs graceful degradation here.
- `reporting.py`'s extracted status-row function returns a small typed row (e.g. a
  `NamedTuple`) that both the CLI's Rich table and the Jinja template consume.

## What's left to the builder

- A small refactor: `cli.py`'s `_build_deps`, `_init_state`, and the status-row logic it
  computes for `status` move into shared, reusable functions (e.g. a
  `openloop/bootstrap.py` for `build_deps()`, and a `openloop/reporting.py` for the
  status-row computation) so `cli.py` and the new `openloop/web/app.py` both call them
  without duplicating logic or `web/app.py` importing Typer. `cli.py`'s own behavior and
  its existing tests must not change.
- Exact route names beyond the two specified, template file layout under
  `openloop/web/templates/`, exact HTML/CSS/Tailwind utility classes, and how the
  edit-body textarea is shown/hidden (a pure-CSS `:checked` sibling trick is preferred
  over JS, but the builder may use a trivial bit of HTMX if that's cleaner).
- `tests/test_web.py` using FastAPI's `TestClient`, mirroring `test_cli.py`'s structure
  and scenarios (a run with no paused review, a run that pauses and is then resolved via
  approve/edit/reject/defer, the status table showing an offer as `escalate_to_human`
  rather than `draft_reply` — the same regression `test_cli.py` already guards against
  for the CLI's `status`, which the shared `reporting.py` extraction must keep true for
  both).
