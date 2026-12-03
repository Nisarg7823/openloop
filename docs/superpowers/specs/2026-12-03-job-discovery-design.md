# Job Discovery & Outreach for openloop — design

## Intent and why

openloop today only reacts to mail already in the inbox — it has no way to find a job
you haven't already applied to or been contacted about. The user's primary want for
this project, stated directly, is proactive discovery: search legitimate job sources
for postings that fit, judge the fit, record it, let a human find and supply the
contact's email (the one piece that can't be automated safely), and then draft and
send the outreach through the exact approval gate everything else already uses.
Inbox-based follow-up tracking (Phases 0–9) keeps working unchanged alongside this.

## Goals

- `openloop discover` searches public, crawl-friendly sources via Firecrawl —
  Greenhouse/Lever/Ashby-hosted boards, company career pages, general web search.
  **Never LinkedIn directly** — that's scraping against their terms regardless of
  which tool does it, and stays out of scope here (the user's separate n8n workflow
  already covers that side).
- Matches each posting against the candidate's profile using a new `judge_fit` method
  on the *same* `LLMClient` protocol triage/compose already use, returning one of the
  user's own fit labels — **Strong / Good / Check** — plus a one-line reason.
- Every match, not just strong ones, becomes a new row in a **new tab inside the
  user's existing Google Sheet** ("Job Search Tracker – SDE / FDE") — never touching
  their other tabs, which their n8n workflow already owns.
- The human supplies the Contact Email by editing that sheet directly — the exact
  habit they already have, no new UI surface needed for this one step.
- `openloop run` notices any row whose Contact Email is now filled in and drafts cold
  outreach through the *existing* review/approve/edit/reject/defer gate and `dry_run`
  safety. No new send path; the one that exists is the only one that exists.
- Keeps the "runs with no credentials" ethos: a fixture job-postings provider and a
  stub fit-judge keep the test suite (and a fresh clone) working with zero new API
  keys, the same pattern Phases 4–5 already established for mail and the LLM.
- The candidate's real profile — name, companies, interview feedback — never reaches
  a commit. Already fixed separately (gitignored); referenced here via a configurable
  path, never a hardcoded personal filename in the shipped defaults.

## Non-goals

- Automating the "LinkedIn post" half of the user's process (posts that mention an
  email) — stays in their separate n8n workflow.
- Automated contact discovery/enrichment (Apollo.io, Hunter.io, RocketReach, etc.) —
  explicitly a human step, by the user's own choice.
- A second OAuth flow — Sheets access is requested as one more scope in the *same*
  one-time Gmail consent, not a separate sign-in.
- Reading or writing the user's other sheet tabs (`Jobs`, `October`, `November`).

## Anti-goals

- Scraping LinkedIn under any framing. The tool doing the scraping doesn't change
  whose terms are violated.
- Sending outreach without a human having supplied the contact *and* then explicitly
  approved the draft. No "approve all" shortcut for this either — same stance as the
  rest of the project.
- Silently dropping a match that isn't "Strong." Every match gets a row; the user
  filters by eye using the Fit column, same as their existing sheet already works.
- Re-adding the same posting on a later run because it scored high again. A posting
  the user has already seen (whatever its current Status) is never duplicated.

## How a sheet row becomes a tracked application (resolved after builder check)

The first draft of this doc left a real gap: `discover` only ever writes to the
sheet, never the database, so nothing explained how `detect_loops` — which reads
only the SQL `Application` repo — would ever see a discovered posting or a
newly-filled contact. Resolved as follows:

- `openloop run` gains one new step, running before mail is even checked: it reads
  the job-discovery tab and (1) creates a tracked `Application` for any posting not
  yet tracked, (2) picks up any `Contact Email` that's been filled in since the last
  run and writes it to that application's `last_contact_address`. `discover` itself
  still never touches the database — it only researches and appends to the sheet;
  this new step is the *only* place a sheet row becomes database state, keeping
  `discover` genuinely credential-free for testing and keeping one place responsible
  for syncing sheet state into the tracker.
- A discovered application's key reuses the existing company-based scheme
  (`co:{company-slug}`), not a new URL-based one. This is deliberate: if the user
  cold-emails a company and that company's recruiter later emails back, the inbound
  message resolves to the *same* key and updates the *same* tracked application
  instead of creating a duplicate. Two different roles at the same company collide
  under this scheme exactly as they already would on the inbox side today — an
  existing, accepted limitation, not a new one.
- Once outreach is actually sent (not merely drafted), that same sync surface writes
  the sheet row's Status back (e.g. to "Sent") — confirmed with the user: the sheet
  stays the human-facing source of truth too, not just an input to the database.

## Constraints

- Firecrawl needs its own API key (`FIRECRAWL_API_KEY`) — paid, external, user-supplied,
  same pattern as Anthropic and Gmail.
- Google Sheets access needs the `spreadsheets` OAuth scope, requested alongside
  `gmail.modify` in the same consent screen and cached token file — one sign-in.
