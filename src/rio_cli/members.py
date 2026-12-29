"""``rio community member``: who is in a community, who runs it, and their community keys."""

from __future__ import annotations

import shlex
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any

import click

from rio_cli import dates, gaps, terminal
from rio_cli.commands import Group, approve, done
from rio_cli.errors import Problem
from rio_cli.inputs import arg, opt
from rio_cli.names import COMMUNITY, IN_COMMUNITY, PERSON
from rio_cli.search import match
from rio_cli.web import (
    ADMIN,
    ASKED,
    BANNED,
    INVITED,
    MEMBER,
    CommunityName,
    Member,
    Person,
    Session,
)

if TYPE_CHECKING:
    from pyrio.web import CommunityMember

BATCH = 50
"""How many people to change in one request. Rio Web saves them one at a time."""
STATUS = click.Choice([ADMIN, MEMBER, INVITED, ASKED, BANNED], case_sensitive=False)
IN = (ADMIN, MEMBER)


@click.group(cls=Group, title="Members", browse=IN_COMMUNITY)
def member() -> None:
    """Who is in a community, who runs it, and their keys."""


# --- in words ------------------------------------------------------------------------------


def names(people: Iterable[Member | Person]) -> str:
    return ", ".join(person.name for person in people)


def count(people: Sequence[Any]) -> str:
    return "1 person" if len(people) == 1 else f"{len(people)} people"


def who(people: Sequence[Member | Person]) -> str:
    return people[0].name if len(people) == 1 else count(people)


def as_json(person: Member) -> dict[str, Any]:
    since = person.since.astimezone(dates.EASTERN).isoformat() if person.since else None
    return {"id": person.id, "name": person.name, "status": person.status or None, "since": since}


def introduce(person: Member) -> None:
    said = {
        ADMIN: "Runs this community",
        MEMBER: "Member",
        INVITED: "Invited, and hasn't joined",
        ASKED: "Asked to join, or left. Rio Web doesn't say which",
        BANNED: "Banned",
    }.get(person.status, "")
    since = f", since {dates.short(person.since)}" if person.since and person.status in IN else ""
    print(f" {terminal.bold(terminal.clean(person.name))}")
    print(f" {said}{since}\n")


@member.command("list", in_menu=False)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("search", needed=False)
@opt(
    "--all", "-a", "everything", is_flag=True, help="Include people who asked, left or are banned."
)
@opt("--status", type=STATUS, help="Only people with this status.")
@click.pass_context
def list_members(
    ctx: click.Context,
    community: CommunityName,
    search: str | None,
    everything: bool,
    status: str | None,
) -> None:
    """List a community's members, admins first."""
    session: Session = ctx.obj
    found = session.members(community)
    if status:
        found, everything = [m for m in found if m.status == status], True
    if search:
        found, everything = [m for m in found if match(search, m.name)], True
    shown = [m for m in found if everything or m.status in IN]
    if session.json:
        terminal.print_json([as_json(m) for m in shown])
        return
    if shown:
        terminal.table(
            ["ID", "Name", "Status", "Since"],
            [[m.id, m.name, m.status, dates.day(m.since) if m.since else ""] for m in shown],
            right=[0],
            give_up=[0, 3],
        )
    if hidden := len(found) - len(shown):
        terminal.note(
            terminal.dim(f"{hidden} more asked, left or are banned. Add --all to see them.")
        )
    elif not shown:
        terminal.note("No one matches." if search or status else "It has no members.")


# --- changing ------------------------------------------------------------------------------


def _can(ctx: click.Context, community: CommunityName, people: Sequence[Member]) -> None:
    """Refuse what Rio Web would skip without saying so."""
    when = getattr(ctx.command, "when", None) or (lambda _: True)
    wrong = [m for m in people if m.status and not when(m)]
    if not wrong:
        return
    said = {
        ADMIN: "an admin",
        MEMBER: "a member",
        INVITED: "invited but hasn't joined",
        ASKED: "not a member",
        BANNED: "banned",
    }
    each = ", ".join(f"{m.name} is {said[m.status]}" for m in wrong)
    hint = None
    if ctx.command.name in ("remove", "ban") and wrong[0].status == ADMIN:
        hint = f"Take that away first: {_line('remove-admin', community, wrong)}"
    elif wrong[0].status == BANNED and ctx.command.name != "ban":
        hint = f"To let them back in: {_line('unban', community, wrong[:1])}"
    elif wrong[0].status == ASKED:
        hint = f"To let them in: {_line('approve', community, wrong[:1])}"
    raise Problem(f"Nothing was changed: {each}.", hint=hint)


def _line(command: str, community: CommunityName, people: Sequence[Member]) -> str:
    return shlex.join(
        ["rio", "community", "member", command, community.name, *(m.name for m in people)]
    )


def _finish(
    ctx: click.Context, community: CommunityName, people: Sequence[Member | Person], said: str
) -> None:
    session: Session = ctx.obj
    session.changed()
    done(said)
    if session.json:
        ids = {person.id for person in people}
        try:
            now = [m for m in session.members(community) if m.id in ids]
        except Problem:
            now = [Member(person.id, person.name) for person in people]
        terminal.print_json([as_json(m) for m in now])


