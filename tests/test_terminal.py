"""``rio`` as a person uses it, in a real terminal."""

from __future__ import annotations

from fake_rio import NOT_ADMIN
from screen import Terminal


def open_mode(t, search: str = "s13 off") -> None:
    """From the menu's first screen to one mode's form."""
    t.see("Manage")
    t.press("enter")
    t.see("+ New game mode")
    t.press(search, "enter")
    t.see("Last day")


def test_the_menu_changes_a_mode_and_teaches_the_command(terminal, world):
    t = terminal()
    open_mode(t)
    assert t.full_screen
    t.press("down", "down", "down", "down", "enter")
    t.see("New  ")
    t.press("2027-3-1")
    t.see("Mon Mar 1, 2027 ·")
    t.press("enter")
    t.see("→ Mon Mar 1, 2027")
    t.press("s")
    t.see("Apply? (y/N)")
    t.press("y")
    screen = t.see("✓ Updated S13 Superstars Off")
    assert "→" not in screen, "the form should show what was saved"
    t.press("esc")
    t.see("+ New game mode")
    t.press("esc")
    t.see("Manage")
    t.press("q")
    assert t.finish() == 0
    assert not t.full_screen
    assert "rio mode update 'S13 Superstars Off' --end 2027-03-01" in t.text()
    assert any(path == "/tag_set/update" for _, path, _, _ in world.requests)


def test_a_new_mode_is_made_on_one_form_and_can_be_opened_straight_away(terminal):
    t = terminal()
    t.see("Manage")
    t.press("enter")
    t.see("❯ ")
    t.press("new", "enter")
    t.see("❯ Name")
    t.press("S14 Off", "enter")
    t.see("❯ Community")
    t.press("project", "enter")
    t.see("❯ Type")
    t.press("enter")
    t.see("❯ First day")
    t.press("today", "enter")
    t.see("❯ Last day")
    t.press("+30d", "enter")
    t.see("❯ Description")
    t.press("enter")
    t.see("❯ Copy tags from")
    t.press("enter")
    t.see("Tags (optional)")
    t.press("down", " ")
    t.see("+ Manual Fielder Select")
    t.press("enter")
    t.see("❯ Review and create")
    t.press("enter")
    t.see("Create it?")
    t.press("y")
    t.see("Created S14 Off")
    t.see("❯ S14 Off")
    t.press("enter")
    t.see("Last day")


def test_a_new_mode_can_be_filled_in_out_of_order(terminal):
    t = terminal()
    t.see("Manage")
    t.press("enter")
    t.see("❯ ")
    t.press("new", "enter")
    t.see("❯ Name")
    t.press("S14 Off", "enter")
    t.see("❯ Community")
    t.press("esc")
    t.see("Review and create")
    t.press("s")
    t.see("Still needed: Community, Type, First day, Last day")
    t.press("up", "enter")
    t.see("enter keep")
    t.press("icial", "enter")
    t.see("S14 Official")
    t.press("esc")
    t.see("Leave without saving?")
    t.press("y")
    t.see("+ New game mode")


def test_a_direct_command_asks_only_for_what_is_missing(terminal):
    t = terminal("mode", "show")
    t.see("Which game mode?")
    t.press("npss", "enter")
    assert t.finish() == 0
    assert "Netplay Superstars" in t.text()


def test_a_complete_command_asks_nothing(terminal):
    t = terminal("mode", "update", "102", "--type", "League", "--yes")
    assert t.finish() == 0
    assert "Updated" in t.text()
    assert "Same as" not in t.text()


def test_enter_at_the_last_question_does_not_apply(terminal, world):
    t = terminal("mode", "update", "102", "--type", "League")
    t.see("Apply?")
    t.press("enter")
    assert t.finish() == 1
    assert "Nothing was changed" in t.text()
    assert world.modes[102]["type"] == "Season"


def test_esc_goes_back_and_keeps_the_answers(terminal):
    t = terminal("mode", "create")
    t.see("Name")
    t.press("S14 Off", "enter")
    t.see("Community")
    t.press("esc")
    screen = t.see("Name S14 Off")
    assert "Community" not in screen
    t.press("esc")
    assert t.finish() == 130


