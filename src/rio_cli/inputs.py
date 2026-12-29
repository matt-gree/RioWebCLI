"""What a command's inputs are, how each kind is read, and what to ask when one is missing."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import click

from rio_cli import dates
from rio_cli.terminal import glyph


class Arg(click.Argument):
    def __init__(self, *args: Any, ask: str | None = None, needed: bool = True, **kwargs: Any):
        super().__init__(*args, required=False, **kwargs)
        self.ask, self.needed, self.change = ask, needed, False


class Opt(click.Option):
    """``needed``: the command can't run without it. ``change``: one of the things it can change.

    ``asker`` replaces the usual question: it's given the context, the question and any earlier
    answer, and returns the new one. ``shown`` is how the answer looks on a form. ``must``
    raises ``ValueError`` for a value that doesn't fit the other answers. ``only`` says whether
    to ask at all.
    """

    def __init__(
        self,
        *args: Any,
        ask: str | None = None,
        needed: bool = False,
        change: bool = False,
        asker: Callable[[click.Context, str, Any], Any] | None = None,
        shown: Callable[[click.Context], str] | None = None,
        must: Callable[[click.Context, Any], None] | None = None,
        only: Callable[[click.Context], bool] | None = None,
        **kwargs: Any,
    ):
        if needed:
            kwargs["help"] = f"{kwargs.get('help', '')}  [needed]"
        super().__init__(*args, **kwargs)
        self.ask, self.needed, self.change = ask, needed, change
        self.asker, self.shown, self.must, self.only = asker, shown, must, only


def arg(name: str, **kwargs: Any) -> Callable[..., Any]:
    return click.argument(name, cls=Arg, metavar=name.upper(), **kwargs)


def opt(*names: str, **kwargs: Any) -> Callable[..., Any]:
    return click.option(*names, cls=Opt, **kwargs)


# --- kinds of input ----------------------------------------------------------------


class OneOf(click.Choice):
    """A choice from a few words, each with a note about it."""

    def __init__(self, about: dict[str, str]) -> None:
        super().__init__(list(about), case_sensitive=False)
        self.about = about


class Day(click.ParamType):
    name = "date"

    def __init__(self, *, end_of_day: bool = False) -> None:
        self.end_of_day = end_of_day

    def convert(self, value: Any, param: Any, ctx: Any) -> datetime:
        if isinstance(value, datetime):
            return value
        try:
            return dates.parse(value, end_of_day=self.end_of_day)
        except ValueError as error:
            self.fail(str(error), param, ctx)

    def to_text(self, value: datetime) -> str:
        return dates.day(value)

    def explain(self, value: datetime, now: datetime | None = None) -> str:
        meant = dates.nice(value)
        far = dates.apart(value, now) if now else ""
        return f"{meant} {glyph('dot')} {far}" if far else meant

    nudge = staticmethod(dates.nudge)

    @property
    def hint(self) -> str:
        return "type a date, +30d or never" if self.end_of_day else "type a date, today or +30d"


class Text(click.ParamType):
    """A line of text that can't be blank or longer than Rio Web's column."""

    name = "text"

    def __init__(self, longest: int) -> None:
        self.longest = longest

    def convert(self, value: Any, param: Any, ctx: Any) -> str:
        value = str(value).strip()
        if not value:
            self.fail("It can't be blank.", param, ctx)
        if len(value) > self.longest:
            self.fail(f"It's {len(value)} characters; the most is {self.longest}.", param, ctx)
        return value


class Label(Text):
    """A Gecko code's name or authors. The client saves both as one ``Name [Authors]`` line."""

    def convert(self, value: Any, param: Any, ctx: Any) -> str:
        value = super().convert(value, param, ctx)
        if re.search(r"[\[\]\r\n]", value):
            self.fail("It has to be one line, without [ or ].", param, ctx)
        return value


@dataclass(frozen=True)
class Written:
    """The text of a Gecko code, and the file or paste it came from."""

    text: str
    source: str
    pasted: bool = False

    @property
    def size(self) -> str:
        return lines_in(self.text)


def lines_in(text: str) -> str:
    count = len(text.splitlines())
    return f"{count} {'line' if count == 1 else 'lines'}"


class CodeText(click.ParamType):
    """Gecko code from a file, from stdin as ``-``, or pasted.

    The ``$Name [Authors]`` and ``*note`` lines of Dolphin's own format are left out.
    """

    name = "file"
    hint = "type a file's path, or paste the code"

    def convert(self, value: Any, param: Any, ctx: Any) -> Written:
        if isinstance(value, Written):
            return value
        words = value.split()
        if value.startswith("$"):
            # Pasted with its name line, which nothing separates from the code any more.
            pair = r"\b[0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8}\b"
            words = re.sub(rf"^\$.*?(?={pair})|\*.*$", "", value).split()
        pasted = bool(words) and all(re.fullmatch(r"[0-9A-Fa-f]{8}", word) for word in words)
        if pasted:
            # Pasting puts it all on one line.
            raw = "\n".join(" ".join(words[at : at + 2]) for at in range(0, len(words), 2))
        elif value == "-":
            if sys.stdin.isatty():
                self.fail("Nothing is piped in.", param, ctx)
            raw = sys.stdin.read()
        else:
            raw = self._read(value, param, ctx)
        lines = [line.strip() for line in raw.splitlines()]
        if sum(line.startswith("$") for line in lines) > 1:
            self.fail("That has more than one Gecko code in it.", param, ctx)
        out = []
        for at, line in enumerate(lines, 1):
            if not line or line[0] in "$*":
                continue
            if not re.fullmatch(r"[0-9A-Fa-f]{8}\s+[0-9A-Fa-f]{8}", line):
                self.fail(
                    f"Line {at} isn't Gecko code, two groups of 8 hex digits: '{line[:40]}'",
                    param,
                    ctx,
                )
            out.append(" ".join(line.split()).upper())
        if not out:
            self.fail("There's no Gecko code in that.", param, ctx)
        return Written("\n".join(out) + "\n", value, pasted)

    def _read(self, value: str, param: Any, ctx: Any) -> str:
        path = typed_path(value)
        try:
            if not path.is_file():
                self.fail(f"There's no file at {path}.", param, ctx)
            return path.read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            self.fail(f"{path} can't be read as text.", param, ctx)

    def to_text(self, value: Written) -> str:
        return value.source

    def in_shell(self, value: Written) -> str:
        """A paste is too long to print back, so it's shown as piped in."""
        return "-" if value.pasted else value.source

    def explain(self, value: Written, now: Any = None) -> str:
        return value.size if value.pasted else f"{value.size} from {value.source}"


def typed_path(value: str) -> Path:
    """A file dragged into the terminal arrives quoted, or with its spaces escaped."""
    return Path(re.sub(r"\\(.)", r"\1", value.strip().strip("'\""))).expanduser()


def is_empty(value: Any) -> bool:
    return value is None or value == ()


def to_text(kind: Any, value: Any) -> str:
    return kind.to_text(value) if hasattr(kind, "to_text") else str(value)
