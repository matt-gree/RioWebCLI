"""Inputs that name something on Rio Web: a game mode, a tag, a community.

Each finds the thing by name or id, suggests names for a typo, and lists the choices for
questions and tab completion.
"""

from __future__ import annotations

import difflib
import re
import shlex
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import click
from click.shell_completion import CompletionItem

from rio_cli import dates
from rio_cli.errors import Problem
from rio_cli.web import (
    ADMIN,
    MEMBER,
    CodeAt,
    GeckoCode,
    Member,
    Person,
    Session,
    can_go_on_a_mode,
    saved_names,
)


def plain(name: str) -> str:
    """Rio Web's idea of the same name: letters and digits only, in lower case."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


class Named(click.ParamType):
    """Subclasses say what the ``things`` are; everything else is the same for all of them."""

    what = "thing"
    look_up = ""
    """The command that lists them, for when a name isn't found."""
    kept = ""
    """Where the names for tab completion are kept."""
    more = "more"
    """What a list calls the ones it leaves out."""

    def ready(self, ctx: Any) -> None:
        """Load what describing one needs. Loading while a list is drawn would write over it."""

    def things(self, ctx: Any) -> Sequence[Any]:
        raise NotImplementedError

    def label(self, thing: Any) -> str:
        return thing.name

    def note(self, thing: Any) -> str:
        return ""

    def number(self, thing: Any) -> int | None:
        return thing.id

    def convert(self, value: Any, param: Any, ctx: Any) -> Any:
        if not isinstance(value, str):
            return value
        things = self.things(ctx)
        for same in (lambda n: n == value, lambda n: plain(n) == plain(value) != ""):
            if found := [thing for thing in things if same(self.label(thing))]:
                return found[0]
        if number := re.fullmatch(r"#?(\d+)", value.strip()):
            for thing in things:
                if self.number(thing) == int(number[1]):
                    return thing
        names = {plain(self.label(thing)): self.label(thing) for thing in things}
        close = [names[key] for key in difflib.get_close_matches(plain(value), names, 3, 0.6)]
        close += [n for key, n in names.items() if plain(value) and plain(value) in key]
        close = list(dict.fromkeys(close))[:3]
        hint = f" Did you mean {' or '.join(repr(n) for n in close)}?" if close else ""
        if self.look_up:
            hint += f" Find it with: {self.look_up} {shlex.quote(value)}"
        raise click.BadParameter(f"No {self.what} called '{value}'.{hint}", ctx, param)

    def to_text(self, thing: Any) -> str:
        return self.label(thing)

    def choices(self, ctx: Any) -> list[Any]:
        from rio_cli.ask import Choice

        return [Choice(thing, self.label(thing), self.note(thing)) for thing in self.things(ctx)]

    def shell_complete(self, ctx: Any, param: Any, incomplete: str) -> list[CompletionItem]:
        names = saved_names(self.kept)
        if names is None:
            ctx.obj = ctx.obj or Session()
            try:
                names = [self.label(thing) for thing in self.things(ctx)]
            except Problem:
                return []
        start = incomplete.casefold()
        return [CompletionItem(name) for name in names if name.casefold().startswith(start)]


class Mode(Named):
    name, what, kept, look_up = "mode", "game mode", "modes", "rio mode list"
    more = "ended modes"

    def things(self, ctx: Any) -> Sequence[Any]:
        return ctx.obj.modes()

    def choices(self, ctx: Any) -> list[Any]:
        from rio_cli.modes import status

        ended = [(c, status(c.value) == "ended") for c in super().choices(ctx)]
        return [replace(c, rank=over, tucked=over) for c, over in ended]

    def note(self, thing: Any) -> str:
        from rio_cli.modes import status

        if (now := status(thing)) == "upcoming":
            return f"starts {dates.short(thing.start_time)}"
        if thing.end_time >= dates.NEVER:
            return "no end date"
        return f"{'ends' if now == 'active' else 'ended'} {dates.short(thing.end_time)}"

    def ready(self, ctx: Any) -> None:
        ctx.obj.modes()

    def describe(self, ctx: Any, thing: Any) -> None:
        from rio_cli.modes import describe

        describe(thing)


class RuleTag(Named):
    """A tag that can go on a mode."""

    name, what, kept, look_up = "tag", "tag", "tags", "rio tag list"
    more = "tags"

    def things(self, ctx: Any) -> Sequence[Any]:
        return [tag for tag in ctx.obj.tags() if can_go_on_a_mode(tag)]

    def note(self, thing: Any) -> str:
        return thing.description or ""

    def choices(self, ctx: Any) -> list[Any]:
        found = super().choices(ctx)
        return [replace(c, detail=self.detail(ctx, c.value), tucked=True) for c in found]

    def detail(self, ctx: Any, tag: Any) -> str:
        where = ctx.obj.community_name(tag.community_id)
        return f"{tag.kind.value} from {where}. {tag.description or ''}"

    def ready(self, ctx: Any) -> None:
        ctx.obj.modes()

    def describe(self, ctx: Any, thing: Any) -> None:
        from rio_cli.tags import describe

        describe(ctx.obj, thing)


