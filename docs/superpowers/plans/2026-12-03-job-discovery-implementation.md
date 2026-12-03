# Job Discovery & Outreach Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `openloop discover`, which searches job boards via Firecrawl, judges fit with a new LLM method, writes matches to a Google Sheet tab, and — once a human fills in a contact email — drives cold outreach through the existing `openloop run` approval gate.

**Architecture:** Two new provider ports (`jobs`, `sheets`) follow the exact fixture/real-adapter pattern `mail` and `llm` already use. `discover` is a plain function, not a graph. `openloop run`'s graph gains one new node (`sync_discovered`, reads the sheet into the tracker DB) and one new loop/action pair (`COLD_OUTREACH_READY` → `DRAFT_OUTREACH`), both detected from `Application` fields that already exist.

**Tech Stack:** Python 3.11, Pydantic 2, SQLAlchemy, LangGraph, LangChain, Google Sheets API v4 (`googleapiclient`), Firecrawl (`firecrawl-py`).

**Spec:** `docs/superpowers/specs/2026-12-03-job-discovery-design.md`

## Global Constraints

- Never scrape LinkedIn, in any provider, under any framing.
- `discover` never writes to the SQL database — only `sync_discovered` (inside `openloop run`) does.
- No second OAuth flow: Google Sheets access is requested as an additional scope on the *same* Gmail credentials/token file, so one consent covers both.
- Fit labels are exactly `Strong` / `Good` / `Check` (serialized lowercase: `strong`/`good`/`check`), matching the user's sheet.
- A posting already in the sheet (by URL) is never re-added, regardless of its current Status.
- `Application` gains no new fields for the cold-outreach loop/action — detection uses only `stage`, `source`, `last_contact_address`, `last_outbound_at`, which already exist.
- The candidate profile is free-form markdown, read fresh from disk on every `discover` run — never cached, never parsed into structure.
- `FIRECRAWL_API_KEY` is a bare env var read directly by the Firecrawl client library, the same way `ANTHROPIC_API_KEY`/`OPENAI_API_KEY` already are — it is never added to the `Settings` model.
- `docs/gmail.md`, which the spec says to mirror, does not exist in this repo (never created in Phase 9) — `docs/job-discovery.md` is written fresh, at the level of detail `README.md` and `.env.example` already use.
- Default `profile_path` is `candidate-profile.md` — already present in `.gitignore` — never a personal filename in shipped defaults.

## Review Focus

- **Re-running `discover` with the same postings already in the sheet**: must add zero new rows, not duplicate them. (Task 7)
- **Two different postings at the same company**: collapse to the same `co:{slug}` `Application` on sync, exactly as the inbox side already does — an accepted limitation, not a bug, but worth a test so it isn't "fixed" by accident later. (Task 8)
- **A sheet row whose Contact Email is still blank**: must never produce a `COLD_OUTREACH_READY` loop or a draft. (Task 8)
- **More fitting postings than `max_new_rows_per_run`**: exactly the cap is appended, in the sheet's existing match order, and the rest are reported as skipped, not silently dropped with no count. (Task 7)
- **`discover` run with no `candidate-profile.md` on disk**: fails loudly with a clear message, rather than judging fit against an empty profile and silently producing misleading `Strong` matches. (Task 9)

---

### Task 1: Domain vocabulary and models

**Files:**
- Modify: `src/openloop/domain/enums.py`
- Modify: `src/openloop/domain/models.py`
- Test: `tests/test_domain.py`

**Interfaces:**
- Produces: `Fit` (StrEnum: `STRONG="strong"`, `GOOD="good"`, `CHECK="check"`); `LoopKind.COLD_OUTREACH_READY = "cold_outreach_ready"`; `ActionKind.DRAFT_OUTREACH = "draft_outreach"`, included in `ActionKind.needs_draft`; `JobSearchCriteria` (frozen `Base`: `target_roles: tuple[str, ...] = ()`, `target_locations: tuple[str, ...] = ()`, `target_companies: tuple[str, ...] = ()`, `avoid_companies: tuple[str, ...] = ()`, `grad_year_min: int | None = None`, `grad_year_max: int | None = None`); `JobPosting` (frozen `Base`: `company: str`, `role: str`, `location: str | None = None`, `url: str`, `source: str`, `description: str = ""`, `posted_at: datetime | None = None`); `FitResult` (plain `BaseModel`, not frozen, like `TriageResult`/`DraftBody`: `fit: Fit`, `reason: str = Field(max_length=300)`); `JobSearchRow` (frozen `Base`: `company: str`, `role: str | None = None`, `location: str | None = None`, `fit: Fit`, `why_it_fits: str`, `source: str`, `link: str`, `date_added: datetime`, `contact_email: str | None = None`, `status: str = "new"`).

