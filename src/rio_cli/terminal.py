"""Everything printed. Results go to stdout; everything else goes to stderr."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import unicodedata
from collections.abc import Iterator, Sequence
from typing import Any

frame: Any = None
"""The menu's full-screen window (a ``frame.Frame``) while it's open."""
_columns_now: int | None = None


class Captured(io.StringIO):
    """Stands in for the terminal, so that what's printed can be drawn somewhere else."""

    encoding = "utf-8"

    def __init__(self) -> None:
        super().__init__()
        self.encoding = getattr(sys.stderr, "encoding", None) or "utf-8"

    def isatty(self) -> bool:
        return True


@contextlib.contextmanager
def capture(columns: int) -> Iterator[Captured]:
    """Collect what's printed inside, laid out for ``columns``."""
    global _columns_now
    before, streams = _columns_now, (sys.stdout, sys.stderr)
    _columns_now, sys.stdout = columns, Captured()
    sys.stderr = sys.stdout
    try:
        yield sys.stdout
    finally:
        _columns_now = before
        sys.stdout, sys.stderr = streams


def _unicode() -> bool:
    return "utf" in (getattr(sys.stderr, "encoding", None) or "").lower()


def glyph(name: str) -> str:
    fancy, plain = {
        "done": ("✓", "ok"),
        "pointer": ("❯", ">"),
        "arrow": ("→", "->"),
        "crumb": ("›", ">"),
        "more": ("…", "..."),
        "on": ("●", "[x]"),
        "off": ("○", "[ ]"),
        "dot": ("·", "-"),
        "rule": ("─", "-"),
        "side": ("│", "|"),
        "down": ("↓", "v"),
        "keys": ("↑↓", "up/down"),
    }[name]
    return fancy if _unicode() else plain


def clean(value: object) -> str:
    """Text from the server, without control characters that could drive the terminal."""
    text = "" if value is None else str(value)
    return "".join(c if c == "\n" or unicodedata.category(c)[0] != "C" else " " for c in text)


def color(stream: Any) -> bool:
    return stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


def _paint(text: str, code: str, stream: Any) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if color(stream) else text


def dim(text: str) -> str:
    return _paint(text, "2", sys.stderr)


def bold(text: str) -> str:
    return _paint(text, "1", sys.stderr)


def green(text: str) -> str:
    return _paint(text, "32", sys.stderr)


def red(text: str) -> str:
    return _paint(text, "31", sys.stderr)


def note(text: str = "") -> None:
    print(text, file=sys.stderr, flush=True)


def width() -> int:
    # The menu's window keeps a column clear down its left side.
    return _columns_now or shutil.get_terminal_size().columns - bool(frame)


def fit(text: str, room: int) -> str:
    """``text`` on one line, cut to ``room`` cells."""
    from prompt_toolkit.utils import get_cwidth

    text = " ".join(text.split())
    if get_cwidth(text) <= room:
        return text
    kept, used, more = "", 0, glyph("more")
    for char in text:
        used += get_cwidth(char)
        if used > room - len(more):
            break
        kept += char
    return kept.rstrip() + more


def print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _columns(sizes: list[int], stretch: int, give_up: Sequence[int]) -> list[int]:
    """Which columns fit, giving up the least important until ``stretch`` has room."""
    kept = list(range(len(sizes)))
    for index in give_up:
        others = sum(sizes[i] + 2 for i in kept if i != stretch)
        if width() - others >= min(sizes[stretch], 24):
            break
        kept.remove(index)
    return kept


def table(
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
    *,
    right: Sequence[int] = (),
    stretch: int = 1,
    give_up: Sequence[int] = (),
) -> None:
    """An aligned table in a terminal; tab-separated lines, with the headers, in a pipe.

    When it's too wide, whole columns go in ``give_up``'s order, then ``stretch`` is cut.
    """
    if not sys.stdout.isatty():
        for row in (headers, *rows):
            print("\t".join(" ".join(clean(cell).split()) for cell in row))
        return
    from prompt_toolkit.utils import get_cwidth
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    cells = [[" ".join(clean(cell).split()) for cell in row] for row in rows]
    sizes = [max(get_cwidth(row[i]) for row in (headers, *cells)) for i in range(len(headers))]
    kept = _columns(sizes, stretch, give_up)
    room = width() - sum(sizes[i] + 2 for i in kept if i != stretch) - 1
    sizes[stretch] = max(8, min(sizes[stretch], room))
    out = Table(box=None, pad_edge=False, padding=(0, 2, 0, 0), header_style="dim")
    for i in kept:
        out.add_column(
            headers[i],
            justify="right" if i in right else "left",
            no_wrap=True,
            overflow="ellipsis",
            width=sizes[i],
        )
    for row in cells:
        out.add_row(*(Text(row[i]) for i in kept))
    Console(highlight=False, width=width()).print(out)


def details(rows: Sequence[tuple[str, object]]) -> None:
    """Labelled lines about one thing."""
    if not sys.stdout.isatty():
        for label, value in rows:
            print(f"{label}\t{' '.join(clean(value).split())}")
        return
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    out = Table(box=None, show_header=False, pad_edge=False, padding=(0, 2, 0, 0))
    out.add_column(style="dim", no_wrap=True)
    out.add_column(overflow="fold")
    for label, value in rows:
        out.add_row(label, Text(clean(value)))
    Console(highlight=False, width=width()).print(out)


def listing(title: str, rows: Sequence[tuple[str, str]]) -> None:
    """Names with a note each, one to a line, under a title. For a terminal."""
    from prompt_toolkit.utils import get_cwidth

    print(f"\n{_paint(title, '1', sys.stdout)}")
    wide = max(get_cwidth(name) for name, _ in rows)
    for name, about in rows:
        name, room = clean(name), width() - wide - 5
        line = f"  {name}"
        if about and room >= 16:
            pad = " " * (wide - get_cwidth(name) + 2)
            line += pad + _paint(fit(clean(about), room), "2", sys.stdout)
        print(line)


@contextlib.contextmanager
def busy(text: str) -> Iterator[None]:
    """A spinner while a request is out, when someone is there to see it."""
    if frame:
        frame.loading(f"{text}{glyph('more')}")
    if frame or not color(sys.stderr):
        yield
        return
    from rich.console import Console

    with Console(stderr=True).status(f"[dim]{text}{glyph('more')}[/dim]", spinner_style="dim"):
        yield
