"""Small settings helpers: read a local ``.env`` file into the environment.

The ``.env`` file is not in git. Each line is ``KEY=VALUE``. Blank lines and
lines that start with ``#`` are ignored. A key that is already set in the
environment is not changed, so a real environment value wins over the file.
"""

from __future__ import annotations

import os
from pathlib import Path


def parse_dotenv(text: str) -> dict[str, str]:
    """Return the KEY=VALUE pairs from the text of a .env file."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_dotenv(path: str | Path = ".env") -> dict[str, str]:
    """Load a .env file into ``os.environ`` and return the values it set.

    A missing file does nothing. Keys that are already in the environment
    keep their current value.
    """
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    values = parse_dotenv(file_path.read_text(encoding="utf-8-sig"))
    applied: dict[str, str] = {}
    for key, value in values.items():
        if key not in os.environ:
            os.environ[key] = value
            applied[key] = value
    return applied
