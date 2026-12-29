"""``rio mode``: game modes, which Rio Web calls tag sets."""

from __future__ import annotations

import sys
import textwrap
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import click

from rio_cli import dates, gaps, terminal
from rio_cli.asking import Change, ask_changes, beside, change_of
from rio_cli.commands import Group, approve, done, show_as_typed
from rio_cli.errors import Problem
from rio_cli.inputs import Day, Text, arg, opt
from rio_cli.names import CODE_AT, COMMUNITY, MODE, TAG
from rio_cli.search import match
from rio_cli.terminal import glyph
from rio_cli.web import CodeAt, CommunityName, Session, can_go_on_a_mode

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pyrio.web import Tag

    from rio_cli.gaps import GameMode as TagSet

KIND = click.Choice(["Season", "League", "Tournament", "Custom", "Test"], case_sensitive=False)


@click.group(cls=Group, title="Game Modes", browse=MODE, opens="update")
def mode() -> None:
    """Seasons, leagues and tournaments: dates, tags and ladders."""


# --- what a mode is, in words ----------------------------------------------------------


def status(mode: TagSet) -> str:
    now = datetime.now(UTC)
    if now < mode.start_time:
        return "upcoming"
    return "active" if now <= mode.end_time else "ended"


def own_tag(mode: TagSet) -> Tag | None:
    """The tag Rio Web makes with each mode. It has the mode's name and holds its description."""
    tags = [tag for tag in mode.tags if tag.kind.value == "Competition"]
    return next((tag for tag in tags if tag.name == mode.name), None)


def community_of(mode: TagSet) -> str:
    tags = [tag for tag in mode.tags if tag.kind.value == "Community"]
    own = next((tag for tag in tags if tag.community_id == mode.community_id), None)
    return own.name if own else f"#{mode.community_id}"


def rules(mode: TagSet) -> list[Tag]:
    return sorted(filter(can_go_on_a_mode, mode.tags), key=lambda tag: tag.name.casefold())


def as_json(mode: TagSet) -> dict[str, Any]:
    """For scripts. ``end`` is null when the mode never ends."""
    tag, endless = own_tag(mode), mode.end_time >= dates.NEVER
    return {
        "id": mode.id,
        "name": mode.name,
        "type": mode.kind.value,
        "status": status(mode),
        "community": {"id": mode.community_id, "name": community_of(mode)},
        "start": mode.start_time.astimezone(dates.EASTERN).isoformat(),
        "end": None if endless else mode.end_time.astimezone(dates.EASTERN).isoformat(),
        "description": tag.description if tag else None,
        "tags": [{"id": t.id, "name": t.name, "type": t.kind.value} for t in rules(mode)],
    } | ({} if mode.codes is None else {"gecko_codes": [code_json(c) for c in mode.codes]})


def code_json(code: CodeAt) -> dict[str, Any]:
    flags = {"retired": code.retired, "beta": code.beta}
    return {"id": code.code_id, "name": code.name, "version": code.version} | flags


def plus_minus(add: Iterable[Tag], remove: Iterable[Tag]) -> str:
    return ", ".join([*(f"+ {tag.name}" for tag in add), *(f"- {tag.name}" for tag in remove)])


def pick_tags(
    ctx: click.Context, question: str, had: list[Tag], add: Sequence[Tag], remove: Sequence[Tag]
) -> tuple[list[Tag], list[Tag]]:
    """Turn tags on and off in one list, the ones it ``had`` first. Returns (added, removed)."""
    from rio_cli import ask

    ids = {tag.id for tag in had}
    on = {tag.id for tag in (*had, *add)} - {tag.id for tag in remove}

    def split(picked: list[Tag]) -> tuple[list[Tag], list[Tag]]:
        kept = {tag.id for tag in picked}
        return [t for t in picked if t.id not in ids], [t for t in had if t.id not in kept]

    choices = sorted(TAG.choices(ctx), key=lambda choice: choice.value.id not in ids)
    choices = [replace(choice, tucked=choice.value.id not in ids) for choice in choices]
    picked = ask.pick(
        question,
        choices,
        many=True,
        start=[choice.value for choice in choices if choice.value.id in on],
        empty="There are no tags",
        summary=lambda now: plus_minus(*split(now)),
        record=False,
        side=beside(ctx, TAG),
        more="more tags" if on else "tags",
    )
    return split(picked)


