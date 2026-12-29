"""``rio community``: communities, their settings, and through ``members.py`` who is in them."""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

import click

from rio_cli import dates, terminal
from rio_cli.asking import Change, ask_changes, change_of
from rio_cli.commands import Group, approve, done, show_as_typed
from rio_cli.errors import NOT_ALLOWED, Problem
from rio_cli.inputs import OneOf, Text, arg, opt
from rio_cli.members import member
from rio_cli.modes import status
from rio_cli.names import COMMUNITY
from rio_cli.search import match
from rio_cli.terminal import glyph
from rio_cli.web import CommunityName, Session

if TYPE_CHECKING:
    from pyrio.web import Community

PUBLIC, PRIVATE = "Public", "Private"
ACCESS = OneOf(
    {
        PUBLIC: "anyone can join",
        PRIVATE: "people are added, or join with a code",
    }
)
ON, OFF, NEW = "On", "Off", "New"
CODE = OneOf(
    {
        ON: "anyone with the code can join",
        OFF: "people can only be added",
        NEW: "replace it, so the old one stops working",
    }
)


@click.group(cls=Group, title="Communities", browse=COMMUNITY, opens="update")
def community() -> None:
    """Who runs game modes: settings, members and admins."""


community.add_command(member)


# --- what a community is, in words -----------------------------------------------------


def access(settings: Community) -> str:
    return PRIVATE if settings.is_private else PUBLIC


def running(session: Session, community: CommunityName) -> int:
    """How many of its game modes haven't ended."""
    return sum(m.community_id == community.id and status(m) != "ended" for m in session.modes())


def shown_access(session: Session, community: CommunityName) -> str:
    """Rio Web lists every public community, so one it leaves out is private."""
    listed = session.listed()
    if community.id in listed:
        return access(listed[community.id])
    return PRIVATE if listed else ""


def _modes(count: int) -> str:
    return f"{count} current {'mode' if count == 1 else 'modes'}"


def as_json(session: Session, community: CommunityName) -> dict[str, Any]:
    """For scripts. What you can't see is null, and so is a code that's off."""
    settings = session.settings(community)
    return {
        "id": community.id,
        "name": community.name,
        "type": settings.kind.value if settings else None,
        "access": access(settings).lower() if settings else None,
        "join_code": settings.url
        if settings and settings.is_private and community.id in session.may_see_code
        else None,
        "mode_limit": settings.tag_set_limit if settings else None,
        "description": settings.description if settings else None,
        "current_modes": running(session, community),
    }


def describe(session: Session, community: CommunityName) -> None:
    """A community at a glance, for beside a list."""
    settings, dot = session.listed().get(community.id), glyph("dot")
    print(terminal.bold(terminal.clean(community.name)))
    if settings:
        print(f"{settings.kind.value} {dot} {access(settings).lower()}")
        if settings.description:
            print("\n" + textwrap.fill(terminal.clean(settings.description), terminal.width()))
    elif known := shown_access(session, community):
        print(known)
    print("\n" + terminal.dim(_modes(running(session, community))))


# --- reading -----------------------------------------------------------------------------


@community.command("list", in_menu=False)
@arg("search", needed=False)
@opt("--all", "-a", "everything", is_flag=True, help="Include the ones with no current modes.")
@click.pass_context
def list_communities(ctx: click.Context, search: str | None, everything: bool) -> None:
    """List communities running game modes, or search them all."""
    session: Session = ctx.obj
    found = session.communities()
    if search:
        found, everything = [c for c in found if match(search, c.name)], True
    count = {c: running(session, c) for c in found}
    shown = sorted((c for c in found if everything or count[c]), key=lambda c: -count[c])
    listed = session.listed()
    if session.json:
        rows = []
        for each in shown:
            settings = listed.get(each.id)
            rows.append(
                {
                    "id": each.id,
                    "name": each.name,
                    "type": settings.kind.value if settings else None,
                    "access": shown_access(session, each).lower() or None,
                    "current_modes": count[each],
                    "description": settings.description if settings else None,
                }
            )
        terminal.print_json(rows)
        return
    if shown:
        rows = []
        for each in shown:
            settings = listed.get(each.id)
            kind, about = (settings.kind.value, settings.description) if settings else ("", "")
            rows.append([each.id, each.name, count[each], kind, shown_access(session, each), about])
        terminal.table(
            ["ID", "Name", "Current modes", "Type", "Access", "Description"],
            rows,
            right=[0, 2],
            give_up=[5, 3, 4, 0],
        )
    if hidden := len(found) - len(shown):
        others = f"{hidden} {'other has' if hidden == 1 else 'others have'} no current modes."
        terminal.note(terminal.dim(f"{others} Add --all to see them."))
    elif not shown:
        terminal.note(f"No community matches '{search}'." if search else "No communities.")
    if shown and not any(each.id in listed for each in shown):
        terminal.note(terminal.dim("Rio Web shows types and access only with an API key."))


