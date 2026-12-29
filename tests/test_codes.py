"""``rio code``, and Gecko codes on game modes, as a script and in the menu."""

from __future__ import annotations

import pytest

OLD, FIXED = "04000000 60000000\n", "04000000 60000000\n04000004 60000001\n"
MODE = "S13 Superstars Off"


@pytest.fixture
def world(world):
    """A Rio Web with versioned codes: Clock is a community's, at 1.1 and a 2.0 in beta."""
    world.staff = True
    world.version_codes()
    clock = world.code("Clock", 2, OLD, "Adds a clock")
    world.version(clock, 1, FIXED, desc="Adds a clock", notes="Stops at zero")
    world.version(clock, 2, "04000000 60000009\n", desc="A new clock", notes="Rewritten")
    world.codes[clock]["beta"].add(2)
    next(m for m in world.modes.values() if m["name"] == "NPSS 22")["codes"] = {clock: 1}
    return world


def sent(world, path: str) -> list[dict]:
    return [body for _, where, body, _ in world.requests if where == path]


def codes_on(world, name: str) -> dict[str, int]:
    mode = next(m for m in world.modes.values() if m["name"] == name)
    return {world.codes[ident]["name"]: major for ident, major in mode["codes"].items()}


def test_list_and_show(rio):
    rows = {row["name"]: row for row in rio("code", "list", "--json").json}
    assert rows["Clock"]["latest_version"] == "1.1"
    assert rows["Clock"]["current_modes"] == [{"id": 105, "name": "NPSS 22", "version": "1.1"}]
    assert "code" not in rows["Clock"]["versions"][0]
    shown = rio("code", "show", "clock", "--json").json
    assert [(v["version"], v["beta"]) for v in shown["versions"]] == [
        ("1.0", False),
        ("1.1", False),
        ("2.0", True),
    ]
    assert shown["versions"][1]["code"] == FIXED
    assert "NPSS 22 (1.1)" in rio("code", "show", "Clock").out
    assert "Adds a clock" in rio("code", "list", "clock").out


def test_retired_codes_are_listed_when_asked_for(rio, world):
    world.codes[2]["retired"] |= {1, 2}
    assert "Clock" not in rio("code", "list").out
    assert "Add --all" in rio("code", "list").err
    assert "Clock" in rio("code", "list", "--all").out


def test_text_prints_only_the_code(rio):
    assert rio("code", "text", "Clock").out == FIXED
    assert rio("code", "text", "Clock", "--version", "1.0").out == OLD
    assert rio("code", "text", "Clock", "--version", "2").out == "04000000 60000009\n"
    missing = rio("code", "text", "Clock", "--version", "3")
    assert missing.code == 1
    assert "It has 2.0, 1.1, 1.0" in missing.err


def test_the_codes_a_game_was_played_with(rio):
    assert "Clock\t1.1" in rio("code", "played", "77").out
    assert rio("code", "played", "78").code == 1


def test_create_reads_a_code_with_its_name_and_notes(rio, world, tmp_path):
    file = tmp_path / "my code.txt"
    file.write_text("$New One [Me]\n04000000 6000000a\n\n04000008 60000000\n*what it does\n")
    done = rio(
        *("code", "create", "New One", "-c", "Netplay Superstars", "--authors", "Me"),
        *("--description", "Does it", "--file", str(file), "--yes", "--json"),
    )
    assert done.code == 0, done.err
    assert done.json["latest_version"] == "1.0"
    (body,) = sent(world, "/gecko_codes/create")
    assert body["code"] == "04000000 6000000A\n04000008 60000000\n"
    assert (body["beta"], body["in_download_list"]) == (False, False)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("04000000 6000000\n", "Line 1 isn't Gecko code"),
        ("$One\n04000000 60000000\n$Two\n04000000 60000000\n", "more than one"),
        ("$Only a name\n", "no Gecko code in that"),
    ],
)
def test_text_that_isnt_one_gecko_code_is_refused(rio, world, text, said):
    refused = rio(
        *("code", "publish", "Clock", "--version", "fix", "--notes", "x", "--file", "-", "--yes"),
        stdin=text,
    )
    assert refused.code == 2
    assert said in refused.err
    assert not sent(world, "/gecko_codes/publish")


def test_a_fix_says_which_modes_get_it(rio, world):
    fix = ("code", "publish", "Clock", "--version", "fix", "--notes", "Faster", "--file", "-")
    dry = rio(*fix, "--dry-run", "--json", stdin=OLD)
    assert dry.json["game_modes"] == ["NPSS 22"]
    assert dry.json["version"] == "1.2"
    assert "Goes live in 1  NPSS 22" in dry.err
    assert not sent(world, "/gecko_codes/publish")
    assert rio(*fix, stdin=OLD).code == 2
    done = rio(*fix, "--yes", "--json", stdin=OLD)
    assert (done.json["latest_version"], done.json["game_modes"]) == ("1.2", ["NPSS 22"])
    assert "beta" not in sent(world, "/gecko_codes/publish")[0]