def _number(code: CodeAt) -> str:
    return f"{code.version}{' (retired)' if code.retired else ' (beta)' if code.beta else ''}"


def with_version(code: CodeAt) -> str:
    return f"{code.name} {_number(code)}"


def code_changes(
    had: Sequence[CodeAt], add: Sequence[CodeAt], remove: Sequence[CodeAt]
) -> list[tuple[str, CodeAt | None, CodeAt | None]]:
    """(name, before, after) for each code that changes. Adding another major version of a code
    the mode has replaces it, and removing one takes off whichever version is there."""
    has = {code.code_id: code for code in had}
    changes = [
        (code.name, has.get(code.code_id), code)
        for code in add
        if code.code_id not in has or has[code.code_id].major != code.major
    ]
    gone = {code.code_id for code in remove}
    return changes + [(code.name, code, None) for code in had if code.code_id in gone]


def codes_said(changes: Sequence[tuple[str, CodeAt | None, CodeAt | None]]) -> str:
    said = []
    for name, old, new in changes:
        if old and new:
            said.append(f"{name} v{old.major} {glyph('arrow')} v{new.major}")
        else:
            said.append(f"+ {with_version(new)}" if new else f"- {name}")
    return ", ".join(said)


def pick_codes(
    ctx: click.Context,
    question: str,
    had: Sequence[CodeAt],
    add: Sequence[CodeAt],
    remove: Sequence[CodeAt],
) -> tuple[tuple[CodeAt, ...], tuple[CodeAt, ...]]:
    """Turn Gecko codes on and off in one list. Returns (added, removed)."""
    from rio_cli import ask

    def key(code: CodeAt) -> tuple[int, int]:
        return code.code_id, code.major

    changed = {code.code_id for code in (*add, *remove)}
    on = {key(code) for code in add} | {key(c) for c in had if c.code_id not in changed}
    has = {key(code) for code in had}

    def split(picked: Sequence[CodeAt]) -> tuple[tuple[CodeAt, ...], tuple[CodeAt, ...]]:
        kept = {code.code_id for code in picked}
        added = tuple(code for code in picked if key(code) not in has)
        return added, tuple(code for code in had if code.code_id not in kept)

    choices = CODE_AT.choices(ctx)
    listed = {key(choice.value) for choice in choices}
    # A retired one can stay on a mode, but isn't there to add.
    choices += [CODE_AT.choice(c) for c in had if key(c) not in listed]
    choices = [replace(choice, tucked=key(choice.value) not in has) for choice in choices]
    choices.sort(key=lambda choice: choice.tucked)
    picked = ask.pick(
        question,
        choices,
        many=True,
        start=[choice.value for choice in choices if key(choice.value) in on],
        empty="There are no Gecko codes",
        summary=lambda now: codes_said(code_changes(had, *split(now))),
        record=False,
        side=beside(ctx, CODE_AT),
        more="more codes" if on else "codes",
        clash=lambda one, other: one.code_id == other.code_id,
    )
    return split(picked)


def describe(mode: TagSet) -> None:
    """A mode at a glance, for beside a list."""
    dot, tag = glyph("dot"), own_tag(mode)
    print(terminal.bold(terminal.clean(mode.name)))
    print(f"{mode.kind.value} {dot} {terminal.clean(community_of(mode))} {dot} {status(mode)}")
    print(f"{dates.nice(mode.start_time)} {glyph('arrow')} {dates.nice(mode.end_time)}")
    if tag and tag.description:
        print("\n" + textwrap.fill(terminal.clean(tag.description), terminal.width()))
    count = len(rules(mode))
    said = f"{count} {'tag' if count == 1 else 'tags'}"
    if mode.codes is not None:
        count = len(mode.codes)
        said += f", {count} Gecko {'code' if count == 1 else 'codes'}"
    print("\n" + terminal.dim(said))


# --- reading ------------------------------------------------------------------------------