- The candidate profile is free-form markdown, not a rigid schema, read fresh on each
  `discover` run and passed as context to the real fit-judge. A small set of
  *structured* settings (target roles, locations, a year range, target/avoid
  companies) drives the actual Firecrawl search queries and the offline stub, and the
  user keeps those in sync with the markdown by hand if it changes — documented, not
  automated, since reliably parsing structure back out of free text is the fragile
  alternative.
- `Application.stage.DISCOVERED` plus the existing `source` field already distinguish
  a job-search-sourced application from an email-sourced one. No new `Stage` is
  needed.
- No new interrupt/pause for the contact-email step — it happens out-of-band in the
  sheet, not as a LangGraph `interrupt()`. `discover` itself needs no human-in-the-loop
  pause (it only researches and records), so it's a plain orchestration function, not
  a graph. The existing `openloop run` graph remains the only place `interrupt()` is
  used anywhere in the project.
- Before appending a row, `discover` checks the sheet for an existing row with the
  same posting URL and skips it if already present, regardless of its current
  Status — a posting already seen is never duplicated.
- A per-run cap on how many new postings get appended (`JobSearchSettings`, default
  informed by the user's own stated target of ~20 per run) — Firecrawl calls cost
  money per search and scrape; unbounded isn't the right default any more than
  `GuardrailSettings.max_outbound_per_run` was.

## Approaches

One coherent shape, built from decisions already made together in conversation — no
competing architecture was weighed against it:

- **Where discovery runs**: a new `openloop discover` command (a `/discover` web
  route can follow later), not folded into `openloop run`'s graph. Discovery and the
  daily mail check are different cadences and different costs — you wouldn't want a
  Firecrawl search firing on every mail check.
- **Where the human step happens**: directly in the sheet's Contact Email column, not
  a new CLI prompt or dashboard panel. Matches the user's own established habit
  exactly and needs no new UI.
- **How `run` finds outreach that's ready**: one new rule in `policy/cadence.py`'s
  `detect_loops` (fires when stage is `DISCOVERED`, source is job-search, a contact
  now exists, and nothing's been sent yet), not a separate code path outside it. Keeps
  one place deciding what needs attention, which is already this project's whole
  design principle for Phase 6 onward.

## Decided (not open to the builder)

- Sources: Firecrawl against Greenhouse/Lever/Ashby-hosted boards, career pages, and
  general web search. Never LinkedIn.
- Fit labels: **Strong / Good / Check**, matching the user's existing sheet colors
  exactly — not a new scale invented for this.
- `LLMClient` gains one new method, `judge_fit`, implemented by both `StubLLM`
  (deterministic keyword rules — role-keyword overlap, avoid-company exclusion,
  location match — matching the project's existing stub philosophy) and
  `LangChainLLM` (reads the full profile markdown as context for a real,
  nuanced judgment).
- Sheet tab: one new, dedicated tab inside the user's existing spreadsheet. Columns
  mirror the existing sheet's schema for consistency (Company, Role, Location, Fit,
  Why it fits, Source, Link, Date Added, Contact Email, Status) rather than inventing
  a new one.
- `openloop discover` is a plain orchestration function, not a LangGraph graph.
- `openloop run`'s existing graph gains the cold-outreach loop and action
  (`LoopKind.COLD_OUTREACH_READY`, `ActionKind.DRAFT_OUTREACH`), detected from
  `Application` fields already on the model (`stage`, `source`, `last_contact_address`,
  `last_outbound_at`) — no schema change to `Application` itself.
- `compose()` gains a third instruction branch for cold outreach, using the three-part
  pattern already documented in the user's own profile (one sentence showing you
  understood what they're building → one or two relevant things built → one specific,
  low-commitment ask).
- Deduplication by posting URL, and a per-run cap on new rows, both described above
  under Constraints.
- The candidate profile file is gitignored by default and referenced via a
  configurable path — never a hardcoded personal filename in the shipped defaults.

## What's left to the builder

- Exact `JobPosting` / `FitResult` field names and the `providers/jobs/` package
  layout (`base.py` Protocol + `JobSearchError`, `fixture.py` with an invented fixture
  postings file mirroring `fixtures/inbox.json`, `firecrawl.py` for the real
  implementation).
- Exact `providers/sheets/` package layout (`base.py` Protocol, a fixture/in-memory
  implementation for tests, `google.py` for the real Sheets API implementation) and
  the precise OAuth/token handling — likely sharing most of `GmailProvider`'s existing
  pattern with the combined scope.
- The new `JobSearchSettings` fields (the structured criteria that drive search
  queries and the stub) and where the candidate-profile path setting lives.
- `docs/job-discovery.md`: a setup walkthrough (Firecrawl key, the combined
  Gmail+Sheets consent, pointing a profile-path setting at a real file) mirroring
  `docs/gmail.md`'s structure and level of detail.
- The exact `detect_loops` priority value and `plan_action` rationale text for the new
  loop/action kinds.
- Tests: a fixture job-postings file; stub `judge_fit` rules built test-first the same
  way the existing stub triage rules were; and a graph-level test proving a
  `DISCOVERED` application whose contact is now filled in correctly produces a
  `DRAFT_OUTREACH` action through the existing pipeline — no send path exists outside
  the one the rest of the project already tests.
