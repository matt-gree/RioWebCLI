"""What can go wrong, and the exit code each kind gives."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rio_cli.web import Key

FAILED = 1
USAGE = 2
NOT_ALLOWED = 3
CANCELLED = 130


class Problem(Exception):
    """Something to tell the person, with what to do about it."""

    def __init__(self, message: str, *, hint: str | None = None, code: int = FAILED) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.code = code


class Declined(Problem):
    """The person looked at the change and said no."""


class Back(Exception):
    """Esc: return to the question or menu before this one."""


class Quit(Exception):
    """Leave the program from the menu."""


def from_api(error: Exception, key: Key | None = None) -> Problem:
    """pyrio's API error in the server's own words, without the request around them. ``key`` is the
    one it was sent with."""
    status = getattr(error, "status_code", None)
    text = str(error)
    if status is None:
        return Problem(text)
    reason = text.partition(f"returned {status}: ")[2] or text
    # Rio Web refuses this with 409, 411, 412 or 418, depending on the endpoint.
    if "not an admin" in reason or "not an active member" in reason:
        return Problem("Only an admin of its community can do that.", code=NOT_ALLOWED)
    if "Non admin user" in reason or "valid permissions" in reason:
        return Problem("Only Rio's staff can do that.", code=NOT_ALLOWED)
    # Rio Web answers 411 when it can't tell who is asking.
    if status in (401, 411):
        return Problem(
            f"Rio Web didn't accept your {key.kind if key else 'key'}: {reason}",
            hint=_other_key(key, status, reason) or "See which key is used with: rio key show",
            code=NOT_ALLOWED,
        )
    if "internal error" in reason:
        return Problem("Rio Web ran into an error.")
    return Problem(f"Rio Web refused: {reason}", code=NOT_ALLOWED if status == 403 else FAILED)


def _other_key(key: Key | None, status: int, reason: str) -> str | None:
    """What to do about the wrong kind of key, which each age of server refuses its own way."""
    if key and key.old and status == 401 and "credential" in reason:
        return "This Rio Web takes API keys now. Make one with: rio key create"
    if key and not key.old and "JWT" in reason:
        return "This Rio Web doesn't take API keys yet. Use your Rio Key: rio key set-rio-key"
    return None
