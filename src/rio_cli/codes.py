"""``rio code``: Gecko codes and their versions.

What Rio Web allows, such as which version number comes next or who may change a code, is left
to it: its own answer is passed on. This says what a change will reach before it's made, and has
the code's name typed for the ones that reach other people's games.
"""

from __future__ import annotations

import difflib
import re
import sys
import textwrap
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import click

from rio_cli import dates, gaps, terminal
from rio_cli.asking import ask_changes, can_ask, change_of
from rio_cli.commands import Group, approve, done, show_as_typed
from rio_cli.errors import Problem
from rio_cli.inputs import CodeText, Label, OneOf, Text, Written, arg, opt
from rio_cli.modes import status
from rio_cli.names import CODE, CODE_AT, COMMUNITY
from rio_cli.search import match
from rio_cli.terminal import glyph
from rio_cli.web import CodeAt, CodeVersion, CommunityName, GeckoCode, Session

if TYPE_CHECKING:
    from rio_cli.gaps import GameMode

ON, OFF = "On", "Off"
OFFERED = OneOf({ON: "the client's Download Codes button has it", OFF: "it doesn't"})


@click.group(cls=Group, title="Gecko Codes", browse=CODE, opens="update")
def code() -> None:
    """Codes that change the game: versions, fixes and betas."""


# --- in words ------------------------------------------------------------------------------


def using(session: Session, code_id: int, major: int | None = None) -> list[GameMode]:
    """The running and upcoming modes with a code, or with one major version of it."""
    return [
        mode
        for mode in session.modes()
        if status(mode) != "ended"
        and any(c.code_id == code_id and major in (None, c.major) for c in mode.codes or ())
    ]


def count(things: Sequence[Any], what: str = "game mode") -> str:
    return f"{len(things)} {what}{'' if len(things) == 1 else 's'}"


def standing(version: CodeVersion | CodeAt) -> str:
    """What's unusual about a version's major version, if anything."""
    return "retired" if version.retired else "beta" if version.beta else ""


def as_json(session: Session, code: GeckoCode) -> dict[str, Any]:
    return {
        "id": code.id,
        "name": code.name,
        "community": {"id": code.community.id, "name": code.community.name},
        "managed_by_rio": code.by_rio,
        "in_download_list": code.offered,
        "latest_version": code.latest.version,
        "description": code.latest.description,
        "authors": code.latest.authors,
        "versions": [
            {
                "version": v.version,
                "major": v.major,
                "retired": v.retired,
                "beta": v.beta,
                "authors": v.authors,
                "description": v.description,
                "change_notes": v.notes,
                "published": v.published.astimezone(dates.EASTERN).isoformat(),
            }
            | ({"code": v.text} if v.text is not None else {})
            for v in code.versions
        ],
        "current_modes": [
            {"id": mode.id, "name": mode.name, "version": c.version}
            for mode in using(session, code.id)
            for c in mode.codes or ()
            if c.code_id == code.id
        ],
    }


def _owner(code: GeckoCode) -> str:
    return f"{code.community.name}{', managed by Rio staff' if code.by_rio else ''}"


def describe(session: Session, code: GeckoCode, version: CodeVersion | None = None) -> None:
    """A code at a glance, for beside a list: its latest version, or one major version of it."""
    latest = version or code.latest
    said = f"{latest.version} {standing(latest)}".strip()
    print(terminal.bold(terminal.clean(code.name)))
    print(f"{said} {glyph('dot')} {terminal.clean(_owner(code))}")
    print(f"By {terminal.clean(latest.authors)}")
    print("\n" + textwrap.fill(terminal.clean(latest.description), terminal.width()))
    for other in code.majors():
        if version is None and other is not latest and _in_beta(other):
            print(f"\n{other.version} is in beta")
    modes = using(session, code.id, version.major if version else None)
    print("\n" + terminal.dim(f"On {len(modes)} current {'mode' if len(modes) == 1 else 'modes'}"))


# --- reading -------------------------------------------------------------------------------


