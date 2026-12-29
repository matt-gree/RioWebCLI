"""Asking for a command's inputs: one after another, or as a form that stays in view."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any

import click

from rio_cli import terminal
from rio_cli.errors import Back, Problem
from rio_cli.inputs import Arg, Opt, is_empty, to_text
from rio_cli.web import Session

if TYPE_CHECKING:
    from rio_cli.ask import Place


class Action(Exception):
    """Another command was chosen from a form."""

    def __init__(self, command: click.Command) -> None:
        super().__init__(command.name)
        self.command = command


def can_ask(session: Session) -> bool:
    return (
        not session.no_input
        and sys.stdin.isatty()
        and sys.stderr.isatty()
        and os.environ.get("TERM") != "dumb"
    )


def beside(ctx: click.Context, kind: Any) -> Callable[[Any, int], str] | None:
    """What the menu shows next to a list of ``kind``: each thing, described."""
    if not hasattr(kind, "describe"):
        return None
    if terminal.frame:
        kind.ready(ctx)

    def described(thing: Any, columns: int) -> str:
        if thing is None:
            return ""
        with terminal.capture(columns) as said:
            kind.describe(ctx, thing)
        return said.getvalue()

    return described


def ask_for(
    ctx: click.Context,
    param: Arg | Opt,
    *,
    optional: bool | None = None,
    before: Any = None,
    now: Any = None,
    place: Place | None = None,
) -> Any:
    """Ask for one input. ``before`` is an answer to start from, ``now`` the value it replaces.

    ``place`` is where it is on a form, which keeps the answer itself.
    """
    from rio_cli import ask

    optional = not param.needed if optional is None else optional
    question = f"{param.ask}{ask.OPTIONAL if optional else ''}"
    record = place is None
    if asker := getattr(param, "asker", None):
        return asker(ctx, question, before)
    if isinstance(param.type, click.Choice):
        about = getattr(param.type, "about", {})
        choices = [
            ask.Choice(c, str(c), "now" if c == now else about.get(c, ""))
            for c in param.type.choices
        ]
        return ask.pick(question, choices, start=before or now, record=record, place=place)
    if hasattr(param.type, "choices"):
        choices = param.type.choices(ctx)
        if optional:
            choices = [ask.Choice(None, "None"), *choices]
        side = beside(ctx, param.type)
        if param.nargs == -1:
            picked = ask.pick(
                question,
                choices,
                many=True,
                needed=param.needed,
                start=before,
                empty="There's no one to choose",
                record=record,
                place=place,
                side=side,
                more=param.type.more,
            )
            return tuple(picked)
        return ask.pick(
            question,
            choices,
            start=before,
            record=record,
            place=place,
            side=side,
            more=param.type.more,
        )

    def check(value: str) -> Any:
        try:
            result = param.type.convert(value, param, ctx)
        except click.BadParameter as error:
            raise ValueError(error.message) from None
        if must := getattr(param, "must", None):
            must(ctx, result)
        return result

    explain = getattr(param.type, "explain", None)
    start = before if before is not None else now
    return ask.text(
        question,
        check=check,
        explain=partial(explain, now=now) if explain else None,
        hint=getattr(param.type, "hint", ""),
        optional=optional,
        default=to_text(param.type, start) if start else "",
        now=(explain or str)(now) if now else "none" if now == "" else "",
        nudge=getattr(param.type, "nudge", None),
        record=record,
        place=place,
    )


# --- everything a command needs --------------------------------------------------------


def fill_in(ctx: click.Context, session: Session) -> None:
    """Ask for what the command still needs."""
    waiting = [
        param
        for param in ctx.command.params
        if getattr(param, "ask", None) and not param.change and is_empty(ctx.params[param.name])
    ]
    needed = [param for param in waiting if param.needed]
    if not needed:
        return
    waiting = [p for p in waiting if not getattr(p, "only", None) or p.only(ctx)]
    if not can_ask(session):
        names = ", ".join(p.metavar if isinstance(p, Arg) else p.opts[0] for p in needed)
        raise click.UsageError(f"Missing {names}.", ctx=ctx)
    session.asked = True
    try:
        if terminal.frame and len(waiting) > 1:
            _on_a_form(ctx, session, waiting)
        else:
            _one_by_one(ctx, waiting)
    except LookupError as error:
        raise Problem(str(error)) from None


def _one_by_one(ctx: click.Context, waiting: Sequence[Arg | Opt]) -> None:
    """Each question leaves its answer above the next, and Esc goes back to the one before."""
    from rio_cli import ask

    at, answers = 0, {}
    while at < len(waiting):
        name = waiting[at].name
        try:
            answers[name] = ctx.params[name] = ask_for(ctx, waiting[at], before=answers.get(name))
            at += 1
        except Back:
            if at == 0:
                raise
            ask.take_back()
            at -= 1
            ctx.params[waiting[at].name] = None


def _on_a_form(ctx: click.Context, session: Session, waiting: Sequence[Arg | Opt]) -> None:
    """Goes down the form opening each line in turn. Esc stops that, to move around freely."""
    from rio_cli import ask

    params, skipped = ctx.params, set()
    going = session.resume is None
    params.update(session.resume or {})
    session.formed = True
    at = 0 if going else len(waiting)

    def row(param: Arg | Opt) -> ask.Row:
        value = params[param.name]
        if (shown := getattr(param, "shown", None)) and (said := shown(ctx)):
            return ask.Row(param.ask, said)
        if not is_empty(value):
            explain = getattr(param.type, "explain", partial(to_text, param.type))
            return ask.Row(param.ask, explain(value))
        if param.name in skipped:
            return ask.Row(param.ask, "none", "class:note")
        return ask.Row(param.ask, "needed" if param.needed else "optional", "class:note")

    while True:
        rows = [row(param) for param in waiting]
        if not going:
            given = any(not is_empty(params[param.name]) for param in waiting)
            action, chosen = ask.form(
                rows,
                at=at,
                save=f"Review and {ctx.command.name}",
                leave="Leave without saving?" if given else "",
            )
            if action == "save":
                missing = [
                    i for i, p in enumerate(waiting) if p.needed and is_empty(params[p.name])
                ]
                if not missing:
                    return
                names = ", ".join(waiting[i].ask for i in missing)
                terminal.frame.flash = ("class:error", f"Still needed: {names}")
                at = missing[0]
                continue
            at = chosen
        param = waiting[at]
        try:
            answer = ask_for(
                ctx, param, before=params[param.name] or None, place=ask.Place(rows, at)
            )
        except Back:
            going = False
            continue
        params[param.name] = answer
        if is_empty(answer):
            skipped.add(param.name)
        if going:
            at += 1
            going = at < len(waiting)


# --- what an update changes --------------------------------------------------------------


@dataclass
class Change:
    """One thing an update can change: a line of its form."""

    label: str
    now: str
    ask: Callable[[Place], None]
    pending: Callable[[], str]
    """What it will be, or "" while it isn't changing."""