@community.command("show", in_menu=False)
@arg("community", type=COMMUNITY, ask="Which community?")
@click.pass_context
def show(ctx: click.Context, community: CommunityName) -> None:
    """Show a community's settings and who sponsors it."""
    session: Session = ctx.obj
    settings = session.settings(community)
    with session.calling("Loading its sponsor") as rio:
        sponsor = rio.communities.sponsor(community.name)
    if session.json:
        terminal.print_json(as_json(session, community) | {"sponsor": sponsor})
        return
    rows: list[tuple[str, object]] = [("Name", community.name), ("ID", community.id)]
    if settings:
        made = settings.created_at
        rows += [
            ("Type", settings.kind.value),
            ("Access", f"{access(settings)}: {ACCESS.about[access(settings)]}"),
            ("Join code", _code(session, settings)),
            ("Mode limit", _limit(settings)),
            ("Description", settings.description or "none"),
            ("Made", dates.nice(made) if made else "unknown"),
        ]
    rows += [("Sponsor", sponsor or "none"), ("Current modes", running(session, community))]
    terminal.details(rows)
    if not settings:
        terminal.note(terminal.dim("Rio Web doesn't show you its settings."))
    show_as_typed(ctx)


def _code(session: Session, settings: Community) -> str:
    if not settings.is_private:
        return "not needed"
    if settings.url and settings.id not in session.may_see_code:
        return "on, and its admins have it"
    return settings.url or "off"


def _limit(settings: Community) -> str:
    # Rio Web only holds unofficial communities to it.
    if settings.kind.value == "Official" or settings.tag_set_limit is None:
        return "none"
    return str(settings.tag_set_limit)


# --- changing ----------------------------------------------------------------------------


@community.command("create", writes=True, label="New community")
@arg("name", type=Text(100), ask="Name")
@opt("--access", type=ACCESS, ask="Access", needed=True, help="Who can join.")
@opt("--description", type=Text(1000), ask="Description", help="What it's for.")
@opt("--join-code", is_flag=True, help="Let people join a private one with a code.")
@opt("--official", is_flag=True, help="Run by Rio. Adds every Rio account to it. Staff only.")
@click.pass_context
def create(
    ctx: click.Context,
    name: str,
    access: str,
    description: str | None,
    join_code: bool,
    official: bool,
) -> None:
    """Create a community that you sponsor and run."""
    from pyrio.web import CommunityKind

    session: Session = ctx.obj
    private = access == PRIVATE
    rows = [
        ("Access", None, f"{access}: {ACCESS.about[access]}"),
        ("Description", None, description or "none"),
    ]
    if private:
        rows.append(("Join code", None, "on" if join_code else "off"))
    if official:
        rows.append(("Official", None, "adds every Rio account as a member"))
    if not approve(ctx, f"New community: {name}", rows, question="Create it?"):
        if session.json:
            terminal.print_json({"dry_run": True, "create": name, "access": access.lower()})
        return
    unsent = False
    try:
        with session.calling("Creating it") as rio:
            rio.communities.create(
                name,
                description=description or "",
                private=private,
                global_link=join_code,
                kind=CommunityKind.OFFICIAL if official else CommunityKind.UNOFFICIAL,
            )
    except Problem as problem:
        if "send email" not in problem.message:
            if problem.code == NOT_ALLOWED and not official and not problem.hint:
                problem.hint = "Rio Web lets staff and Patreon supporters make communities."
            raise
        # It sends the email last, so the community is there.
        unsent = True
    session.changed()
    made = next((c for c in session.communities() if c.name == name), None)
    if made is None:
        raise Problem(f"Rio Web accepted {name} but doesn't list it.")
    session.made = made.id
    session.may_see_code.add(made.id)
    done(f"Created {name}" + (", but the email about it wasn't sent" if unsent else ""))
    if session.json:
        terminal.print_json(as_json(session, made))


def _code_change(ctx: click.Context, settings: Community | None) -> Change:
    want = ctx.params

    def ask_it(place: Any) -> None:
        from rio_cli import ask

        private = want["access"] == PRIVATE or (
            want["access"] is None and (settings is None or settings.is_private)
        )
        if not private:
            if terminal.frame:
                terminal.frame.flash = ("class:error", "Only a private community needs a code")
            return
        has = settings is not None and bool(settings.url)
        options = [NEW, OFF] if has else [ON] if settings else [ON, OFF]
        choices = [ask.Choice(c, c, CODE.about[c]) for c in options]
        if want["join_code"]:
            choices.append(ask.Choice(None, "Leave it as it is"))
        want["join_code"] = ask.pick(
            "Join code", choices, start=want["join_code"], record=place is None, place=place
        )

    return Change(
        "Join code",
        _code(ctx.obj, settings) if settings else "unknown",
        ask_it,
        lambda: {ON: "on", OFF: "off", NEW: "a new one"}.get(want["join_code"], ""),
    )


