"""The connection to Rio Web: which server, which key, and the names it knows."""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from rio_cli import terminal
from rio_cli.errors import FAILED, NOT_ALLOWED, Problem, from_api

if TYPE_CHECKING:
    from pyrio.web import Community, RioClient, Tag

    from rio_cli.gaps import GameMode

PRODUCTION = "https://api.projectrio.app"
NAMES_TTL = 24 * 3600


def server() -> str:
    url = (os.environ.get("RIO_API_URL") or PRODUCTION).rstrip("/")
    if "://" not in url:
        url = f"http://{url}"
    return url


def host() -> str:
    return urlsplit(server()).netloc


# --- keys, one per server so a test server never sees the real one ---------


def _folder(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback) / "rio"


def keys_file() -> Path:
    return _folder("XDG_CONFIG_HOME", ".config") / "keys.json"


@dataclass(frozen=True)
class Key:
    value: str
    source: str
    """Where it came from."""
    old: bool = False
    """A Rio Key, for a Rio Web that doesn't take API keys yet."""

    @property
    def kind(self) -> str:
        return "Rio Key" if self.old else "API key"


def _saved_keys() -> dict[str, Any]:
    try:
        saved = json.loads(keys_file().read_text())
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def find_key() -> Key | None:
    """The key for this server."""
    if key := os.environ.get("RIO_API_KEY"):
        return Key(key, "the RIO_API_KEY environment variable")
    saved = _saved_keys().get(server())
    if isinstance(saved, dict):
        saved = saved.get("rio_key")
        return Key(saved, str(keys_file()), old=True) if saved else None
    return Key(saved, str(keys_file())) if saved else None


def uses_rio_key() -> bool:
    key = find_key()
    return bool(key and key.old)


def save_key(key: str | None, *, old: bool = False) -> None:
    """Keep the key for this server, readable only by you, in place of any other. ``None`` forgets
    it. ``old`` is for a Rio Key."""
    saved = _saved_keys()
    saved.pop(server(), None)
    if key:
        saved[server()] = {"rio_key": key} if old else key
    path = keys_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        json.dump(saved, handle, indent=2)
    temp.replace(path)


# --- names for tab completion, which has to answer without a request ------------


def _names_file() -> Path:
    return _folder("XDG_CACHE_HOME", ".cache") / f"names-{host().replace(':', '-')}.json"


def saved_names(kind: str) -> list[str] | None:
    try:
        path = _names_file()
        if time.time() - path.stat().st_mtime > NAMES_TTL:
            return None
        return json.loads(path.read_text()).get(kind)
    except (OSError, ValueError, AttributeError):
        return None


def _save_names(kind: str, names: list[str]) -> None:
    path = _names_file()
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            known = json.loads(path.read_text())
        except (OSError, ValueError):
            known = {}
        temp = path.with_suffix(f".{os.getpid()}")
        temp.write_text(json.dumps(known | {kind: names}))
        temp.replace(path)


# --- one run of the program ------------------------------------------------------


@dataclass(frozen=True)
class CommunityName:
    """What anyone can know about a community, even a private one."""

    id: int
    name: str


@dataclass(frozen=True)
class Person:
    """A Rio account."""

    id: int
    name: str


ADMIN, MEMBER, INVITED, ASKED, BANNED = "admin", "member", "invited", "asked or left", "banned"
"""How someone stands in a community. Rio Web keeps a request to join and someone who left or was
removed the same way, so there's no telling those apart."""


@dataclass(frozen=True)
class Member:
    """A person in a community, or who was. ``status`` is "" when Rio Web won't say."""

    id: int
    name: str
    status: str = ""
    since: datetime | None = None


@dataclass(frozen=True)
class CodeAt:
    """A Gecko code at one major version, which is how a game mode has it."""

    code_id: int
    name: str
    major: int
    version: str
    """The newest of that major version, such as 4.2."""
    retired: bool = False
    beta: bool = False
    others: bool = field(default=False, compare=False)
    """Whether the code has other major versions, so that this one has to be told apart."""
    about: str = field(default="", compare=False)


@dataclass(frozen=True)
class CodeVersion:
    """One published version of a Gecko code. ``retired`` and ``beta`` go for its whole major
    version, and ``text`` is None where the code wasn't asked for."""

    id: int
    version: str
    major: int
    authors: str
    description: str
    notes: str
    published: datetime
    retired: bool
    beta: bool
    text: str | None = None


