"""``rio mod``: what Rio's staff can do to accounts and games."""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

import click

from rio_cli import dates, terminal
from rio_cli.asking import can_ask
from rio_cli.commands import Group, approve, done, show_as_typed
from rio_cli.errors import Problem
from rio_cli.inputs import arg, typed_path
from rio_cli.keys import NO_KEYS_YET, sign_in
from rio_cli.names import PERSON
from rio_cli.web import Person, Session, uses_rio_key

if TYPE_CHECKING:
    from pyrio import Game

BANNED = "Banned"
"""The user group whose members can't play online."""
STAFF_ONLY = "On this Rio Web, that can mean you aren't one of Rio's staff."


@click.group(cls=Group, title="Mod Functions")
def mod() -> None:
    """For Rio's staff: bans, and adding or deleting a game."""


# --- bans ------------------------------------------------------------------------------------


def _set_ban(ctx: click.Context, person: Person, *, banned: bool) -> None:
    session: Session = ctx.obj
    old = uses_rio_key()
    if not old and not session.dry_run and not can_ask(session):
        # Rio Web takes no key for this, so that a leaked one can't change who has what power.
        raise click.UsageError("This asks you to sign in, so it needs a terminal.", ctx=ctx)
    verb = "Ban" if banned else "Unban"
    note = "They can't play online" if banned else "They can play online again"
    if not approve(
        ctx,
        f"{verb} {person.name}",
        [("What it does", None, note)]
        + ([] if old else [("Sign in", None, "you'll be asked to, next")]),
        question="ban them" if banned else "Go ahead?",
        retype=person.name if banned else None,
        key=old,
    ):
        if session.json:
            terminal.print_json({"dry_run": True, ctx.command.name: person.name})
        return
    try:
        if not old:
            sign_in(session)
        with session.calling("Saving", hint=STAFF_ONLY if old else NO_KEYS_YET) as rio:
            already = rio.users.is_in_group(person.name, BANNED) == banned
            if not already and old:
                from rio_cli import rio_key

                rio_key.set_group(rio, person.name, BANNED, member=banned)
            elif not already:
                change = rio.users.add_to_group if banned else rio.users.remove_from_group
                change(person.name, BANNED)
    finally:
        session.sign_out()
    if already:
        done(f"{person.name} {'is already' if banned else 'is not'} banned")
    else:
        done(f"{'Banned' if banned else 'Unbanned'} {person.name}")
    if session.json:
        terminal.print_json({"id": person.id, "name": person.name, "banned": banned})


@mod.command("ban", writes=True, label="Ban a player")
@arg("person", type=PERSON, ask="Who?")
@click.pass_context
def ban(ctx: click.Context, person: Person) -> None:
    """Stop a player from playing online."""
    _set_ban(ctx, person, banned=True)


@mod.command("unban", writes=True, label="Unban a player")
@arg("person", type=PERSON, ask="Who?")
@click.pass_context
def unban(ctx: click.Context, person: Person) -> None:
    """Let a banned player play online again."""
    _set_ban(ctx, person, banned=False)


@mod.command("check", label="Check a player")
@arg("person", type=PERSON, ask="Who?")
@click.pass_context
def check(ctx: click.Context, person: Person) -> None:
    """Show whether a player is banned."""
    session: Session = ctx.obj
    session.need_key()
    with session.calling("Checking") as rio:
        banned = rio.users.is_in_group(person.name, BANNED)
    if session.json:
        terminal.print_json({"id": person.id, "name": person.name, "banned": banned})
        return
    print(f"{terminal.clean(person.name)} is {'' if banned else 'not '}banned")
    show_as_typed(ctx)


@mod.command("banned", label="Banned players")
@click.pass_context
def list_banned(ctx: click.Context) -> None:
    """List the players who are banned."""
    session: Session = ctx.obj
    session.need_key()
    with session.calling(
        "Loading them",
        hint="This Rio Web can't list them until it's updated." if uses_rio_key() else None,
    ) as rio:
        names = sorted(rio.users.group_members(BANNED), key=str.casefold)
    if session.json:
        terminal.print_json(names)
    elif names:
        for name in names:
            print(terminal.clean(name))
    else:
        terminal.note("No one is banned.")


# --- games -------------------------------------------------------------------------------------


