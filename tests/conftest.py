from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fake_rio import KEY, World, serve
from screen import Terminal


@dataclass
class Result:
    code: int
    out: str
    err: str

    @property
    def json(self) -> Any:
        return json.loads(self.out)


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def env(world: World, tmp_path: Path) -> Iterator[dict[str, str]]:
    server = serve(world)
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("RIO_", "NO_COLOR"))}
    yield kept | {
        "RIO_API_URL": f"http://127.0.0.1:{server.server_port}",
        "RIO_API_KEY": KEY,
        "TERM": "xterm-256color",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    server.shutdown()


@pytest.fixture
def rio(env: dict[str, str]) -> Callable[..., Result]:
    """Run ``rio`` as a script would, with no terminal."""

    def run(*args: str, stdin: str = "", **extra: str) -> Result:
        done = subprocess.run(
            [sys.executable, "-m", "rio_cli", *args],
            input=stdin,
            env=env | extra,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return Result(done.returncode, done.stdout, done.stderr)

    return run


@pytest.fixture
def terminal(env: dict[str, str]) -> Iterator[Callable[..., Terminal]]:
    """Run ``rio`` in a real terminal, to press keys and read the screen."""
    opened: list[Terminal] = []

    def run(*args: str, columns: int = 90, rows: int = 34, **extra: str) -> Terminal:
        opened.append(Terminal(list(args), env | extra, columns=columns, rows=rows))
        return opened[-1]

    yield run
    for each in opened:
        each.child.close(force=True)