@dataclass(frozen=True)
class GeckoCode:
    id: int
    name: str
    community: CommunityName
    by_rio: bool
    """In an Official community, so only Rio's staff can change it."""
    offered: bool
    """Whether the client's Download Codes button has it."""
    versions: tuple[CodeVersion, ...]
    """Oldest first."""
    latest: CodeVersion
    """What someone gets without asking for a version: not a beta or retired, if it can help it."""

    def newest(self, major: int) -> CodeVersion | None:
        return next((v for v in reversed(self.versions) if v.major == major), None)

    def majors(self) -> list[CodeVersion]:
        """The newest of each major version, latest major first."""
        return [v for v in reversed(self.versions) if v is self.newest(v.major)]

    def at(self, version: CodeVersion) -> CodeAt:
        newest = self.newest(version.major) or version
        return CodeAt(
            self.id,
            self.name,
            newest.major,
            newest.version,
            newest.retired,
            newest.beta,
            others=len(self.majors()) > 1,
            about=f"From {self.community.name}. {newest.description}",
        )


@dataclass
class Session:
    """What a command needs: Rio Web, and how this run was asked to behave."""

    json: bool = False
    yes: bool = False
    dry_run: bool = False
    no_input: bool = False
    asked: bool = False
    """Whether this command had to ask for anything."""
    resume: dict[str, Any] | None = None
    """Answers from a try that failed, so that a form opens as it was left."""
    at: Any = 0
    """Where the pointer was on the form that's open: a line, or an action."""
    formed: bool = False
    """Whether the command asked with a form, which can open again after a failure."""
    actions: Any = ()
    """In the menu, the other commands for the thing whose form is open."""
    made: int | None = None
    """The id of what was just created, for the menu to point at."""
    may_see_code: set[int] = field(default_factory=set)
    """Communities whose join code can be shown: ones Rio Web lists to you, or let you change."""
    _lists: dict[str, Any] = field(default_factory=dict)

    @cached_property
    def client(self) -> RioClient:
        from pyrio.web import RioClient

        key = find_key()
        if key and key.old:
            from rio_cli import rio_key

            return rio_key.client(key.value, server())
        return RioClient(api_key=key and key.value, base_url=server())

    @contextlib.contextmanager
    def calling(self, doing: str, hint: str | None = None) -> Iterator[RioClient]:
        """Make requests with a spinner, and turn pyrio's errors into ours. ``hint`` goes with one
        that has none, unless it's about who may do this."""
        from pyrio import RioError

        try:
            with terminal.busy(doing):
                yield self.client
        except RioError as error:
            problem = from_api(error, find_key())
            if problem.code == FAILED:
                problem.hint = problem.hint or hint
            raise problem from error

    def modes(self) -> list[GameMode]:
        """Every game mode: current ones first, the latest to start on top, then ended ones."""
        if "modes" not in self._lists:
            from rio_cli import gaps

            try:
                with self.calling("Loading game modes") as rio:
                    modes = gaps.modes(rio)
            except Problem as problem:
                # Rio Web answers an error rather than an empty list when there are none.
                if "no TagSets" not in problem.message:
                    raise
                modes = []
            now = datetime.now(UTC)
            modes.sort(key=lambda mode: mode.name.casefold())
            modes.sort(key=lambda m: m.end_time if m.end_time < now else m.start_time, reverse=True)
            modes.sort(key=lambda mode: mode.end_time < now)
            self._lists["modes"] = modes
            _save_names("modes", [mode.name for mode in modes])
        return self._lists["modes"]

    def _every_tag(self) -> list[Tag]:
        if "every tag" not in self._lists:
            with self.calling("Loading tags") as rio:
                tags = rio.tags.list()
            tags.sort(key=lambda tag: tag.name.casefold())
            self._lists["every tag"] = tags
            _save_names("communities", [tag.name for tag in tags if tag.kind.value == "Community"])
        return self._lists["every tag"]

    def tags(self) -> list[Tag]:
        """Every tag. A Rio Web with versioned Gecko codes lists those too, for older clients."""
        if "tags" not in self._lists:
            tags = self._every_tag()
            if self.has_codes():
                tags = [tag for tag in tags if tag.kind.value != "Gecko Code"]
            self._lists["tags"] = tags
            _save_names("tags", [tag.name for tag in tags if can_go_on_a_mode(tag)])
        return self._lists["tags"]

    def has_codes(self) -> bool:
        """Whether this Rio Web has versioned Gecko codes. Before that, they were tags."""
        if "codes" not in self._lists:
            from rio_cli import gaps

            codes = None
            try:
                with self.calling("Loading Gecko codes") as rio:
                    codes = gaps.codes(rio)
            except Problem as problem:
                if getattr(problem.__cause__, "status_code", None) != 404:
                    raise
            self._lists["codes"] = codes
            if codes is not None:
                _save_names("codes", [code.name for code in codes])
        return self._lists["codes"] is not None

    def codes(self) -> list[GeckoCode]:
        """Every Gecko code by name, with its versions but not their text."""
        if not self.has_codes():
            raise Problem(
                f"{host()} doesn't have versioned Gecko codes yet.",
                hint="It has them as tags: rio tag list --type 'Gecko Code'",
            )
        return self._lists["codes"]

    def code(self, ident: int) -> GeckoCode:
        """A Gecko code as it is now."""
        found = next((code for code in self.codes() if code.id == ident), None)
        if found is None:
            raise Problem(f"There's no Gecko code with ID {ident} any more.")
        return found

    def communities(self) -> list[CommunityName]:
        """Each community has a tag of its own, which anyone can list."""
        own = [t for t in self._every_tag() if t.kind.value == "Community"]
        return [CommunityName(t.community_id, t.name) for t in own if t.community_id is not None]

    def community_name(self, ident: int | None) -> str:
        return next((c.name for c in self.communities() if c.id == ident), f"#{ident}")

    def listed(self) -> dict[int, Community]:
        """Communities' settings by id, for the ones Rio Web lists. It lists none without a key,
        and private ones only to Rio's staff."""
        if "listed" not in self._lists:
            found: list[Community] = []
            if find_key():
                with contextlib.suppress(Problem), self.calling("Loading communities") as rio:
                    found = rio.communities.list()
            self._lists["listed"] = {community.id: community for community in found}
            self.may_see_code.update(self._lists["listed"])
        return self._lists["listed"]

    def settings(self, community: CommunityName) -> Community | None:
        """A community's settings, or None when Rio Web won't show them.

        One that isn't listed is still among those of its sponsor and its admins.
        """
        listed = self.listed()
        if community.id not in listed and find_key():
            found: list[Community] = []
            with contextlib.suppress(Problem):
                with self.calling("Loading its settings") as rio:
                    if sponsor := rio.communities.sponsor(community.name):
                        found = rio.users.sponsored_communities(sponsor)
                if not found:
                    admins = [m for m in self.members(community) if m.status == ADMIN]
                    with self.calling("Loading its settings") as rio:
                        found = rio.users.communities(admins[0].name) if admins else []
            listed.update({each.id: each for each in found})
        return listed.get(community.id)

    def people(self) -> dict[int, str]:
        """Every account's name, by id."""
        if "people" not in self._lists:
            from rio_cli import gaps

            with self.calling("Loading people") as rio:
                self._lists["people"] = gaps.user_names(rio)
        return self._lists["people"]

    def members(self, community: CommunityName) -> list[Member]:
        """Everyone in a community and everyone who was, admins first."""
        known = self._lists.setdefault("members", {})
        if community.id not in known:
            names = self.people()
            with self.calling("Loading members") as rio:
                rows = rio.communities.members(community.name)
            order = (ADMIN, MEMBER, BANNED, INVITED, ASKED)
            found: dict[int, Member] = {}
            for row in rows:
                status = (
                    BANNED
                    if row.is_banned
                    else (ADMIN if row.is_admin else MEMBER)
                    if row.is_active
                    else INVITED
                    if row.was_invited
                    else ASKED
                )
                name = names.get(row.user_id, f"#{row.user_id}")
                one = Member(row.user_id, name, status, row.joined_at)
                # Someone can have two rows, from asking to join more than once.
                other = found.get(one.id)
                if other is None or order.index(status) < order.index(other.status):
                    found[one.id] = one
            known[community.id] = sorted(
                found.values(), key=lambda m: (order.index(m.status), m.name.casefold())
            )
        return known[community.id]

    def changed(self) -> None:
        """Forget what was loaded, because something on the server is different now."""
        people = self._lists.get("people")
        self._lists.clear()
        if people is not None:
            self._lists["people"] = people

    def sign_out(self) -> None:
        """Drop the signed-in session, or a key that was replaced."""
        self.__dict__.pop("client", None)

    def need_key(self) -> None:
        if not find_key():
            raise Problem(
                f"This needs a key for {host()}.",
                hint="Go back to the first screen and open API Key."
                if terminal.frame
                else "Make one with 'rio key create'. If this Rio Web doesn't take API keys yet,"
                " use your Rio Key with 'rio key set-rio-key'.",
                code=NOT_ALLOWED,
            )


def can_go_on_a_mode(tag: Tag) -> bool:
    """Rio Web makes Community and Competition tags itself, and puts them on modes itself."""
    return tag.kind.value not in ("Community", "Competition")