def test_a_bad_answer_can_be_fixed_in_place(terminal):
    t = terminal("mode", "update", "102")
    t.see("Last day")
    t.press("down", "down", "down", "down", "enter")
    t.see("New  ")
    t.press("soon", "enter")
    t.see("isn't a date")
    t.press("back", "back", "back", "back", "2001-1-1", "enter")
    t.see("That's before the first day")
    t.press(*["back"] * 8, "+900d", "enter")
    t.see("Save 1 change")


def test_a_date_moves_a_day_at_a_time(terminal):
    t = terminal("mode", "update", "102")
    t.see("Last day")
    t.press("down", "down", "down", "down", "enter")
    t.see("no change")
    t.press("up")
    t.see("1 day later")
    t.press("down", "down")
    t.see("1 day earlier")
    t.press("pagedown")
    t.see("8 days earlier")
    t.press("never")
    t.see("New  never")
    t.press("enter")
    t.see("→ never")


def test_deleting_needs_the_name(terminal, world):
    t = terminal("mode", "delete", "NPSS 22")
    t.see("Type the name to delete it")
    t.press("yes", "enter")
    assert t.finish() == 1
    assert 105 in world.modes
    t = terminal("mode", "delete", "NPSS 22")
    t.see("Type the name to delete it")
    t.press("NPSS 22", "enter")
    assert t.finish() == 0
    assert 105 not in world.modes


def test_a_failure_in_the_menu_returns_to_the_mode(terminal):
    t = terminal()
    open_mode(t, "s12")
    t.press("up", "enter")
    t.see("Type the name")
    t.press("no", "enter")
    screen = t.see("Nothing was changed")
    assert "❯ Delete" in screen
    t.press("enter")
    t.see("Type the name")
    t.press("S12 Superstars Off", "enter")
    t.see("games have been played")
    t.see("❯ Delete")
    t.press("ctrl-c")
    assert t.finish() == 0


def test_a_failed_save_keeps_what_was_typed(terminal):
    t = terminal(RIO_API_KEY=NOT_ADMIN)
    open_mode(t)
    t.press("enter")
    t.see("New  ")
    t.press("!", "enter")
    t.see("Save 1 change")
    t.press("s")
    t.see("Apply?")
    t.press("n")
    t.see("Nothing was changed")
    t.see("→ S13 Superstars Off!")
    t.press("s")
    t.see("Apply?")
    t.press("y")
    t.see("Only an admin")
    t.see("→ S13 Superstars Off!")


def test_the_menu_says_when_there_is_no_key(terminal):
    t = terminal(RIO_API_KEY="")
    open_mode(t)
    t.see("no key")
    t.press("enter", "!", "enter", "s")
    t.see("open API Key")
    t.see("→ S13 Superstars Off!")


def test_a_deleted_mode_leaves_the_list(terminal, world):
    t = terminal()
    open_mode(t, "npss")
    t.press("up", "enter")
    t.see("Type the name")
    t.press("NPSS 22", "enter")
    t.see("Deleted NPSS 22")
    assert "NPSS 22 " not in t.see("+ New game mode")
    assert 105 not in world.modes


def test_the_ladder_opens_and_comes_back_to_the_mode(terminal):
    t = terminal()
    open_mode(t)
    t.press("up", "up", "enter")
    t.see("Rating")
    t.press("esc")
    t.see("❯ Ladder")


def test_esc_never_closes_the_menu(terminal):
    t = terminal()
    open_mode(t)
    t.press("esc", "esc", "esc", "esc")
    t.see("Manage")
    t.press("down", "down", "down", "enter")
    t.see("RioWebCLI › Tags")
    t.press("b", "enter")
    t.see("Manage")
    t.press("q")
    assert t.finish() == 0


def test_the_menu_fits_any_window(terminal):
    for columns, rows in ((60, 14), (80, 24), (140, 50)):
        t = terminal(columns=columns, rows=rows)
        open_mode(t)
        t.press("up")
        t.see("❯ Delete")
        t.press("down", "enter")
        t.see("New  ")
        t.press("esc")
        t.see("❯ Name")
        t.resize(70, 16)
        assert "❯ Name" in t.settle()
        t.press("ctrl-c")
        assert t.finish() == 0


def test_a_reply_it_cannot_read_leaves_the_menu_open(terminal, world):
    world.tags[1]["type"] = "A type this version has never heard of"
    t = terminal()
    t.see("Manage")
    t.press("enter")
    t.see("expected a TagKind")
    t.press("q")
    assert t.finish() == 0