class Community(Named):
    name, what, kept, look_up = "community", "community", "communities", "rio community list"
    more = "other communities"

    def things(self, ctx: Any) -> Sequence[Any]:
        return ctx.obj.communities()

    def choices(self, ctx: Any) -> list[Any]:
        """The ones running the most now come first, since a new mode is usually theirs."""
        from rio_cli.modes import status

        running = Counter(m.community_id for m in ctx.obj.modes() if status(m) != "ended")
        found = super().choices(ctx)
        for at, choice in enumerate(found):
            if count := running[choice.value.id]:
                note = f"{count} current {'mode' if count == 1 else 'modes'}"
                found[at] = replace(choice, note=note)
            else:
                found[at] = replace(choice, rank=1, tucked=True)
        return sorted(found, key=lambda choice: -running[choice.value.id])

    def ready(self, ctx: Any) -> None:
        ctx.obj.modes()
        ctx.obj.listed()

    def describe(self, ctx: Any, thing: Any) -> None:
        from rio_cli.communities import describe

        describe(ctx.obj, thing)


class Code(Named):
    """A Gecko code, whatever its version."""

    name, what, kept, look_up = "code", "Gecko code", "codes", "rio code list"
    more = "codes no current mode has"

    def things(self, ctx: Any) -> Sequence[GeckoCode]:
        return ctx.obj.codes()

    def choices(self, ctx: Any) -> list[Any]:
        """The ones on current modes. The rest turn up when searched for."""
        from rio_cli.codes import count, standing, using

        found = []
        for choice in super().choices(ctx):
            code = choice.value
            modes = using(ctx.obj, code.id)
            on = count(modes, "mode") if modes else ""
            note = ", ".join(filter(None, (standing(code.latest), on)))
            about = f"From {code.community.name}. {code.latest.description}"
            idle = not modes
            found.append(replace(choice, note=note, detail=about, rank=idle, tucked=idle))
        return found

    def ready(self, ctx: Any) -> None:
        ctx.obj.modes()
        ctx.obj.codes()

    def describe(self, ctx: Any, thing: Any) -> None:
        from rio_cli.codes import describe

        describe(ctx.obj, thing)


class CodeVersionOf(Named):
    """A Gecko code at one major version: ``NAME`` for its latest, or ``NAME@MAJOR``."""

    name, what, kept, look_up = "code", "Gecko code", "codes", "rio code list"
    more = "codes"

    def things(self, ctx: Any) -> Sequence[CodeAt]:
        return [code.at(v) for code in ctx.obj.codes() for v in code.majors() if not v.retired]

    def number(self, thing: CodeAt) -> int:
        return thing.code_id

    def note(self, thing: CodeAt) -> str:
        return "retired" if thing.retired else "beta" if thing.beta else ""

    def convert(self, value: Any, param: Any, ctx: Any) -> Any:
        if not isinstance(value, str):
            return value
        named = re.fullmatch(r"(.+)@v?(\d+)(\.\d+)?", value)
        code = CODE.convert(named[1] if named else value, param, ctx)
        found = code.newest(int(named[2])) if named else code.latest
        if found is None:
            has = ", ".join(str(v.major) for v in code.majors())
            self.fail(f"{code.name} has no version {named[2]}. It has {has}.", param, ctx)
        return code.at(found)

    def to_text(self, thing: CodeAt) -> str:
        return f"{thing.name}@{thing.major}"

    def choices(self, ctx: Any) -> list[Any]:
        return [replace(choice, tucked=True) for choice in map(self.choice, self.things(ctx))]

    def choice(self, thing: CodeAt) -> Any:
        """One in a list, with its version if the code has others."""
        from rio_cli.ask import Choice

        name = f"{thing.name} v{thing.major}" if thing.others else thing.name
        return Choice(thing, name, self.note(thing), thing.about)

    def ready(self, ctx: Any) -> None:
        CODE.ready(ctx)

    def describe(self, ctx: Any, thing: CodeAt) -> None:
        from rio_cli.codes import describe

        code = ctx.obj.code(thing.code_id)
        describe(ctx.obj, code, code.newest(thing.major))


class InCommunity(Named):
    """Someone in the community that the same command names, or who was."""

    name, what, more = "person", "one in that community", "others"

    def things(self, ctx: Any) -> Sequence[Any]:
        return ctx.obj.members(ctx.params["community"])

    def convert(self, value: Any, param: Any, ctx: Any) -> Any:
        try:
            self.things(ctx)
        except Problem:
            # Rio Web shows a private community's members only to its members, but Rio's
            # staff can still manage them.
            person = PERSON.convert(value, param, ctx)
            return Member(person.id, person.name)
        return super().convert(value, param, ctx)

    def choices(self, ctx: Any) -> list[Any]:
        """The ones the command can do something with, or everyone."""
        when = getattr(ctx.command, "when", None)
        found = [c for c in super().choices(ctx) if not when or when(c.value)]
        crowded = sum(choice.value.status == MEMBER for choice in found) > CROWD
        shown = (ADMIN,) if crowded else (ADMIN, MEMBER)
        return [
            replace(
                c, rank=c.value.status not in (ADMIN, MEMBER), tucked=c.value.status not in shown
            )
            if when is None
            else c
            for c in found
        ]

    def note(self, thing: Any) -> str:
        return thing.status

    def introduce(self, thing: Any) -> None:
        """What to say above the things that can be done with someone."""
        from rio_cli.members import introduce

        introduce(thing)


class Anyone(Named):
    """Any Rio account, by username."""

    name, what, more = "person", "Rio account", "accounts"

    def things(self, ctx: Any) -> Sequence[Any]:
        return [Person(ident, name) for ident, name in ctx.obj.people().items()]

    def choices(self, ctx: Any) -> list[Any]:
        return [replace(choice, tucked=True) for choice in super().choices(ctx)]


MODE, TAG, COMMUNITY = Mode(), RuleTag(), Community()
CODE, CODE_AT = Code(), CodeVersionOf()
IN_COMMUNITY, PERSON = InCommunity(), Anyone()
CROWD = 50
"""With more members than this, a community's list opens on its admins."""
