"""``rio`` as a script or an agent uses it: no terminal, nothing asked."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fake_rio import KEY, NOT_ADMIN


def writes(world):
    return [r for r in world.requests if r[1].endswith(("/create", "/update", "/delete"))]


def test_bare_rio_prints_help_instead_of_hanging(rio):
    result = rio()
    assert result.code == 0
    assert "Usage: rio" in result.out


def test_list_hides_ended_modes_until_asked(rio):
    assert "S12" not in rio("mode", "list").out
    assert "1 ended mode" in rio("mode", "list").err
    assert "S12" in rio("mode", "list", "--all").out


def test_list_is_tab_separated_in_a_pipe(rio):
    header, first, *_ = rio("mode", "list").out.splitlines()
    assert header.split("\t")[:2] == ["ID", "Name"]
    assert len(first.split("\t")) == len(header.split("\t"))


def test_list_by_community(rio):
    modes = rio("mode", "list", "-c", "netplay superstars", "--json").json
    assert [mode["name"] for mode in modes] == ["NPSS 22"]
    assert modes[0]["status"] == "upcoming"


@pytest.mark.parametrize("name", ["S13 Superstars Off", "s13superstarsoff", "102", "#102"])
def test_a_mode_is_found_by_name_or_id(rio, name):
    shown = rio("mode", "show", name, "--json").json
    assert shown["name"] == "S13 Superstars Off"
    assert shown["description"] == "About S13 Superstars Off"
    assert [tag["name"] for tag in shown["tags"]] == ["Manual Fielder Select", "Superstars Off"]


def test_a_typo_gets_a_suggestion_and_json_errors_are_json(rio):
    result = rio("mode", "show", "s13 superstar off", "--json")
    assert result.code == 2
    assert result.out == ""
    assert "'S13 Superstars Off'" in json.loads(result.err)["error"]["message"]


def test_missing_inputs_are_all_named(rio):
    result = rio("mode", "create", "S14")
    assert result.code == 2
    assert "Missing --community, --type, --start, --end" in result.err


def test_ladder_is_ranked(rio):
    rows = rio("mode", "ladder", "102", "--json").json
    assert [(row["rank"], row["user"]) for row in rows] == [(1, "Flatbread"), (2, "MattGree")]
    assert len(rio("mode", "ladder", "102", "--top", "1", "--json").json) == 1


def test_a_change_needs_yes_without_a_terminal(rio, world):
    result = rio("mode", "update", "102", "--end", "2027-03-01")
    assert result.code == 2
    assert "--yes" in result.err
    assert not writes(world)


def test_dry_run_changes_nothing(rio, world):
    result = rio("mode", "update", "102", "--end", "2027-03-01", "--dry-run", "--json")
    assert result.code == 0
    assert result.json["changes"][0]["what"] == "End"
    assert not writes(world)


def test_update_everything_at_once(rio, world):
    result = rio(
        *("mode", "update", "102", "--name", "S13 Off", "--description", "The main ladder"),
        *("--end", "03-01-2027", "--add-tag", "no bunting", "--remove-tag", "Superstars Off"),
        *("--yes", "--json"),
    )
    assert result.code == 0, result.err
    assert result.json["name"] == "S13 Off"
    assert result.json["description"] == "The main ladder"
    assert result.json["end"] == "2027-03-01T23:59:59-05:00"
    assert [t["name"] for t in result.json["tags"]] == ["Manual Fielder Select", "No Bunting"]
    assert all(auth == f"ApiKey {KEY}" for *_, auth in writes(world))
    assert not any(KEY in json.dumps(body) for _, _, body, _ in world.requests)


def test_update_to_what_it_already_is_sends_nothing(rio, world):
    result = rio("mode", "update", "102", "--type", "season", "--yes")
    assert (result.code, writes(world)) == (0, [])
    assert "already like that" in result.err


def test_success_that_saved_nothing_is_a_failure(rio, world):
    world.ignore_updates = True
    result = rio("mode", "update", "102", "--type", "League", "--yes")
    assert result.code == 1
    assert "didn't save: type" in result.err


def test_dates_the_wrong_way_round_never_reach_the_server(rio, world):
    result = rio("mode", "update", "102", "--end", "2020-01-01", "--yes")
    assert result.code == 1
    assert "before it starts" in result.err
    assert not writes(world)


def test_create_copies_tags_and_can_be_deleted(rio):
    made = rio(
        *("mode", "create", "S14 Off", "-c", "Project Rio", "--type", "season"),
        *("--start", "2027-01-01", "--end", "2027-03-31", "--copy-from", "102"),
        *("--tag", "No Bunting", "--description", "Next", "--yes", "--json"),
    )
    assert made.code == 0, made.err
    names = [tag["name"] for tag in made.json["tags"]]
    assert names == ["Manual Fielder Select", "No Bunting", "Superstars Off"]
    assert rio("mode", "delete", "S14 Off", "--yes").code == 0
    assert rio("mode", "show", "S14 Off").code == 2


def test_a_refusal_is_in_the_servers_words(rio):
    result = rio("mode", "delete", "S12 Superstars Off", "--yes")
    assert result.code == 1
    assert "games have been played" in result.err


def test_a_change_without_a_key_says_how_to_get_one(rio, world):
    result = rio("mode", "update", "102", "--type", "League", "--yes", RIO_API_KEY="")
    assert result.code == 3
    assert "rio key create" in result.err
    assert not writes(world)


def test_a_bad_key_is_not_allowed(rio):
    result = rio("mode", "update", "102", "--type", "League", "--yes", RIO_API_KEY="wrong")
    assert result.code == 3


def test_server_down_and_unreachable_fail_cleanly(rio, world):
    world.down = True
    assert rio("mode", "list").code == 1
    result = rio("mode", "list", RIO_API_URL="http://127.0.0.1:9")
    assert result.code == 1
    assert "Traceback" not in result.err


def test_a_saved_key_is_private_and_only_for_its_server(rio, env):
    assert rio("key", "set", stdin="abcdefgh12345\n", RIO_API_KEY="").code == 0
    path = Path(env["XDG_CONFIG_HOME"]) / "rio" / "keys.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    shown = rio("key", "show", RIO_API_KEY="")
    assert "ends in 2345" in shown.out
    assert "abcdefgh" not in shown.out + shown.err
    other = rio("key", "show", "--json", RIO_API_KEY="", RIO_API_URL="http://other.test")
    assert other.json["key"] is None
    assert rio("key", "remove", RIO_API_KEY="").code == 0
    assert rio("key", "show", "--json", RIO_API_KEY="").json["key"] is None


def test_control_characters_from_the_server_are_not_printed(rio, world):
    world.modes[102]["name"] = "Evil \x1b[31mred"
    assert "\x1b" not in rio("mode", "list").out


def test_a_closed_pipe_is_quiet(env):
    command = f"{sys.executable} -m rio_cli mode list --all | true"
    done = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True)
    assert "Traceback" not in done.stderr
    assert "BrokenPipe" not in done.stderr


def test_tab_completion_offers_names_without_asking_the_server_again(rio, world):
    complete = {"_RIO_COMPLETE": "fish_complete", "COMP_WORDS": "rio mode show s13"}
    first = rio(COMP_CWORD="s13", **complete)
    assert "S13 Superstars Off" in first.out
    world.down = True
    assert "S13 Superstars Off" in rio(COMP_CWORD="s13", **complete).out


def test_no_modes_is_not_an_error(rio, world):
    world.modes.clear()
    assert rio("mode", "list").code == 0
    assert rio("mode", "list", "--json").json == []


def test_someone_who_is_not_an_admin_is_told_so(rio):
    result = rio("mode", "update", "102", "--type", "League", "--yes", RIO_API_KEY=NOT_ADMIN)
    assert result.code == 3
    assert "Only an admin" in result.err


def test_tags_are_looked_up_by_name_or_description(rio, world):
    world.tags[6]["desc"] = "Nobody may square around"
    assert [t["name"] for t in rio("tag", "list", "square", "--json").json] == ["No Bunting"]
    assert [t["name"] for t in rio("tag", "list", "bunt", "--json").json] == ["No Bunting"]
    kinds = rio("tag", "list", "--type", "gecko code", "--json").json
    assert [t["name"] for t in kinds] == ["Manual Fielder Select"]
    assert rio("tag", "show", "manual fielder select", "--json").json["current_modes"] == [
        "S13 Superstars Off"
    ]


def test_a_tag_that_is_not_found_says_how_to_look(rio):
    result = rio("mode", "update", "102", "--add-tag", "bunting rule", "--yes")
    assert result.code == 2
    assert "rio tag list 'bunting rule'" in result.err


def test_searching_modes_includes_ended_ones(rio):
    names = [mode["name"] for mode in rio("mode", "list", "stars off", "--json").json]
    assert names == ["S13 Superstars Off", "S12 Superstars Off"]


def test_a_mode_without_an_end_says_never(rio, world):
    world.modes[102]["end_date"] = 2**31 - 1
    assert "never" in rio("mode", "show", "102").out
    assert json.loads(rio("mode", "show", "102", "--json").out)["end"] is None
    assert rio("mode", "update", "103", "--end", "never", "--yes").code == 0
    assert world.modes[103]["end_date"] == 2**31 - 1