def test_a_crash_still_gives_the_terminal_back(env):
    code = "from rio_cli.frame import Frame\nwith Frame(): raise RuntimeError('broken')"
    t = Terminal(["-c", code], env, module=())
    assert t.finish() == 1
    assert b"\x1b[?1049h" in t.raw
    assert not t.full_screen
    assert "RuntimeError: broken" in t.text()


def test_ctrl_c_and_ctrl_d_leave(terminal):
    for key in ("ctrl-c", "ctrl-d"):
        t = terminal("mode", "show")
        t.see("Which game mode?")
        t.press(key)
        assert t.finish() == 130


def test_a_pasted_name_with_line_breaks_stays_one_line(terminal, world):
    t = terminal("mode", "update", "102")
    t.see("❯ Name")
    t.press("enter")
    t.see("New  ")
    t.press("\x1b[200~ S13\nOff \x1b[201~", "enter")
    t.see("Save 1 change")
    t.press("s")
    assert "→ S13 Superstars OffS13 Off" in t.see("Apply?")


def test_signing_in_makes_a_key_without_showing_the_password(terminal, env):
    t = terminal("key", "create", RIO_API_KEY="")
    t.see("email")
    t.press("matt@example.test", "enter")
    t.see("Password")
    t.press("letmein")
    assert "letmein" not in t.text()
    t.press("enter")
    assert t.finish() == 0
    assert "Made a key for MattGree" in t.text()
    t = terminal("mode", "update", "102", "--type", "League", "--yes", RIO_API_KEY="")
    assert t.finish() == 0


def test_a_narrow_window_keeps_names_and_dates_whole(terminal):
    t = terminal("mode", "list", columns=42)
    t.finish()
    assert "S13 Superstars Off" in t.text()
    assert "…" not in t.text()


def test_no_input_never_asks_even_in_a_terminal(terminal):
    t = terminal("mode", "show", "--no-input")
    assert t.finish() == 2
    assert "Missing MODE" in t.text()


def test_no_color(terminal):
    t = terminal("mode", "show", "zzz", NO_COLOR="1")
    t.finish()
    assert b"\x1b[31m" not in t.raw


def test_a_lost_key_can_be_replaced(terminal, world):
    world.has_key = True
    for answer, code, says in (("n", 1, "old key still works"), ("y", 0, "Made a key")):
        t = terminal("key", "create", RIO_API_KEY="")
        t.see("email")
        t.press("matt@example.test", "enter")
        t.see("Password")
        t.press("letmein", "enter")
        t.see("Replace it?")
        t.press(answer)
        assert t.finish() == code
        assert says in t.text()


def test_picking_from_no_modes_says_so(terminal, world):
    world.modes.clear()
    t = terminal("mode", "show")
    assert t.finish() == 1
    assert "Nothing to choose from" in t.text()


def test_the_menu_opens_with_the_art_when_it_fits(terminal):
    t = terminal(columns=80, rows=24)
    assert r"|_|  \_\_|\___/ \/  \/" in t.see("Manage")
    t = terminal(columns=50, rows=24)
    assert "RioWebCLI" in t.see("Manage")
    assert "|_____|" not in t.text()


def test_every_field_shows_what_it_is_now(terminal):
    t = terminal("mode", "update", "102")
    screen = t.see("Last day")
    for now in ("S13 Superstars Off", "About S13 Superstars Off", "Season", "2 on"):
        assert now in screen
    for now in (
        "Now  S13 Superstars Off",
        "Now  About S13 Superstars Off",
        "Season      now",
        "Now  ",
        "Now  ",
    ):
        t.press("enter")
        # The rest of the form stays in view while one line is being changed.
        assert "Tags" in t.see(now)
        t.press("esc")
        t.see("↑↓ move")
        t.press("down")


def test_words_are_edited_rather_than_retyped(terminal, world):
    t = terminal("mode", "update", "102")
    t.see("❯ Name")
    t.press("enter")
    t.see("Now")
    t.press(" Hazards", "enter")
    t.see("S13 Superstars Off → S13 Superstars Off Hazards")
    t.press("s")
    t.see("Apply?")
    t.press("y")
    assert t.finish() == 0
    assert world.modes[102]["name"] == "S13 Superstars Off Hazards"


