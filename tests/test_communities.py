"""``rio community`` and ``rio community member``, as a script and in the menu."""

from __future__ import annotations

import pytest
from fake_rio import NOT_ADMIN
from screen import Terminal

CLUB = "Netplay Superstars"
MEMBER = ("community", "member")


def standing(rio, name: str = CLUB) -> dict[str, str]:
    people = rio(*MEMBER, "list", name, "--all", "--json").json
    return {person["name"]: person["status"] for person in people}


def sent(world, path: str) -> list[dict]:
    return [body for _, where, body, _ in world.requests if where == path]


def test_list_hides_communities_with_no_current_modes(rio, world):
    world.community(3, "Quiet Club")
    world.tag("Quiet Club", "Community", 3)
    assert "Quiet Club" not in rio("community", "list").out
    assert "1 other has no current modes" in rio("community", "list").err
    rows = rio("community", "list", "--all", "--json").json
    assert [row["name"] for row in rows] == ["Project Rio", CLUB, "Quiet Club"]


def test_a_community_rio_web_leaves_out_of_its_list_is_private(rio):
    rows = {row["name"]: row["access"] for row in rio("community", "list", "--json").json}
    assert rows == {"Project Rio": "public", CLUB: "private"}
    assert rio("community", "list", "--json", RIO_API_KEY="").json[0]["access"] is None


def test_a_private_communitys_settings_are_found_through_its_sponsor(rio, world):
    shown = rio("community", "show", CLUB, "--json").json
    assert (shown["access"], shown["mode_limit"]) == ("private", 5)
    world.communities[2]["sponsor"] = None
    assert rio("community", "show", CLUB, "--json").json["mode_limit"] == 5


def test_a_join_code_is_shown_only_to_people_who_run_the_community(rio, world):
    for extra in ((), ("--json",)):
        shown = rio("community", "show", CLUB, *extra)
        assert "code-2-1" not in shown.out + shown.err
        assert "code-2-1" not in rio("community", "show", CLUB, *extra, RIO_API_KEY="").out
    assert "its admins have it" in rio("community", "show", CLUB).out
    # Rio Web only lets its admins change it, and lists it to Rio's staff.
    new = rio("community", "update", CLUB, "--join-code", "new", "--yes", "--json")
    assert new.json["join_code"] == world.communities[2]["url"]
    world.staff = True
    assert rio("community", "show", CLUB, "--json").json["join_code"] == world.communities[2]["url"]


def test_update_sends_only_what_changed(rio, world):
    done = rio(
        *("community", "update", CLUB, "--description", "New", "--access", "private"),
        *("--yes", "--json"),
    )
    assert done.code == 0, done.err
    assert done.json["description"] == "New"
    assert sent(world, "/community/update") == [{"community_id": 2, "desc": "New"}]


def test_join_code_can_be_replaced_or_turned_off_but_a_public_one_needs_none(rio, world):
    assert rio("community", "update", CLUB, "--join-code", "new", "--yes").code == 0
    assert world.communities[2]["url"] != "code-2-1"
    off = rio("community", "update", CLUB, "--join-code", "off", "--yes", "--json")
    assert off.json["join_code"] is None
    refused = rio("community", "update", "Project Rio", "--join-code", "off", "--yes")
    assert refused.code == 1
    assert "doesn't need a join code" in refused.err


def test_going_private_says_the_code_was_public(rio):
    result = rio("community", "update", "Project Rio", "--access", "private", "--dry-run")
    assert "look it up while it was public" in result.err


def test_a_limit_only_staff_can_change_is_not_reported_as_saved(rio, world):
    result = rio("community", "update", CLUB, "--mode-limit", "9", "--yes")
    assert result.code == 1
    assert "didn't save: mode limit" in result.err
    world.staff = True
    assert rio("community", "update", CLUB, "--mode-limit", "9", "--yes").code == 0


def test_create_and_the_email_that_fails_after_it(rio, world):
    world.mail_fails = True
    made = rio("community", "create", "Night Owls", "--access", "private", "--yes", "--json")
    assert made.code == 0, made.err
    assert "email about it wasn't sent" in made.err
    assert made.json["join_code"] is None
    taken = rio("community", "create", "night owls", "--access", "public", "--yes")
    assert "already in use" in taken.err