@mode.command("list", in_menu=False)
@arg("search", needed=False)
@opt("--all", "-a", "everything", is_flag=True, help="Include the ones that have ended.")
@opt("--community", "-c", type=COMMUNITY, help="Only this community's.")
@click.pass_context
def list_modes(
    ctx: click.Context, search: str | None, everything: bool, community: CommunityName | None
) -> None:
    """List current game modes, or search them all."""
    session: Session = ctx.obj
    modes = session.modes()
    if community:
        modes = [mode for mode in modes if mode.community_id == community.id]
    if search:
        modes, everything = [m for m in modes if match(search, m.name)], True
    shown = [mode for mode in modes if everything or status(mode) != "ended"]
    if session.json:
        terminal.print_json([as_json(mode) for mode in shown])
        return
    if shown:
        terminal.table(
            ["ID", "Name", "Type", "Community", "Status", "Start", "End"],
            [
                [
                    mode.id,
                    mode.name,
                    mode.kind.value,
                    community_of(mode),
                    status(mode),
                    dates.day(mode.start_time),
                    dates.day(mode.end_time),
                ]
                for mode in shown
            ],
            right=[0],
            give_up=[5, 2, 3, 4, 6],
        )
    if hidden := len(modes) - len(shown):
        ended = f"{hidden} ended {'mode' if hidden == 1 else 'modes'}."
        terminal.note(terminal.dim(f"{ended} Add --all to see them."))
    elif not shown:
        terminal.note(f"No game mode matches '{search}'." if search else "No game modes.")


@mode.command("show", in_menu=False)
@arg("mode", type=MODE, ask="Which game mode?")
@click.pass_context
def show(ctx: click.Context, mode: TagSet) -> None:
    """Show a game mode's dates, description, tags and Gecko codes."""
    if ctx.obj.json:
        terminal.print_json(as_json(mode))
        return
    tag = own_tag(mode)
    tags = [t for t in rules(mode) if t.kind.value != "Gecko Code"]
    if mode.codes is None:
        codes = [(t.name, t.description or "") for t in rules(mode) if t not in tags]
    else:
        about = {c.id: c.latest.description for c in ctx.obj.codes()} if mode.codes else {}
        codes = [(with_version(c), about.get(c.code_id, "")) for c in mode.codes]
    rows = [
        ("Name", mode.name),
        ("ID", mode.id),
        ("Type", mode.kind.value),
        ("Community", community_of(mode)),
        ("Status", status(mode)),
        ("Start", dates.full(mode.start_time)),
        ("End", dates.full(mode.end_time)),
        ("Description", (tag.description if tag else None) or "none"),
    ]
    groups = [("Tags", [(t.name, t.description or "") for t in tags]), ("Gecko codes", codes)]
    if sys.stdout.isatty():
        terminal.details(rows)
        for title, found in groups:
            if found:
                terminal.listing(f"{title} ({len(found)})", found)
    else:
        names = [(title, ", ".join(name for name, _ in found) or "none") for title, found in groups]
        terminal.details(rows + names)
    show_as_typed(ctx)


@mode.command("ladder")
@arg("mode", type=MODE, ask="Which game mode?")
@opt("--top", "-n", type=click.IntRange(min=1), help="Only the first N players.")
@click.pass_context
def ladder(ctx: click.Context, mode: TagSet, top: int | None) -> None:
    """Show a game mode's ladder."""
    session: Session = ctx.obj
    with session.calling("Loading the ladder") as rio:
        rows = rio.tag_sets.ladder(mode.name)
    rows = list(enumerate(rows, 1))[:top]
    if session.json:
        terminal.print_json(
            [
                {
                    "rank": rank,
                    "user": row.user,
                    "rating": row.rating,
                    "wins": row.wins,
                    "losses": row.losses,
                    "ties": row.ties,
                }
                for rank, row in rows
            ]
        )
        return
    if not rows:
        terminal.note(f"No one has played a rated game in {terminal.clean(mode.name)}.")
        return
    terminal.table(
        ["#", "Player", "Rating", "W", "L", "T"],
        [[rank, r.user, r.rating, r.wins, r.losses, r.ties] for rank, r in rows],
        right=[0, 2, 3, 4, 5],
        give_up=[5],
    )
    show_as_typed(ctx)