@code.command("list", in_menu=False)
@arg("search", needed=False)
@opt("--all", "-a", "everything", is_flag=True, help="Include codes with every version retired.")
@opt("--community", "-c", type=COMMUNITY, help="Only this community's.")
@click.pass_context
def list_codes(
    ctx: click.Context, search: str | None, everything: bool, community: CommunityName | None
) -> None:
    """List Gecko codes, or search their names and descriptions."""
    session: Session = ctx.obj
    found = session.codes()
    if community:
        found = [c for c in found if c.community.id == community.id]
    if search:
        hits = [(hit, c) for c in found if (hit := match(search, c.name, c.latest.description))]
        found = [c for _, c in sorted(hits, key=lambda pair: pair[0].score)]
        everything = True
    shown = [c for c in found if everything or not c.latest.retired]
    if session.json:
        terminal.print_json([as_json(session, c) for c in shown])
        return
    if shown:
        terminal.table(
            ["ID", "Name", "Version", "", "Community", "Modes", "Description"],
            [
                [
                    c.id,
                    c.name,
                    c.latest.version,
                    standing(c.latest),
                    c.community.name,
                    len(using(session, c.id)),
                    c.latest.description,
                ]
                for c in shown
            ],
            right=[0, 5],
            stretch=6,
            give_up=[4, 5, 0, 3],
        )
    if hidden := len(found) - len(shown):
        terminal.note(terminal.dim(f"{count([None] * hidden, 'retired code')}. Add --all."))
    elif not shown:
        terminal.note(f"No Gecko code matches '{search}'." if search else "No Gecko codes.")


@code.command("show", label="Versions")
@arg("code", type=CODE, ask="Which Gecko code?")
@click.pass_context
def show(ctx: click.Context, code: GeckoCode) -> None:
    """Show a code's versions and the current modes on each."""
    session: Session = ctx.obj
    if session.json:
        with session.calling("Loading it") as rio:
            code = gaps.code(rio, code.id)
        terminal.print_json(as_json(session, code))
        return
    latest = code.latest
    rows: list[tuple[str, object]] = [
        ("Name", code.name),
        ("ID", code.id),
        ("Community", _owner(code)),
        ("Latest version", f"{latest.version} {standing(latest)}".strip()),
        ("Authors", latest.authors),
        ("Description", latest.description),
        ("Download Codes", "yes" if code.offered else "no"),
    ]
    versions = [
        (
            f"{v.version} {standing(v)}".strip(),
            f"{dates.short(v.published)}: {v.notes or 'no notes'}",
        )
        for v in reversed(code.versions)
    ]
    modes = [
        (mode.name, next(c.version for c in mode.codes or () if c.code_id == code.id))
        for mode in using(session, code.id)
    ]
    if sys.stdout.isatty():
        terminal.details(rows)
        terminal.listing("Versions", versions)
        if modes:
            terminal.listing("Current modes", modes)
    else:
        said = "; ".join(f"{name} ({version})" for name, version in modes) or "none"
        terminal.details([*rows, *versions, ("Current modes", said)])
    show_as_typed(ctx)


@code.command("text", label="The code itself")
@arg("code", type=CODE, ask="Which Gecko code?")
@opt("--version", help="Such as 4.1, or 4 for its newest. The latest if left out.")
@click.pass_context
def text(ctx: click.Context, code: GeckoCode, version: str | None) -> None:
    """Print a version's Gecko code, ready to save to a file."""
    found = _version(ctx, code, version)
    with ctx.obj.calling("Loading it") as rio:
        full = gaps.code(rio, code.id)
    found = next(v for v in full.versions if v.id == found.id)
    if ctx.obj.json:
        terminal.print_json({"name": code.name, "version": found.version, "code": found.text})
    else:
        print(terminal.clean(found.text).rstrip("\n"))


@code.command("played", in_menu=False)
@arg("game", type=click.INT, ask="Which game's ID?")
@click.pass_context
def played(ctx: click.Context, game: int) -> None:
    """Show the codes a game was played with."""
    with ctx.obj.calling("Loading the game") as rio:
        found = gaps.codes_of_game(rio, game)
    if ctx.obj.json:
        terminal.print_json(found)
        return
    if rows := found["gecko_codes"]:
        terminal.table(["Name", "Version"], [[c["name"], c["version"]] for c in rows], stretch=0)
    how = {
        "Reported": "The client reported these.",
        "Served": "These are what its game mode had when it started.",
        "Assumed": "Assumed from its game mode. What it really ran wasn't kept.",
    }.get(found["source"], "Rio Web doesn't know which codes it had.")
    terminal.note(terminal.dim(how if rows or not found["source"] else "It had no Gecko codes."))


