"""The menu: the same commands in a full-screen window, found by looking instead of typing.

It is drawn from the commands themselves, so a new command is in it without being added. A
group that browses things opens on a list of them; choosing one opens its form or its details,
with the group's other commands for it underneath.
"""

from __future__ import annotations

import contextlib
import shutil
import textwrap
from typing import Any

import click

from rio_cli import ask, terminal
from rio_cli.asking import Action, beside
from rio_cli.commands import Command, Group
from rio_cli.errors import Back, Problem, Quit
from rio_cli.frame import Frame
from rio_cli.inputs import Arg
from rio_cli.terminal import glyph

ART = r"""
     _____  _   __          __  _      _____ _      _____
    |  __ \(_)  \ \        / / | |    / ____| |    |_   _|
    | |__)| _  __\ \  /\  / /__| |__ | |    | |      | |
    |  _  /| |/ _ \ \/  \/ / _ \ '_ \| |    | |      | |
    | | \ \| | (_) \  /\  /  __/ |_) | |____| |____ _| |_
    |_|  \_\_|\___/ \/  \/ \___|_.__/ \_____|______|_____|
"""


def run(root: click.Context) -> None:
    with Frame() as frame, contextlib.suppress(Back, Quit, KeyboardInterrupt):
        _home(root, frame)
    for text, typed in frame.log:
        terminal.note(f"{terminal.green(glyph('done'))} {terminal.clean(text)}")
        if typed:
            terminal.note(terminal.dim(f"  {typed}"))


def _home(root: click.Context, frame: Frame) -> None:
    groups = [
        ask.Choice(command, command.title, command.get_short_help_str(60))
        for command in root.command.commands.values()
        if isinstance(command, Group)
    ]
    last = None
    while True:
        size = shutil.get_terminal_size()
        frame.crumbs = []
        frame.clear()
        if size.columns > max(map(len, ART.splitlines())) and size.lines >= 20:
            terminal.note(ART)
        last = ask.pick("Manage", groups, menu=True, start=last, record=False)
        try:
            _group(click.Context(last, info_name=last.name, parent=root), frame, last, [], {})
        except Back:
            continue
        except Problem as problem:
            _report(problem)


def _group(
    ctx: click.Context, frame: Frame, group: Group, trail: list[str], given: dict[str, Any]
) -> None:
    """A group's screen: its things to open, or just its commands.

    ``trail`` is the screens before it, and ``given`` the thing it's about when it's inside
    another group.
    """
    ctx.params.update(given)
    commands = [
        c
        for c in group.commands.values()
        if isinstance(c, Group) or (isinstance(c, Command) and c.in_menu)
    ]
    # What's about the whole of the outer thing, such as new keys for everyone, is on its form.
    commands = [c for c in commands if isinstance(c, Group) or not _about(c, given)]
    alone = [c for c in commands if not _takes(c, group.browse) and c.name != group.opens]
    others = [c for c in commands if _takes(c, group.browse) and c.name != group.opens]
    for inner in [c for c in others if isinstance(c, Group)]:
        others += [c for c in inner.commands.values() if c.in_menu and _takes(c, group.browse)]
    last: Any = None
    while True:
        frame.crumbs = [*trail, group.title]
        frame.clear()
        if group.browse is None:
            choices = [ask.Choice(c, c.label, c.get_short_help_str(60)) for c in alone]
            side = _printed(group.beside) if group.beside else None
        else:
            choices = [ask.Choice(c, f"+ {c.label}") for c in alone]
            choices += group.browse.choices(ctx)
            side = _described(ctx, group.browse)
            things = [c.value for c in choices if _id(c.value) is not None]
            first = next((c.value for c in choices if c.value in things and not c.tucked), ask.MORE)
            last = next((t for t in things if _id(t) == last), first)
        question = "Search" if group.browse else "Choose"
        chosen = ask.pick(
            question,
            choices,
            menu=True,
            start=last,
            record=False,
            side=side,
            more=group.browse.more if group.browse else "",
        )
        if isinstance(chosen, Command):
            ctx.obj.made = None
            frame.crumbs = [*trail, group.title, chosen.label]
            _command(ctx, frame, chosen, given)
            last = ctx.obj.made if group.browse else chosen
        else:
            last = _id(chosen)
            _open(ctx, frame, group, last, others, [*trail, group.title], given)


def _takes(command: click.Command, kind: Any) -> bool:
    """Whether a command, or a group inside this one, is about one thing of this kind."""
    if isinstance(command, Group):
        return True
    named = [p for p in command.params if isinstance(p, Arg)]
    return kind is not None and bool(named) and named[-1].type is kind


def _about(command: click.Command, given: dict[str, Any]) -> bool:
    """Whether the outer thing is all a command needs."""
    named = [p.name for p in command.params if isinstance(p, Arg)]
    return bool(given) and named == list(given)


def _given(command: click.Command, thing: Any) -> dict[str, Any]:
    """The thing, as what the command is about."""
    named = [p for p in command.params if isinstance(p, Arg)][-1]
    return {named.name: (thing,) if named.nargs == -1 else thing}


