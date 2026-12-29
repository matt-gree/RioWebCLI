"""``rio mod``: bans, and submitting and deleting games."""

from __future__ import annotations

import json

import pytest

DEFENSE = (
    "Batters Faced, Runs Allowed, Earned Runs, Batters Walked, Batters Hit, Hits Allowed,"
    " HRs Allowed, Pitches Thrown, Stamina, Was Pitcher, Strikeouts, Star Pitches Thrown,"
    " Big Plays, Outs Pitched"
)
OFFENSE = (
    "At Bats, Hits, Singles, Doubles, Triples, Homeruns, Successful Bunts, Sac Flys, Strikeouts,"
    " Walks (4 Balls), Walks (Hit), RBI, Bases Stolen, Star Hits"
)


def sent(world, path: str) -> list[dict]:
    return [body for _, where, body, _ in world.requests if where == path]


@pytest.fixture(autouse=True)
def _on_staff(world):
    world.staff = True


@pytest.fixture
def stat_file(tmp_path):
    def write(**changes):
        def player(team: int, spot: int) -> dict:
            positions = ("Batters Per Position", "Batter Outs Per Position", "Outs Per Position")
            return {
                "Team": str(team), "RosterID": spot, "CharID": team * 9 + spot, "Superstar": 0,
                "Captain": int(spot == 0), "Fielding Hand": 0, "Batting Hand": 0,
                "Defensive Stats": dict.fromkeys(DEFENSE.split(", "), 0)
                | {name: [] for name in positions},
                "Offensive Stats": dict.fromkeys(OFFENSE.split(", "), 0),
            }  # fmt: skip

        game = {
            "GameID": "4,075,106,999", "Date - Start": "1767754107", "Date - End": "1767755149",
            "TagSetID": 102, "Netplay": 1, "StadiumID": 0, "Away Player": "Flatbread",
            "Home Player": "Nuche", "Away Score": 2, "Home Score": 3, "Innings Selected": 5,
            "Innings Played": 8, "Quitter Team": 255, "Average Ping": 60, "Lag Spikes": 1,
            "Version": "2.1.1", "Events": [],
            "Character Game Stats": {
                f"{side} Roster {spot}": player(team, spot)
                for team, side in enumerate(("Away", "Home")) for spot in range(9)
            },
        }  # fmt: skip
        path = tmp_path / "a game.json"
        path.write_text(json.dumps(game | changes))
        return str(path)

    return write


# --- bans -----------------------------------------------------------------------------------


def test_who_is_banned(rio):
    assert rio("mod", "banned", "--json").json == ["Waluigi"]
    assert rio("mod", "check", "waluigi", "--json").json["banned"] is True
    assert "Toad is not banned" in rio("mod", "check", "Toad").out


def test_only_staff_can_look(rio, world):
    world.staff = False
    for command in (("banned",), ("check", "Toad"), ("delete-game", "4075106891", "--yes")):
        done = rio("mod", *command)
        assert done.code == 3
        assert "Only Rio's staff" in done.err
        assert "with that ID" not in done.err


def test_a_ban_needs_someone_to_sign_in(rio, world):
    done = rio("mod", "ban", "Toad", "--yes")
    assert done.code == 2
    assert "sign in" in done.err
    assert rio("mod", "ban", "Toad", "--dry-run", "--json").json == {"dry_run": True, "ban": "Toad"}
    assert world.banned == {6}


def sign_in(asked):
    asked.see("email")
    asked.press("matt@example.test", "enter")
    asked.see("Password")
    asked.press("letmein", "enter")


def test_banning_takes_the_name_and_a_sign_in(terminal, world):
    asked = terminal("mod", "ban", "Toad")
    asked.see("Type the name to ban them")
    asked.press("yes", "enter")
    assert asked.finish() == 1
    assert world.banned == {6}
    asked = terminal("mod", "ban", "Toad")
    asked.see("Type the name to ban them")
    asked.press("Toad", "enter")
    sign_in(asked)
    assert asked.finish() == 0
    assert "Banned Toad" in asked.text()
    assert "letmein" not in asked.text()
    assert world.banned == {6, 7}


def test_unbanning_takes_a_yes_and_a_sign_in(terminal, world):
    asked = terminal("mod", "unban", "Waluigi")
    asked.see("Go ahead?")
    asked.press("y")
    sign_in(asked)
    assert asked.finish() == 0
    assert world.banned == set()


def test_banning_someone_already_banned_says_so(terminal, world):
    asked = terminal("mod", "ban", "Waluigi", "--yes")
    sign_in(asked)
    assert asked.finish() == 0
    assert "already banned" in asked.text()
    assert not sent(world, "/user_group/add_user")


# --- games ----------------------------------------------------------------------------------


def test_deleting_a_game(rio, world):
    assert rio("mod", "delete-game", "4,075,106,891").code == 2
    assert rio("mod", "delete-game", "that one", "--yes").code == 2
    assert world.games
    assert rio("mod", "delete-game", "4,075,106,891", "--yes", "--json").json == {
        "deleted": 4075106891
    }
    assert not world.games
    again = rio("mod", "delete-game", "4075106891", "--yes")
    assert again.code == 1
    assert "Is there a game with that ID" in again.err


def test_deleting_a_game_takes_its_id(terminal, world):
    asked = terminal("mod", "delete-game", "4,075,106,891")
    asked.see("Type the game's ID to delete it")
    asked.press("4075106891", "enter")
    assert asked.finish() == 0
    assert not world.games


def test_submitting_a_game(rio, world, stat_file):
    path = stat_file()
    dry = rio("mod", "submit-game", path, "--dry-run", "--json").json
    assert (dry["winner"], dry["loser"]) == (
        {"name": "Nuche", "score": 3},
        {"name": "Flatbread", "score": 2},
    )
    assert not sent(world, "/manual_submit_game/")
    done = rio("mod", "submit-game", path, "--yes")
    assert done.code == 0, done.err
    (body,) = sent(world, "/manual_submit_game/")
    assert body["date"] == 1767755149
    assert body["game_id_dec"] == 4075106999
    assert (body["winner_username"], body["winner_score"]) == ("Nuche", 3)
    assert body["tag_set"] == world.modes[102]["name"]


def test_an_older_files_time_is_eastern(rio, world, stat_file):
    times = {"Date - Start": "Tue Jan  6 21:48:27 2026", "Date - End": "Tue Jan  6 22:05:49 2026"}
    path = stat_file(**times)
    assert rio("mod", "submit-game", path, "--yes").code == 0
    assert sent(world, "/manual_submit_game/")[0]["date"] == 1767755149


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"TagSetID": 999}, "no game mode with the file's ID"),
        ({"Home Score": 2}, "no winner"),
        ({"GameID": "4,075,106,891"}, "already exists"),
    ],
)
def test_games_that_cant_be_submitted(rio, stat_file, changes, says):
    done = rio("mod", "submit-game", stat_file(**changes), "--yes")
    assert done.code == 1
    assert says in done.err


def test_a_file_that_isnt_a_stat_file(rio, tmp_path):
    (tmp_path / "x.json").write_text("{}")
    for path in (tmp_path / "x.json", tmp_path / "none.json"):
        assert rio("mod", "submit-game", str(path), "--yes").code == 2