# --- which version ---------------------------------------------------------------------------


class Major(click.ParamType):
    """A major version, as ``4``, ``v4`` or any version of it, such as ``4.2``."""

    name = "major"

    def convert(self, value: Any, param: Any, ctx: Any) -> int:
        if isinstance(value, int):
            return value
        if not (number := re.fullmatch(r"v?(\d+)(\.\d+)?", value.strip())):
            self.fail(f"'{value}' isn't a version. Use one like 4.", param, ctx)
        return int(number[1])


MAJOR = Major()


def _version(ctx: click.Context, code: GeckoCode, asked: str | None) -> CodeVersion:
    if asked is None:
        return code.latest
    found = next((v for v in code.versions if v.version == asked), None)
    if found is None and "." not in asked:
        found = code.newest(MAJOR.convert(asked, None, ctx))
    if found is None:
        raise Problem(f"{code.name} has no version {asked}.", hint=_has(code))
    return found


def _has(code: GeckoCode) -> str:
    return f"It has {', '.join(v.version for v in reversed(code.versions))}."


def _pick_major(
    ctx: click.Context, code: GeckoCode, fits: Callable[[CodeVersion], bool]
) -> CodeVersion | None:
    """The major version to change: the one named, the only one it could be, or the one chosen.

    None when the one named is already like that.
    """
    if ctx.params["major"] is not None:
        found = code.newest(ctx.params["major"])
        if found is None:
            raise Problem(f"{code.name} has no version {ctx.params['major']}.", hint=_has(code))
        return found if fits(found) else None
    could = [v for v in code.majors() if fits(v)]
    if not could:
        raise Problem(f"{code.name} has no version to do that to.", hint=_has(code))
    if len(could) > 1:
        if not can_ask(ctx.obj):
            numbers = ", ".join(str(v.major) for v in could)
            raise click.UsageError(f"Say which version with --major: {numbers}.", ctx=ctx)
        from rio_cli import ask

        notes = [f"{count(using(ctx.obj, code.id, v.major))} {standing(v)}" for v in could]
        ctx.obj.asked = True
        choices = [
            ask.Choice(v, f"v{v.major}", note.strip()) for v, note in zip(could, notes, strict=True)
        ]
        could = [ask.pick("Which version?", choices)]
    ctx.params["major"] = could[0].major
    return could[0]


# --- changing --------------------------------------------------------------------------------


def _reached(session: Session, code: GeckoCode, major: int | None = None) -> list[GameMode]:
    """``using``, from modes loaded just now: a menu can have been open for hours."""
    if terminal.frame:
        session.changed()
    return using(session, code.id, major)


def _names(modes: Sequence[GameMode]) -> str:
    return ", ".join(mode.name for mode in modes) or "none"


def _send(
    ctx: click.Context, what: str, said: Callable[[dict[str, Any]], str], **body: Any
) -> None:
    session: Session = ctx.obj
    try:
        with session.calling("Saving") as rio:
            answer = gaps.change_code(rio, what, **body)
    finally:
        session.changed()
    # Most answers name the code by ``gecko_code_id``; those that return the code itself, by ``id``.
    ident = answer.get("gecko_code_id", answer.get("id"))
    session.made = ident
    message = said(answer)
    if playing := answer.get("ongoing_games"):
        message += f". {count([None] * playing, 'game')} being played now won't change"
    done(message)
    if session.json:
        reach = {key: answer[key] for key in ("game_modes", "ongoing_games") if key in answer}
        terminal.print_json(as_json(session, session.code(ident)) | reach)


def _dry(ctx: click.Context, code: str, modes: Sequence[GameMode] = (), **more: Any) -> None:
    if ctx.obj.json:
        what = {ctx.command.name: code, "game_modes": [mode.name for mode in modes]}
        terminal.print_json({"dry_run": True} | what | more)


def _ask_beta(ctx: click.Context, question: str, before: Any) -> bool:
    from rio_cli import ask

    version = ctx.params.get("version")
    if version and version != NEW and not version.endswith(".0"):
        return False
    return ask.pick(
        "Start in beta?",
        [
            ask.Choice(False, "No", "it's what people get from now on"),
            ask.Choice(True, "Yes", "only used where someone picks it"),
        ],
        start=before,
        record=terminal.frame is None,
    )


