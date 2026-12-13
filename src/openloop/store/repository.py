"""The tracker repository: the only module that imports SQLAlchemy.

Graph nodes receive a ``TrackerRepository`` and never see a ``Session``. That keeps
nodes testable against ``sqlite:///:memory:`` and makes the Postgres swap a config change.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from openloop.domain.enums import ActionKind, Category, Disposition, Fit, Stage, Verdict
from openloop.domain.models import Application, Base, JobSearchRow
from openloop.store.db import (
    ActionLogRow,
    ApplicationRow,
    JobSearchEntryRow,
    RunRow,
    SeenMessageRow,
    init_db,
    make_engine,
    make_session_factory,
)


def _aware(value: datetime | None) -> datetime | None:
    # SQLite drops tzinfo on read even for DateTime(timezone=True) columns. Every datetime
    # leaving this module passes through here, so callers never see a naive value and
    # date arithmetic in the policy layer cannot fail on mixed awareness.
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


def _aware_required(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class ActionRecord(Base):
    """One audit-log entry, as read back from the store."""

    action_id: str
    run_id: str
    application_key: str
    kind: ActionKind
    verdict: Verdict | None = None
    disposition: Disposition | None = None
    subject: str | None = None
    body: str | None = None
    created_at: datetime
    detail: str = ""


class TrackerRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    @classmethod
    def from_url(cls, url: str) -> TrackerRepository:
        engine = make_engine(url)
        init_db(engine)
        return cls(make_session_factory(engine))

    @contextmanager
    def _session(self) -> Iterator[Session]:
        with self._sessions.begin() as session:
            yield session

    # ------------------------------------------------------------ applications

    def get(self, key: str) -> Application | None:
        with self._session() as session:
            row = session.get(ApplicationRow, key)
            return self._to_model(row) if row is not None else None

    def list_all(self, include_terminal: bool = True) -> list[Application]:
        with self._session() as session:
            rows = session.scalars(select(ApplicationRow).order_by(ApplicationRow.key)).all()
            apps = [self._to_model(row) for row in rows]
        if include_terminal:
            return apps
        return [app for app in apps if not app.stage.is_terminal]

    def upsert(self, app: Application) -> None:
        with self._session() as session:
            row = session.get(ApplicationRow, app.key)
            if row is None:
                row = ApplicationRow(key=app.key)
                session.add(row)
            self._apply(app, row)

    # ---------------------------------------------------------- idempotency ledger

    def unseen_ids(self, message_ids: Iterable[str]) -> set[str]:
        wanted = set(message_ids)
        if not wanted:
            return set()
        with self._session() as session:
            seen = session.scalars(
                select(SeenMessageRow.message_id).where(SeenMessageRow.message_id.in_(wanted))
            ).all()
        return wanted - set(seen)

    def mark_seen(
        self,
        message_id: str,
        thread_id: str,
        category: Category | None = None,
        *,
        seen_at: datetime | None = None,
    ) -> None:
        with self._session() as session:
            # merge rather than add: marking the same id twice must be a no-op, not an
            # IntegrityError, because a resumed run can legitimately revisit a message.
            session.merge(
                SeenMessageRow(
                    message_id=message_id,
                    thread_id=thread_id,
                    seen_at=seen_at or datetime.now(UTC),
                    category=category.value if category is not None else None,
                )
            )

    # ---------------------------------------------------------------- audit log

    def log_action(
        self,
        *,
        action_id: str,
        run_id: str,
        application_key: str,
        kind: ActionKind,
        verdict: Verdict | None = None,
        disposition: Disposition | None = None,
        subject: str | None = None,
        body: str | None = None,
        detail: str | None = None,
        created_at: datetime | None = None,
    ) -> None:
        """Record or update an action. One row per action id across its whole lifecycle.

        ``plan`` logs the proposal, ``execute`` later logs the verdict and disposition.
        Fields left as None keep their previous value, so the later write enriches the
        row instead of erasing what the earlier write recorded.
        """
        with self._session() as session:
            row = session.get(ActionLogRow, action_id)
            if row is None:
                row = ActionLogRow(
                    action_id=action_id,
                    run_id=run_id,
                    application_key=application_key,
                    kind=kind.value,
                    created_at=created_at or datetime.now(UTC),
                    detail="",
                )
                session.add(row)
            row.kind = kind.value
            if verdict is not None:
                row.verdict = verdict.value
            if disposition is not None:
                row.disposition = disposition.value
            if subject is not None:
                row.subject = subject
            if body is not None:
                row.body = body
            if detail is not None:
                row.detail = detail

    def latest_disposition(self, application_key: str, kind: ActionKind) -> Disposition | None:
        """The most recent logged disposition for one application/kind pair - lets a
        caller tell a real send apart from a dry-run draft, which ``last_outbound_at``
        alone cannot (both set it).
        """
        with self._session() as session:
            row = session.scalars(
                select(ActionLogRow)
                .where(
                    ActionLogRow.application_key == application_key,
                    ActionLogRow.kind == kind.value,
                )
                .order_by(ActionLogRow.created_at.desc())
                .limit(1)
            ).first()
            return Disposition(row.disposition) if row and row.disposition else None

    def recent_actions(self, limit: int = 20) -> list[ActionRecord]:
        with self._session() as session:
            rows = session.scalars(
                select(ActionLogRow).order_by(ActionLogRow.created_at.desc()).limit(limit)
            ).all()
            return [
                ActionRecord(
                    action_id=row.action_id,
                    run_id=row.run_id,
                    application_key=row.application_key,
                    kind=ActionKind(row.kind),
                    verdict=Verdict(row.verdict) if row.verdict else None,
                    disposition=Disposition(row.disposition) if row.disposition else None,
                    subject=row.subject,
                    body=row.body,
                    created_at=_aware_required(row.created_at),
                    detail=row.detail,
                )
                for row in rows
            ]

    # --------------------------------------------------------------------- runs

    def start_run(self, run_id: str, started_at: datetime) -> None:
        with self._session() as session:
            session.merge(RunRow(run_id=run_id, started_at=started_at, messages_seen=0, meta={}))

    def finish_run(
        self,
        run_id: str,
        *,
        finished_at: datetime,
        messages_seen: int,
        brief: str,
        meta: dict[str, Any] | None = None,
    ) -> None:
        with self._session() as session:
            row = session.get(RunRow, run_id)
            if row is None:
                row = RunRow(run_id=run_id, started_at=finished_at)
                session.add(row)
            row.finished_at = finished_at
            row.messages_seen = messages_seen
            row.brief = brief
            row.meta = meta or {}

    def last_run_at(self) -> datetime | None:
        """When the last *finished* run ended: the ingest watermark.

        Unfinished runs are ignored. A run paused at the review gate has not reconciled
        its outcome, so advancing the watermark past it would hide mail from the next run.
        """
        with self._session() as session:
            latest = session.scalar(select(func.max(RunRow.finished_at)))
        return _aware(latest)

    def unfinished_run_id(self) -> str | None:
        """The most recently started run still awaiting review, if any."""
        with self._session() as session:
            row = session.scalar(
                select(RunRow)
                .where(RunRow.finished_at.is_(None))
                .order_by(RunRow.started_at.desc())
            )
        return row.run_id if row is not None else None

    def latest_brief(self) -> str | None:
        """The text brief of the most recently *finished* run, if any."""
        with self._session() as session:
            row = session.scalar(
                select(RunRow)
                .where(RunRow.finished_at.isnot(None))
                .order_by(RunRow.finished_at.desc())
            )
        return row.brief if row is not None else None

    # ------------------------------------------------------------------ mapping

    @staticmethod
    def _to_model(row: ApplicationRow) -> Application:
        return Application(
            key=row.key,
            company=row.company,
            role=row.role,
            stage=Stage(row.stage),
            source=row.source,
            thread_ids=set(row.thread_ids or []),
            first_seen_at=_aware_required(row.first_seen_at),
            last_inbound_at=_aware(row.last_inbound_at),
            last_outbound_at=_aware(row.last_outbound_at),
            deadline=_aware(row.deadline),
            follow_ups_sent=row.follow_ups_sent,
            last_follow_up_at=_aware(row.last_follow_up_at),
            awaiting_my_reply=bool(row.awaiting_my_reply),
            last_contact_address=row.last_contact_address,
            last_inbound_message_id=row.last_inbound_message_id,
            notes=list(row.notes or []),
        )

    @staticmethod
    def _apply(app: Application, row: ApplicationRow) -> None:
        row.company = app.company
        row.role = app.role
        row.stage = app.stage.value
        row.source = app.source
        # Sorted so the stored JSON is stable and diffs of the database stay readable.
        row.thread_ids = sorted(app.thread_ids)
        row.first_seen_at = app.first_seen_at
        row.last_inbound_at = app.last_inbound_at
        row.last_outbound_at = app.last_outbound_at
        row.deadline = app.deadline
        row.follow_ups_sent = app.follow_ups_sent
        row.last_follow_up_at = app.last_follow_up_at
        row.awaiting_my_reply = int(app.awaiting_my_reply)
        row.last_contact_address = app.last_contact_address
        row.last_inbound_message_id = app.last_inbound_message_id
        row.notes = list(app.notes)

    # --------------------------------------------------------- job search entries

    def list_job_search_entries(self) -> list[JobSearchRow]:
        with self._session() as session:
            rows = session.scalars(select(JobSearchEntryRow)).all()
            return [self._to_entry(row) for row in rows]

    def upsert_job_search_entry(self, entry: JobSearchRow) -> None:
        with self._session() as session:
            row = session.get(JobSearchEntryRow, entry.link)
            if row is None:
                row = JobSearchEntryRow(link=entry.link)
                session.add(row)
            row.company = entry.company
            row.role = entry.role
            row.location = entry.location
            row.fit = entry.fit.value
            row.why_it_fits = entry.why_it_fits
            row.source = entry.source
            row.date_added = entry.date_added
            row.contact_email = entry.contact_email
            row.status = entry.status

    def update_job_search_status(self, link: str, status: str) -> None:
        with self._session() as session:
            row = session.get(JobSearchEntryRow, link)
            if row is not None:
                row.status = status

    def update_job_search_contact(self, link: str, contact_email: str) -> None:
        with self._session() as session:
            row = session.get(JobSearchEntryRow, link)
            if row is not None:
                row.contact_email = contact_email

    @staticmethod
    def _to_entry(row: JobSearchEntryRow) -> JobSearchRow:
        return JobSearchRow(
            company=row.company,
            role=row.role,
            location=row.location,
            fit=Fit(row.fit),
            why_it_fits=row.why_it_fits,
            source=row.source,
            link=row.link,
            date_added=_aware_required(row.date_added),
            contact_email=row.contact_email,
            status=row.status,
        )
