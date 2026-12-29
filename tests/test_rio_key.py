"""Signing in with a Rio Key, on a Rio Web that doesn't take API keys yet."""

from __future__ import annotations

import pytest
from fake_rio import RIO_KEY

CHANGE = ("mode", "update", "102", "--type", "League", "--yes")
NO_KEY = {"RIO_API_KEY": ""}


@pytest.fixture
def old(world):
    world.old = world.staff = True
    return world


@pytest.fixture
def signed(rio, old):
    """``rio`` with a Rio Key saved."""
    assert rio("key", "set-rio-key", stdin=f"{RIO_KEY}\n", **NO_KEY).code == 0
    return lambda *args, **extra: rio(*args, **NO_KEY, **extra)


def test_changes_work_with_a_rio_key(signed, old):
    done = signed(*CHANGE)
    assert done.code == 0, done.err
    assert old.modes[102]["type"] == "League"


def test_the_key_goes_in_the_body_and_nowhere_else(signed, old):
    for command in (CHANGE, ("mod", "check", "Toad"), ("mod", "ban", "Toad", "--yes")):
        assert signed(*command).code == 0
    changed = [body for method, path, body, _ in old.requests if path == "/tag_set/update"]
    assert changed[0]["rio_key"] == RIO_KEY
    assert not any(auth for *_, auth in old.requests)
    # An address would end up in the server's log.
    assert not any("key" in path or "key" in body for how, path, body, _ in old.requests
                   if how == "GET")  # fmt: skip


def test_it_is_never_shown(signed):
    shown = signed("key", "show")
    assert "Rio Key" in shown.out
    assert "ends in 5678" in shown.out
    assert RIO_KEY not in shown.out + shown.err
    assert signed("key", "show", "--json").json["kind"] == "Rio Key"


def test_it_is_only_for_its_server(signed):
    other = signed("key", "show", "--json", RIO_API_URL="http://other.test")
    assert other.json["key"] is None


def test_a_community_key_is_not_one(rio, old):
    done = rio("key", "set-rio-key", stdin="ABCD\n", **NO_KEY)
    assert done.code == 1
    assert "community key" in done.err


def test_a_ban_needs_no_sign_in(signed, old):
    assert signed("mod", "ban", "Toad", "--yes", "--json").json["banned"] is True
    assert old.banned == {6, 7}
    assert signed("mod", "unban", "Toad", "--yes").code == 0
    assert old.banned == {6}


def test_a_ban_by_someone_else_says_who_can(signed, old):
    old.staff = False
    done = signed("mod", "ban", "Toad", "--yes")
    assert done.code == 1
    assert "Rio's staff" in done.err


def test_listing_the_banned_says_why_it_fails(signed):
    done = signed("mod", "banned")
    assert done.code == 1
    assert "until it's updated" in done.err


def test_each_server_says_when_it_wants_the_other_key(rio, signed, old):
    done = rio(*CHANGE)
    assert done.code == 3
    assert "rio key set-rio-key" in done.err
    old.old = False
    done = signed(*CHANGE)
    assert done.code == 3
    assert "rio key create" in done.err


def test_making_an_api_key_replaces_it(terminal, signed, old):
    old.old = False
    t = terminal("key", "create", **NO_KEY)
    t.see("email")
    t.press("matt@example.test", "enter")
    t.see("Password")
    t.press("letmein", "enter")
    assert t.finish() == 0
    assert signed("key", "show", "--json").json["kind"] == "API key"
    assert signed(*CHANGE).code == 0


def test_signing_in_with_a_password_does_not_send_it(terminal, signed, old):
    t = terminal("key", "create", **NO_KEY)
    t.see("email")
    t.press("matt@example.test", "enter")
    t.see("Password")
    t.press("letmein", "enter")
    assert t.finish() == 1
    assert "set-rio-key" in t.text()
    (body,) = [body for _, path, body, _ in old.requests if path == "/login/"]
    assert "rio_key" not in body
