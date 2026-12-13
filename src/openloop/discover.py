"""``openloop discover``: searches job sources, judges fit, and records matches in the
Job Search Tracker sheet. A plain orchestration function, not a graph - it needs no
human-in-the-loop pause, and it never touches the SQL database. The *only* place a
sheet row becomes database state is the ``sync_discovered`` graph node.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from openloop.config import Settings
from openloop.domain.models import Base, JobSearchCriteria, JobSearchRow
from openloop.providers.embeddings.base import Embedder
from openloop.providers.jobs.base import JobsProvider
from openloop.providers.llm.base import LLMClient
from openloop.providers.sheets.base import SheetsProvider
from openloop.rag import build_profile_index, retrieve_context


@dataclass(frozen=True)
class DiscoverDeps:
    jobs: JobsProvider
    sheets: SheetsProvider
    llm: LLMClient
    settings: Settings
    embedder: Embedder


class DiscoverSummary(Base):
    postings_found: int
    rows_added: int
    skipped_duplicate: int
    skipped_cap: int


def run_discover(deps: DiscoverDeps, profile: str, now: datetime) -> DiscoverSummary:
    job_search = deps.settings.job_search
    criteria = JobSearchCriteria(
        target_roles=job_search.target_roles,
        target_locations=job_search.target_locations,
        target_companies=job_search.target_companies,
        avoid_companies=job_search.avoid_companies,
        grad_year_min=job_search.grad_year_min,
        grad_year_max=job_search.grad_year_max,
    )

    postings = deps.jobs.search(criteria)
    existing_links = {row.link for row in deps.sheets.list_rows()}

    new_postings = [p for p in postings if p.url not in existing_links]
    skipped_duplicate = len(postings) - len(new_postings)

    to_add = new_postings[: job_search.max_new_rows_per_run]
    skipped_cap = len(new_postings) - len(to_add)

    profile_index = build_profile_index(deps.embedder, profile, job_search.profile_chunk_chars)

    for posting in to_add:
        query = f"{posting.role} at {posting.company}. {posting.description}"
        context = (
            retrieve_context(profile_index, deps.embedder, query, job_search.retrieval_top_k)
            or profile
        )
        fit_result = deps.llm.judge_fit(posting, context, criteria)
        deps.sheets.append_row(
            JobSearchRow(
                company=posting.company,
                role=posting.role,
                location=posting.location,
                fit=fit_result.fit,
                why_it_fits=fit_result.reason,
                source=posting.source,
                link=posting.url,
                date_added=now,
                contact_email=None,
                status="new",
            )
        )

    return DiscoverSummary(
        postings_found=len(postings),
        rows_added=len(to_add),
        skipped_duplicate=skipped_duplicate,
        skipped_cap=skipped_cap,
    )
