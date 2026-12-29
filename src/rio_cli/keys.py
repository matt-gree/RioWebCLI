"""``rio key``: the API key this computer uses for Rio Web."""

from __future__ import annotations

import sys

import click

from rio_cli import terminal
from rio_cli.asking import can_ask
from rio_cli.commands import Group, done
from rio_cli.errors import Declined, Problem
from rio_cli.web import Key, Session, find_key, host, save_key

NO_KEYS_YET = "If this Rio Web doesn't take API keys yet, use your Rio Key: rio key set-rio-key"


def _details() -> list[tuple[str, object]]:
    key = find_key()
    return [
        ("Server", host()),
        (key.kind if key else "Key", _hidden(key) or "none"),
        ("From", key.source if key else "none"),
    ]


def _hidden(key: Key | None) -> str | None:
    """Enough of a key to recognise it."""
    if not key:
        return None
    return f"ends in {key.value[-4:]}" if len(key.value) > 8 else "set"


def sign_in(session: Session) -> str:
    """Sign in with a password, for what Rio Web takes no key for. Lasts until ``sign_out``."""
    from rio_cli import ask

    email = ask.text("Rio Web email:")
    password = ask.text("Password:", secret=True)
    try:
        with session.calling("Signing in") as rio:
            return rio.login(email=email, password=password)
    except Problem as problem:
        if "Incorrect email" in problem.message:
            problem.message, problem.hint = "Incorrect email or password.", None
        raise


@click.group(cls=Group, title="API Key", beside=lambda: terminal.details(_details()))
def key() -> None:
    """The key that changes are made with."""


@key.command("show", in_menu=False)
@click.pass_context
def show(ctx: click.Context) -> None:
    """Show which server and key are in use."""
    if ctx.obj.json:
        key = find_key()
        terminal.print_json(
            {
                "server": host(),
                "key": _hidden(key),
                "kind": key and key.kind,
                "from": key and key.source,
            }
        )
        return
    terminal.details(_details())


@key.command("set", label="Save a key you have")
@click.pass_context
def set_key(ctx: click.Context) -> None:
    """Save an API key you have. Also reads it from a pipe."""
    _save_typed(ctx, "API key")


@key.command("set-rio-key", label="Use your Rio Key")
@click.pass_context
def set_rio_key(ctx: click.Context) -> None:
    """Save your Rio Key, for a Rio Web that doesn't take API keys yet."""
    _save_typed(ctx, "Rio Key")


def _save_typed(ctx: click.Context, kind: str) -> None:
    old = kind == "Rio Key"
    if can_ask(ctx.obj):
        from rio_cli import ask

        value = ask.text(f"{kind} for {host()}:", secret=True)
    elif not sys.stdin.isatty():
        value = sys.stdin.readline()
    else:
        raise click.UsageError("Pipe the key in, or run this in a terminal.", ctx=ctx)
    if not (value := value.strip()) or not value.isprintable() or " " in value:
        raise Problem(f"That isn't {'a' if old else 'an'} {kind}.")
    if old and len(value) < 20:
        # Rio Web would take four letters for a community key, and act as whoever has it.
        raise Problem("That's too short for a Rio Key. A community key won't do.")
    save_key(value, old=old)
    ctx.obj.sign_out()
    done(f"Saved the {kind if old else 'key'} for {host()}")


@key.command("create", label="Make a key by signing in")
@click.option("--replace", is_flag=True, help="Replace a lost key. The old one stops working.")
@click.pass_context
def create(ctx: click.Context, replace: bool) -> None:
    """Make an API key by signing in to Rio Web, and save it."""
    session: Session = ctx.obj
    if not can_ask(session):
        raise click.UsageError("This asks for your password, so it needs a terminal.", ctx=ctx)
    from rio_cli import ask

    try:
        user = sign_in(session)
        try:
            with session.calling("Making a key", hint=NO_KEYS_YET) as rio:
                issued = rio.keys.reset() if replace else rio.keys.create()
        except Problem as problem:
            if "already has an api key" not in problem.message:
                raise
            terminal.note("Your account already has an API key. Replacing it stops the old one.")
            if not ask.confirm("Replace it?"):
                raise Declined("Your old key still works.") from None
            with session.calling("Replacing it") as rio:
                issued = rio.keys.reset()
    finally:
        # Drops the signed-in session, so only the key is used from here.
        session.sign_out()
    save_key(issued.key)
    done(f"Made a key for {user} and saved it for {host()}")


@key.command("remove", label="Forget the saved key")
@click.pass_context
def remove(ctx: click.Context) -> None:
    """Forget the saved key on this computer."""
    save_key(None)
    ctx.obj.sign_out()
    done(f"Removed the key for {host()}")
