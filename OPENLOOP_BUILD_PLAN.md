# openloop — Build Plan

> **An agent that closes your open loops.** A job-search copilot and follow-up tracker
> built on LangGraph: it reads your inbox, works out where every application stands,
> notices what has gone quiet, and drafts the nudge — but never sends anything without
> your say-so.

---

## Why this project (the portfolio argument)

Most "AI agent" portfolio projects are a chat wrapper with a vector store. This one is
deliberately different in four ways, and each is an interview talking point:

| Choice | Why it reads well |
| --- | --- |
| **Human-in-the-loop via `interrupt()`** | A real agent that touches the outside world must be interruptible and resumable. This forces a genuine understanding of LangGraph checkpointing, not just node wiring. |
| **Two separate persistence layers** | The checkpointer stores *run* state; a SQLAlchemy tracker stores *business* state. Conflating them is the most common LangGraph design mistake — you end up unable to answer "what is my pipeline?" without replaying a graph. |
| **Ports and adapters, with a real stub** | The repo clones and runs end to end with **no API key and no Google project**. Reviewers actually run it. Most portfolio repos cannot be run by the person reviewing them. |
| **Policy as configuration** | Cadence and guardrails are config, not constants. "How patient is the agent" is a product decision, and showing you know that is a senior signal. |


---

## Architecture

```
                   ┌──────────┐
  mail provider ──▶│  ingest  │  fetch since watermark, drop already-seen ids
                   └────┬─────┘
                        ▼
                   ┌──────────┐
  LLM client ─────▶│  triage  │  structured output per message → TriageResult
                   └────┬─────┘
                        ▼
                   ┌───────────┐
  tracker repo ◀──▶│ reconcile │  upsert applications, advance stages, mark seen
                   └────┬──────┘
                        ▼
                   ┌──────────────┐
                   │ detect_loops │  PURE. no LLM, no IO. the heart of the agent.
                   └────┬─────────┘
                        ▼
                   ┌──────────┐
                   │   plan   │  loop + policy → PlannedAction, or nothing
                   └────┬─────┘
                        ▼
               ┌────────┴────────┐  conditional edge: nothing to draft → brief
               ▼                 │
          ┌─────────┐            │
          │  draft  │            │  LLM composes, guardrails screen recipients
          └────┬────┘            │
               ▼                 │
          ┌──────────┐           │
          │  review  │  ◀── interrupt() — graph pauses here, state persisted
          └────┬─────┘           │
               ▼                 │
          ┌──────────┐           │
          │ execute  │  send, or save as provider draft when dry_run
          └────┬─────┘           │
               ▼                 ▼
               └────────▶ ┌──────────┐
                          │  brief   │  human-readable summary of the run
                          └──────────┘
```

### Package layout

```
openloop/
├── pyproject.toml
├── README.md
├── ARCHITECTURE.md
├── .env.example
├── .gitignore
├── Makefile
├── Dockerfile
├── docker-compose.yml
├── fixtures/
│   └── inbox.json
├── src/openloop/
│   ├── __init__.py
│   ├── config.py
│   ├── cli.py
│   ├── domain/
│   │   ├── enums.py
│   │   └── models.py
│   ├── store/
│   │   ├── db.py
│   │   └── repository.py
│   ├── providers/
│   │   ├── mail/{base,fixture,gmail}.py
│   │   └── llm/{base,prompts,stub,langchain_client}.py
│   ├── policy/
│   │   ├── cadence.py
│   │   └── guardrails.py
│   └── graph/
│       ├── state.py
│       ├── builder.py
│       └── nodes/{ingest,triage,reconcile,loops,plan,draft,review,execute,report}.py
└── tests/
```

---

## Definition of done

- [ ] `git clone && pip install -e ".[dev]" && openloop init && openloop run --yes` works with **no credentials**
- [ ] `pytest` green; `ruff check` and `mypy src` clean
- [ ] CI passes with no secrets configured
- [ ] Nothing can be sent without either an explicit approval or `dry_run=False` plus a per-draft approve
- [ ] Running twice in a row processes zero messages the second time
- [ ] `openloop status` answers "where is my job search" in one screen
- [ ] README has a demo GIF above the fold and a credential-free quickstart
- [ ] Every phase is a separate, readable commit on `main`