def _beta_shown(ctx: click.Context) -> str:
    beta = ctx.params["beta"]
    return "" if beta is None else "yes" if beta else "no"


@code.command("create", writes=True, label="New Gecko code")
@arg("name", type=Label(100), ask="Name")
@opt("--community", "-c", type=COMMUNITY, ask="Community", needed=True, help="Whose code it is.")
@opt("--authors", type=Label(200), ask="Authors", needed=True, help="Who made it.")
@opt("--description", type=Text(1000), ask="Description", needed=True, help="What it does.")
@opt(
    "--file",
    "-f",
    type=CodeText(),
    ask="Gecko code",
    needed=True,
    help="A file with the code, or - to pipe it in.",
)
@opt(
    "--beta",
    is_flag=True,
    default=None,
    ask="Beta",
    asker=_ask_beta,
    shown=_beta_shown,
    help="Only use it where someone picks it, until it's released.",
)
@opt("--download", type=OFFERED, help="Offer it in the client. Rio's own codes only.")
@click.pass_context
def create(
    ctx: click.Context,
    name: str,
    community: CommunityName,
    authors: str,
    description: str,
    file: Written,
    beta: bool | None,
    download: str | None,
) -> None:
    """Add a Gecko code, starting at version 1.0."""
    session: Session = ctx.obj
    session.codes()
    rows = [
        ("Community", None, community.name),
        ("Version", None, "1.0, in beta" if beta else "1.0"),
        ("Authors", None, authors),
        ("Description", None, description),
        ("Gecko code", None, file.size),
    ]
    rows += [("Download Codes", None, download)] if download else []
    if not approve(ctx, f"New Gecko code: {name}", rows, question="Create it?"):
        _dry(ctx, name)
        return
    _send(
        ctx,
        "create",
        lambda made: f"Created {made['name']} 1.0 (ID {made['id']})",
        community_name=community.name,
        name=name,
        authors=authors,
        description=description,
        code=file.text,
        beta=bool(beta),
        in_download_list=download == ON,
    )


FIX, NEW = "fix", "new"


def _numbered(code: GeckoCode, asked: str) -> str:
    """The number for ``fix`` or ``new``. Any other is Rio Web's to accept or refuse."""
    if asked == NEW:
        return f"{max(v.major for v in code.versions) + 1}.0"
    return _next(code.latest) if asked == FIX else asked


def _next(version: CodeVersion) -> str:
    return f"{version.major}.{int(version.version.partition('.')[2]) + 1}"


def _ask_version(ctx: click.Context, question: str, before: Any) -> str:
    from rio_cli import ask

    code: GeckoCode = ctx.params["code"]
    majors = sorted(code.majors(), key=lambda v: v.major != code.latest.major)
    choices = []
    for v in majors:
        reach = using(ctx.obj, code.id, v.major)
        note = f"a fix to {v.version} {standing(v)}".strip()
        choices.append(ask.Choice(_next(v), _next(v), f"{note}, for {count(reach)}"))
    new = _numbered(code, NEW)
    choices.append(ask.Choice(new, new, "plays differently. Modes only get it when switched to it"))
    return ask.pick("Version", choices, start=before, record=terminal.frame is None)


def _before(code: GeckoCode, version: str) -> CodeVersion:
    """What a new version follows, which is where Rio Web copies its details from."""
    return code.newest(MAJOR.convert(version, None, None)) or code.latest


def _kept(field: str) -> Callable[[click.Context], str]:
    def shown(ctx: click.Context) -> str:
        if given := ctx.params[field]:
            return given
        code, version = ctx.params["code"], ctx.params["version"]
        return f"same: {getattr(_before(code, _numbered(code, version)), field)}" if version else ""

    return shown


def _difference(old: str, new: str) -> str:
    lines = list(difflib.ndiff(old.upper().split("\n"), new.upper().split("\n")))
    added, removed = (sum(line.startswith(mark) for line in lines) for mark in ("+ ", "- "))
    return f"{added} added, {removed} removed"


