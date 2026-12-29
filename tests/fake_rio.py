"""A small stand-in for Rio Web, with the parts of its behaviour the CLI depends on.

Run it to try the CLI on made-up data: ``python tests/fake_rio.py`` opens the menu, and
``python tests/fake_rio.py mode list`` runs one command. Nothing is kept afterwards.
If there's a ``practice.json`` beside the README, it uses the tags and modes in that instead.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

KEY = "test-api-key-1234"
RIO_KEY = "test-rio-key-abcdefghijkl-5678"
NOT_ADMIN = "someone-elses-key"
DAY = 86400


def plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class Refused(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


class World:
    """The server's data. ``ignore_updates`` answers "Success" and saves nothing."""

    def __init__(self) -> None:
        now = int(time.time())
        self.tags: dict[int, dict[str, Any]] = {}
        self.modes: dict[int, dict[str, Any]] = {}
        self.played = {"S12 Superstars Off"}
        self.codes: dict[int, dict[str, Any]] | None = None
        """Versioned Gecko codes. None is a Rio Web from before them, where they're tags."""
        self.requests: list[tuple[str, str, dict[str, Any], str | None]] = []
        self.ignore_updates = False
        self.down = False
        self.has_key = False
        self.mail_fails = False
        self.staff = False
        """Whether the key's owner, MattGree, is one of Rio's staff."""
        self.users = {1: "MattGree", 2: "Flatbread", 3: "Nuche", 4: "LittleCoaks", 5: "Peach99",
                      6: "Waluigi", 7: "Toad", 8: "Birdo", 9: None}  # fmt: skip
        self.old = False
        """Before API keys: a Rio Key in the body, and what that server gets wrong."""
        self.banned: set[int] = {6}
        self.games = {4075106891}
        self.communities: dict[int, dict[str, Any]] = {}
        self.members: dict[int, dict[int, dict[str, Any]]] = {}
        self.community(1, "Project Rio", official=True)
        self.community(2, "Netplay Superstars", private=True)
        for user in (1, 2, 3):
            self.member(1, user, admin=user == 1)
        self.member(2, 1, admin=True)
        self.member(2, 2)
        self.member(2, 3)
        self.member(2, 4, active=False)
        self.member(2, 5, active=False, banned=True)
        self.tag("Project Rio", "Community", 1)
        self.tag("Netplay Superstars", "Community", 2)
        for name in ("Superstars Off", "Superstars On", "Big Balla", "No Bunting"):
            self.tag(name, "Component", 1, f"{name} rule")
        self.tag("Manual Fielder Select", "Gecko Code", 1)
        self.mode("S12 Superstars Off", "Season", 1, now - 200 * DAY, now - 90 * DAY, [3])
        self.mode("S13 Superstars Off", "Season", 1, now - 30 * DAY, now + 60 * DAY, [3, 7])
        self.mode("S13 Superstars On", "Season", 1, now - 30 * DAY, now + 60 * DAY, [4])
        self.mode("S13 Big Balla", "Season", 1, now - 30 * DAY, now + 60 * DAY, [5])
        self.mode("NPSS 22", "Tournament", 2, now + 10 * DAY, now + 40 * DAY, [])

    @classmethod
    def from_file(cls, path: Path) -> World:
        """Tags and modes saved from a real Rio Web, to see how the CLI copes with them."""
        world, saved = cls(), json.loads(path.read_text(encoding="utf-8"))
        world.tags = {tag["id"]: tag for tag in saved["tags"]}
        world.modes = {mode["id"]: mode for mode in saved["modes"]}
        if "communities" in saved:
            world.users = {user[0]: user[1] for user in saved["users"]}
            world.communities, world.members = {}, {}
            for each in saved["communities"]:
                ident = each["id"]
                world.community(ident, each["name"], each["type"] == "Official", each["private"])
                world.communities[ident] |= {"desc": each["desc"], "sponsor": each["sponsor"]}
                for user, how in each["members"]:
                    world.member(ident, user, **how)
        return world

    def version_codes(self) -> None:
        """What Rio Web's migration does: each Gecko Code tag becomes a code at version 1.0."""
        self.codes, tags = {}, [t for t in self.tags.values() if t["type"] == "Gecko Code"]
        for mode in self.modes.values():
            mode["codes"] = {}
        for tag in tags:
            text = f"04{tag['id']:06X} 60000000\n"
            made = self.code(tag["name"], tag["comm_id"], text, tag["desc"] or tag["name"])
            for mode in self.modes.values():
                if tag["id"] in mode["tag_ids"]:
                    mode["codes"][made] = 1

    def code(self, name: str, community: int, text: str, desc: str, beta: bool = False) -> int:
        ident = max(self.codes, default=0) + 1
        self.codes[ident] = {
            "id": ident, "comm_id": community, "name": name, "in_download_list": False,
            "game": "GYQE01", "date_created": 1700000000, "versions": [],
            "beta": {1} if beta else set(), "retired": set(),
        }  # fmt: skip
        self.version(ident, 1, text, desc=desc, notes="First version")
        return ident

    def version(self, code: int, major: int, text: str, **details: str) -> dict[str, Any]:
        versions = self.codes[code]["versions"]
        minor = sum(v["major"] == major for v in versions)
        versions.append({
            "id": code * 1000 + len(versions), "major": major, "version": f"{major}.{minor}",
            "code": text, "authors": details.get("authors", "PeacockSlayer"),
            "description": details.get("desc", ""), "change_notes": details.get("notes", ""),
            "date_published": 1700000000 + len(versions) * DAY,
        })  # fmt: skip
        versions.sort(key=lambda v: v["id"])
        return versions[-1]

    def newest(self, code: dict[str, Any], major: int | None = None) -> dict[str, Any]:
        """The newest of a major version, or what someone gets without asking for one."""
        found = code["versions"]
        if major is not None:
            return max((v for v in found if v["major"] == major), key=lambda v: v["id"])
        released = [v for v in found if v["major"] not in code["retired"] | code["beta"]]
        betas = [v for v in found if v["major"] not in code["retired"]]
        return max(released or betas or found, key=lambda v: (v["major"], v["id"]))

    def by_rio(self, code: dict[str, Any]) -> bool:
        return self.communities[code["comm_id"]]["type"] == "Official"

    def code_json(self, code: dict[str, Any], text: bool, history: bool = True) -> dict[str, Any]:
        def shown(version: dict[str, Any]) -> dict[str, Any]:
            return {k: v for k, v in version.items() if text or k != "code"}

        out = {k: v for k, v in code.items() if k not in ("versions", "beta", "retired")}
        out |= {
            "community_name": self.communities[code["comm_id"]]["name"],
            "managed_by_rio": self.by_rio(code),
            "majors": [
                {"major": m, "retired": m in code["retired"], "beta": m in code["beta"]}
                for m in sorted({v["major"] for v in code["versions"]})
            ],
            "latest_version": shown(self.newest(code)),
        }
        return out | {"versions": list(map(shown, code["versions"]))} if history else out

    def mode_codes(self, mode: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for ident, major in mode["codes"].items():
            code = self.codes[ident]
            newest = self.newest(code, major)
            out.append({
                "gecko_code_id": ident, "name": code["name"], "major": major,
                "version": newest["version"], "gecko_code_version_id": newest["id"],
                "code": newest["code"], "managed_by_rio": self.by_rio(code),
                "retired": major in code["retired"], "beta": major in code["beta"],
            })  # fmt: skip
        return out

    def community(
        self, ident: int, name: str, official: bool = False, private: bool = False
    ) -> None:
        self.communities[ident] = {
            "id": ident, "name": name, "type": "Official" if official else "Unofficial",
            "private": private, "url": f"code-{ident}-1", "desc": f"All about {name}",
            "tag_set_limit": 5, "date_created": 1700000000, "sponsor": 1,
        }  # fmt: skip
        self.members[ident] = {}

    def member(self, community: int, user: int, **how: bool) -> dict[str, Any]:
        self.members[community][user] = {
            "id": community * 100000 + user, "user_id": user, "admin": False, "invited": False,
            "active": True, "banned": False, "date_joined": 1700000000, "key": None,
        } | how  # fmt: skip
        return self.members[community][user]

    def tag(self, name: str, kind: str, community: int, desc: str = "") -> int:
        ident = max(self.tags, default=0) + 1
        self.tags[ident] = {
            "id": ident, "comm_id": community, "name": name, "type": kind,
            "desc": desc, "active": True, "date_created": 1700000000,
        }  # fmt: skip
        return ident

    def mode(self, name: str, kind: str, comm: int, start: int, end: int, tags: list[int]) -> int:
        ident = max(self.modes, default=100) + 1
        own = self.tag(name, "Competition", comm, f"About {name}")
        self.modes[ident] = {
            "id": ident, "comm_id": comm, "name": name, "type": kind,
            "start_date": start, "end_date": end, "tag_ids": [*tags, own, comm], "codes": {},
        }  # fmt: skip
        return ident

    def mode_json(self, mode: dict[str, Any]) -> dict[str, Any]:
        out = mode | {"tags": [self.tags[i] for i in mode["tag_ids"]]}
        if self.codes is None:
            return out
        return out | {"codes": None, "gecko_codes": self.mode_codes(mode)}

    def named(self, name: str) -> dict[str, Any]:
        for mode in self.modes.values():
            if plain(mode["name"]) == plain(name):
                return mode
        raise Refused(409, f"Could not find TagSet with name={name}")

    def answer(
        self, method: str, path: str, body: dict[str, Any], auth: str | None, query: dict[str, str]
    ) -> Any:
        if self.down:
            raise Refused(500, "Something broke")
        if self.old:
            auth = self.old_sign_in(path, body, auth)
        if path == "/tag_set/list":
            if not self.modes:
                raise Refused(409, "No/Invalid Rio Key provided or no TagSets were created")
            return {"Tag Sets": [self.mode_json(m) | {"comm_type": "Official"}
                                 for m in self.modes.values()]}  # fmt: skip
        if path == "/tag/list":
            return {"Tags": list(self.tags.values())}
        if method == "GET" and path.startswith("/tag_set/"):
            return {"Tag Set": [self.mode_json(self.modes[int(path.rpartition("/")[2])])]}
        if path == "/tag_set/ladder/":
            if self.named(body["TagSet"])["name"] == "NPSS 22":
                return {}
            row = {"num_wins": 9, "num_losses": 2, "num_ties": 0}
            return {
                "MattGree": row | {"username": "MattGree", "rating": 1600},
                "Flatbread": row | {"username": "Flatbread", "rating": 1720},
            }
        if path == "/user/all/":
            return {"users": self.users}
        if self.codes is not None and method == "GET" and path.startswith("/gecko_codes/"):
            ident = path.strip("/").rpartition("/")[2]
            if path.startswith("/gecko_codes/game/"):
                if ident != "77":
                    raise Refused(404, f"No game found with id={ident}")
                used = self.mode_codes(self.modes[max(m for m in self.modes)])
                return {"game_id": 77, "source": "Served" if used else None, "gecko_codes": used}
            if ident != "gecko_codes":
                return self.code_json(self.codes[int(ident)], text=True)
            codes = sorted(self.codes.values(), key=lambda code: plain(code["name"]))
            return {"Gecko Codes": [self.code_json(code, text=False) for code in codes]}
        if path in ("/user/community/", "/user/community/sponsor/"):
            sponsor = path.endswith("/sponsor/")
            user = self.user(query["username"])
            found = [
                self.shown(c) for c in self.communities.values()
                if (c["sponsor"] == user if sponsor
                    else self.members[c["id"]].get(user, {}).get("active"))
            ]  # fmt: skip
            return {"sponsored_communities" if sponsor else "communities": found}
        signed_in = auth == f"ApiKey {KEY}"
        if path == "/community/sponsor" and body["action"] == "get":
            sponsor = self.called(body["community_name"])["sponsor"]
            return {"sponsor": sponsor and self.users[sponsor]}
        if path == "/community/members":
            community = self.called(body["community_name"])
            rows = self.members[community["id"]]
            if community["private"] and not signed_in:
                raise Refused(409, "Must be logged in to see private community members.")
            if community["private"] and not rows.get(1, {}).get("active"):
                raise Refused(409, "Must be a member of private community to see all members.")
            return {"Members": [self.row(row) for row in rows.values()]}
        if path == "/login/":
            if body["Password"] != "letmein":
                raise Refused(401, "Incorrect email or password")
            return {"username": "MattGree", "access_token": "session"}
        if path == "/api_key/register/" and self.has_key:
            raise Refused(409, "This account already has an api key. POST to /api_key/reset/")
        if path in ("/api_key/register/", "/api_key/reset/") and auth == "Bearer session":
            return {"api_key": KEY, "email_sent": True}
        if path in ("/user_group/add_user", "/user_group/remove_user"):
            # Rio Web takes no key for these.
            if auth != "Bearer session":
                raise Refused(401, "No valid credential provided")
            change = self.banned.add if path.endswith("add_user") else self.banned.discard
            change(self.user(body["username"]))
            return "Done"
        staff = ("/user_group/check_for_member", "/user_group/members", "/delete_game/")
        if path in staff:
            if auth != "Bearer session" and (auth != f"ApiKey {KEY}" or not self.staff):
                raise Refused(403, "You do not have valid permissions to use this endpoint.")
            if path == "/user_group/members":
                return {"users": [self.users[ident] for ident in self.banned]}
            if path == "/user_group/check_for_member":
                return {"is_member": self.user(query["username"]) in self.banned}
            if body["game_id"] not in self.games:
                raise Refused(500, "Internal Server Error")
            self.games.remove(body["game_id"])
            return "Game deleted"
        if auth == f"ApiKey {NOT_ADMIN}":
            raise Refused(412, "User not a part of community or not an admin")
        if auth != f"ApiKey {KEY}":
            raise Refused(401, "No valid credential provided")
        if path == "/community/list":
            found = self.communities.values()
            return {"Communities": [self.shown(c) for c in found if self.staff or not c["private"]]}
        if path.startswith("/community/"):
            return self.change_community(path, body)
        if path.startswith("/gecko_codes/"):
            if self.codes is None:
                raise Refused(404, "Not Found")
            return self.change_code(path.rpartition("/")[2], body)
        return self.change(path, body)

    def old_sign_in(self, path: str, body: dict[str, Any], auth: str | None) -> str | None:
        """The header that a request with a Rio Key stands for."""
        broken = ("/api_key/register/", "/api_key/reset/", "/user_group/members")
        groups = ("/user_group/add_user", "/user_group/remove_user")
        key = body.get("submitter_rio_key" if path == "/manual_submit_game/" else "rio_key")
        if path in broken or (path in groups and (key != RIO_KEY or not self.staff)):
            raise Refused(500, "The server encountered an internal error.")
        if path in groups:
            return "Bearer session"
        if path == "/user_group/check_for_member":
            return "Bearer session"  # Anyone may ask.
        if auth and auth.startswith("ApiKey") and path == "/tag_set/update":
            raise Refused(411, "Username associated with JWT not found.")
        return f"ApiKey {KEY}" if key == RIO_KEY else auth if path == "/login/" else None

    def user(self, name: str) -> int:
        for ident, each in self.users.items():
            if each and plain(each) == plain(name):
                return ident
        raise Refused(409, f"User does not exist. Username={name}")

    def called(self, name: str) -> dict[str, Any]:
        for community in self.communities.values():
            if plain(community["name"]) == plain(name):
                return community
        raise Refused(409, f"Could not find community with name={name}")

    def shown(self, community: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in community.items() if k != "sponsor"}

    def row(self, row: dict[str, Any], key: bool = False) -> dict[str, Any]:
        out = {k: v for k, v in row.items() if k != "key"} | {"date_key_created": None}
        return out | {"community_key": row["key"]} if key else out

    def change_community(self, path: str, body: dict[str, Any]) -> Any:
        """As Rio Web does it, including what it skips without saying so."""
        if path == "/community/create":
            name, private = body["community_name"], body["private"] == 1
            if any(plain(t["name"]) == plain(name) for t in self.tags.values()):
                raise Refused(409, "Community name already in use")
            if body["type"] == "Official" and not self.staff:
                raise Refused(411, "Non admin user cannot create official community")
            ident = max(self.communities) + 1
            self.community(ident, name, body["type"] == "Official", private)
            made = self.communities[ident]
            made["desc"] = body["desc"]
            if private and body["global_link"] != 1:
                made["url"] = None
            self.member(ident, 1, admin=True)
            self.tag(name, "Community", ident)
            if self.mail_fails:
                raise Refused(502, "Failed to send email")
            return {"community_name": name, "private": private, "active_url": made["url"]}
        if path == "/community/update":
            community = self.communities[body["community_id"]]
        else:
            community = self.called(body["community_name"])
        rows = self.members[community["id"]]
        if not self.staff and not rows.get(1, {}).get("admin"):
            raise Refused(412, "User not a part of community or not an admin")
        if path == "/community/update":
            if self.ignore_updates:
                return "Success"
            if "name" in body:
                if any(plain(t["name"]) == plain(body["name"]) for t in self.tags.values()):
                    raise Refused(413, "Name already in use (Tag, TagSet, or Community)")
                own = next(t for t in self.tags.values() if t["name"] == community["name"])
                own["name"] = community["name"] = body["name"]
            community["desc"] = body.get("desc", community["desc"])
            if self.staff:
                limit = body.get("active_tag_set_limit", community["tag_set_limit"])
                community["tag_set_limit"] = limit
            community["private"] = body.get("private", community["private"])
            if "link" in body or not community["private"]:
                on = body.get("link") or not community["private"]
                community["url"] = f"code-{community['id']}-{len(self.requests)}" if on else None
            return "Success"
        if path == "/community/invite":
            for name in body["invite_list"]:
                user = self.user(name)
                if row := rows.get(user):
                    if not row["invited"]:
                        row |= {"active": True, "invited": True, "banned": False}
                    continue
                self.member(community["id"], user, invited=True)
                if self.mail_fails:
                    raise Refused(502, "Failed to send email")
            return {"Invited Users": body["invite_list"]}
        if path == "/community/manage":
            out = []
            for each in body["user_list"]:
                row = rows.get(self.user(each["username"]))
                if row is None:
                    raise Refused(409, "User not a part of the community, cannot be made admin.")
                gone = {"active": False, "invited": False, "key": None}
                if each.get("remove") and not row["admin"]:
                    row |= gone
                elif each.get("ban") and not row["admin"]:
                    row |= gone | {"banned": True}
                elif each.get("key") and row["active"]:
                    row["key"] = f"k{row['user_id']:03}"
                elif each.get("key") is False:
                    row["key"] = None
                elif "admin" in each:
                    row["admin"] = each["admin"] and row["active"]
                else:
                    continue
                out.append(self.row(row, key=bool(each.get("key"))))
            return {"members": out}
        raise Refused(404, "Not Found")

    def manages(self, community: dict[str, Any]) -> bool:
        admin = self.members[community["id"]].get(1, {}).get("admin")
        return self.staff or (community["type"] != "Official" and bool(admin))

    def change_code(self, what: str, body: dict[str, Any]) -> Any:
        if what == "create":
            community = self.called(body["community_name"])
            if not self.manages(community):
                name = community["name"]
                raise Refused(403, f"You don't have permission to add codes to {name}")
            for other in self.codes.values():
                if plain(other["name"]) == plain(body["name"]):
                    raise Refused(400, f"There is already a code named '{other['name']}'")
            made = self.code(
                body["name"], community["id"], body["code"], body["description"], body["beta"]
            )
            self.codes[made]["versions"][0]["authors"] = body["authors"]
            self.codes[made]["in_download_list"] = body["in_download_list"]
            return self.code_json(self.codes[made], text=True)
        code, major = self.codes[body["gecko_code_id"]], body.get("major")
        swap = body.get("swap_to_major")
        if (what == "adopt" or swap) and not self.staff:
            raise Refused(403, "Only Rio staff can do this")
        if not self.manages(self.communities[code["comm_id"]]):
            raise Refused(403, f"You don't have permission to change {code['name']}")
        if what == "adopt":
            to_rio = body.get("adopted", True)
            community = self.communities[1] if to_rio else self.called(body["community_name"])
            code["comm_id"] = community["id"]
            code["in_download_list"] = body.get("in_download_list", False)
            return self.code_json(code, text=False, history=False)
        if what == "update":
            code["name"] = body.get("name", code["name"])
            code["in_download_list"] = body.get("in_download_list", code["in_download_list"])
            for version in code["versions"]:
                if version["version"] == body.get("version"):
                    version |= {k: body[k] for k in ("authors", "description") if k in body}
            return self.code_json(code, text=False)
        answer = {}
        if what == "publish":
            major, minor = map(int, body["version"].split("."))
            old = [v for v in code["versions"] if v["major"] == major]
            newest = max(v["major"] for v in code["versions"])
            if minor != len(old) or (not old and major != newest + 1):
                raise Refused(400, f"{body['version']} skips ahead")
            before = old[-1] if old else self.newest(code)
            if before["code"].split() == body["code"].split():
                raise Refused(
                    400, f"{code['name']} {before['version']} already has this exact code"
                )
            made = self.version(
                code["id"], major, body["code"], notes=body["change_notes"],
                authors=body.get("authors", before["authors"]),
                desc=body.get("description", before["description"]),
            )  # fmt: skip
            if body.get("beta"):
                code["beta"].add(major)
            answer = {"version": made["version"], "beta": major in code["beta"]}
        flag, on = ("beta", not body.get("released", True)) if what == "release" else (
            "retired", body.get("retired", True))  # fmt: skip
        if what in ("release", "retire"):
            (code[flag].add if on else code[flag].discard)(major)
        now = time.time()
        modes = [
            m for m in self.modes.values()
            if m["end_date"] > now and m["codes"].get(code["id"]) == major
        ]  # fmt: skip
        for mode in modes if swap else ():
            del mode["codes"][code["id"]]
            mode["codes"][body["swap_to_code_id"]] = swap
        return answer | {
            "gecko_code_id": code["id"], "name": code["name"],
            "game_modes": [m["name"] for m in modes], "ongoing_games": len(modes),
        }  # fmt: skip

    def codes_for(self, mode: dict[str, Any], body: dict[str, Any]) -> None:
        """Make the changes to a mode's codes that a request asks for."""
        if self.codes is None:
            return
        codes = dict(mode.get("codes", {}))
        for ident in body.get("remove_gecko_code_ids", []):
            codes.pop(ident)
        for each in body.get("add_gecko_codes", []):
            codes[each["gecko_code_id"]] = each["major"]
        for ident, major in codes.items():
            new = mode.get("codes", {}).get(ident) != major or "tag_set_id" not in body
            if major in self.codes[ident]["retired"] and (new or body.get("copying")):
                raise Refused(400, f"{self.codes[ident]['name']} {major} is retired")
        mode["codes"] = codes

    def free(self, name: str) -> None:
        if any(plain(t["name"]) == plain(name) for t in self.tags.values()):
            raise Refused(413, "Name already in use (Tag, TagSet, or Community)")

    def change(self, path: str, body: dict[str, Any]) -> Any:
        if path == "/tag/create":
            self.free(body["name"])
            community = self.called(body["community_name"])["id"]
            return self.tags[self.tag(body["name"], body["type"], community, body["desc"])]
        if path == "/manual_submit_game/":
            if body["game_id_dec"] in self.games:
                raise Refused(409, "Game with provided game_id already exists")
            return {"game_history_id": 1}
        if path == "/tag_set/create":
            if any(plain(t["name"]) == plain(body["name"]) for t in self.tags.values()):
                raise Refused(414, "Name already in use (Tag, TagSet, or Community)")
            comm = next(t["comm_id"] for t in self.tags.values()
                        if t["name"] == body["community_name"])  # fmt: skip
            tags = list(body.get("add_tag_ids", []))
            left_out = body.get("remove_tag_ids", [])
            for ident in self.modes.get(body.get("tag_set_id", 0), {}).get("tag_ids", []):
                kind = self.tags[ident]["type"]
                if ident not in tags + left_out and kind not in ("Community", "Competition"):
                    tags.append(ident)
            source = {"codes": self.modes.get(body.get("tag_set_id", 0), {}).get("codes", {})}
            self.codes_for(source, body | {"copying": True})
            made = self.mode(
                body["name"], body["type"], comm, body["start_date"], body["end_date"], tags
            )
            self.modes[made]["codes"] = source["codes"]
            own = next(t for t in self.tags.values() if t["name"] == body["name"])
            own["desc"] = body["desc"]
            return self.mode_json(self.modes[made])
        if self.ignore_updates:
            return "Success"
        if path == "/tag_set/update":
            mode = self.modes[body["tag_set_id"]]
            self.codes_for(mode, body)
            if "name" in body:
                own = next(t for t in self.tags.values() if t["name"] == mode["name"])
                own["name"] = mode["name"] = body["name"]
            for field in ("type", "start_date", "end_date"):
                mode[field] = body.get(field, mode[field])
            mode["tag_ids"] = [
                i
                for i in [*mode["tag_ids"], *body.get("add_tag_ids", [])]
                if i not in body.get("remove_tag_ids", [])
            ]
            return "Success"
        if path == "/tag/update":
            if "name" in body:
                self.free(body["name"])
            self.tags[body["tag_id"]] |= {k: body[k] for k in ("name", "desc", "type") if k in body}
            return "Success"
        if path == "/tag_set/delete":
            mode = self.named(body["name"])
            if mode["name"] in self.played:
                raise Refused(412, "Could not delete, games have been played")
            del self.modes[mode["id"]]
            return {"msg": "deleted"}
        raise Refused(404, "Not Found")


def serve(world: World, port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size) or b"{}")
            path, _, asked = self.path.partition("?")
            query, auth = dict(parse_qsl(asked)), self.headers.get("Authorization")
            world.requests.append((self.command, path, body, auth))
            try:
                status, kind = 200, "application/json"
                out = json.dumps(world.answer(self.command, path, body, auth, query))
            except Refused as no:
                status, kind = no.status, "text/html"
                out = f"<!doctype html><title>{no.status}</title><h1>No</h1><p>{no.reason}</p>"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(out.encode())))
            self.end_headers()
            self.wfile.write(out.encode())

        do_GET = do_POST = handle_any

        def log_message(self, *_: Any) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


if __name__ == "__main__":
    real = Path(__file__).parent.parent / "practice.json"
    practice = World.from_file(real) if real.exists() else World()
    practice.staff = True
    practice.version_codes()
    url = f"http://127.0.0.1:{serve(practice).server_port}"
    with tempfile.TemporaryDirectory() as home:
        env = os.environ | {"RIO_API_URL": url, "RIO_API_KEY": KEY}
        env |= {"XDG_CONFIG_HOME": home, "XDG_CACHE_HOME": home}
        command = [sys.executable, "-m", "rio_cli", *sys.argv[1:]]
        sys.exit(subprocess.run(command, env=env).returncode)