def test_a_new_major_version_reaches_no_mode(rio, world):
    done = rio(
        *("code", "publish", "Clock", "--version", "new", "--notes", "x", "--file", "-"),
        *("--authors", "Someone", "--beta", "--yes", "--json"),
        stdin=OLD,
    )
    assert done.json["versions"][-1]["version"] == "3.0"
    assert done.json["versions"][-1]["authors"] == "Someone"
    assert done.json["game_modes"] == []
    assert sent(world, "/gecko_codes/publish")[0]["beta"] is True


def test_rio_webs_own_reason_is_passed_on(rio):
    refused = rio(
        *("code", "publish", "Clock", "--version", "1.7", "--notes", "x", "--file", "-", "--yes"),
        stdin=OLD,
    )
    assert refused.code == 1
    assert "1.7 skips ahead" in refused.err


def test_releasing_finds_the_only_beta_and_says_when_there_is_nothing_to_do(rio, world):
    assert "Released Clock v2" in rio("code", "release", "Clock", "--yes").err
    assert world.codes[2]["beta"] == set()
    assert "already released" in rio("code", "release", "Clock", "--major", "2", "--yes").err
    assert len(sent(world, "/gecko_codes/release")) == 1


def test_a_version_has_to_be_named_when_it_could_be_either(rio, world):
    unsure = rio("code", "retire", "Clock", "--yes")
    assert unsure.code == 2
    assert "--major: 2, 1" in unsure.err
    assert rio("code", "retire", "Clock", "--major", "1.1", "--yes").code == 0
    assert world.codes[2]["retired"] == {1}
    assert rio("code", "bring-back", "Clock", "--yes").code == 0
    assert world.codes[2]["retired"] == set()


def test_replacing_moves_modes(rio, world):
    done = rio(
        *("code", "replace", "Clock", "--major", "1", "--with", "Manual Fielder Select"),
        *("--yes", "--json"),
    )
    assert done.json["game_modes"] == ["NPSS 22"]
    assert codes_on(world, "NPSS 22") == {"Manual Fielder Select": 1}
    itself = rio("code", "replace", "Clock", "--major", "2", "--with", "Clock@2", "--yes")
    assert "with itself" in itself.err


def test_adopting_and_giving(rio, world):
    assert rio("code", "adopt", "Clock", "--download", "on", "--yes").code == 0
    assert (world.codes[2]["comm_id"], world.codes[2]["in_download_list"]) == (1, True)
    given = rio("code", "give", "Clock", "-c", "Netplay Superstars", "--yes")
    assert given.code == 0, given.err
    assert (world.codes[2]["comm_id"], world.codes[2]["in_download_list"]) == (2, False)
    world.staff = False
    assert rio("code", "adopt", "Clock", "--yes").code == 3


def test_update_sends_the_version_its_details_are_for(rio, world):
    done = rio("code", "update", "Clock", "--description", "Better", "--yes", "--json")
    assert done.json["description"] == "Better"
    rio("code", "update", "Clock", "--name", "Shot Clock", "--yes")
    assert sent(world, "/gecko_codes/update") == [
        {"gecko_code_id": 2, "version": "1.1", "description": "Better"},
        {"gecko_code_id": 2, "name": "Shot Clock"},
    ]


# --- on game modes ---------------------------------------------------------------------------


def test_codes_are_apart_from_tags(rio):
    mode = rio("mode", "show", MODE, "--json").json
    assert [tag["name"] for tag in mode["tags"]] == ["Superstars Off"]
    assert [(c["name"], c["version"]) for c in mode["gecko_codes"]] == [
        ("Manual Fielder Select", "1.0")
    ]
    assert "Manual Fielder" not in rio("tag", "list").out
    assert "rio code list" in rio("tag", "list", "--type", "Gecko Code").err


def test_adding_switching_and_removing_codes(rio, world):
    assert rio("mode", "update", MODE, "--add-code", "Clock", "--yes").code == 0
    assert codes_on(world, MODE) == {"Manual Fielder Select": 1, "Clock": 1}
    switched = rio("mode", "update", MODE, "--add-code", "Clock@2", "--yes")
    assert "1.1 → 2.0 (beta)" in switched.err
    assert codes_on(world, MODE)["Clock"] == 2
    already = rio("mode", "update", MODE, "--add-code", "Clock@2", "--yes")
    assert "already like that" in already.err
    assert rio("mode", "update", MODE, "--remove-code", "Clock", "--yes").code == 0
    assert codes_on(world, MODE) == {"Manual Fielder Select": 1}
    twice = rio("mode", "update", MODE, "--add-code", "Clock", "--add-code", "Clock@2", "--yes")
    assert "is there twice" in twice.err


def new_mode(rio, *more: str):
    return rio(
        *("mode", "create", "S14", "-c", "Project Rio", "--type", "Season", "--start", "today"),
        *("--end", "+90d", *more, "--yes", "--json"),
    )