@code.command("publish", writes=True, label="Publish a version")
@arg("code", type=CODE, ask="Which Gecko code?")
@opt(
    "--version",
    metavar="fix|new|NUMBER",
    ask="Version",
    asker=_ask_version,
    needed=True,
    help="A fix to the latest, a new major version, or a number such as 4.2.",
)
@opt(
    "--file",
    "-f",
    type=CodeText(),
    ask="Gecko code",
    needed=True,
    help="A file with the code, or - to pipe it in.",
)
@opt("--notes", type=Text(1000), ask="What changed", needed=True, help="What changed.")
@opt(
    "--beta",
    is_flag=True,
    default=None,
    ask="Beta",
    asker=_ask_beta,
    shown=_beta_shown,
    help="Start a new major version in beta.",
)
@opt(
    "--authors",
    type=Label(200),
    ask="Authors",
    shown=_kept("authors"),
    help="Who made this version, if it's someone new.",
)
@opt(
    "--description",
    type=Text(1000),
    ask="Description",
    shown=_kept("description"),
    help="What it does, if that's different now.",
)
@click.pass_context
def publish(
    ctx: click.Context,
    code: GeckoCode,
    version: str,
    file: Written,
    notes: str,
    beta: bool | None,
    authors: str | None,
    description: str | None,
) -> None:
    """Publish a new version. A fix goes live in game modes at once."""
    session: Session = ctx.obj
    number = _numbered(code, version)
    major = MAJOR.convert(number, None, ctx)
    before, fix = _before(code, number), code.newest(major) is not None
    with session.calling("Loading the version before") as rio:
        old = next(v.text or "" for v in gaps.code(rio, code.id).versions if v.id == before.id)
    modes = _reached(session, code, major) if fix else []
    rows: list[tuple[str, str | None, str]] = [
        ("Version", before.version, f"{number}, in beta" if beta else number),
        ("Lines", None, f"{file.size}: {_difference(old.strip(), file.text.strip())}"),
        ("What changed", None, notes),
    ]
    rows += [("Authors", before.authors, authors)] if authors else []
    rows += [("Description", before.description, description)] if description else []
    if modes:
        rows += [
            (f"Goes live in {len(modes)}", None, _names(modes)),
            ("Careful", None, "Two players can desync if one opened their lobby before this"),
        ]
    else:
        rows.append(("Game modes", None, "none change"))
    title = f"Publish {code.name} {number}"
    question = f"publish it to {count(modes)}" if modes else "Publish it?"
    if not approve(ctx, title, rows, question=question, retype=code.name if modes else None):
        _dry(ctx, code.name, modes, version=number)
        return
    body: dict[str, Any] = {"authors": authors, "description": description}
    if not fix:
        body["beta"] = bool(beta)
    elif beta:
        body["beta"] = True

    def said(answer: dict[str, Any]) -> str:
        live = f", live in {count(answer['game_modes'])}" if answer["game_modes"] else ""
        return f"Published {answer['name']} {answer['version']}{live}"

    _send(
        ctx,
        "publish",
        said,
        gecko_code_id=code.id,
        version=number,
        code=file.text,
        change_notes=notes,
        **{key: value for key, value in body.items() if value is not None},
    )


@code.command("update", writes=True)
@arg("code", type=CODE, ask="Which Gecko code?")
@opt("--name", type=Label(100), ask="Name", change=True, help="A new name, for every version.")
@opt("--authors", type=Label(200), ask="Authors", change=True, help="Who made a version.")
@opt("--description", type=Text(1000), ask="Description", change=True, help="What it does.")
@opt(
    "--download",
    type=OFFERED,
    ask="Download Codes",
    change=True,
    help="Offer it in the client. Rio's own codes only.",
)
@opt("--version", help="The version the authors or description are for. The latest if left out.")
@click.pass_context
def update(ctx: click.Context, code: GeckoCode, version: str | None, **_: Any) -> None:
    """Change a code's name or details. To change what it does, publish a version."""
    session: Session = ctx.obj
    about, offered = _version(ctx, code, version), ON if code.offered else OFF
    lines = [
        change_of(ctx, "name", code.name),
        change_of(ctx, "authors", about.authors),
        change_of(ctx, "description", about.description),
    ]
    if code.by_rio:
        lines.append(change_of(ctx, "download", offered))
    ask_changes(ctx, session, lines)
    want = ctx.params
    changes: list[tuple[str, str | None, str]] = []
    body: dict[str, Any] = {}
    for field, label, now in (
        ("name", "Name", code.name),
        ("authors", f"Authors of {about.version}", about.authors),
        ("description", f"Description of {about.version}", about.description),
        ("download", "Download Codes", offered),
    ):
        if want[field] and want[field] != now:
            changes.append((label, now or "none", want[field]))
            body[field] = want[field]
    if not changes:
        done(f"{code.name} is already like that")
        if session.json:
            terminal.print_json(as_json(session, code))
        return
    if not approve(ctx, code.name, changes):
        _dry(ctx, code.name, changes=[{"what": w, "before": b, "after": a} for w, b, a in changes])
        return
    if "download" in body:
        body["in_download_list"] = body.pop("download") == ON
    if body.keys() & {"authors", "description"}:
        body["version"] = about.version
    _send(ctx, "update", lambda now: f"Updated {now['name']}", gecko_code_id=code.id, **body)