def test_only_staff_make_official_communities(rio):
    result = rio("community", "create", "Big", "--access", "public", "--official", "--yes")
    assert result.code == 3
    assert "adds every Rio account" in result.err


def test_add_brings_people_in_and_survives_a_failed_email(rio, world):
    world.mail_fails = True
    result = rio(*MEMBER, "add", CLUB, "toad", "Birdo", "--yes")
    assert result.code == 0, result.err
    assert "The email to Toad, Birdo wasn't sent" in result.err
    assert standing(rio)["Toad"] == standing(rio)["Birdo"] == "member"


def test_add_never_lifts_a_ban_or_changes_who_is_already_in(rio, world):
    result = rio(*MEMBER, "add", CLUB, "Toad", "Peach99", "--yes")
    assert result.code == 1
    assert "rio community member unban 'Netplay Superstars' Peach99" in result.err
    assert rio(*MEMBER, "add", CLUB, "Flatbread", "--yes").code == 0
    assert not sent(world, "/community/invite")


def test_letting_people_in(rio):
    assert rio(*MEMBER, "approve", CLUB, "LittleCoaks", "--yes").code == 0
    assert rio(*MEMBER, "unban", CLUB, "Peach99", "--yes").code == 0
    assert standing(rio)["LittleCoaks"] == standing(rio)["Peach99"] == "member"


@pytest.mark.parametrize("command", ["remove", "ban"])
def test_an_admin_has_to_stop_being_one_first(rio, world, command):
    # Rio Web would answer that this worked, and change nothing.
    result = rio(*MEMBER, command, CLUB, "Flatbread", "MattGree", "--yes")
    assert result.code == 1
    assert "MattGree is an admin" in result.err
    assert "remove-admin" in result.err
    assert not sent(world, "/community/manage")
    assert rio(*MEMBER, command, CLUB, "Flatbread", "--yes").code == 0
    assert standing(rio)["Flatbread"] == ("banned" if command == "ban" else "asked or left")


def test_admins_come_and_go(rio):
    assert rio(*MEMBER, "make-admin", CLUB, "Nuche", "--yes").code == 0
    assert standing(rio)["Nuche"] == "admin"
    last = rio(*MEMBER, "remove-admin", CLUB, "Nuche", "MattGree", "--dry-run")
    assert "No one will be left to run it" in last.err
    assert rio(*MEMBER, "remove-admin", CLUB, "Nuche", "--yes").code == 0
    assert standing(rio)["Nuche"] == "member"


def test_new_keys_go_only_to_members(rio, world):
    one = rio(*MEMBER, "new-key", CLUB, "Nuche", "--yes", "--json")
    assert one.json == [{"name": "Nuche", "key": "k003"}]
    everyone = rio(*MEMBER, "new-keys", CLUB, "--yes", "--json").json
    assert [each["name"] for each in everyone] == ["MattGree", "Flatbread", "Nuche"]
    assert world.members[2][5]["key"] is None, "someone banned shouldn't get a key"
    assert rio(*MEMBER, "revoke-key", CLUB, "Nuche", "--yes").code == 0
    assert world.members[2][3]["key"] is None


def test_remove_everyone_leaves_the_admins(rio):
    assert rio(*MEMBER, "remove-everyone", CLUB, "--yes").code == 0
    now = standing(rio)
    assert (now["MattGree"], now["Flatbread"], now["Peach99"]) == (
        "admin",
        "asked or left",
        "banned",
    )


def test_staff_can_manage_a_private_community_whose_members_they_cannot_see(rio, world):
    world.staff = True
    del world.members[2][1]
    assert rio(*MEMBER, "list", CLUB).code == 1
    assert rio(*MEMBER, "ban", CLUB, "Flatbread", "--yes").code == 0
    assert world.members[2][2]["banned"]
    world.members[2][3]["admin"] = True
    result = rio(*MEMBER, "remove", CLUB, "Nuche", "--yes")
    assert result.code == 1
    assert "didn't change Nuche" in result.err