def _dry(ctx: click.Context, community: CommunityName, people: Sequence[Member | Person]) -> None:
    if ctx.obj.json:
        what = {ctx.command.name: [person.name for person in people]}
        terminal.print_json({"dry_run": True, "community": community.name} | what)


def _change(
    ctx: click.Context,
    community: CommunityName,
    people: Sequence[Member],
    *,
    title: str,
    note: str,
    said: str,
    send: Callable[[Any, list[str]], list[CommunityMember]],
    retype: bool = False,
) -> list[CommunityMember] | None:
    """Show it, get a yes, send it, and make sure it worked for everyone."""
    session: Session = ctx.obj
    people = list({m.id: m for m in people}.values())
    _can(ctx, community, people)
    listed = names(people[:20]) + (f" and {len(people) - 20} more" if len(people) > 20 else "")
    rows = [("Community", None, community.name), ("Who", None, listed)]
    rows += [("Note", None, note)] if note else []
    if not approve(
        ctx,
        title,
        rows,
        question="do it" if retype else "Go ahead?",
        retype=community.name if retype else None,
    ):
        _dry(ctx, community, people)
        return None
    answered: list[CommunityMember] = []
    try:
        for at in range(0, len(people), BATCH):
            with session.calling("Saving") as rio:
                answered += send(rio, [m.name for m in people[at : at + BATCH]])
    finally:
        session.changed()
    # Rio Web answers with only the people it changed.
    changed = {row.user_id for row in answered}
    if missed := [m for m in people if m.id not in changed]:
        raise Problem(f"Rio Web didn't change {names(missed)}.")
    _finish(ctx, community, people, said)
    return answered


def _bring_in(
    ctx: click.Context, community: CommunityName, people: Sequence[Member | Person], verb: str
) -> None:
    """Adding, approving and unbanning are one request to Rio Web, which it calls inviting."""
    session: Session = ctx.obj
    people = list({person.id: person for person in people}.values())
    rows = [("Community", None, community.name), ("Who", None, names(people))]
    new = [p for p in people if isinstance(p, Person)]
    if new:
        rows.append(("Email", None, "Rio Web emails them to say they've been added"))
    if not approve(ctx, verb.format(who(people)), rows, question="Go ahead?"):
        _dry(ctx, community, people)
        return
    unsent, added = [], []
    try:
        # One at a time, because Rio Web stops at the first email it can't send.
        for person in people:
            try:
                with session.calling(f"Adding {person.name}") as rio:
                    rio.communities.invite(community.name, [person.name])
            except Problem as problem:
                if "send email" not in problem.message:
                    if added:
                        problem.message += f" {names(added)} had already been added."
                    raise
                unsent.append(person)
            added.append(person)
    finally:
        session.changed()
    try:
        inside = {m.id for m in session.members(community) if m.status in IN}
    except Problem:
        inside = {person.id for person in people}
    if missed := [person for person in people if person.id not in inside]:
        raise Problem(f"Rio Web didn't add {names(missed)}.")
    said = f"{names(people) if len(people) <= 3 else count(people)} joined {community.name}"
    if unsent:
        said += f". The email to {names(unsent)} wasn't sent"
    _finish(ctx, community, people, said)


@member.command("add", writes=True, label="Add people")
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=PERSON, nargs=-1, ask="Who?")
@click.pass_context
def add(ctx: click.Context, community: CommunityName, person: tuple[Person, ...]) -> None:
    """Add people to a community. They're in at once."""
    session: Session = ctx.obj
    try:
        now = {m.id: m for m in session.members(community)}
    except Problem:
        now = {}
    standing = [now[p.id] for p in person if p.id in now]
    if banned := [m for m in standing if m.status == BANNED]:
        raise Problem(
            f"Nothing was changed: {names(banned)} {'is' if len(banned) == 1 else 'are'} banned.",
            hint=f"To let them back in: {_line('unban', community, banned)}",
        )
    if waiting := [m for m in standing if m.status == INVITED]:
        # Rio Web skips anyone it has invited before.
        raise Problem(f"{names(waiting)} was already invited, and has to join on their own.")
    coming = [now.get(p.id, p) for p in person if p.id not in now or now[p.id].status == ASKED]
    if not coming:
        done(f"{names(person)} {'is' if len(person) == 1 else 'are'} already in {community.name}")
        if session.json:
            terminal.print_json([as_json(m) for m in standing])
        return
    _bring_in(ctx, community, coming, "Add {}")


@member.command("approve", writes=True, label="Let in", when=lambda m: m.status == ASKED)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def approve_members(
    ctx: click.Context, community: CommunityName, person: tuple[Member, ...]
) -> None:
    """Let in people who asked to join, or who left."""
    _can(ctx, community, person)
    _bring_in(ctx, community, person, "Let {} in")


