from __future__ import annotations

from rio_cli.search import match


def order(query, *labels):
    hits = [(hit.score, label) for label in labels if (hit := match(query, label))]
    return [label for _, label in sorted(hits, key=lambda pair: pair[0])]


def test_closer_names_come_first():
    names = ("No Stars Off Rule", "Superstars Off", "Stars Off", "Stars Off, Season 8", "Big Balla")
    assert order("stars off", *names) == [
        "Stars Off",
        "Stars Off, Season 8",
        "No Stars Off Rule",
        "Superstars Off",
    ]


def test_initials_match_but_scattered_letters_do_not():
    assert match("s16so", "S16 Superstars Off")
    assert not match("stamina", "Random Stadium with optional re-roll")


def test_a_description_matches_after_every_name():
    by_name, by_note = match("bunt", "Remove Bunting"), match("bunt", "Fielders", "No bunt charge")
    assert by_name and by_note
    assert by_name.score < by_note.score