def _any(fits: Callable[[CodeVersion], bool]) -> Callable[[GeckoCode], bool]:
    return lambda code: any(map(fits, code.majors()))


def _in_beta(version: CodeVersion) -> bool:
    return version.beta and not version.retired


def _released(version: CodeVersion) -> bool:
    return not version.beta and not version.retired


def _change_major(
    ctx: click.Context,
    code: GeckoCode,
    fits: Callable[[CodeVersion], bool],
    *,
    what: str,
    title: str,
    note: str,
    said: str,
    already: str,
    big: bool = False,
    **body: Any,
) -> None:
    """Change one major version. ``big`` has the code's name typed first."""
    version = _pick_major(ctx, code, fits)
    if version is None:
        done(f"{code.name} v{ctx.params['major']} is already {already}")
        if ctx.obj.json:
            terminal.print_json(as_json(ctx.obj, code))
        return
    called = f"{code.name} v{version.major}"
    modes = _reached(ctx.obj, code, version.major)
    rows = [("Newest", None, version.version), ("Current modes", None, _names(modes))]
    rows.append(("Note", None, note))
    retype = code.name if big else None
    question = f"{ctx.command.name} it" if big else "Go ahead?"
    if not approve(ctx, title.format(called), rows, question=question, retype=retype):
        _dry(ctx, code.name, modes, major=version.major)
        return
    _send(
        ctx,
        what,
        lambda _: said.format(called),
        gecko_code_id=code.id,
        major=version.major,
        **body,
    )


def major_option(command: Any) -> Any:
    return opt("--major", type=MAJOR, help="Which major version, such as 4.")(command)


@code.command("release", writes=True, label="Release a beta", when=_any(_in_beta))
@arg("code", type=CODE, ask="Which Gecko code?")
@major_option
@click.pass_context
def release(ctx: click.Context, code: GeckoCode, major: int | None) -> None:
    """Take a version out of beta."""
    _change_major(
        ctx,
        code,
        _in_beta if major is None else lambda v: v.beta,
        what="release",
        title="Release {}",
        note="People can get it without asking for it. Game modes keep the version they have",
        said="Released {}",
        already="released",
        released=True,
    )


def _newer_released(code: GeckoCode) -> bool:
    """A code with only one major version is what people get, in beta or not."""
    return any(v.major > 1 and _released(v) for v in code.majors())


@code.command("unrelease", writes=True, label="Put back in beta", when=_newer_released)
@arg("code", type=CODE, ask="Which Gecko code?")
@major_option
@click.pass_context
def unrelease(ctx: click.Context, code: GeckoCode, major: int | None) -> None:
    """Put a version back in beta, so it's only used where picked."""
    _change_major(
        ctx,
        code,
        _released if major is None else lambda v: not v.beta,
        what="release",
        title="Put {} back in beta",
        note="Only used where someone picks it. Game modes that have it keep it",
        said="{} is in beta",
        already="in beta",
        released=False,
    )


@code.command("retire", writes=True, when=_any(lambda v: not v.retired))
@arg("code", type=CODE, ask="Which Gecko code?")
@major_option
@click.pass_context
def retire(ctx: click.Context, code: GeckoCode, major: int | None) -> None:
    """Stop a version being added to game modes."""
    _change_major(
        ctx,
        code,
        lambda v: not v.retired,
        what="retire",
        title="Retire {}",
        note="It can't be added to more game modes. The ones that have it keep it",
        said="Retired {}",
        already="retired",
        big=True,
        retired=True,
    )


