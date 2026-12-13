"""Read/write ``.env`` key=value pairs in place, preserving every other line
(comments, unrelated keys, ordering) - what the settings page needs to persist a
key through the dashboard without clobbering the rest of the file.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

_KEY_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def read_env_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        match = _KEY_LINE.match(line)
        if match:
            values[match.group(1)] = _unquote(match.group(2))
    return values


def write_env_values(path: Path, values: dict[str, str]) -> None:
    lines = path.read_text().splitlines() if path.is_file() else []
    remaining = dict(values)

    for i, line in enumerate(lines):
        match = _KEY_LINE.match(line)
        if match and match.group(1) in remaining:
            lines[i] = f"{match.group(1)}={_quote(remaining.pop(match.group(1)))}"

    for key, value in remaining.items():
        lines.append(f"{key}={_quote(value)}")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def _quote(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./:-]*", value):
        return value
    return shlex.quote(value) if "'" in value else f'"{value}"'


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value