def test_copying_keeps_versions(rio, world):
    rio("mode", "update", MODE, "--add-code", "Clock@2", "--yes")
    world.codes[2]["beta"].clear()
    world.version(2, 3, OLD, desc="x")
    made = new_mode(rio, "--copy-from", MODE, "--remove-code", "Manual Fielder Select")
    assert made.code == 0, made.err
    assert codes_on(world, "S14") == {"Clock": 2}
    assert [tag["name"] for tag in made.json["tags"]] == ["Superstars Off"]


def test_copying_a_retired_code_says_what_to_do(rio, world):
    world.codes[1]["retired"].add(1)
    refused = new_mode(rio, "--copy-from", MODE)
    assert refused.code == 1
    assert "is retired" in refused.err
    assert "Take it off the new mode" in refused.err
    assert new_mode(rio, "--copy-from", MODE, "--remove-code", "Manual Fielder Select").code == 0


def test_a_change_that_wasnt_saved_is_reported(rio, world):
    world.ignore_updates = True
    done = rio("mode", "update", MODE, "--add-code", "Clock", "--yes")
    assert done.code == 1
    assert "didn't save: code Clock" in done.err


def test_a_rio_web_from_before_versions_still_has_codes_as_tags(rio, world):
    world.codes = None
    assert "Manual Fielder Select" in rio("tag", "list").out
    assert "gecko_codes" not in rio("mode", "show", MODE, "--json").json
    refused = rio("code", "list")
    assert refused.code == 1
    assert "doesn't have versioned Gecko codes yet" in refused.err
    assert new_mode(rio, "--copy-from", MODE).code == 0


# --- at a terminal ------------------------------------------------------------------------------


def open_code(terminal, name: str = "Clock"):
    menu = terminal()
    menu.see("Manage")
    menu.press("down", "down", "enter")
    menu.see("New Gecko code")
    menu.press(*name)
    menu.see("1 found")
    menu.press("enter")
    menu.see("Publish a version")
    return menu


def action(menu, label: str) -> None:
    for _ in range(14):
        if f"❯ {label}" in menu.settle(0.1):
            menu.press("enter")
            return
        menu.press("down")
    raise AssertionError(f"no {label!r}:\n{menu.text()}")


def test_publishing_a_live_fix_needs_the_codes_name(terminal, world):
    menu = open_code(terminal)
    action(menu, "Publish a version")
    assert "a fix to 1.1, for 1 game mode" in menu.see("plays differently")
    menu.press("enter")
    menu.see("paste the code")
    menu.child.send(f"\x1b[200~$Clock [Me]\r\n{OLD}\x1b[201~")
    menu.see("1 line")
    menu.press("enter")
    menu.settle()
    menu.press(*"Quicker", "enter", "enter", "enter")
    menu.see("❯ Review and publish")
    menu.press("enter")
    menu.see("Type the name to publish it to 1 game mode")
    menu.press("y", "enter")
    menu.see("Nothing was changed")
    assert not sent(world, "/gecko_codes/publish")
    menu.press("enter")
    menu.see("Type the name")
    menu.press(*"Clock", "enter")
    menu.see("Published Clock 1.2, live in 1 game mode")
    assert sent(world, "/gecko_codes/publish")[0]["code"] == OLD


@pytest.mark.parametrize(
    ("args", "path"),
    [
        (("code", "retire", "Clock", "--major", "1"), "/gecko_codes/retire"),
        (("code", "replace", "Clock", "--major", "1", "--with", "Clock@2"), "/gecko_codes/retire"),
        (("code", "adopt", "Clock"), "/gecko_codes/adopt"),
        (("mode", "update", MODE, "--add-code", "Clock"), "/tag_set/update"),
    ],
)
def test_changes_that_reach_other_people_need_the_name(terminal, world, args, path):
    for typed, code in (("yes", 1), (MODE if args[0] == "mode" else "Clock", 0)):
        asked = terminal(*args)
        asked.see("Type the name to")
        asked.press(*typed, "enter")
        assert asked.finish() == code
        assert len(sent(world, path)) == (code == 0)


def test_a_smaller_change_only_needs_a_yes(terminal, world):
    asked = terminal("code", "release", "Clock")
    asked.see("Go ahead?")
    asked.press("y")
    asked.see("Released Clock v2")
    assert asked.finish() == 0


def test_actions_are_only_the_ones_a_code_can_have(terminal, world):
    screen = open_code(terminal).text()
    assert "Release a beta" in screen
    assert "Make it Rio's" in screen
    assert "Bring back" not in screen
    assert "Give to a community" not in screen
    assert "Download Codes" not in screen


def test_switching_a_modes_version_in_the_menu(terminal, world):
    menu = terminal("mode", "update", "NPSS 22")
    menu.see("Gecko codes")
    for _ in range(6):
        menu.press("down")
    menu.see("❯ Gecko codes")
    menu.press("enter")
    menu.see("Clock v1")
    menu.press(*"clock")
    menu.see("2 found")
    menu.press("down", "enter")
    menu.see("Clock v1 → v2")
    menu.press("enter")
    menu.see("Save 1 change")
    menu.press("s")
    menu.see("1.1 → 2.0 (beta)")
    menu.press("y")
    assert menu.finish() == 0
    assert codes_on(world, "NPSS 22") == {"Clock": 2}