@code.command("bring-back", writes=True, when=_any(lambda v: v.retired))
@arg("code", type=CODE, ask="Which Gecko code?")
@major_option
@click.pass_context
def bring_back(ctx: click.Context, code: GeckoCode, major: int | None) -> None:
    """Undo retiring a version. Modes that were moved off it stay moved."""
    _change_major(
        ctx,
        code,
        lambda v: v.retired,
        what="retire",
        title="Bring back {}",
        note="It can be added to game modes again",
        said="{} can be used again",
        already="in use",
        retired=False,
    )


@code.command(
    "replace", writes=True, label="Retire and replace", when=_any(lambda v: not v.retired)
)
@arg("code", type=CODE, ask="Which Gecko code?")
@opt(
    "--with",
    "other",
    type=CODE_AT,
    ask="Replace it with",
    needed=True,
    help="A code, or NAME@MAJOR for one version, such as 'Clock@2'.",
)
@major_option
@click.pass_context
def replace(ctx: click.Context, code: GeckoCode, other: CodeAt, major: int | None) -> None:
    """Retire a version and move every current mode off it. Rio's staff only."""
    session: Session = ctx.obj

    def fits(version: CodeVersion) -> bool:
        same = other.code_id == code.id and version.major == other.major
        return not same and (major is not None or not version.retired)

    version = _pick_major(ctx, code, fits)
    if version is None:
        raise Problem("That would replace a version with itself.")
    modes = _reached(session, code, version.major)
    called, new = f"{code.name} v{version.major}", f"{other.name} {other.version}"
    rows = [
        ("Now", None, f"{code.name} {version.version}"),
        ("Instead", None, new),
        (f"Moves {len(modes)}", None, _names(modes)),
        ("Note", None, "It changes how they play at once, and bringing it back won't undo that"),
    ]
    question = f"change {count(modes)}"
    if not approve(ctx, f"Replace {called}", rows, question=question, retype=code.name):
        _dry(ctx, code.name, modes, major=version.major, to=CODE_AT.to_text(other))
        return
    _send(
        ctx,
        "retire",
        lambda now: f"Retired {called} and moved {count(now['game_modes'])} to {new}",
        gecko_code_id=code.id,
        major=version.major,
        swap_to_major=other.major,
        swap_to_code_id=other.code_id,
    )


@code.command("adopt", writes=True, label="Make it Rio's", when=lambda c: not c.by_rio)
@arg("code", type=CODE, ask="Which Gecko code?")
@opt("--download", type=OFFERED, help="Offer it in the client.")
@click.pass_context
def adopt(ctx: click.Context, code: GeckoCode, download: str | None) -> None:
    """Move a community's code to Rio. Rio's staff only."""
    modes = _reached(ctx.obj, code)
    rows = [
        ("From", None, code.community.name),
        ("Download Codes", None, download or OFF),
        ("Current modes", None, f"{_names(modes)}{'. They keep it' if modes else ''}"),
        ("Note", None, f"{code.community.name}'s admins can't change it any more"),
    ]
    title = f"Make {code.name} one of Rio's codes"
    if not approve(ctx, title, rows, question="move it to Rio", retype=code.name):
        _dry(ctx, code.name, modes)
        return
    _send(
        ctx,
        "adopt",
        lambda now: f"{now['name']} is one of Rio's codes",
        gecko_code_id=code.id,
        in_download_list=download == ON,
    )


@code.command("give", writes=True, label="Give to a community", when=lambda c: c.by_rio)
@arg("code", type=CODE, ask="Which Gecko code?")
@opt("--community", "-c", type=COMMUNITY, ask="Community", needed=True, help="Who gets it.")
@click.pass_context
def give(ctx: click.Context, code: GeckoCode, community: CommunityName) -> None:
    """Move one of Rio's codes to a community. Rio's staff only."""
    modes = _reached(ctx.obj, code)
    fixes = ", and their fixes go live in these modes" if modes else ""
    rows = [
        ("To", None, community.name),
        ("Current modes", None, _names(modes)),
        ("Note", None, f"Its admins can change the code{fixes}"),
    ]
    rows += [("Download Codes", ON, OFF)] if code.offered else []
    title, question = f"Give {code.name} to {community.name}", f"give it to {community.name}"
    if not approve(ctx, title, rows, question=question, retype=code.name):
        _dry(ctx, code.name, modes, community=community.name)
        return
    _send(
        ctx,
        "adopt",
        lambda now: f"{now['name']} belongs to {community.name}",
        gecko_code_id=code.id,
        adopted=False,
        community_name=community.name,
    )