@community.command("update", writes=True)
@arg("community", type=COMMUNITY, ask="Which community?")
@opt("--name", type=Text(100), ask="Name", change=True, help="A new name.")
@opt("--description", type=Text(1000), ask="Description", change=True, help="What it's for.")
@opt("--access", type=ACCESS, ask="Access", change=True, help="Who can join.")
@opt("--join-code", type=CODE, change=True, help="The code a private community is joined with.")
@opt(
    "--mode-limit",
    type=click.IntRange(0, 1000),
    ask="Mode limit",
    change=True,
    help="How many current modes it can have. Staff only.",
)
@click.pass_context
def update(ctx: click.Context, community: CommunityName, **_: Any) -> None:
    """Change a community's name, description or who can join."""
    session: Session = ctx.obj
    settings = session.settings(community)
    about = (settings.description or "") if settings else None
    limit = settings.tag_set_limit if settings else None
    ask_changes(
        ctx,
        session,
        [
            change_of(ctx, "name", community.name),
            _known(change_of(ctx, "description", about), settings),
            _known(change_of(ctx, "access", access(settings) if settings else None), settings),
            _code_change(ctx, settings),
            _limit_change(ctx, settings),
        ],
    )
    want = ctx.params
    changes: list[tuple[str, str | None, str]] = []
    if want["name"] and want["name"] != community.name:
        changes.append(("Name", community.name, want["name"]))
    if want["description"] and want["description"] != about:
        before = None if about is None else about or "none"
        changes.append(("Description", before, want["description"]))
    if want["access"] and not (settings and want["access"] == access(settings)):
        changes.append(("Access", access(settings) if settings else None, want["access"]))
    code = want["join_code"]
    private = (want["access"] or (access(settings) if settings else PRIVATE)) == PRIVATE
    if code and not private:
        raise Problem("Anyone can join a public community, so it doesn't need a join code.")
    if code and not (settings and code == (ON if settings.url else OFF)):
        now = ("on" if settings.url else "off") if settings else None
        changes.append(("Join code", now, "a new one" if code == NEW else code.lower()))
    if want["mode_limit"] is not None and want["mode_limit"] != limit:
        before = str(limit) if limit is not None else None
        changes.append(("Mode limit", before, str(want["mode_limit"])))
    if not changes:
        done(f"{community.name} is already like that")
        if session.json:
            terminal.print_json(as_json(session, community))
        return
    closing = private and settings is not None and not settings.is_private
    told = list(changes)
    if closing and not code and settings.url:
        # While it's public, Rio Web lists its code to anyone signed in.
        told.append(("Join code", None, "on, and anyone could look it up while it was public"))
    if not approve(ctx, community.name, told):
        if session.json:
            rows = [{"what": w, "before": b, "after": a} for w, b, a in changes]
            terminal.print_json({"dry_run": True, "update": community.name, "changes": rows})
        return
    changed = {what for what, _, _ in changes}
    with session.calling("Saving") as rio:
        rio.communities.update(
            community.id,
            name=want["name"] if "Name" in changed else None,
            description=want["description"] if "Description" in changed else None,
            private=private if "Access" in changed else None,
            global_link=code != OFF if "Join code" in changed else None,
            active_tag_set_limit=want["mode_limit"] if "Mode limit" in changed else None,
        )
    session.changed()
    session.may_see_code.add(community.id)
    saved = next((c for c in session.communities() if c.id == community.id), community)
    _check_saved(saved, session.settings(saved), want, changed, settings)
    done(f"Updated {saved.name}")
    if session.json:
        terminal.print_json(as_json(session, saved))


def _limit_change(ctx: click.Context, settings: Community | None) -> Change:
    change = change_of(ctx, "mode_limit", settings.tag_set_limit if settings else None)
    if settings:
        change.now = _limit(settings)
    return _known(change, settings)


def _known(change: Change, settings: Community | None) -> Change:
    """Rio Web doesn't show everyone the settings of a private community."""
    if settings is None:
        change.now = "unknown"
    return change


def _check_saved(
    saved: CommunityName,
    settings: Community | None,
    want: dict[str, Any],
    changed: set[str],
    before: Community | None,
) -> None:
    """Rio Web can answer "Success" without changing anything, so compare."""
    wrong = ["name"] if "Name" in changed and saved.name != want["name"] else []
    if settings:
        code = want["join_code"]
        kept = before is not None and settings.url == before.url
        wrong += [
            what.lower()
            for what, failed in (
                ("Description", settings.description != want["description"]),
                ("Access", access(settings) != want["access"]),
                ("Join code", bool(settings.url) == (code == OFF) or (code == NEW and kept)),
                ("Mode limit", settings.tag_set_limit != want["mode_limit"]),
            )
            if what in changed and failed
        ]
    if wrong:
        raise Problem(
            f"Rio Web accepted the change but didn't save: {', '.join(wrong)}.",
            hint="Only Rio's staff can change the mode limit." if "mode limit" in wrong else None,
        )