def _id(thing: Any) -> int | None:
    return getattr(thing, "id", None)


def _open(
    ctx: click.Context,
    frame: Frame,
    group: Group,
    ident: int,
    others: list[Any],
    trail: list[str],
    given: dict[str, Any],
) -> None:
    """One thing: its form, its details or what can be done with it, until Esc or it's gone."""
    resume, ctx.obj.at, last = None, 0, None
    command = group.commands.get(group.opens)
    while thing := next((t for t in group.browse.things(ctx) if _id(t) == ident), None):
        here = [*trail, group.browse.label(thing)]
        frame.crumbs = here
        if command is None:
            last = _choose(ctx, frame, group, thing, others, last)
            if last is None:
                return
            chosen = last
        else:
            ctx.obj.actions = [_listed(c) for c in others if _fits(c, thing)]
            try:
                about = given | _given(command, thing)
                if not _command(ctx, frame, command, about, resume) or not command.writes:
                    return
                resume = None
                continue
            except _Chosen as picked:
                resume, chosen = picked.answers, picked.command
        if isinstance(chosen, Group):
            inner = click.Context(chosen, info_name=chosen.name, parent=ctx)
            first = next(p for p in _any_command(chosen).params if isinstance(p, Arg))
            at = ctx.obj.at
            with contextlib.suppress(Back):
                _group(inner, frame, chosen, here, {first.name: thing})
            ctx.obj.at = at
        else:
            frame.crumbs = [*here, chosen.label]
            groups = [g for g in others if isinstance(g, Group) and chosen in g.commands.values()]
            owner = ctx
            for inside in groups:
                owner = click.Context(inside, info_name=inside.name, parent=ctx)
            # A form it opens is its own, without the other actions of this one.
            at, ctx.obj.at, ctx.obj.actions = ctx.obj.at, 0, ()
            _command(owner, frame, chosen, given | _given(chosen, thing))
            ctx.obj.at = at


def _any_command(group: Group) -> click.Command:
    """Every command of a group inside another starts with the thing the group is about."""
    return next(iter(group.commands.values()))


def _fits(command: Any, thing: Any) -> bool:
    """Whether a command can be used on this thing now."""
    when = getattr(command, "when", None)
    return when is None or when(thing)


def _listed(command: Any) -> ask.Choice:
    name = command.title if isinstance(command, Group) else command.label
    return ask.Choice(command, name, command.get_short_help_str(60))


def _choose(
    ctx: click.Context, frame: Frame, group: Group, thing: Any, others: list[Any], last: Any
) -> Any:
    """What to do with a thing that has no form, under its description. None for Esc."""
    frame.clear()
    group.browse.introduce(thing)
    fitting = [c for c in others if _fits(c, thing)]
    try:
        return ask.pick(
            "Choose", [_listed(c) for c in fitting], menu=True, start=last, record=False
        )
    except Back:
        return None


class _Chosen(Exception):
    """An action chosen from a form, with the form's answers to come back to."""

    def __init__(self, command: click.Command, answers: dict[str, Any]) -> None:
        super().__init__(command.name)
        self.command, self.answers = command, answers


def _command(
    parent: click.Context,
    frame: Frame,
    command: click.Command,
    given: dict[str, Any],
    resume: dict[str, Any] | None = None,
) -> bool:
    """Run a command and say whether it finished. A form that fails opens again as it was."""
    crumbs = list(frame.crumbs)
    while True:
        frame.crumbs = list(crumbs)
        frame.clear()
        ctx = command.make_context(command.name, [], parent=parent)
        ctx.params.update(given)
        ctx.obj.resume, ctx.obj.formed = resume, False
        before = len(frame.log)
        try:
            with ctx:
                command.invoke(ctx)
        except Back:
            return False
        except Action as action:
            raise _Chosen(action.command, dict(ctx.params)) from None
        except (Problem, click.ClickException) as error:
            _report(error)
            if not ctx.obj.formed:
                return False
            resume = dict(ctx.params)
            continue
        finally:
            ctx.obj.resume = None
        said = frame.said.getvalue().strip()
        if said and (len(frame.log) == before or command.shows):
            frame.clear()
            with contextlib.suppress(Back):
                ask.view(said)
        return True


def _report(error: Problem | click.ClickException) -> None:
    from rio_cli.app import report

    report(error, as_json=False)


def _printed(show: Any) -> Any:
    def side(_: Any, columns: int) -> str:
        with terminal.capture(columns) as said:
            show()
        return said.getvalue()

    return side


def _described(ctx: click.Context, kind: Any) -> Any:
    """Describe a thing, or say what a command on the same list does."""
    things = beside(ctx, kind)

    def side(value: Any, columns: int) -> str:
        if isinstance(value, click.Command):
            return textwrap.fill(value.get_short_help_str(200), columns)
        return things(value, columns) if things else ""

    return side
