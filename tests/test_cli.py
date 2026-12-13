from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from openloop.bootstrap import build_deps
from openloop.cli import app
from openloop.config import Settings
from openloop.providers.sheets.fixture import InMemorySheetsProvider

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
JOB_POSTINGS_PATH = Path(__file__).parent.parent / "fixtures" / "job_postings.json"
runner = CliRunner()


def _env(tmp_path: Path, *, dry_run: bool = True) -> dict[str, str]:
    return {
        "OPENLOOP_DATABASE_URL": f"sqlite:///{tmp_path / 'openloop.db'}",
        "OPENLOOP_CHECKPOINT_PATH": str(tmp_path / "checkpoints.sqlite"),
        "OPENLOOP_MAIL__FIXTURE_PATH": str(FIXTURE_PATH),
        "OPENLOOP_DRY_RUN": "true" if dry_run else "false",
    }


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # `init` and `.env` discovery are relative to the current directory.
    monkeypatch.chdir(tmp_path)


def test_init_creates_database_and_env_from_example(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("# example\n")
    result = runner.invoke(app, ["init"], env=_env(tmp_path))
    assert result.exit_code == 0
    assert (tmp_path / ".env").exists()
    assert (tmp_path / "openloop.db").exists()


def test_init_does_not_clobber_an_existing_env(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("# example\n")
    (tmp_path / ".env").write_text("OPENLOOP_CANDIDATE_NAME=Keep Me\n")
    result = runner.invoke(app, ["init"], env=_env(tmp_path))
    assert result.exit_code == 0
    assert (tmp_path / ".env").read_text() == "OPENLOOP_CANDIDATE_NAME=Keep Me\n"


def test_run_yes_under_dry_run_saves_drafts_and_prints_brief(tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", "--yes"], env=_env(tmp_path))
    assert result.exit_code == 0
    assert "Messages processed: 9" in result.stdout
    assert "saved_as_draft" in result.stdout
    # The offer and the deadline both escalate rather than being drafted.
    assert "escalate_to_human" in result.stdout


def test_run_yes_refuses_when_dry_run_is_false() -> None:
    result = runner.invoke(app, ["run", "--yes"], env=_env(Path(), dry_run=False))
    assert result.exit_code != 0
    assert "only auto-approves when dry_run is true" in result.stdout


def test_status_before_any_run_is_empty(tmp_path: Path) -> None:
    result = runner.invoke(app, ["init"], env=_env(tmp_path))
    result = runner.invoke(app, ["status"], env=_env(tmp_path))
    assert result.exit_code == 0
    assert "No applications tracked yet" in result.stdout


def test_status_after_run_previews_the_offer_as_escalate_not_draft(tmp_path: Path) -> None:
    env = _env(tmp_path)
    runner.invoke(app, ["run", "--yes"], env=env)
    result = runner.invoke(app, ["status"], env=env)
    assert result.exit_code == 0
    assert "Heliostat" in result.stdout
    # A plain `plan_action(loop, app, None, ...)` would have shown draft_reply here -
    # the regression this test guards against.
    assert "escalate_to_human" in result.stdout


def test_brief_without_a_finished_run_errors(tmp_path: Path) -> None:
    env = _env(tmp_path)
    runner.invoke(app, ["init"], env=env)
    result = runner.invoke(app, ["brief"], env=env)
    assert result.exit_code != 0
    assert "No finished run yet" in result.stdout


def test_brief_matches_the_run_output(tmp_path: Path) -> None:
    env = _env(tmp_path)
    run_result = runner.invoke(app, ["run", "--yes"], env=env)
    brief_result = runner.invoke(app, ["brief"], env=env)
    assert brief_result.exit_code == 0
    assert "Messages processed: 9" in brief_result.stdout
    assert "Messages processed: 9" in run_result.stdout


def test_log_shows_entries_after_a_run(tmp_path: Path) -> None:
    env = _env(tmp_path)
    runner.invoke(app, ["run", "--yes"], env=env)
    result = runner.invoke(app, ["log", "--limit", "3"], env=env)
    assert result.exit_code == 0
    assert "co:vectorly" in result.stdout or "co:northbeam-labs" in result.stdout


def test_review_with_nothing_paused_errors(tmp_path: Path) -> None:
    env = _env(tmp_path)
    runner.invoke(app, ["run", "--yes"], env=env)  # completes; nothing left paused
    result = runner.invoke(app, ["review"], env=env)
    assert result.exit_code != 0
    assert "No paused run to review" in result.stdout


def _leave_a_run_paused(tmp_path: Path) -> dict[str, str]:
    """Starts a run and lets its review prompt hit EOF, leaving it checkpointed but
    unresolved - the state `review` and a second `run` need to detect.
    """
    env = _env(tmp_path)
    result = runner.invoke(app, ["run"], env=env, input="")
    assert result.exit_code != 0  # aborted by EOF on the first prompt
    return env


def test_run_without_once_refuses_while_a_run_is_paused(tmp_path: Path) -> None:
    env = _leave_a_run_paused(tmp_path)
    result = runner.invoke(app, ["run"], env=env)
    assert result.exit_code != 0
    assert "still awaiting review" in result.stdout
    assert "openloop review" in result.stdout


def test_run_once_starts_a_fresh_run_despite_a_paused_one(tmp_path: Path) -> None:
    env = _leave_a_run_paused(tmp_path)
    result = runner.invoke(app, ["run", "--once", "--yes"], env=env)
    assert result.exit_code == 0
    assert "Messages processed" in result.stdout


def test_review_resumes_the_paused_run(tmp_path: Path) -> None:
    env = _leave_a_run_paused(tmp_path)
    result = runner.invoke(app, ["review"], env=env, input="defer\ndefer\ndefer\n")
    assert result.exit_code == 0
    assert "Messages processed: 9" in result.stdout
    assert "skipped" in result.stdout

    # The run is no longer paused - brief now reflects a finished run.
    brief_result = runner.invoke(app, ["brief"], env=env)
    assert brief_result.exit_code == 0


def test_discover_command_fails_cleanly_with_no_profile_file(tmp_path: Path) -> None:
    env = _env(tmp_path)
    env["OPENLOOP_JOB_SEARCH__PROFILE_PATH"] = str(tmp_path / "missing-profile.md")
    result = runner.invoke(app, ["discover"], env=env)
    assert result.exit_code == 1
    assert "missing-profile.md" in result.stdout


def test_discover_command_reports_a_summary_with_fixture_providers(tmp_path: Path) -> None:
    profile_path = tmp_path / "candidate-profile.md"
    profile_path.write_text("I build backend systems.\n")
    env = _env(tmp_path)
    env["OPENLOOP_JOB_SEARCH__PROFILE_PATH"] = str(profile_path)
    env["OPENLOOP_JOB_SEARCH__FIXTURE_POSTINGS_PATH"] = str(JOB_POSTINGS_PATH)

    result = runner.invoke(app, ["discover"], env=env)

    assert result.exit_code == 0
    assert "Found 6 postings" in result.stdout
    assert "added 6" in result.stdout


def test_outreach_command_drafts_without_touching_mail(tmp_path: Path) -> None:
    from openloop.domain.enums import Stage
    from openloop.domain.models import Application
    from openloop.store.repository import TrackerRepository

    env = _env(tmp_path)
    repo = TrackerRepository.from_url(env["OPENLOOP_DATABASE_URL"])
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            role="Backend Engineer",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=datetime.now(UTC),
            last_contact_address="hr@acme.com",
        )
    )

    result = runner.invoke(app, ["outreach", "--yes"], env=env)

    assert result.exit_code == 0
    assert "Messages processed: 0" in result.stdout


def test_build_deps_wires_a_sheets_provider(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        mail={"fixture_path": FIXTURE_PATH},
    )
    deps = build_deps(settings)
    assert isinstance(deps.sheets, InMemorySheetsProvider)