# --- changing --------------------------------------------------------------------------------


def _check_dates(start: datetime, end: datetime) -> None:
    if end < start:
        raise Problem(f"It would end ({dates.day(end)}) before it starts ({dates.day(start)}).")


def _start_fits(ctx: click.Context, start: datetime) -> None:
    end = ctx.params["end"] or getattr(ctx.params.get("mode"), "end_time", None)
    if end and end < start:
        raise ValueError(f"That's after the last day, {dates.nice(end)}.")


def _end_fits(ctx: click.Context, end: datetime) -> None:
    start = ctx.params["start"] or getattr(ctx.params.get("mode"), "start_time", None)
    if start and end < start:
        raise ValueError(f"That's before the first day, {dates.nice(start)}.")


def _reload(session: Session, ident: int) -> TagSet:
    session.changed()
    with session.calling("Checking the result") as rio:
        return gaps.mode(rio, ident)


def _ask_new_tags(ctx: click.Context, question: str, before: Any) -> tuple[Tag, ...]:
    from rio_cli import ask

    source = ctx.params["copy_from"]
    copied = rules(source) if source else []
    add, remove = pick_tags(ctx, question, copied, before or (), ctx.params["remove_tag"] or ())
    ctx.params["remove_tag"] = tuple(remove)
    if terminal.frame is None:
        ask.answered(question, _tags_on(copied, add, remove))
    return tuple(add)


def _new_tags(ctx: click.Context) -> str:
    source = ctx.params["copy_from"]
    copied, add = rules(source) if source else [], ctx.params["tags"] or ()
    return _tags_on(copied, add, ctx.params["remove_tag"] or ()) if copied or add else ""


def _tags_on(had: Sequence[Tag], add: Sequence[Tag], remove: Sequence[Tag]) -> str:
    ids = {tag.id for tag in had}
    remove = [tag for tag in remove if tag.id in ids]
    changed = plus_minus(add, remove)
    count = f"{len(had) + len(add) - len(remove)} on"
    return f"{count}: {changed}" if changed else count


def _ask_new_codes(ctx: click.Context, question: str, before: Any) -> tuple[CodeAt, ...]:
    from rio_cli import ask

    copied = _copied_codes(ctx)
    add, remove = pick_codes(ctx, question, copied, before or (), ctx.params["remove_code"] or ())
    ctx.params["remove_code"] = remove
    if terminal.frame is None:
        ask.answered(question, _codes_on(copied, add, remove))
    return add


def _copied_codes(ctx: click.Context) -> tuple[CodeAt, ...]:
    source = ctx.params["copy_from"]
    return (source.codes or ()) if source else ()


def _new_codes(ctx: click.Context) -> str:
    copied, add = _copied_codes(ctx), ctx.params["codes"] or ()
    return _codes_on(copied, add, ctx.params["remove_code"] or ()) if copied or add else ""


def _codes_on(had: Sequence[CodeAt], add: Sequence[CodeAt], remove: Sequence[CodeAt]) -> str:
    changes = code_changes(had, add, remove)
    count = f"{len(_after(had, changes))} on"
    return f"{count}: {codes_said(changes)}" if changes else count


def _after(
    had: Sequence[CodeAt], changes: Sequence[tuple[str, CodeAt | None, CodeAt | None]]
) -> list[CodeAt]:
    """The codes a mode has once these are made."""
    gone = {old.code_id for _, old, _ in changes if old}
    return [c for c in had if c.code_id not in gone] + [new for _, _, new in changes if new]


def _no_code_twice(add: Sequence[CodeAt], remove: Sequence[CodeAt]) -> None:
    ids = [code.code_id for code in (*add, *remove)]
    if twice := {code.name for code in (*add, *remove) if ids.count(code.code_id) > 1}:
        raise Problem(f"{', '.join(sorted(twice))} is there twice. A mode has one version of it.")


