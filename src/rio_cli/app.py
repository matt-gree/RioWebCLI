"""``rio``: the entry point, and what happens when something goes wrong."""

from __future__ import annotations

import json
import os
import sys
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import click

from rio_cli import errors, terminal
from rio_cli.asking import can_ask
from rio_cli.codes import code
from rio_cli.commands import Group
from rio_cli.communities import community
from rio_cli.errors import Back, Declined, Problem, Quit
from rio_cli.keys import key
from rio_cli.modes import mode
from rio_cli.mods import mod
from rio_cli.tags import tag
from rio_cli.web import Session


def _version() -> str:
    try:
        return version("rio-cli")
    except PackageNotFoundError:
        return "dev"


@click.group(
    cls=Group,
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 100},
    epilog="Set RIO_API_URL to use another server, such as a test one. "
    "Exit codes: 0 done, 1 failed, 2 wrong usage, 3 not allowed, 130 cancelled.",
)
@click.version_option(_version(), "--version", "-V", message="rio %(version)s")
@click.pass_context
def rio(ctx: click.Context) -> None:
    """Manage Project Rio.

    Run rio by itself for a menu. Or name a command: it asks for anything you leave out, and
    --json and --no-input make it suit a script.
    """
    ctx.obj = ctx.obj or Session()
    if ctx.invoked_subcommand is None:
        if can_ask(ctx.obj):
            from rio_cli import menu

            menu.run(ctx)
        else:
            click.echo(ctx.get_help())


rio.add_command(mode)
rio.add_command(community)
rio.add_command(code)
rio.add_command(tag)
rio.add_command(mod)
rio.add_command(key)


@rio.command("completion", cls=click.Command)
@click.argument("shell", type=click.Choice(["zsh", "bash", "fish"]))
def completion(shell: str) -> None:
    """Print the script that adds tab completion to your shell.

    For zsh, add this to ~/.zshrc: eval "$(rio completion zsh)"
    """
    from click.shell_completion import get_completion_class

    found = get_completion_class(shell)
    assert found is not None
    click.echo(found(rio, {}, "rio", "_RIO_COMPLETE").source())


def report(error: Problem | click.ClickException, *, as_json: bool) -> int:
    """Say what went wrong, and return the exit code for it."""
    if isinstance(error, Problem):
        message, hint, code = error.message, error.hint, error.code
    else:
        message, hint, code = error.format_message(), None, error.exit_code
        if isinstance(error, click.BadParameter) and isinstance(error.param, click.Argument):
            message = error.message
        ctx = getattr(error, "ctx", None)
        if isinstance(error, click.UsageError) and ctx and terminal.frame is None:
            hint = f"See: {ctx.command_path} --help"
    if as_json:
        body: dict[str, Any] = {"message": message, "hint": hint, "code": code}
        terminal.note(json.dumps({"error": body}, ensure_ascii=False))
        return code
    if terminal.frame:
        style = "class:note" if isinstance(error, Declined) else "class:error"
        terminal.frame.flash = (style, f"{terminal.clean(message)}\n{hint or ''}")
        return code
    terminal.note(f"{terminal.red('Error:')} {terminal.clean(message)}")
    if hint:
        terminal.note(terminal.dim(f"  {hint}"))
    return code


def main() -> None:
    sys.exit(run(sys.argv[1:]))


def run(args: list[str]) -> int:
    as_json = "--json" in args
    try:
        result = rio.main(args, prog_name="rio", standalone_mode=False)
        sys.stdout.flush()
        return result if isinstance(result, int) else 0
    except (Problem, click.ClickException) as error:
        return report(error, as_json=as_json)
    except (Back, Quit, KeyboardInterrupt, click.Abort):
        terminal.note("Cancelled")
        return errors.CANCELLED
    except BrokenPipeError:
        # The reader left, as in `rio mode list | head`. Keep Python from saying so at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