class GameId(click.ParamType):
    name = "id"
    hint = "the number in the game's stat file"

    def convert(self, value: Any, param: Any, ctx: Any) -> int:
        if isinstance(value, int):
            return value
        # Stat files write it with commas.
        digits = value.strip().replace(",", "")
        if not re.fullmatch(r"\d+", digits, re.ASCII):
            self.fail("A game's ID is a number, such as 4075106891.", param, ctx)
        return int(digits)


class StatFile(click.ParamType):
    """A game's stat file, read by pyrio."""

    name = "file"
    hint = "type a stat file's path, or drag the file here"

    def convert(self, value: Any, param: Any, ctx: Any) -> Game:
        from pyrio import Game, StatFileError, read_game

        if isinstance(value, Game):
            return value
        path = typed_path(value)
        if not path.is_file():
            self.fail(f"There's no file at {path}.", param, ctx)
        ctx.meta["stat file"] = str(path)
        try:
            return read_game(path)
        except (StatFileError, OSError) as error:
            self.fail(f"That isn't a stat file rio can read: {error}", param, ctx)

    def to_text(self, value: Game) -> str:
        return click.get_current_context().meta.get("stat file", "")


@mod.command("delete-game", writes=True, label="Delete a game")
@arg("game", type=GameId(), ask="Game ID")
@click.pass_context
def delete_game(ctx: click.Context, game: int) -> None:
    """Delete a game and its stats, for good."""
    session: Session = ctx.obj
    rows = [
        ("Deletes", None, "the game, its stats and its place in the ladder's history"),
        ("Ratings", None, "stay as the game left them"),
        ("Careful", None, "this can't be undone"),
    ]
    if not approve(
        ctx, f"Delete game {game}", rows, question="delete it", retype=str(game), typing="game's ID"
    ):
        if session.json:
            terminal.print_json({"dry_run": True, "delete": game})
        return
    with session.calling(
        "Deleting it", hint="Is there a game with that ID, and are you one of Rio's staff?"
    ) as rio:
        rio.delete_game(game)
    done(f"Deleted game {game}")
    if session.json:
        terminal.print_json({"deleted": game})


@mod.command("submit-game", writes=True, label="Submit a game")
@arg("file", type=StatFile(), ask="Stat file")
@click.pass_context
def submit_game(ctx: click.Context, file: Game) -> None:
    """Add a game to its mode's ladder, from its stat file."""
    session: Session = ctx.obj
    mode = next((m for m in session.modes() if m.id == file.tag_set_id), None)
    if mode is None:
        raise Problem(
            f"There's no game mode with the file's ID, {file.tag_set_id}."
            if file.tag_set_id
            else "That game wasn't played in a game mode, so there's no ladder to add it to."
        )
    if file.away.score == file.home.score:
        raise Problem("That game has no winner: the scores are level.")
    loser, winner = sorted((file.away, file.home), key=lambda team: team.score)
    result = f"{winner.player} beat {loser.player}, {winner.score} to {loser.score}"
    played = _eastern(file.end_time)
    rows = [
        ("Game mode", None, mode.name),
        ("Result", None, result),
        ("Played", None, dates.full(played)),
        ("Careful", None, "it counts each time it's submitted, and can't be deleted later"),
    ]
    if not approve(
        ctx,
        "Submit a game",
        rows,
        question="submit it",
        retype=mode.name,
        typing="game mode's name",
    ):
        if session.json:
            terminal.print_json({"dry_run": True} | _submitted(file, mode.name, winner, loser))
        return
    with session.calling("Submitting it") as rio:
        # With the game's own ID, Rio Web refuses one that was uploaded to it.
        rio.submit_game(
            winner=winner.player,
            loser=loser.player,
            winner_score=winner.score,
            loser_score=loser.score,
            tag_set=mode.name,
            played_at=played,
            game_id=file.id,
        )
    done(f"Submitted to {mode.name}: {result}")
    if session.json:
        terminal.print_json(_submitted(file, mode.name, winner, loser))


def _eastern(when: datetime) -> datetime:
    """Decoded stat files don't say their time zone. Take it to be Eastern."""
    return when if when.tzinfo else when.replace(tzinfo=dates.EASTERN)


def _submitted(game: Game, mode: str, winner: Any, loser: Any) -> dict[str, Any]:
    return {
        "game_id": game.id,
        "mode": mode,
        "winner": {"name": winner.player, "score": winner.score},
        "loser": {"name": loser.player, "score": loser.score},
        "played": _eastern(game.end_time).astimezone(dates.EASTERN).isoformat(),
    }
