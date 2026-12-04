# Job discovery & outreach

`openloop discover` searches public, crawl-friendly job sources - Greenhouse/Lever/
Ashby-hosted boards, company career pages, general web search - via Firecrawl, judges
how well each posting fits you, and records every match (not just strong ones) as a
new row in a dedicated tab of your Google Sheet. **It never scrapes LinkedIn**, under
any framing, and it never touches openloop's own database - that's `openloop run`'s
job, described below.

It does not:

- discover or enrich contacts (Apollo.io, Hunter.io, etc.) - finding and entering the
  right person's email is a deliberate human step, done in the sheet itself.
- send anything, or draft anything, by itself - a discovered posting only ever
  produces a draft once you've filled in a contact and run `openloop run`.
- re-add a posting it has already seen (matched by URL), no matter its current Status.

## Setup

1. **Firecrawl key.** Set `FIRECRAWL_API_KEY` in your environment (a bare env var, the
   same way `ANTHROPIC_API_KEY`/`OPENAI_API_KEY` already are - it's read directly by
   the Firecrawl client, not through `OPENLOOP_*`). Needed only when
   `OPENLOOP_JOB_SEARCH__JOBS_PROVIDER=firecrawl`; the default `fixture` provider needs
   no key.
2. **Google Sheets consent.** Set `OPENLOOP_JOB_SEARCH__SHEETS_PROVIDER=google` and
   `OPENLOOP_JOB_SEARCH__SPREADSHEET_ID` to your sheet's id. This reuses your existing
   Gmail OAuth token file: the next time you run `openloop`, you'll be asked to consent
   once more, to a scope list that now includes Sheets - **one sign-in**, not a second
   one. Nothing changes if you don't use Gmail at all; Sheets access is requested on
   its own in that case.

   Before the first `discover`, create the tab named `SHEET_TAB_NAME` (default `Job
   Search Tracker`) and give it a header row, since `discover`/`run` always read and
   write starting at row 2: `Company | Role | Location | Fit | Why it fits | Source |
   Link | Date Added | Contact Email | Status`.
3. **Candidate profile.** Write a free-form markdown file about yourself - what you
   build, what you're looking for, anything the fit judgment should know - and point
   `OPENLOOP_JOB_SEARCH__PROFILE_PATH` at it. The default, `candidate-profile.md`, is
   already gitignored. `discover` refuses to run without a real file there, rather than
   judging fit against an empty profile.
4. **Structured criteria.** `target_roles`, `target_locations`, `target_companies`,
   `avoid_companies`, `grad_year_min`/`grad_year_max` drive both the real Firecrawl
   search queries and the offline stub's fit rules. These are kept in sync with your
   profile markdown by hand - parsing structure back out of free text reliably is the
   fragile alternative, so openloop doesn't try.

## Settings (`OPENLOOP_JOB_SEARCH__*`)

| Setting | Default | What it does |
|---|---|---|
| `JOBS_PROVIDER` | `fixture` | `fixture` (no key needed) or `firecrawl` (real search). |
| `SHEETS_PROVIDER` | `fixture` | `fixture` (in-memory, no Google project needed) or `google`. |
| `FIXTURE_POSTINGS_PATH` | `fixtures/job_postings.json` | Postings file for the fixture jobs provider. |
| `PROFILE_PATH` | `candidate-profile.md` | Your free-form profile markdown. Never a personal filename by default - already gitignored. |
| `SPREADSHEET_ID` | `""` | Your Google Sheet's id. Required when `SHEETS_PROVIDER=google`. |
| `SHEET_TAB_NAME` | `Job Search Tracker` | The tab `discover` reads and appends to - never your sheet's other tabs. |
| `TARGET_ROLES` | `()` | Role keywords used in search queries and the fit stub. |
| `TARGET_LOCATIONS` | `()` | Location keywords. Empty means "don't filter on location." |
| `TARGET_COMPANIES` | `()` | Companies to search for directly. |
| `AVOID_COMPANIES` | `()` | Always judged `check`, whatever the role match. |
| `GRAD_YEAR_MIN` / `GRAD_YEAR_MAX` | unset | Optional grad-year range, passed through to the real fit judge. |
| `MAX_NEW_ROWS_PER_RUN` | `20` | Caps how many new sheet rows one `discover` run adds - Firecrawl calls cost money per search/scrape. |

## From a sheet row to an outreach draft

1. `openloop discover` appends a row for every match, with a `Fit` of Strong, Good, or
   Check and a one-line reason, and leaves `Contact Email` and `Status` blank/`new`.
2. You look through the sheet and fill in `Contact Email` for the postings you want to
   pursue - the same habit you already have, directly in the sheet, no new UI.
3. `openloop run` reads that sheet tab before it even checks mail. Any posting not yet
   tracked becomes a new application (stage `discovered`, source `job-search`); any
   row whose `Contact Email` has been filled in since the last run gets written to that
   application. Two different postings at the same company resolve to the same tracked
   application, deliberately: if that company's recruiter later emails you back, it
   lands on the same thread - an existing, accepted limitation also true on the inbox
   side today.

   If all you want is to draft outreach for contacts you just added - without
   re-checking mail or spending a triage LLM call on messages that have nothing to do
   with this - run `openloop outreach` instead. It still syncs the sheet first, but
   skips `ingest`/`triage`/`reconcile` entirely and only acts on cold-outreach-ready
   applications; reply/follow-up/ghost loops stay `openloop run`'s job. Same review
   gate either way.
4. A tracked, contact-filled posting that hasn't been emailed yet surfaces as a normal
   open loop and drafts cold outreach through the *same* review/approve/edit/reject/
   defer gate, and the same `dry_run` safety, that every other draft already goes
   through. There is no separate send path.
5. Once outreach is actually sent, that sync step writes the sheet row's `Status` back
   to `sent` - the sheet stays your source of truth, not just an input to the database.