def test_an_account_with_no_name_breaks_nothing(rio, world):
    world.member(2, 9)
    assert standing(rio)["#9"] == "member"


def test_someone_who_is_not_an_admin_is_told_so(rio):
    # Names still work, since the community's list is public.
    result = rio(*MEMBER, "ban", "Project Rio", "Nuche", "--yes", RIO_API_KEY=NOT_ADMIN)
    assert result.code == 3
    assert "Only an admin" in result.err


def test_copying_a_mode_is_left_to_rio_web(rio, world):
    # Sending a Gecko code's tag id adds its newest version, not the one that was copied.
    made = rio(
        *("mode", "create", "S14 Off", "-c", "Project Rio", "--type", "season"),
        *("--start", "2027-01-01", "--end", "2027-03-31", "--copy-from", "102"),
        *("--tag", "No Bunting", "--remove-tag", "Superstars Off", "--yes", "--json"),
    )
    assert [tag["name"] for tag in made.json["tags"]] == ["Manual Fielder Select", "No Bunting"]
    (body,) = sent(world, "/tag_set/create")
    assert (body["tag_set_id"], body["add_tag_ids"], body["remove_tag_ids"]) == (102, [6], [3])


# --- in the menu ----------------------------------------------------------------------------


def open_community(t: Terminal, name: str = "netplay") -> None:
    t.see("Manage")
    t.press("down", "enter")
    t.see("+ New community")
    t.press(name, "enter")
    t.see("Join code")


def test_a_community_is_a_form_and_its_members_a_screen(terminal, world):
    t = terminal()
    open_community(t)
    t.press("down", "enter")
    t.see("All about")
    t.press("!", "enter")
    t.see("Save 1 change")
    t.press("s")
    t.see("Apply?")
    t.press("y")
    t.see("✓ Updated Netplay Superstars")
    assert world.communities[2]["desc"].endswith("!")
    t.press("down", "down", "down", "down", "enter")
    t.see("+ Add people")
    t.press("flat", "enter")
    screen = t.see("Make admin")
    assert "Remove admin" not in screen
    assert "Let in" not in screen
    t.press("enter")
    t.see("Go ahead?")
    t.press("y")
    screen = t.see("Remove admin")
    assert "✓ Flatbread can now run" in screen
    assert "  Ban " not in screen
    t.press("esc")
    t.see("+ Add people")
    t.press("esc")
    t.see("Join code")
    t.press("ctrl-c")
    assert t.finish() == 0
    assert "rio community member make-admin 'Netplay Superstars' Flatbread" in t.text()


def test_adding_several_people_from_a_search(terminal, world):
    t = terminal()
    open_community(t)
    t.press("up", "up", "up", "enter")
    t.see("+ Add people")
    t.press("add", "enter")
    t.see("Who?")
    t.press("toad", "enter")
    t.see("● Toad")
    t.press("birdo", "enter")
    t.see("● Birdo")
    t.press("enter")
    t.see("Go ahead?")
    t.press("y")
    t.see("Toad, Birdo joined")
    assert world.members[2][7]["active"]


def test_a_new_key_is_shown_and_not_kept_after_quitting(terminal):
    t = terminal()
    open_community(t)
    t.press("up", "up", "up", "enter")
    t.see("+ Add people")
    t.press("nuche", "enter")
    t.see("New community key")
    t.press("new community", "enter")
    t.see("Go ahead?")
    t.press("y")
    t.see("k003")
    t.press("ctrl-c")
    assert t.finish() == 0
    assert "k003" not in t.text()


def test_a_public_community_has_no_join_code_to_change(terminal):
    t = terminal()
    open_community(t, "project")
    t.press("down", "down", "down", "enter")
    t.see("Only a private community needs a code")


def test_a_crowded_community_opens_on_its_admins(terminal, world):
    for user in range(100, 200):
        world.users[user] = f"Player{user}"
        world.member(1, user)
    t = terminal()
    open_community(t, "project")
    t.press("up", "up", "up", "enter")
    screen = t.see("Show 102 others")
    assert "MattGree" in screen
    assert "Player" not in screen
    t.press("player150", "enter")
    t.see("Make admin")
