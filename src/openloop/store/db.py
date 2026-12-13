"""SQLAlchemy schema for business state: the pipeline, the idempotency ledger, the audit log.

This is deliberately separate from the LangGraph checkpointer. The checkpointer stores
*run* state; these tables store *what is true about my job search*. Conflating the two
means you cannot answer "where is my pipeline?" without replaying a graph.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Engine, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class ApplicationRow(Base):
    __tablename__ = "applications"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    company: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(32))
    thread_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_ups_sent: Mapped[int] = mapped_column(Integer, default=0)
    last_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Integer rather than Boolean: SQLite has no native bool, and being explicit keeps
    # the stored shape identical across SQLite and Postgres.
    awaiting_my_reply: Mapped[int] = mapped_column(Integer, default=0)
    last_contact_address: Mapped[str | None] = mapped_column(String(320))
    last_inbound_message_id: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)


class SeenMessageRow(Base):
    """The idempotency ledger.

    Without it a re-run re-triages everything, burns tokens and can double-nudge. The
    agent must be safe to run twice.
    """

    __tablename__ = "seen_messages"

    message_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(255), index=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    category: Mapped[str | None] = mapped_column(String(32))


class ActionLogRow(Base):
    """Every proposal and its fate, including the ones that were deferred or blocked."""

    __tablename__ = "action_log"

    action_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    application_key: Mapped[str] = mapped_column(String(200), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    verdict: Mapped[str | None] = mapped_column(String(16))
    disposition: Mapped[str | None] = mapped_column(String(32))
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")


class JobSearchEntryRow(Base):
    """One Job Search Tracker row, when the dashboard's database is the sheet
    replacement (``job_search.sheets_provider = "database"``) instead of a real
    Google Sheet. Keyed by link, same as the sheet providers dedupe by link.
    """

    __tablename__ = "job_search_entries"

    link: Mapped[str] = mapped_column(String(500), primary_key=True)
    company: Mapped[str] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200))
    fit: Mapped[str] = mapped_column(String(16))
    why_it_fits: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(32))
    date_added: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(32), default="new")


class RunRow(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    messages_seen: Mapped[int] = mapped_column(Integer, default=0)
    brief: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


def make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        return create_engine(url)
    kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
    if url in ("sqlite://", "sqlite:///:memory:"):
        # Each new connection to :memory: is a brand-new empty database. A single shared
        # connection is what makes an in-memory repository behave like a real one.
        kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
