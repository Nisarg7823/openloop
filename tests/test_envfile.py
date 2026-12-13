from __future__ import annotations

from pathlib import Path

from openloop.envfile import read_env_values, write_env_values


def test_write_env_values_creates_a_new_file(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    write_env_values(path, {"FOO": "bar"})
    assert path.read_text() == "FOO=bar\n"


def test_write_env_values_updates_an_existing_key_in_place(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("# a comment\nFOO=old\nBAR=unrelated\n")

    write_env_values(path, {"FOO": "new"})

    text = path.read_text()
    assert "FOO=new" in text
    assert "FOO=old" not in text
    assert "BAR=unrelated" in text
    assert "# a comment" in text


def test_write_env_values_appends_a_missing_key(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("FOO=bar\n")

    write_env_values(path, {"BAZ": "qux"})

    text = path.read_text()
    assert "FOO=bar" in text
    assert "BAZ=qux" in text


def test_write_env_values_quotes_a_value_with_spaces() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".env"
        write_env_values(path, {"PITCH": "two lines of text"})
        assert 'PITCH="two lines of text"' in path.read_text()


def test_write_env_values_skips_a_commented_out_line(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("# FOO=commented\n")

    write_env_values(path, {"FOO": "bar"})

    text = path.read_text()
    assert "# FOO=commented" in text
    assert "\nFOO=bar" in text


def test_read_env_values_round_trips_with_write(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    write_env_values(path, {"FOO": "bar", "PITCH": "two lines of text"})

    values = read_env_values(path)

    assert values["FOO"] == "bar"
    assert values["PITCH"] == "two lines of text"


def test_read_env_values_on_a_missing_file_returns_empty() -> None:
    assert read_env_values(Path("/tmp/does-not-exist-openloop-test.env")) == {}
