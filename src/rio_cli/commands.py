"""Running a command: filling in what's missing, showing a change, and getting a yes.

A command is a plain function whose inputs are declared once, with ``arg`` and ``opt``.
An input with ``ask`` gets a question. Given on the command line, it's used as typed; missing,
it's asked for when someone is at the terminal, and named in the error when no one is. The
menu runs the same functions with nothing filled in, so there is nothing to add to it.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import textwrap
from collections.abc import Callable, Sequence
from typing import Any

import click

from rio_cli import terminal
from rio_cli.asking import can_ask, fill_in
from rio_cli.errors import Declined
from rio_cli.inputs import is_empty, to_text
from rio_cli.terminal import glyph
from rio_cli.web import Session

FLAGS = ("json", "yes", "dry_run", "no_input")


class Command(click.Command):
    """A click command that asks for what's missing. ``writes`` adds --yes and --dry-run.

    ``label`` is its name in the menu. ``in_menu`` is False for one whose work the menu's own
    screens do, such as listing. ``when`` says whether it can be used on a thing. ``shows`` is
    for a change that also prints something to read, such as a new key.
    """

    def __init__(
        self,
        *args: Any,
        writes: bool = False,
        label: str = "",
        in_menu: bool = True,
        when: Callable[[Any], bool] | None = None,
        shows: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.writes, self.in_menu, self.when, self.shows = writes, in_menu, when, shows
        self.label = label or (self.name or "").replace("-", " ").capitalize()
        self.params.append(click.Option(["--json"], is_flag=True, help="Print JSON."))
        if writes:
            self.params += [
                click.Option(["--dry-run"], is_flag=True, help="Show the change, don't make it."),
                click.Option(["--yes", "-y"], is_flag=True, help="Don't ask before the change."),
            ]
        self.params.append(click.Option(["--no-input"], is_flag=True, help="Never ask questions."))

    def invoke(self, ctx: click.Context) -> Any:
        session = ctx.obj
        for flag in FLAGS:
            setattr(session, flag, bool(ctx.params.pop(flag, False)))
        session.asked = False
        fill_in(ctx, session)
        return super().invoke(ctx)


class Group(click.Group):
    command_class = Command

    """Commands about one kind of thing.

    In the menu, ``title`` names it. ``browse`` is the input type whose things fill its screen,
    and ``opens`` the command that runs on the one chosen; without it, choosing one lists what
    can be done with it. ``beside`` prints what to show next to a group that has only commands.
    A group inside another is about one of the outer group's things.
    """

    def __init__(
        self,
        *args: Any,
        title: str = "",
        browse: Any = None,
        opens: str = "",
        beside: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.title, self.browse, self.opens, self.beside = title, browse, opens, beside


Group.group_class = Group


def as_typed(ctx: click.Context) -> str:
    """The command line that does what was just answered."""
    words, options = ctx.command_path.split(), []
    for param in ctx.command.params:
        value = ctx.params.get(param.name)
        if is_empty(value) or value is False:
            continue
        values = value if isinstance(value, tuple) else [value]
        for each in values:
            in_shell = getattr(param.type, "in_shell", None)
            if getattr(param, "is_flag", False):
                options.append(param.opts[0])
                continue
            shown = in_shell(each) if in_shell else to_text(param.type, each)
            if isinstance(param, click.Argument):
                words.append(shown)
            else:
                options += [param.opts[0], shown]
    words += options
    return subprocess.list2cmdline(words) if os.name == "nt" else shlex.join(words)


def show_as_typed(ctx: click.Context) -> None:
    if terminal.frame is None and ctx.obj.asked:
        terminal.note(terminal.dim(f"  Same as: {as_typed(ctx)}"))


def approve(
    ctx: click.Context,
    title: str,
    changes: Sequence[tuple[str, str | None, str]],
    *,
    question: str = "Apply?",
    retype: str | None = None,
    typing: str = "name",
    key: bool = True,
) -> bool:
    """Show what's about to change and get a yes. False means it was only a dry run.

    ``changes`` are (what, before, after), with ``None`` before for something new. ``retype``
    is a name to type in full, for what can't be undone or reaches other people, and
    ``typing`` says what it is. ``key`` is False for a change made by signing in instead.
    """
    session: Session = ctx.obj
    terminal.note()
    terminal.note(f"  {terminal.bold(terminal.clean(title))}")
    wide = max((len(what) for what, _, _ in changes), default=0)
    for what, before, after in changes:
        after = terminal.clean(after)
        old = f"{terminal.clean(before)} {glyph('arrow')} " if before is not None else ""
        lines = textwrap.wrap(old + after, max(20, terminal.width() - wide - 7)) or [""]
        if old and len(lines) > 1:
            lines = [
                *textwrap.wrap(terminal.clean(before), max(20, terminal.width() - wide - 7)),
                glyph("arrow"),
                *textwrap.wrap(after, max(20, terminal.width() - wide - 7)),
            ]
        for at, line in enumerate(lines):
            terminal.note(f"    {terminal.dim((what if at == 0 else '').ljust(wide))}  {line}")
    terminal.note()
    if session.dry_run:
        show_as_typed(ctx)
        terminal.note("Dry run: nothing was changed.")
        return False
    if key:
        session.need_key()
    if session.yes:
        return True
    if not can_ask(session):
        raise click.UsageError(
            "This changes Rio Web. Add --yes to do it, or --dry-run to only look.", ctx=ctx
        )
    from rio_cli import ask

    if retype is None:
        agreed = ask.confirm(question)
    else:
        typed = ask.text(
            f"Type the {typing} to {question}:",
            record=False,
            optional=True,
            skip="anything else cancels",
        )
        agreed = typed == retype
    if not agreed:
        raise Declined("Nothing was changed.")
    show_as_typed(ctx)
    if terminal.frame:
        terminal.frame.clear()
    return True


def done(text: str) -> None:
    """Say that a change was made. The menu shows it on the next screen, and again at the end."""
    if terminal.frame is None:
        terminal.note(f"{terminal.green(glyph('done'))} {terminal.clean(text)}")
        return
    ctx = click.get_current_context()
    terminal.frame.flash = ("class:on", f"{glyph('done')} {terminal.clean(text)}")
    typed = as_typed(ctx) if getattr(ctx.command, "writes", False) else ""
    terminal.frame.log.append((text, typed))