def change_of(ctx: click.Context, name: str, now: Any) -> Change:
    """The change made by one option, whose value is ``now``."""
    param = next(p for p in ctx.command.params if p.name == name)
    shown = getattr(param.type, "explain", partial(to_text, param.type))

    def ask_it(place: Place) -> None:
        answer = ask_for(ctx, param, optional=False, before=ctx.params[name], now=now, place=place)
        same = answer == now or (now and shown(answer) == shown(now))
        ctx.params[name] = None if same else answer

    def pending() -> str:
        given = ctx.params[name]
        return "" if given is None else shown(given)

    return Change(param.ask, (shown(now) if now else "") or "none", ask_it, pending)


def ask_changes(
    ctx: click.Context,
    session: Session,
    changes: Sequence[Change],
) -> None:
    """The thing as a form: what each part is now, and what it will be."""
    from rio_cli import ask

    options = [p for p in ctx.command.params if getattr(p, "change", False)]
    if any(not is_empty(ctx.params[p.name]) for p in options):
        return
    if not can_ask(session):
        raise click.UsageError(
            f"Say what to change: {', '.join(p.opts[0] for p in options)}.", ctx=ctx
        )
    session.asked = True
    session.formed = True
    ctx.params.update(session.resume or {})
    while True:
        rows = []
        for change in changes:
            new = change.pending()
            row = ask.Row(change.label, change.now)
            rows.append(ask.Row(change.label, new, "class:on", change.now) if new else row)
        count = sum(bool(change.pending()) for change in changes)
        action, chosen = ask.form(
            rows,
            at=session.at,
            save=f"Save {count} {'change' if count == 1 else 'changes'}" if count else "",
            actions=session.actions if terminal.frame else (),
            leave="Leave without saving?" if count else "",
        )
        if action == "save":
            return
        session.at = chosen
        if action == "action":
            raise Action(chosen)
        try:
            changes[chosen].ask(ask.Place(rows, chosen))
        except Back:
            continue
