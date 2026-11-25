"""Read a local ``.env`` file when Solwise starts on this computer (2026-11-21, owner request).

Only ``python run.py`` calls this. Lines are ``NAME=value`` (an optional ``export`` prefix and surrounding quotes are
allowed; ``#`` lines and blanks are skipped). A setting that is already in the environment always wins, so Windows user
variables and the server's own environment are never overridden. Values are never printed or logged. The file is
git-ignored; the live server reads its own ``/opt/solwise/deploy/.env`` through Docker instead."""

from __future__ import annotations

import os
import re
from collections.abc import MutableMapping
from pathlib import Path

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def load_env_file(path: str | os.PathLike[str], environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Add the file's settings that are not set yet. Returns the names added (never the values)."""
    env = os.environ if environ is None else environ
    file = Path(path)
    if not file.is_file():
        return []
    added = []
    for line in file.read_text(encoding="utf-8-sig").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = _LINE.match(line)
        if not match:
            continue
        name, value = match.group(1), match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name not in env:
            env[name] = value
            added.append(name)
    return added