@mode.command("create", writes=True, label="New game mode")
@arg("name", type=Text(100), ask="Name")
@opt("--community", "-c", type=COMMUNITY, ask="Community", needed=True, help="Who runs it.")
@opt("--type", "kind", type=KIND, ask="Type", needed=True, help="What kind of mode.")
@opt(
    "--start",
    type=Day(),
    ask="First day",
    must=_start_fits,
    needed=True,
    help="First day, Eastern time.",
)
@opt(
    "--end",
    type=Day(end_of_day=True),
    ask="Last day",
    must=_end_fits,
    needed=True,
    help="Last day, to 11:59 PM.",
)
@opt("--description", type=Text(1000), ask="Description", help="What it's for.")
@opt(
    "--copy-from",
    type=MODE,
    ask="Copy tags from",
    help="A mode whose tags and Gecko codes to start with.",
)
@opt(
    "--tag",
    "tags",
    type=TAG,
    multiple=True,
    ask="Tags",
    asker=_ask_new_tags,
    shown=_new_tags,
    help="A tag to add. Repeatable.",
)
@opt("--remove-tag", type=TAG, multiple=True, help="A copied tag to leave out. Repeatable.")
@opt(
    "--code",
    "codes",
    type=CODE_AT,
    multiple=True,
    ask="Gecko codes",
    asker=_ask_new_codes,
    shown=_new_codes,
    only=lambda ctx: ctx.obj.has_codes(),
    help="A Gecko code to add, or NAME@MAJOR for one version. Repeatable.",
)
@opt("--remove-code", type=CODE_AT, multiple=True, help="A copied code to leave out. Repeatable.")
@click.pass_context
def create(
    ctx: click.Context,
    name: str,
    community: CommunityName,
    kind: str,
    start: datetime,
    end: datetime,
    description: str | None,
    copy_from: TagSet | None,
    tags: tuple[Tag, ...],
    remove_tag: tuple[Tag, ...],
    codes: tuple[CodeAt, ...],
    remove_code: tuple[CodeAt, ...],
) -> None:
    """Create a game mode."""
    from pyrio.web import TagSetKind

    session: Session = ctx.obj
    _check_dates(start, end)
    copied = rules(copy_from) if copy_from else []
    left_out = {tag.id for tag in remove_tag}
    added = [tag for tag in tags if tag.id not in left_out | {tag.id for tag in copied}]
    names = [tag.name for tag in (*copied, *added) if tag.id not in left_out]
    _no_code_twice(codes, remove_code)
    had = _copied_codes(ctx)
    code_edits = code_changes(had, codes, remove_code)
    with_codes = [with_version(code) for code in _after(had, code_edits)]
    rows = [
        ("Community", None, community.name),
        ("Type", None, kind),
        ("Start", None, dates.full(start)),
        ("End", None, dates.full(end)),
        ("Description", None, description or "none"),
        (f"Tags ({len(names)})", None, ", ".join(names) or "none"),
    ]
    if with_codes:
        rows.append((f"Gecko codes ({len(with_codes)})", None, ", ".join(with_codes)))
    if not approve(ctx, f"New game mode: {name}", rows, question="Create it?"):
        if session.json:
            what = {"create": name, "tags": names, "gecko_codes": with_codes}
            terminal.print_json({"dry_run": True} | what)
        return
    # Rio Web won't put a retired version on a new mode, even a copied one.
    retired = [c.name for c in _after(had, code_edits) if c.retired]
    hint = f"Take it off the new mode, or pick another version: {', '.join(retired)}"
    with session.calling("Creating it", hint=hint if retired else None) as rio:
        # Rio Web does the copying. Sending the copied tags' ids instead would add each Gecko
        # code at its newest version, not the version the other mode has.
        made = gaps.create_mode(
            rio,
            name=name,
            description=description or "",
            kind=TagSetKind(kind),
            community=community.name,
            start_time=start,
            end_time=end,
            tag_ids=[tag.id for tag in added] or None,
            copy_tags_from=copy_from.id if copy_from else None,
            leave_out=[tag.id for tag in copied if tag.id in left_out],
            add_codes=[new for _, _, new in code_edits if new],
            remove_codes=[old.code_id for _, old, new in code_edits if old and not new],
        )
    made = _reload(session, made.id)
    session.made = made.id
    done(f"Created {made.name} (ID {made.id})")
    if session.json:
        terminal.print_json(as_json(made))


