"""``rio tag``: the rules that game modes are made of, and Gecko codes where they're still tags.

Rio Web makes the Community and Competition tags itself, so those aren't here. It has no way to
delete a tag.
"""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

import click

from rio_cli import terminal
from rio_cli.asking import ask_changes, change_of
from rio_cli.commands import Group, approve, done, show_as_typed
from rio_cli.errors import Problem
from rio_cli.inputs import Text, arg, opt
from rio_cli.modes import status
from rio_cli.names import COMMUNITY, TAG, plain
from rio_cli.search import match
from rio_cli.terminal import glyph
from rio_cli.web import CommunityName, Session, can_go_on_a_mode

if TYPE_CHECKING:
    from pyrio.web import Tag

COMPONENT, GECKO = "Component", "Gecko Code"
KINDS = [COMPONENT, "Client Code", "Test"]
"""The types a tag can be given. Nearly all are Component."""
KIND = click.Choice([*KINDS, GECKO], case_sensitive=False)
NEW_KIND = click.Choice(KINDS, case_sensitive=False)


@click.group(cls=Group, title="Tags", browse=TAG, opens="update")
def tag() -> None:
    """The rules game modes are made of."""


@tag.command("list", in_menu=False)
@arg("search", needed=False)
@opt("--type", "kind", type=KIND, help="Only this type.")
@opt("--community", "-c", type=COMMUNITY, help="Only this community's.")
@click.pass_context
def list_tags(
    ctx: click.Context, search: str | None, kind: str | None, community: CommunityName | None
) -> None:
    """List tags, or search their names and descriptions."""
    session: Session = ctx.obj
    if kind == GECKO and session.has_codes():
        raise Problem("Gecko codes aren't tags any more.", hint="List them with: rio code list")
    found = [t for t in session.tags() if can_go_on_a_mode(t)]
    if kind:
        found = [t for t in found if t.kind.value == kind]
    if community:
        found = [t for t in found if t.community_id == community.id]
    if search:
        hits = [(hit, t) for t in found if (hit := match(search, t.name, t.description or ""))]
        found = [t for _, t in sorted(hits, key=lambda pair: pair[0].score)]
    if session.json:
        terminal.print_json([_as_json(session, t) for t in found])
    elif found:
        terminal.table(
            ["ID", "Name", "Type", "Community", "Description"],
            [
                [t.id, t.name, t.kind.value, session.community_name(t.community_id), t.description]
                for t in found
            ],
            right=[0],
            stretch=4,
            give_up=[3, 2, 0],
        )
    else:
        terminal.note(f"No tag matches '{search}'." if search else "No tags.")


@tag.command("show", label="Where it's used")
@arg("tag", type=TAG, ask="Which tag?")
@click.pass_context
def show(ctx: click.Context, tag: Tag) -> None:
    """Show what a tag does and which current modes use it."""
    session: Session = ctx.obj
    current, ended = _using(session, tag)
    if session.json:
        terminal.print_json(_as_json(session, tag) | {"current_modes": current})
        return
    terminal.details(
        [
            ("Name", tag.name),
            ("ID", tag.id),
            ("Type", tag.kind.value),
            ("Community", session.community_name(tag.community_id)),
            ("Description", tag.description or "none"),
            ("Current modes", ", ".join(current) or "none"),
            ("Ended modes", ended),
        ]
    )
    show_as_typed(ctx)


def _using(session: Session, tag: Tag) -> tuple[list[str], int]:
    """The current modes with a tag, and how many ended ones had it."""
    using = [m for m in session.modes() if any(t.id == tag.id for t in m.tags)]
    current = [m.name for m in using if status(m) != "ended"]
    return current, len(using) - len(current)


def describe(session: Session, tag: Tag) -> None:
    """A tag at a glance, for beside a list."""
    current, ended = _using(session, tag)
    where = session.community_name(tag.community_id)
    print(terminal.bold(terminal.clean(tag.name)))
    print(f"{tag.kind.value} {glyph('dot')} {terminal.clean(where)}")
    print("\n" + textwrap.fill(terminal.clean(tag.description) or "none", terminal.width()))
    count = f"{len(current)} current {'mode' if len(current) == 1 else 'modes'}"
    print("\n" + terminal.dim(f"On {count}, and {ended} ended" if ended else f"On {count}"))


def _names(modes: list[str]) -> str:
    return f"{len(modes)}: {', '.join(modes)}" if modes else "none"


