"""Requests that Rio Web answers and pyrio doesn't offer yet. Move each to pyrio, then use that."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pyrio.web import TagSet
from pyrio.web import _encode as encode

from rio_cli.web import CodeAt, CodeVersion, CommunityName, GeckoCode

if TYPE_CHECKING:
    from pyrio.web import CommunityMember, RioClient


def user_names(rio: RioClient) -> dict[int, str]:
    """Every account's name by id. pyrio's own list fails on an account with no name."""

    def read(data: Any) -> dict[int, str]:
        return {int(ident): name for ident, name in data["users"].items() if name}

    return rio._send(replace(encode.users(include_unverified=True), decode=read, cacheable=False))


def set_keys(
    rio: RioClient, community: str, users: Sequence[str], *, on: bool
) -> list[CommunityMember]:
    """Give members of a community new keys, or take their keys away. Returns who it worked for."""
    return rio._send(encode.manage_members(community, users, {"key": on}))


def create_mode(
    rio: RioClient,
    *,
    leave_out: Sequence[int],
    add_codes: Sequence[CodeAt] = (),
    remove_codes: Sequence[int] = (),
    **mode: Any,
) -> TagSet:
    """``rio.tag_sets.create`` with Gecko codes, leaving out some of what it would copy."""
    call = encode.create_tag_set(**mode)
    body = {**(call.body or {}), **_code_changes(add_codes, remove_codes)}
    if leave_out:
        body["remove_tag_ids"] = list(leave_out)
    return rio._send(replace(call, body=body))


# --- Gecko codes ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class GameMode(TagSet):
    """pyrio's ``TagSet`` with its Gecko codes, or None from a Rio Web that has them as tags."""

    codes: tuple[CodeAt, ...] | None = None


def _with_codes(mode: TagSet, row: dict[str, Any]) -> GameMode:
    known = {field.name: getattr(mode, field.name) for field in fields(mode)}
    if "gecko_codes" not in row:
        return GameMode(**known)
    codes = [
        CodeAt(c["gecko_code_id"], c["name"], c["major"], c["version"], c["retired"], c["beta"])
        for c in row["gecko_codes"]
    ]
    # Rio Web lists them among the tags as well, for clients from before it had codes.
    known["tags"] = tuple(tag for tag in mode.tags if tag.kind.value != "Gecko Code")
    return GameMode(**known, codes=tuple(sorted(codes, key=lambda code: code.name.casefold())))


def modes(rio: RioClient) -> list[GameMode]:
    call = encode.list_tag_sets(active_only=False, community_ids=None)

    def read(data: Any) -> list[GameMode]:
        return list(map(_with_codes, call.decode(data), data["Tag Sets"]))

    return rio._send(replace(call, decode=read, cacheable=False))


def mode(rio: RioClient, ident: int) -> GameMode:
    call = encode.get_tag_set(ident)

    def read(data: Any) -> GameMode:
        return _with_codes(call.decode(data), data["Tag Set"][0])

    return rio._send(replace(call, decode=read, cacheable=False))


def _code_changes(add: Sequence[CodeAt], remove: Sequence[int]) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if add:
        body["add_gecko_codes"] = [{"gecko_code_id": c.code_id, "major": c.major} for c in add]
    if remove:
        body["remove_gecko_code_ids"] = list(remove)
    return body


def update_mode(
    rio: RioClient,
    ident: int,
    *,
    add_codes: Sequence[CodeAt] = (),
    remove_codes: Sequence[int] = (),
    **mode: Any,
) -> None:
    """``rio.tag_sets.update``, which can also change the mode's Gecko codes."""
    call = encode.update_tag_set(ident, **mode)
    body = {**(call.body or {}), **_code_changes(add_codes, remove_codes)}
    rio._send(replace(call, body=body))


def _code(row: dict[str, Any]) -> GeckoCode:
    how = {major["major"]: major for major in row["majors"]}
    versions = [
        CodeVersion(
            id=v["id"],
            version=v["version"],
            major=v["major"],
            authors=v["authors"],
            description=v["description"],
            notes=v["change_notes"],
            published=datetime.fromtimestamp(v["date_published"], UTC),
            retired=how[v["major"]]["retired"],
            beta=how[v["major"]]["beta"],
            text=v.get("code"),
        )
        for v in row["versions"]
    ]
    return GeckoCode(
        id=row["id"],
        name=row["name"],
        community=CommunityName(row["comm_id"], row["community_name"]),
        by_rio=row["managed_by_rio"],
        offered=row["in_download_list"],
        versions=tuple(versions),
        latest=next(v for v in versions if v.id == row["latest_version"]["id"]),
    )


def codes(rio: RioClient) -> list[GeckoCode]:
    """Every Gecko code with its history, without the text of any version."""
    return rio._send(
        encode.Call(
            "GET",
            "/gecko_codes/",
            lambda data: [_code(row) for row in data["Gecko Codes"]],
            [("history", "true")],
        )
    )


def code(rio: RioClient, ident: int) -> GeckoCode:
    """One Gecko code, with the text of every version."""
    return rio._send(encode.Call("GET", f"/gecko_codes/{ident}/", _code, [("history", "true")]))


def codes_of_game(rio: RioClient, game: int) -> dict[str, Any]:
    return rio._send(encode.Call("GET", f"/gecko_codes/game/{game}/", dict))


def change_code(rio: RioClient, what: str, **body: Any) -> dict[str, Any]:
    """Send one of ``/gecko_codes/``'s changes: create, update, publish, release, retire, adopt."""
    return rio._send(
        encode.Call("POST", f"/gecko_codes/{what}", dict, body=body, auth=encode.Auth.CREDENTIAL)
    )
