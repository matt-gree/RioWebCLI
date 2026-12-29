"""``rio tag create`` and ``rio tag update``, as a script and in the menu."""

from __future__ import annotations

import pytest
from fake_rio import NOT_ADMIN

MODE = "S13 Superstars Off"
LONG = "Players take turns to pick one character each until both teams are full, and then swap."


def sent(world, path: str) -> list[dict]:
    return [body for _, where, body, _ in world.requests if where == path]


def test_create(rio, world):
    new = ("tag", "create", "Pitch Limit", "-c", "Netplay Superstars", "--description", "Ninety")
    dry = rio(*new, "--dry-run", "--json")
    assert dry.json == {
        "dry_run": True,
        "create": "Pitch Limit",
        "community": "Netplay Superstars",
    }
    assert rio(*new).code == 2
    assert not sent(world, "/tag/create")
    made = rio(*new, "--yes", "--json")
    assert made.code == 0, made.err
    assert made.json["type"] == "Component"
    assert made.json["community"] == "Netplay Superstars"
    assert "Ninety" in rio("tag", "list", "pitch limit").out
    again = rio(*new, "--yes")
    assert again.code == 1
    assert "Name already in use" in again.err


def test_create_names_everything_it_needs(rio):
    missing = rio("tag", "create", "Pitch Limit", "--yes")
    assert missing.code == 2
    assert "Missing --community, --description" in missing.err


def test_gecko_codes_are_not_made_here(rio):
    refused = rio(
        *("tag", "create", "X", "-c", "Project Rio", "--description", "x"),
        *("--type", "Gecko Code", "--yes"),
    )
    assert refused.code == 2


def test_update_says_which_modes_have_it(rio, world):
    change = ("tag", "update", "Superstars Off", "--description", "No star hits")
    dry = rio(*change, "--dry-run", "--json").json
    assert dry["current_modes"] == [MODE]
    assert dry["changes"] == [
        {"what": "Description", "before": "Superstars Off rule", "after": "No star hits"}
    ]
    assert not sent(world, "/tag/update")
    done = rio(*change, "--yes", "--json")
    assert done.json["description"] == "No star hits"
    assert "Current modes  1: S13 Superstars Off" in done.err
    assert "which will show the change too" in done.err
    assert sent(world, "/tag/update") == [{"tag_id": 3, "desc": "No star hits"}]
    assert "already like that" in rio(*change, "--yes").err


def test_update_name_and_type(rio, world):
    done = rio("tag", "update", "Big Balla", "--name", "Bigger", "--type", "test", "--yes")
    assert done.code == 0, done.err
    assert sent(world, "/tag/update") == [{"tag_id": 5, "name": "Bigger", "type": "Test"}]


def test_a_name_that_is_the_same_to_rio_web_says_why(rio):
    refused = rio("tag", "update", "Big Balla", "--name", "BIG BALLA", "--yes")
    assert refused.code == 1
    assert "It can't change only the capitals" in refused.err
    taken = rio("tag", "update", "Big Balla", "--name", "No Bunting", "--yes")
    assert "capitals" not in taken.err


def test_a_gecko_codes_type_is_kept_on_an_older_rio_web(rio, world):
    """That server deletes the code when its tag gets another type."""
    refused = rio("tag", "update", "Manual Fielder Select", "--type", "Component", "--yes")
    assert refused.code == 1
    assert "deletes the code" in refused.err
    assert not sent(world, "/tag/update")
    assert rio("tag", "update", "Manual Fielder Select", "--description", "x", "--yes").code == 0


@pytest.mark.parametrize("name", [MODE, "Project Rio"])
def test_tags_rio_web_makes_are_not_found(rio, name):
    assert rio("tag", "update", name, "--description", "x", "--yes").code == 2


def test_only_admins(rio):
    change = ("tag", "update", "Big Balla", "--description", "x", "--yes")
    assert rio(*change, RIO_API_KEY=NOT_ADMIN).code == 3


def test_a_change_that_wasnt_saved_is_reported(rio, world):
    world.ignore_updates = True
    done = rio("tag", "update", "Big Balla", "--description", "x", "--yes")
    assert done.code == 1
    assert "didn't save: description" in done.err


# --- at a terminal ------------------------------------------------------------------------------


def test_a_tag_on_current_modes_needs_its_name(terminal, world):
    for typed, code in (("yes", 1), ("Superstars Off", 0)):
        asked = terminal("tag", "update", "Superstars Off", "--description", "New rule")
        asked.see("Type the name to change it in 1 game mode")
        asked.press(*typed, "enter")
        assert asked.finish() == code
        assert len(sent(world, "/tag/update")) == (code == 0)


def test_a_tag_on_no_current_mode_needs_a_yes(terminal, world):
    asked = terminal("tag", "update", "No Bunting", "--description", "New rule")
    asked.see("Apply?")
    asked.press("y")
    assert asked.finish() == 0


def test_making_and_editing_one_in_the_menu(terminal, world):
    menu = terminal()
    menu.see("Manage")
    menu.press("down", "down", "down", "enter")
    menu.see("+ New tag")
    menu.press("up")
    menu.see("❯ + New tag")
    menu.press("enter")
    menu.see("❯ Name")
    menu.press(*"Snake", "enter")
    menu.see("Netplay Superstars")
    menu.press("enter")
    menu.see("❯ Description")
    menu.press(*LONG, "enter")
    menu.see("Review and create")
    menu.press("s")
    menu.see("Create it?")
    menu.press("y")
    menu.see("Created Snake")
    assert "❯ Snake" in menu.text()
    menu.press("enter")
    # The whole rule is there to read, on as many lines as it takes.
    assert "and then swap." in menu.see("Where it's used")
    menu.press("enter", " ", "2", "enter")
    menu.see("Snake → Snake 2")
    menu.press("s")
    menu.see("Apply?")
    menu.press("y")
    menu.see("Updated Snake 2")
    menu.press("q", "esc", "esc")


def test_a_form_too_tall_for_the_window_keeps_to_a_line_each(terminal, world):
    world.tags[5]["desc"] = f"{LONG} " * 9
    menu = terminal("tag", "update", "Big Balla")
    assert "…" in menu.see("❯ Name")