@tag.command("create", writes=True, label="New tag")
@arg("name", type=Text(100), ask="Name")
@opt("--community", "-c", type=COMMUNITY, ask="Community", needed=True, help="Whose tag it is.")
@opt("--description", type=Text(1000), ask="Description", needed=True, help="The rule in full.")
@opt("--type", "kind", type=NEW_KIND, default=COMPONENT, show_default=True, help="Its type.")
@click.pass_context
def create(
    ctx: click.Context, name: str, community: CommunityName, description: str, kind: str
) -> None:
    """Add a rule that any community's game modes can use."""
    from pyrio.web import TagKind

    session: Session = ctx.obj
    rows = [("Community", None, community.name), ("Description", None, description)]
    rows += [("Type", None, kind)] if kind != COMPONENT else []
    if not approve(ctx, f"New tag: {name}", rows, question="Create it?"):
        if session.json:
            terminal.print_json({"dry_run": True, "create": name, "community": community.name})
        return
    with session.calling("Creating it") as rio:
        made = rio.tags.create(
            name, description=description, kind=TagKind(kind), community=community.name
        )
    session.changed()
    session.made = made.id
    done(f"Created {made.name} (ID {made.id})")
    if session.json:
        terminal.print_json(_as_json(session, made))


@tag.command("update", writes=True)
@arg("tag", type=TAG, ask="Which tag?")
@opt("--name", type=Text(100), ask="Name", change=True, help="A new name.")
@opt("--description", type=Text(1000), ask="Description", change=True, help="The rule in full.")
@opt("--type", "kind", type=NEW_KIND, change=True, help="Its type.")
@click.pass_context
def update(ctx: click.Context, tag: Tag, **_: Any) -> None:
    """Change a tag's name or description, in every mode that has it."""
    from pyrio.web import TagKind

    session: Session = ctx.obj
    about = tag.description or ""
    lines = [change_of(ctx, "name", tag.name), change_of(ctx, "description", about)]
    ask_changes(ctx, session, lines)
    now = {"name": tag.name, "description": about, "kind": tag.kind.value}
    changes = {
        what: ctx.params[what] for what in now if ctx.params[what] and ctx.params[what] != now[what]
    }
    if not changes:
        done(f"{tag.name} is already like that")
        if session.json:
            terminal.print_json(_as_json(session, tag))
        return
    if "kind" in changes and tag.kind.value == GECKO:
        raise Problem("A Gecko code's type can't be changed, because that deletes the code.")
    if terminal.frame:
        # The menu can have been open for a while.
        session.changed()
    current, ended = _using(session, tag)
    labels = {"name": "Name", "description": "Description", "kind": "Type"}
    rows = [(labels[what], now[what] or "none", new) for what, new in changes.items()]
    reach = [("Current modes", None, _names(current))]
    if ended:
        reach.append(("Ended modes", None, f"{ended}, which will show the change too"))
    count = "1 game mode" if len(current) == 1 else f"{len(current)} game modes"
    if not approve(
        ctx,
        tag.name,
        rows + reach,
        question=f"change it in {count}" if current else "Apply?",
        retype=tag.name if current else None,
    ):
        if session.json:
            told = [{"what": w, "before": b, "after": a} for w, b, a in rows]
            terminal.print_json(
                {"dry_run": True, "update": tag.name, "changes": told, "current_modes": current}
            )
        return
    same = "name" in changes and plain(changes["name"]) == plain(tag.name)
    hint = "It can't change only the capitals, spaces or punctuation of a name." if same else None
    with session.calling("Saving", hint=hint) as rio:
        rio.tags.update(
            tag.id,
            name=changes.get("name"),
            description=changes.get("description"),
            kind=TagKind(changes["kind"]) if "kind" in changes else None,
        )
    session.changed()
    saved = next((t for t in session.tags() if t.id == tag.id), tag)
    after = {"name": saved.name, "description": saved.description, "kind": saved.kind.value}
    # Rio Web can answer "Success" without changing anything, so compare.
    if wrong := [labels[what].lower() for what, new in changes.items() if after[what] != new]:
        raise Problem(f"Rio Web accepted the change but didn't save: {', '.join(wrong)}.")
    done(f"Updated {saved.name}")
    if session.json:
        terminal.print_json(_as_json(session, saved))


def _as_json(session: Session, tag: Tag) -> dict[str, object]:
    return {
        "id": tag.id,
        "name": tag.name,
        "type": tag.kind.value,
        "community": session.community_name(tag.community_id),
        "description": tag.description,
    }