def _tag_change(ctx: click.Context, mode: TagSet) -> Change:
    had, want = rules(mode), ctx.params

    def ask_it(_: Any) -> None:
        add, remove = pick_tags(ctx, "Tags", had, want["add_tag"] or (), want["remove_tag"] or ())
        want["add_tag"], want["remove_tag"] = tuple(add), tuple(remove)

    return Change(
        "Tags",
        f"{len(had)} on",
        ask_it,
        lambda: plus_minus(want["add_tag"] or (), want["remove_tag"] or ()),
    )


def _code_change(ctx: click.Context, mode: TagSet) -> Change:
    had, want = mode.codes or (), ctx.params

    def ask_it(_: Any) -> None:
        want["add_code"], want["remove_code"] = pick_codes(
            ctx, "Gecko codes", had, want["add_code"] or (), want["remove_code"] or ()
        )

    return Change(
        "Gecko codes",
        f"{len(had)} on",
        ask_it,
        lambda: codes_said(code_changes(had, want["add_code"] or (), want["remove_code"] or ())),
    )


@mode.command("update", writes=True)
@arg("mode", type=MODE, ask="Which game mode?")
@opt("--name", type=Text(100), ask="Name", change=True, help="A new name.")
@opt("--description", type=Text(1000), ask="Description", change=True, help="What it's for.")
@opt("--type", "kind", type=KIND, ask="Type", change=True, help="What kind of mode.")
@opt(
    "--start",
    type=Day(),
    ask="First day",
    must=_start_fits,
    change=True,
    help="First day, Eastern time.",
)
@opt(
    "--end",
    type=Day(end_of_day=True),
    ask="Last day",
    must=_end_fits,
    change=True,
    help="Last day, to 11:59 PM.",
)
@opt("--add-tag", type=TAG, multiple=True, change=True, help="A tag to put on. Repeatable.")
@opt("--remove-tag", type=TAG, multiple=True, change=True, help="A tag to take off. Repeatable.")
@opt(
    "--add-code",
    type=CODE_AT,
    multiple=True,
    change=True,
    help="A Gecko code to put on, or NAME@MAJOR to switch versions. Repeatable.",
)
@opt("--remove-code", type=CODE_AT, multiple=True, change=True, help="One to take off. Repeatable.")
@click.pass_context
def update(ctx: click.Context, mode: TagSet, **_: Any) -> None:
    """Change a game mode's name, dates, description, tags or Gecko codes."""
    from pyrio.web import TagSetKind

    session: Session = ctx.obj
    tag = own_tag(mode)
    about = (tag.description if tag else None) or ""
    ask_changes(
        ctx,
        session,
        [
            change_of(ctx, "name", mode.name),
            change_of(ctx, "description", about),
            change_of(ctx, "kind", mode.kind.value),
            change_of(ctx, "start", mode.start_time),
            change_of(ctx, "end", mode.end_time),
            _tag_change(ctx, mode),
            *([_code_change(ctx, mode)] if mode.codes is not None else []),
        ],
    )
    want = ctx.params
    has = {t.id for t in mode.tags}
    add = [t for t in want["add_tag"] or () if t.id not in has]
    remove = [t for t in want["remove_tag"] or () if t.id in has]
    if both := {t.id for t in want["add_tag"] or ()} & {t.id for t in want["remove_tag"] or ()}:
        names = ", ".join(t.name for t in want["add_tag"] if t.id in both)
        raise Problem(f"Can't both add and remove {names}.")
    _no_code_twice(want["add_code"] or (), want["remove_code"] or ())
    codes = code_changes(mode.codes or (), want["add_code"] or (), want["remove_code"] or ())
    _check_dates(want["start"] or mode.start_time, want["end"] or mode.end_time)

    changes: list[tuple[str, str | None, str]] = []
    if want["name"] and want["name"] != mode.name:
        changes.append(("Name", mode.name, want["name"]))
    if want["description"] and want["description"] != about:
        if tag is None:
            raise Problem("This mode has no tag of its own, which is where a description goes.")
        changes.append(("Description", about or "none", want["description"]))
    if want["kind"] and want["kind"] != mode.kind.value:
        changes.append(("Type", mode.kind.value, want["kind"]))
    if want["start"] and dates.full(want["start"]) != dates.full(mode.start_time):
        changes.append(("Start", dates.full(mode.start_time), dates.full(want["start"])))
    if want["end"] and dates.full(want["end"]) != dates.full(mode.end_time):
        changes.append(("End", dates.full(mode.end_time), dates.full(want["end"])))
    changes += [("Add tag", None, t.name) for t in add]
    changes += [("Remove tag", None, t.name) for t in remove]
    for name, old, new in codes:
        if old and new:
            changes.append((name, _number(old), _number(new)))
        else:
            changes.append(
                ("Add code", None, with_version(new)) if new else ("Remove code", None, name)
            )
    if not changes:
        done(f"{mode.name} is already like that")
        if session.json:
            terminal.print_json(as_json(mode))
        return
    # Players get other codes from their next lobby on, so a running mode takes more than a "y".
    live = bool(codes) and status(mode) == "active"
    noted = [("Careful", None, "People are playing this mode. Its codes change at once")]
    if not approve(
        ctx,
        mode.name,
        changes + (noted if live else []),
        question="change a running mode" if live else "Apply?",
        retype=mode.name if live else None,
    ):
        if session.json:
            rows = [{"what": w, "before": b, "after": a} for w, b, a in changes]
            terminal.print_json({"dry_run": True, "update": mode.name, "changes": rows})
        return

    described = [change for change in changes if change[0] == "Description"]
    if len(changes) > len(described):
        with session.calling("Saving") as rio:
            gaps.update_mode(
                rio,
                mode.id,
                add_codes=[new for _, _, new in codes if new],
                remove_codes=[old.code_id for _, old, new in codes if old and not new],
                name=want["name"],
                kind=TagSetKind(want["kind"]) if want["kind"] else None,
                start_time=want["start"],
                end_time=want["end"],
                add_tag_ids=[t.id for t in add] or None,
                remove_tag_ids=[t.id for t in remove] or None,
            )
    if described:
        with session.calling("Saving the description") as rio:
            rio.tags.update(tag.id, description=want["description"])
    saved = _reload(session, mode.id)
    _check_saved(saved, want, add, remove, _after(mode.codes or (), codes))
    done(f"Updated {saved.name}")
    if session.json:
        terminal.print_json(as_json(saved))