- [ ] **Step 1: Write failing tests**

```python
def test_action_kind_draft_outreach_needs_draft() -> None:
    assert ActionKind.DRAFT_OUTREACH.needs_draft is True

def test_fit_enum_values_match_sheet_labels() -> None:
    assert [f.value for f in Fit] == ["strong", "good", "check"]

def test_job_search_row_round_trips_fit() -> None:
    row = JobSearchRow(
        company="Acme", fit=Fit.STRONG, why_it_fits="matches", source="greenhouse",
        link="https://example.com/job/1", date_added=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert row.fit is Fit.STRONG
```

- [ ] **Step 2: Run `pytest tests/test_domain.py -v`, verify these three fail (names/attrs don't exist yet)**
- [ ] **Step 3: Add the enum members and models listed above** to `enums.py` and `models.py`, following the existing `Base`/frozen convention (see `EmailMessage`, `TriageResult` for the frozen-vs-not distinction).
- [ ] **Step 4: Run `pytest tests/test_domain.py -v`, verify all pass**
- [ ] **Step 5: Commit** (`git add tests/test_domain.py src/openloop/domain/; git commit -m "feat(domain): job-discovery vocabulary and models"`)

---

### Task 2: `JobSearchSettings`

**Files:**
- Modify: `src/openloop/config.py`
- Modify: `.env.example` (document the new section, same style as the existing ones)
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `JobSearchSettings(BaseModel)`: `jobs_provider: Literal["fixture", "firecrawl"] = "fixture"`, `sheets_provider: Literal["fixture", "google"] = "fixture"`, `fixture_postings_path: Path = Path("fixtures/job_postings.json")`, `profile_path: Path = Path("candidate-profile.md")`, `spreadsheet_id: str = ""`, `sheet_tab_name: str = "Job Search Tracker"`, `target_roles: tuple[str, ...] = ()`, `target_locations: tuple[str, ...] = ()`, `target_companies: tuple[str, ...] = ()`, `avoid_companies: tuple[str, ...] = ()`, `grad_year_min: int | None = None`, `grad_year_max: int | None = None`, `max_new_rows_per_run: int = Field(default=20, ge=0)`. `Settings.job_search: JobSearchSettings = Field(default_factory=JobSearchSettings)`.

- [ ] **Step 1: Write failing test**

```python
def test_job_search_settings_defaults_are_credential_free() -> None:
    settings = Settings()
    assert settings.job_search.jobs_provider == "fixture"
    assert settings.job_search.sheets_provider == "fixture"
    assert settings.job_search.max_new_rows_per_run == 20

def test_job_search_settings_env_override() -> None:
    monkeypatch_env = {"OPENLOOP_JOB_SEARCH__MAX_NEW_ROWS_PER_RUN": "5"}
    # use the existing monkeypatch pattern already in test_config.py for nested env vars
```

- [ ] **Step 2: Run `pytest tests/test_config.py -v`, verify failure (`job_search` attribute doesn't exist)**
- [ ] **Step 3: Add `JobSearchSettings` and wire it into `Settings`** as specified above.
- [ ] **Step 4: Run `pytest tests/test_config.py -v`, verify pass**
- [ ] **Step 5: Add the documented, commented-out `OPENLOOP_JOB_SEARCH__*` block to `.env.example`**, matching the existing section style (see the `MAIL`/`GUARDRAILS` blocks).
- [ ] **Step 6: Commit**

---

### Task 3: `providers/jobs` (fixture adapter + factory)

**Files:**
- Create: `src/openloop/providers/jobs/base.py`
- Create: `src/openloop/providers/jobs/fixture.py`
- Create: `src/openloop/providers/jobs/__init__.py`
- Create: `fixtures/job_postings.json`
- Test: `tests/test_jobs.py`

**Interfaces:**
- Consumes: `JobSearchCriteria`, `JobPosting` (Task 1); `Settings`, `JobSearchSettings` (Task 2).
- Produces: `JobSearchError(RuntimeError)`; `JobsProvider` (`runtime_checkable` Protocol): `def search(self, criteria: JobSearchCriteria) -> list[JobPosting]: ...`; `FixtureJobsProvider(path: Path)`, implementing `search` (ignores `criteria`, returns every posting in the fixture — deterministic, same stub philosophy as `StubLLM`); `build_jobs_provider(settings: Settings) -> JobsProvider`.

- [ ] **Step 1: Create `fixtures/job_postings.json`** with 4–6 entries mirroring `fixtures/inbox.json`'s `_scenario` + array style — vary `company`/`role`/`location`/`source` so later fit-rule tests (Task 6) have both a clear match and a clear non-match to exercise. Include one posting whose `company` matches a value you'll later put in a test's `avoid_companies`.

- [ ] **Step 2: Write failing tests**

```python
def test_fixture_jobs_provider_returns_all_postings(provider: FixtureJobsProvider) -> None:
    assert len(provider.search(JobSearchCriteria())) == <N>  # N = however many you seeded

def test_missing_fixture_file_raises_job_search_error(tmp_path: Path) -> None:
    with pytest.raises(JobSearchError, match="not found"):
        FixtureJobsProvider(tmp_path / "missing.json")

def test_fixture_jobs_provider_satisfies_protocol(provider: FixtureJobsProvider) -> None:
    assert isinstance(provider, JobsProvider)

def test_build_jobs_provider_defaults_to_fixture() -> None:
    settings = Settings()
    assert isinstance(build_jobs_provider(settings), FixtureJobsProvider)
```

- [ ] **Step 3: Run `pytest tests/test_jobs.py -v`, verify failure (modules don't exist)**
- [ ] **Step 4: Implement `base.py`, `fixture.py`, `__init__.py`** following `providers/mail/base.py`, `fixture.py`, `__init__.py` exactly (same error-wrapping for missing file / bad JSON; same `runtime_checkable` Protocol pattern; same `build_*` factory shape, raising `JobSearchError` for an unknown provider name — the `firecrawl` branch is added in Task 4 and can `raise JobSearchError("firecrawl provider not yet implemented")` for now if Task 4 isn't done yet, but write it directly since Task 4 is next).
- [ ] **Step 5: Run `pytest tests/test_jobs.py -v`, verify pass**
- [ ] **Step 6: Commit**

---

### Task 4: `providers/jobs/firecrawl.py` (real adapter)

**Files:**
- Create: `src/openloop/providers/jobs/firecrawl.py`
- Modify: `src/openloop/providers/jobs/__init__.py` (wire the `firecrawl` branch)
- Modify: `pyproject.toml` (new `firecrawl` optional-dependency group: `firecrawl-py>=...` — pin the installed version the same way `langchain-anthropic` is pinned, by checking `pip show firecrawl-py` after installing it)
- Test: `tests/test_jobs.py` (append)

**Interfaces:**
- Consumes: `JobsProvider` Protocol (Task 3).
- Produces: `FirecrawlJobsProvider(api_key: str, criteria_to_query: ... )` implementing `search(self, criteria: JobSearchCriteria) -> list[JobPosting]`, deferring the `firecrawl-py` import into the method (same reason `GmailProvider` defers `google.*` imports — importing this module must not require the extra). Reads `FIRECRAWL_API_KEY` from the environment itself (not from `Settings`) when not passed explicitly.

- [ ] **Step 1: `pip install firecrawl-py` into the project's venv and read its actual client class/method names** — do not guess them; `LangChainLLM`'s docstring records this same discipline ("verified against the installed client library ... not guessed here"). Build the Greenhouse/Lever/Ashby/general-web search queries from `criteria.target_roles`, `criteria.target_locations`, `criteria.target_companies`, excluding LinkedIn explicitly from any URL pattern or domain filter passed to the client.
- [ ] **Step 2: Write a failing test** asserting `FirecrawlJobsProvider` satisfies `JobsProvider` and that constructing it with no `firecrawl-py` installed raises `JobSearchError` with the install hint (mirror `test_import_mail_package_succeeds_without_gmail_extra`, adapted to `openloop.providers.jobs`).
- [ ] **Step 3: Implement `FirecrawlJobsProvider`**, mapping each result to a `JobPosting`; wrap any client exception in `JobSearchError`.
- [ ] **Step 4: Wire `build_jobs_provider`'s `"firecrawl"` branch** to construct it, raising `JobSearchError` with an install hint if the import fails.
- [ ] **Step 5: Run the full `tests/test_jobs.py`, verify pass**
- [ ] **Step 6: Commit**

---

### Task 5: Shared Google OAuth helper + `providers/sheets`

**Files:**
- Create: `src/openloop/providers/google_auth.py`
- Modify: `src/openloop/providers/mail/gmail.py` (use the shared helper; add `extra_scopes` param)
- Create: `src/openloop/providers/sheets/base.py`
- Create: `src/openloop/providers/sheets/fixture.py`
- Create: `src/openloop/providers/sheets/google.py`
- Create: `src/openloop/providers/sheets/__init__.py`
- Modify: `src/openloop/providers/mail/__init__.py` (pass combined scopes when job-search is configured for Google Sheets)
- Test: `tests/test_mail.py` (append, for the scope refactor)
- Test: `tests/test_sheets.py`

**Interfaces:**
- Produces in `google_auth.py`: `GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"`, `SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"`, `def build_credentials(credentials_path: Path, token_path: Path, scopes: list[str]) -> Any` (the exact body of today's `GmailProvider._service`'s credential-loading branch, extracted verbatim, imports deferred inside the function).
- Modifies `GmailProvider.__init__(self, credentials_path: Path, token_path: Path, candidate_email: str, extra_scopes: tuple[str, ...] = ()) -> None` — the three-positional-arg call in `test_mail.py`'s `test_both_adapters_satisfy_mail_provider_protocol` must keep working unchanged. `_service()` calls `build_credentials(self._credentials_path, self._token_path, [GMAIL_SCOPE, *self._extra_scopes])`.
- Produces in `sheets/base.py`: `SheetsError(RuntimeError)`; `SheetsProvider` (`runtime_checkable` Protocol): `def list_rows(self) -> list[JobSearchRow]: ...`, `def append_row(self, row: JobSearchRow) -> None: ...`, `def update_status(self, link: str, status: str) -> None: ...`.
- Produces in `sheets/fixture.py`: `InMemorySheetsProvider()` — holds `self.rows: list[JobSearchRow]`, implements all three methods against that list (`update_status` replaces the matching row's `status` by `link`, no-op if no row matches).
- Produces in `sheets/google.py`: `GoogleSheetsProvider(credentials_path: Path, token_path: Path, spreadsheet_id: str, tab_name: str)`, using `google_auth.build_credentials(credentials_path, token_path, [GMAIL_SCOPE, SHEETS_SCOPE])` and `googleapiclient.discovery.build("sheets", "v4", credentials=creds)`, deferred import exactly like `gmail.py`.
- Produces in `sheets/__init__.py`: `build_sheets_provider(settings: Settings) -> SheetsProvider`, constructing `GoogleSheetsProvider` from `settings.mail.credentials_path` / `settings.mail.token_path` (reused, not duplicated) and `settings.job_search.spreadsheet_id` / `sheet_tab_name`.
- Modifies `build_mail_provider`: when `settings.job_search.sheets_provider == "google"`, pass `extra_scopes=(SHEETS_SCOPE,)` to `GmailProvider` so the one consent screen covers both scopes.

- [ ] **Step 1: Write a failing test** that `GmailProvider(Path(...), Path(...), "")` (today's 3-arg call) still satisfies `MailProvider` after the refactor (this already exists in `test_mail.py` — running it first against the *old* code establishes the baseline, then re-run after the refactor to prove no regression).
- [ ] **Step 2: Extract `build_credentials` into `google_auth.py`**, re-point `GmailProvider._service` at it, add the `extra_scopes` param. Run `pytest tests/test_mail.py -v`, verify all still pass.
- [ ] **Step 3: Write failing tests for `sheets`**

```python
def test_append_then_list_round_trips(provider: InMemorySheetsProvider) -> None:
    row = JobSearchRow(company="Acme", fit=Fit.GOOD, why_it_fits="x", source="web",
                        link="https://x", date_added=NOW)
    provider.append_row(row)
    assert provider.list_rows() == [row]

def test_update_status_changes_only_the_matching_row(provider: InMemorySheetsProvider) -> None:
    # append two rows with different links, update_status on one, assert only it changed

def test_both_sheets_adapters_satisfy_protocol() -> None:
    assert isinstance(InMemorySheetsProvider(), SheetsProvider)
    assert isinstance(GoogleSheetsProvider(Path(".secrets/credentials.json"), Path(".secrets/token.json"), "sheet-id", "tab"), SheetsProvider)
```

- [ ] **Step 4: Run `pytest tests/test_sheets.py -v`, verify failure**
- [ ] **Step 5: Implement `sheets/base.py`, `fixture.py`, `google.py`, `__init__.py`** as specified. For `google.py`'s actual range reads/writes (append vs. `values().append`, matching a row by Link column for `update_status`), check the installed `googleapiclient` client the same way Task 4 checks `firecrawl-py` — do not guess the exact call shape.
- [ ] **Step 6: Run `pytest tests/test_sheets.py tests/test_mail.py -v`, verify pass**
- [ ] **Step 7: Commit**

---

### Task 6: `LLMClient.judge_fit`

**Files:**
- Modify: `src/openloop/providers/llm/base.py`
- Modify: `src/openloop/providers/llm/stub.py`
- Modify: `src/openloop/providers/llm/langchain_client.py`
- Modify: `src/openloop/providers/llm/prompts.py`
- Test: `tests/test_llm.py`

**Interfaces:**
- Consumes: `JobPosting`, `JobSearchCriteria`, `FitResult`, `Fit` (Task 1).
- Produces: `LLMClient.judge_fit(self, posting: JobPosting, profile: str, criteria: JobSearchCriteria) -> FitResult`, implemented by both `StubLLM` and `LangChainLLM`.

Deterministic `StubLLM.judge_fit` rule, in this exact precedence order:
1. If `posting.company` (case-insensitive) is in `criteria.avoid_companies` → `Fit.CHECK`, reason `"avoid-listed company"`.
2. Else compute `role_match`: any of `criteria.target_roles` (case-insensitive substring) appears in `posting.role`. Compute `location_match`: `criteria.target_locations` is empty, OR `posting.location` is `None`, OR any target location (case-insensitive substring) appears in `posting.location`.
3. `role_match and location_match` → `Fit.STRONG`, reason citing the matched role keyword.
4. `role_match and not location_match` → `Fit.GOOD`, reason noting the location mismatch.
5. `not role_match` → `Fit.CHECK`, reason `"no target-role keyword matched"`.

- [ ] **Step 1: Write failing tests**

```python
def test_judge_fit_avoid_company_is_check() -> None:
    posting = JobPosting(company="Acme", role="Backend Engineer", url="https://x", source="web")
    criteria = JobSearchCriteria(avoid_companies=("acme",))
    result = StubLLM().judge_fit(posting, profile="", criteria=criteria)
    assert result.fit is Fit.CHECK

def test_judge_fit_role_and_location_match_is_strong() -> None: ...
def test_judge_fit_role_only_match_is_good() -> None: ...
def test_judge_fit_no_role_match_is_check() -> None: ...
def test_both_llm_clients_satisfy_protocol_with_judge_fit() -> None:
    assert isinstance(StubLLM(), LLMClient)
```

- [ ] **Step 2: Run `pytest tests/test_llm.py -v`, verify failure**
- [ ] **Step 3: Add `judge_fit` to the `LLMClient` Protocol and to `StubLLM`**, implementing the five-rule precedence above.
- [ ] **Step 4: Add `JUDGE_FIT_SYSTEM` / `JUDGE_FIT_USER` to `prompts.py`** (same shape as `TRIAGE_SYSTEM`/`TRIAGE_USER`: system message states the Strong/Good/Check rubric and that `reason` must be one line; user message interpolates `profile`, `posting.company`, `posting.role`, `posting.location`, `posting.description`).
- [ ] **Step 5: Add `judge_fit` to `LangChainLLM`**, building `self._fit_model = model.with_structured_output(FitResult)` in `__init__` alongside the existing two, following the exact try/except-degrade-to-a-safe-default pattern `triage()` uses (degrade to `Fit.CHECK` with reason `"fit judgment failed; routed to a human"` on any exception, never raise out of `judge_fit`).
- [ ] **Step 6: Run `pytest tests/test_llm.py -v`, verify pass**
- [ ] **Step 7: Commit**

---

### Task 7: `discover` orchestration

**Files:**
- Create: `src/openloop/discover.py`
- Test: `tests/test_discover.py`

**Interfaces:**
- Consumes: `JobsProvider`, `SheetsProvider` (Tasks 3, 5), `LLMClient.judge_fit` (Task 6), `JobSearchSettings` (Task 2), `JobSearchCriteria`, `JobSearchRow`, `JobPosting` (Task 1).
- Produces: `DiscoverDeps` (frozen dataclass: `jobs: JobsProvider`, `sheets: SheetsProvider`, `llm: LLMClient`, `settings: Settings`); `DiscoverSummary` (frozen `Base`: `postings_found: int`, `rows_added: int`, `skipped_duplicate: int`, `skipped_cap: int`); `def run_discover(deps: DiscoverDeps, profile: str, now: datetime) -> DiscoverSummary`.

- [ ] **Step 1: Write failing tests**

```python
def test_discover_skips_postings_already_in_sheet_by_url() -> None:
    # seed sheets.rows with one row whose link matches a fixture posting's url;
    # assert rows_added excludes it and skipped_duplicate == 1

def test_discover_caps_at_max_new_rows_per_run() -> None:
    # settings.job_search.max_new_rows_per_run = 1, fixture has >= 2 postings;
    # assert exactly 1 row appended, skipped_cap == (total - 1)

def test_discover_never_touches_the_database() -> None:
    # run_discover takes no TrackerRepository at all - this is enforced by DiscoverDeps's
    # type, not a runtime check; assert the dataclass fields are exactly
    # {"jobs", "sheets", "llm", "settings"}

def test_discover_appends_rows_with_judged_fit() -> None:
    # fixture jobs + StubLLM judge_fit; assert each appended JobSearchRow's fit/why_it_fits
    # came from judge_fit, not hardcoded
```

- [ ] **Step 2: Run `pytest tests/test_discover.py -v`, verify failure**
- [ ] **Step 3: Implement `run_discover`**: build a `JobSearchCriteria` from `deps.settings.job_search`; `postings = deps.jobs.search(criteria)`; `existing_links = {r.link for r in deps.sheets.list_rows()}`; filter out duplicates (count into `skipped_duplicate`); cap at `deps.settings.job_search.max_new_rows_per_run` (count overflow into `skipped_cap`); for each remaining posting call `deps.llm.judge_fit(posting, profile, criteria)` and `deps.sheets.append_row(...)` with `status="new"`, `contact_email=None`, `date_added=now`; return the summary.
- [ ] **Step 4: Run `pytest tests/test_discover.py -v`, verify pass**
- [ ] **Step 5: Commit**

---

### Task 8: Graph integration — sync, cadence, draft, compose

**Files:**
- Create: `src/openloop/graph/nodes/sync_discovered.py`
- Modify: `src/openloop/graph/state.py` (`Deps.sheets: SheetsProvider | None = None`)
- Modify: `src/openloop/graph/builder.py` (wire `sync_discovered` before `ingest`)
- Modify: `src/openloop/policy/cadence.py` (new detector, `plan_action` branch, urgency map)
- Modify: `src/openloop/graph/nodes/draft.py` (new instruction branch)
- Modify: `src/openloop/providers/llm/stub.py` (`StubLLM.compose` cold-outreach branch)
- Test: `tests/test_graph.py`, `tests/test_policy.py` (append)

**Interfaces:**
- Consumes: `SheetsProvider` (Task 5), `slugify` (already in `domain/models.py`), `Application`, `Stage.DISCOVERED` (already exist).
- Produces: `make_sync_discovered_node(deps: Deps) -> GraphNode`; cadence's `_cold_outreach_ready(app, cadence, now) -> OpenLoop | None`.

`make_sync_discovered_node` behavior: if `deps.sheets is None`, return `{}` (no-op — keeps every test and call site that builds `Deps` without `sheets` working unchanged, per the field's default). Otherwise, for each `row` in `deps.sheets.list_rows()`: `key = f"co:{slugify(row.company)}"`; if `deps.repo.get(key)` is `None`, create and `upsert` an `Application(key=key, company=row.company, role=row.role, stage=Stage.DISCOVERED, source="job-search", first_seen_at=state["now"])`; if `row.contact_email` is truthy and differs from the (possibly just-created) application's `last_contact_address`, set it and `upsert`; if the application's `last_outbound_at` is not `None` and `row.status != "sent"`, call `deps.sheets.update_status(link=row.link, status="sent")`. Returns `{}` — no `GraphState` field changes needed.

`_cold_outreach_ready` fires when `app.source == "job-search"`, `app.stage is Stage.DISCOVERED`, `app.last_contact_address` is truthy, and `app.last_outbound_at is None`. Priority `55`. Add it to `_detect_for_one`'s precedence tuple right after `_deadline_approaching`. `plan_action` gains a branch for `LoopKind.COLD_OUTREACH_READY` → `ActionKind.DRAFT_OUTREACH`, rationale `f"Contact now available ({loop.detail}) - drafting cold outreach."`. `_URGENCY_FOR_ACTION[ActionKind.DRAFT_OUTREACH] = Urgency.NORMAL`.

`draft.py`'s instruction branch becomes: `"draft a reply"` for `DRAFT_REPLY`, `"draft a follow-up"` for `DRAFT_FOLLOW_UP`, `"draft cold outreach"` for `DRAFT_OUTREACH`.

`StubLLM.compose` gains, checked before the existing `is_follow_up` branch: `is_cold_outreach = "outreach" in instruction.lower()` → calls a new `_cold_outreach_body(contact, candidate_name, company, role, pitch_line)` builder using the same three-part structure as `_full_reply_body` (understood-what-they're-building sentence is generic since there's no inbound message to react to — reference the role/company instead), rationale `"Cold outreach using the three-part structure: understood the role, relevant work, one specific ask."`.

- [ ] **Step 1: Write failing tests** in `tests/test_policy.py`:

```python
def test_cold_outreach_ready_fires_when_contact_is_filled() -> None:
    app = Application(key="co:acme", company="Acme", stage=Stage.DISCOVERED, source="job-search",
                       first_seen_at=NOW, last_contact_address="hr@acme.com")
    loops = detect_loops([app], CadenceSettings(), NOW)
    assert loops[0].kind is LoopKind.COLD_OUTREACH_READY

def test_cold_outreach_ready_does_not_fire_without_contact() -> None:
    app = Application(key="co:acme", company="Acme", stage=Stage.DISCOVERED, source="job-search",
                       first_seen_at=NOW)
    assert detect_loops([app], CadenceSettings(), NOW) == []

def test_cold_outreach_ready_does_not_refire_after_sending() -> None:
    # same app but last_outbound_at set -> no loop
```

- [ ] **Step 2: Run `pytest tests/test_policy.py -v`, verify failure**
- [ ] **Step 3: Implement `_cold_outreach_ready`, wire it in, extend `plan_action` and `_URGENCY_FOR_ACTION`** as specified.
- [ ] **Step 4: Run `pytest tests/test_policy.py -v`, verify pass**
- [ ] **Step 5: Write failing tests** in `tests/test_graph.py`:

```python
def test_sync_discovered_creates_application_from_sheet_row() -> None:
    # Deps with an InMemorySheetsProvider holding one row, no matching Application yet;
    # run the node directly (not the whole graph); assert repo.get(key) now exists,
    # stage is DISCOVERED, source is "job-search"

def test_sync_discovered_fills_in_contact_email() -> None:
    # existing DISCOVERED application with no last_contact_address; sheet row has one;
    # assert it's now set after sync

def test_sync_discovered_is_a_noop_when_deps_sheets_is_none() -> None:
    # existing Deps() call sites (no sheets kwarg) still work and the node returns {}

def test_two_postings_same_company_collapse_to_one_application() -> None:
    # two sheet rows, same company, different links; assert both resolve to the same key

def test_discovered_application_with_contact_drives_a_draft_outreach_action() -> None:
    # full graph run: seed repo with a DISCOVERED/job-search app that has a contact
    # address and no outbound yet; run the graph to the interrupt; assert the payload
    # contains a draft whose action maps to ActionKind.DRAFT_OUTREACH
```

- [ ] **Step 6: Run `pytest tests/test_graph.py -v`, verify failure**
- [ ] **Step 7: Implement `sync_discovered.py`**, add the `sheets` field to `Deps`, wire the node into `builder.py` (`START -> sync_discovered -> ingest`, replacing the old `START -> ingest` edge), add the `draft.py` instruction branch and the `StubLLM.compose` cold-outreach branch.
- [ ] **Step 8: Run `pytest tests/test_graph.py tests/test_policy.py tests/test_llm.py -v`, verify all pass**
- [ ] **Step 9: Commit**

---

### Task 9: `openloop discover` CLI command

**Files:**
- Modify: `src/openloop/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `run_discover`, `DiscoverDeps` (Task 7); `build_jobs_provider` (Task 3); `build_sheets_provider` (Task 5).

- [ ] **Step 1: Write failing test**

```python
def test_discover_command_fails_cleanly_with_no_profile_file(tmp_path, monkeypatch) -> None:
    # point OPENLOOP_JOB_SEARCH__PROFILE_PATH at a nonexistent file; invoke `discover`;
    # assert exit code 1 and an error message naming the missing path

def test_discover_command_reports_a_summary_with_fixture_providers() -> None:
    # default settings (fixture jobs + fixture sheets); a real candidate-profile.md
    # written to tmp_path and pointed at via env; assert the command prints counts
    # and exits 0
```

- [ ] **Step 2: Run `pytest tests/test_cli.py -v`, verify failure (no `discover` command)**
- [ ] **Step 3: Add the `discover` command**: read `settings.job_search.profile_path`; if missing, `console.print` a red error naming the path and `raise typer.Exit(1)`; otherwise build `jobs`/`sheets`/`llm`, call `run_discover`, and print a one-line summary from the returned `DiscoverSummary` (found / added / duplicate / over-cap counts).
- [ ] **Step 4: Run `pytest tests/test_cli.py -v`, verify pass**
- [ ] **Step 5: Commit**

---

### Task 10: `docs/job-discovery.md`

**Files:**
- Create: `docs/job-discovery.md`
- Modify: `README.md` (one new line in whatever section lists available commands, pointing at it — match the existing style exactly)

**Interfaces:** None (docs only).

- [ ] **Step 1: Write `docs/job-discovery.md`** covering: what `openloop discover` does and does not do (point at the spec's Goals/Non-goals/Anti-goals verbatim where useful); the `FIRECRAWL_API_KEY` env var; the combined Gmail+Sheets consent (one sign-in, what scope gets added and why); every `OPENLOOP_JOB_SEARCH__*` setting from Task 2, with its default; how the human fills in Contact Email directly in the sheet; and that `openloop run` is what turns a filled-in contact into a drafted, reviewable cold outreach — at the level of detail `.env.example`'s comments and `README.md` already use elsewhere in this repo (there is no `docs/gmail.md` to mirror; it was never created).
- [ ] **Step 2: Add the one-line pointer to it from `README.md`.**
- [ ] **Step 3: Commit**

---

## Final Verification

- [ ] Run the full suite: `pytest -v`
- [ ] Run `mypy src` (strict mode is on; every new Protocol/dataclass/model above must satisfy it)
- [ ] Run `ruff check src tests`
- [ ] Confirm `python -I -c "import openloop.cli"` still succeeds with none of `gmail`/`firecrawl` extras installed (the deferred-import discipline must hold for the two new provider packages exactly as it already does for `mail`/`llm`)