@member.command("make-admin", writes=True, when=lambda m: m.status == MEMBER)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def make_admin(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Let members run the community."""
    _change(
        ctx,
        community,
        person,
        title=f"Let {who(person)} run {community.name}",
        note="An admin can change its settings, members and game modes",
        said=f"{names(person)} can now run {community.name}",
        send=lambda rio, who: rio.communities.set_admins(community.name, who, admin=True),
    )


@member.command("remove-admin", writes=True, when=lambda m: m.status == ADMIN)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def remove_admin(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Make admins ordinary members."""
    left = None
    try:
        admins = {m.id for m in ctx.obj.members(community) if m.status == ADMIN}
        left = len(admins - {m.id for m in person})
    except Problem:
        pass
    _change(
        ctx,
        community,
        person,
        title=f"Take admin from {who(person)}",
        note="No one will be left to run it, except Rio's staff" if left == 0 else "",
        said=f"{names(person)} can no longer run {community.name}",
        send=lambda rio, who: rio.communities.set_admins(community.name, who, admin=False),
    )


@member.command("remove", writes=True, when=lambda m: m.status in (MEMBER, INVITED))
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def remove(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Remove members. They can be added again, or join again."""
    _change(
        ctx,
        community,
        person,
        title=f"Remove {who(person)}",
        note="Their community keys stop working",
        said=f"Removed {names(person)} from {community.name}",
        send=lambda rio, who: rio.communities.remove_members(community.name, who),
    )


@member.command("ban", writes=True, when=lambda m: m.status not in (ADMIN, BANNED))
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def ban(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Remove people and stop them joining again."""
    _change(
        ctx,
        community,
        person,
        title=f"Ban {who(person)}",
        note="They're removed, their keys stop working, and they can't join again",
        said=f"Banned {names(person)} from {community.name}",
        send=lambda rio, who: rio.communities.ban_members(community.name, who),
    )


@member.command("unban", writes=True, when=lambda m: m.status == BANNED)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def unban(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Lift a ban, which also makes them a member again."""
    _can(ctx, community, person)
    _bring_in(ctx, community, person, "Unban {} and let them back in")


def _in(person: Member) -> bool:
    return person.status in IN


def _show_keys(ctx: click.Context, people: Sequence[Member], rows: list[CommunityMember]) -> None:
    key = {row.user_id: row.key for row in rows}
    if ctx.obj.json:
        terminal.print_json([{"name": m.name, "key": key.get(m.id)} for m in people])
        return
    terminal.table(["Name", "Key"], [[m.name, key.get(m.id)] for m in people], stretch=0)


def _new_keys(
    ctx: click.Context, community: CommunityName, people: Sequence[Member], *, everyone: bool
) -> None:
    session: Session = ctx.obj
    as_data, session.json = session.json, False
    try:
        rows = _change(
            ctx,
            community,
            people,
            title=f"New community {'key' if len(people) == 1 else 'keys'} for {who(people)}",
            note="Any community key they have now stops working",
            said=f"Made {'a new key' if len(people) == 1 else 'new keys'} for {who(people)}",
            send=lambda rio, who: gaps.set_keys(rio, community.name, who, on=True),
            retype=everyone,
        )
    finally:
        session.json = as_data
    if rows is None:
        _dry(ctx, community, people)
        return
    _show_keys(ctx, people, rows)


@member.command("new-key", writes=True, label="New community key", when=_in, shows=True)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def new_key(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Give members a new community key, and show it."""
    _new_keys(ctx, community, person, everyone=False)


@member.command("revoke-key", writes=True, label="Take away community key", when=_in)
@arg("community", type=COMMUNITY, ask="Which community?")
@arg("person", type=IN_COMMUNITY, nargs=-1, ask="Who?")
@click.pass_context
def revoke_key(ctx: click.Context, community: CommunityName, person: tuple[Member, ...]) -> None:
    """Take away members' community keys."""
    _change(
        ctx,
        community,
        person,
        title=f"Take away community keys from {who(person)}",
        note="",
        said=f"{names(person)} no longer {'has' if len(person) == 1 else 'have'} a community key",
        send=lambda rio, who: gaps.set_keys(rio, community.name, who, on=False),
    )


@member.command("new-keys", writes=True, label="New keys for everyone", shows=True)
@arg("community", type=COMMUNITY, ask="Which community?")
@click.pass_context
def new_keys(ctx: click.Context, community: CommunityName) -> None:
    """Give every member a new community key, and list them."""
    # Not Rio Web's own way to do this, which also makes keys for people who were banned.
    people = [m for m in ctx.obj.members(community) if _in(m)]
    if not people:
        raise Problem(f"{community.name} has no members.")
    _new_keys(ctx, community, people, everyone=True)


@member.command("remove-everyone", writes=True)
@arg("community", type=COMMUNITY, ask="Which community?")
@click.pass_context
def remove_everyone(ctx: click.Context, community: CommunityName) -> None:
    """Remove every member who isn't an admin."""
    people = [m for m in ctx.obj.members(community) if m.status == MEMBER]
    if not people:
        raise Problem(f"{community.name} has no members to remove.")
    _change(
        ctx,
        community,
        people,
        title=f"Remove everyone but the admins: {count(people)}",
        note="Their community keys stop working",
        said=f"Removed {count(people)} from {community.name}",
        send=lambda rio, who: rio.communities.remove_members(community.name, who),
        retype=True,
    )