def test_tags_are_one_list_searched_by_what_they_do(terminal, world):
    world.tags[6]["desc"] = "Nobody may square around"
    t = terminal("mode", "update", "102")
    t.see("❯ Name")
    t.press("up", "enter")
    t.see("● Manual Fielder Select")
    t.press("square")
    assert "○ No Bunting" in t.see("enter turn on")
    t.press("enter")
    t.see("+ No Bunting")
    t.press("superstars off")
    t.see("enter turn off")
    t.press("enter")
    t.see("+ No Bunting, - Superstars Off")
    t.press("enter")
    t.see("2 on → + No Bunting, - Superstars Off")
    t.press("s")
    t.see("Apply?")
    t.press("y")
    assert t.finish() == 0
    assert 6 in world.modes[102]["tag_ids"]
    assert 3 not in world.modes[102]["tag_ids"]


def test_esc_clears_a_search_before_it_goes_back(terminal):
    t = terminal("mode", "show")
    t.see("Which game mode?")
    t.press("zzz")
    t.see("No match")
    t.press("esc")
    t.see("❯ NPSS 22")
    t.press("esc")
    assert t.finish() == 130


def test_leaving_with_changes_asks_first(terminal):
    t = terminal("mode", "update", "102")
    t.see("❯ Name")
    t.press("down", "down", "enter")
    t.see("League")
    t.press("down", "enter")
    t.see("Season → League")
    t.press("esc")
    t.see("Leave without saving?")
    t.press("n")
    t.see("Season → League")
    t.press("esc")
    t.see("Leave without saving?")
    t.press("y")
    assert t.finish() == 130


def test_copied_tags_can_be_left_out_of_a_new_mode(terminal, world):
    dates = ("--start", "today", "--end", "never", "--type", "season", "--description", "Next")
    t = terminal("mode", "create", "S14 Off", *dates, "--copy-from", "102")
    t.see("Community")
    t.press("project", "enter")
    t.see("● Superstars Off")
    t.press("fielder", "enter")
    t.see("- Manual Fielder Select")
    t.press("enter")
    assert "never" in t.see("Create it?")
    t.press("y")
    assert t.finish() == 0
    assert "--remove-tag 'Manual Fielder Select'" in " ".join(t.text().split())
    made = world.modes[max(world.modes)]
    assert made["end_date"] == 2**31 - 1
    assert 3 in made["tag_ids"]
    assert 7 not in made["tag_ids"]


def fill(world) -> None:
    """Enough ended modes and tags to be too many to show at once."""
    tags = [world.tag(f"Rule {n}", "Component", 1, f"What rule {n} does") for n in range(12)]
    for n in range(12):
        world.mode(f"Old {n}", "Season", 1, 1_600_000_000, 1_600_000_000 + n, tags[:1])


def test_ended_modes_stay_out_of_the_way_until_asked_for(terminal, world):
    fill(world)
    t = terminal()
    t.see("Manage")
    t.press("enter")
    screen = t.see("ended modes")
    assert "❯ S13" in screen or "❯ NPSS" in screen
    assert "Old 3" not in screen
    t.press("old 3")
    t.see("❯ Old 3")
    t.press("enter")
    t.see("Last day")
    t.press("esc")
    # The one just open stays in the list, and the others don't.
    screen = t.see("more ended modes")
    assert "❯ Old 3" in screen
    assert "Old 4" not in screen
    t.press("down", "enter")
    t.see("Old 4")
    assert "ended modes" not in t.text()


def test_tags_wait_to_be_searched_for(terminal, world):
    fill(world)
    t = terminal()
    t.see("Manage")
    t.press("down", "down", "down", "enter")
    assert "Rule 1" not in t.see("❯ Show all 17 tags")
    t.press("rule 7")
    t.see("❯ Rule 7")
    t.press("esc", "enter")
    t.see("Rule 1")


def test_a_modes_tags_open_on_the_ones_it_has(terminal, world):
    fill(world)
    t = terminal("mode", "update", "102")
    t.see("❯ Name")
    t.press("up", "enter")
    screen = t.see("Show 15 more tags")
    assert "● Superstars Off" in screen
    assert "Rule" not in screen
    t.press("rule 7", "enter")
    t.see("❯ ● Rule 7")
    t.see("Show 14 more tags")
    t.press("enter")
    t.see("+ Rule 7")
    t.press("enter")
    t.see("Show 14 more tags")
    t.press("up", "enter")
    t.see("❯ ○")
    t.press("enter")
    t.see("+ Rule 7")