def _check_saved(
    saved: TagSet, want: dict[str, Any], add: list[Tag], remove: list[Tag], codes: list[CodeAt]
) -> None:
    """Rio Web can answer "Success" without changing anything, so compare."""
    has, tag = {t.id for t in saved.tags}, own_tag(saved)
    wrong = [
        what
        for what, asked, now in (
            ("name", want["name"], saved.name),
            ("type", want["kind"], saved.kind.value),
            ("start", want["start"], saved.start_time),
            ("end", want["end"], saved.end_time),
            ("description", want["description"], tag.description if tag else None),
        )
        if asked and asked != now
    ]
    wrong += [f"tag {t.name}" for t in add if t.id not in has]
    wrong += [f"tag {t.name}" for t in remove if t.id in has]
    if saved.codes is not None:
        asked, now = ({(c.name, c.major) for c in each} for each in (codes, saved.codes))
        wrong += [f"code {name}" for name in sorted({name for name, _ in asked ^ now})]
    if wrong:
        raise Problem(f"Rio Web accepted the change but didn't save: {', '.join(wrong)}.")


@mode.command("delete", writes=True)
@arg("mode", type=MODE, ask="Which game mode?")
@click.pass_context
def delete(ctx: click.Context, mode: TagSet) -> None:
    """Delete a game mode no one has played."""
    session: Session = ctx.obj
    rows = [("Community", None, community_of(mode)), ("End", None, dates.full(mode.end_time))]
    title = f"Delete {mode.name}. This can't be undone."
    if not approve(ctx, title, rows, question="delete it", retype=mode.name):
        if session.json:
            terminal.print_json({"dry_run": True, "delete": as_json(mode)})
        return
    with session.calling("Deleting it") as rio:
        rio.tag_sets.delete(mode.name)
    session.changed()
    done(f"Deleted {mode.name}")
    if session.json:
        terminal.print_json({"deleted": as_json(mode)})
