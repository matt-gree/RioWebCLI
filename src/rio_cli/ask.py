"""Questions in the terminal: a list you can type to search, a form, a line of text, yes or no.

In the menu they draw in its full-screen window. Otherwise each draws in place on stderr, so
``rio mode show > file`` still asks, and leaves one line behind as a record. Esc raises
``Back``, Ctrl-C raises ``KeyboardInterrupt`` and Ctrl-D raises ``Quit``.
"""

from __future__ import annotations

import shutil
import sys
import textwrap
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.processors import (
    AfterInput,
    BeforeInput,
    PasswordProcessor,
    Processor,
    Transformation,
)
from prompt_toolkit.output import create_output

from rio_cli import terminal
from rio_cli.errors import Back, Quit
from rio_cli.frame import STYLE, Body, Fragments, color_depth
from rio_cli.search import EXACT, INITIALS, Hit, best, match
from rio_cli.terminal import fit, glyph

ROWS = 10
OPTIONAL = " (optional)"
FEW = 10
"""A list no longer than this shows everything."""
MORE = object()
"""The value of the line that shows what a list left out."""


@dataclass(frozen=True)
class Choice:
    value: Any
    label: str
    note: str = ""
    detail: str = ""
    """More about it, shown under the list while the pointer is on it."""
    rank: int = 0
    """Search lists lower ranks first, such as current modes before ended ones."""
    tucked: bool = False
    """Left out of a long list until it's searched for, or the rest is asked for."""


@dataclass(frozen=True)
class Row:
    """A line of a form: a label and its value, and what it was if that's changing."""

    label: str
    value: str = ""
    style: str = ""
    was: str = ""

    def shown(self, room: int) -> str:
        """The value in ``room`` columns. The old one goes first, being the one already known."""
        value = terminal.clean(self.value)
        if self.was:
            value = f"{glyph('arrow')} {value}"
            both = f"{terminal.clean(self.was)} {value}"
            value = both if len(both) <= room else value
        return fit(value, room)

    def in_full(self, room: int) -> list[str]:
        """The value on as many lines as it takes."""
        value = self.shown(100_000)
        if self.was and len(value) > room:
            value = f"{glyph('arrow')} {terminal.clean(self.value)}"
        return textwrap.wrap(value, room) or [""]


@dataclass(frozen=True)
class Place:
    """The line of a form where a question is being answered, so the rest stays in view."""

    rows: Sequence[Row]
    at: int

    @property
    def pad(self) -> int:
        return max(len(row.label) for row in self.rows) + 2


def search(query: str, choices: Sequence[Choice]) -> list[tuple[Choice, Hit]]:
    found = [(c, hit) for c in choices if (hit := match(query, c.label, c.note))]
    if best(hit for _, hit in found):
        found = [(c, hit) for c, hit in found if hit.score != INITIALS]
    if query.strip():
        found.sort(key=lambda pair: (pair[1].score != EXACT, pair[0].rank, pair[1].score))
    return found


# --- the pieces every question shares ----------------------------------------------


def _keys() -> KeyBindings:
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def _(event: Any) -> None:
        event.app.exit(exception=Back())

    @keys.add("c-c")
    @keys.add("<sigint>")
    def _(event: Any) -> None:
        event.app.exit(exception=KeyboardInterrupt())

    @keys.add("c-d")
    def _(event: Any) -> None:
        if not event.app.current_buffer.text:
            event.app.exit(exception=Quit())

    @keys.add(Keys.BracketedPaste)
    def _(event: Any) -> None:
        event.current_buffer.insert_text(" ".join(event.data.split()))

    return keys


def _room(side: bool = False) -> int:
    return (terminal.frame.room(side=side) if terminal.frame else terminal.width()) - 1


def _height(used: int, side: bool = False) -> int:
    """How many lines a list can have, when the rest of its question needs ``used``."""
    if terminal.frame:
        return max(3, terminal.frame.height(side=side, needs=used + 3) - used)
    return max(3, min(ROWS, shutil.get_terminal_size().lines - 3 - used))


def _run(body: Body, **options: Any) -> Any:
    if terminal.frame:
        return terminal.frame.run(body, **options)
    app: Application[Any] = Application(
        layout=Layout(
            HSplit([*body.rows, Window(FormattedTextControl(body.hint), height=1)]),
            focused_element=body.focus,
        ),
        key_bindings=body.keys,
        style=STYLE,
        erase_when_done=True,
        output=create_output(stdout=sys.stderr),
        color_depth=color_depth(),
    )
    app.ttimeoutlen = 0.05
    return app.run()


def _hint(*parts: str, style: str = "class:hint") -> Fragments:
    lead = " " if terminal.frame else "  "
    line = f" {glyph('dot')} ".join(part for part in parts if part)
    return [(style, lead + fit(line, terminal.width() - 3))]


def _rows(
    rows: Sequence[Row], pad: int, room: int, pointer: int | None = None, whole: bool = False
) -> Fragments:
    """Each row on a line, or with ``whole`` on as many as its value takes."""
    out: Fragments = []
    room = max(4, room - pad - 2)
    for at, row in enumerate(rows):
        here = at == pointer
        out.append(("class:pointer", f"{glyph('pointer')} " if here else "  "))
        out.append(("class:current" if here else "", row.label.ljust(pad)))
        value = f"\n{' ' * (pad + 2)}".join(row.in_full(room)) if whole else row.shown(room)
        out.append((row.style, value))
        out.append(("", "\n"))
    return out[:-1]


def _around(place: Place | None, side: bool) -> tuple[list[Window], list[Window]]:
    """The lines of the form above and below the one being answered."""

    def part(rows: Sequence[Row]) -> list[Window]:
        if not place or not rows:
            return []
        drawn = FormattedTextControl(lambda: _rows(rows, place.pad, _room(side)))
        return [Window(drawn, height=Dimension(min=0, preferred=len(rows), max=len(rows)))]

    return (part(place.rows[: place.at]), part(place.rows[place.at + 1 :])) if place else ([], [])


def _width(fragments: Fragments) -> int:
    return sum(len(text) for _, text in fragments)


def _labelled(lead: Fragments, control: Any) -> VSplit:
    """A label, then something that can wrap without running under it."""
    label = Window(FormattedTextControl(lead), width=_width(lead), dont_extend_height=True)
    return VSplit([label, Window(control, wrap_lines=True, dont_extend_height=True)])


def answered(question: str, answer: str) -> None:
    """The line a question leaves behind, never more than one row so it can be taken back."""
    label = question.removesuffix(OPTIONAL).rstrip("?: ")
    room = max(8, terminal.width() - len(label) - 5)
    mark = terminal.green(glyph("done"))
    terminal.note(f"{mark} {terminal.dim(label)}  {fit(answer, room)}")


def take_back() -> None:
    """Remove the last answered line, when Esc returns to its question."""
    if sys.stderr.isatty():
        sys.stderr.write("\x1b[1A\r\x1b[2K")
        sys.stderr.flush()


# --- a list ------------------------------------------------------------------------


def pick(
    question: str,
    choices: Sequence[Choice],
    *,
    many: bool = False,
    needed: bool = False,
    menu: bool = False,
    start: Any = None,
    empty: str = "Nothing to choose from",
    record: bool = True,
    summary: Callable[[list[Any]], str] | None = None,
    place: Place | None = None,
    side: Callable[[Any, int], str] | None = None,
    more: str = "more",
    clash: Callable[[Any, Any], bool] | None = None,
) -> Any:
    """One choice's value, or a list of them with ``many``.

    ``start`` is where the pointer begins, or with ``many`` the values already chosen. ``MORE``
    begins at the choices that are left out.
    ``summary`` describes what's chosen in place of a count. ``side`` describes the choice
    under the pointer, for the menu to show beside the list. ``needed`` makes Enter choose the
    one under the pointer when none is chosen.

    ``clash`` says whether two can't both be chosen: turning one on turns the other off.

    A long list leaves out its ``tucked`` choices and ends with a line that shows them. ``more``
    is what that line calls them.

    ``menu`` adds two letters: b then Enter goes back, q then Enter quits.
    """
    if not choices:
        raise LookupError(empty)
    chosen = [choice for choice in choices if many and choice.value in (start or ())]
    in_view = [c for c in choices if not c.tucked or c in chosen or (not many and c.value == start)]
    if len(choices) <= FEW:
        in_view = list(choices)
    if start is MORE:
        index = next((i for i, c in enumerate(in_view) if c.tucked), len(in_view))
    else:
        index = next((i for i, c in enumerate(in_view) if not many and c.value == start), 0)
    top, home = 0, index
    letters = {"b": Choice(Back, "Back"), "q": Choice(Quit, "Quit")} if menu else {}
    framed = terminal.frame is not None
    detailed = any(choice.detail for choice in choices)
    beside = framed and (side is not None or detailed)
    about = 2 if detailed and not framed else 0
    indent = place.pad + 2 if place else 0
    used = 1 + about + bool(summary) + (len(place.rows) - 1 if place else 0)
    searchable = len(choices) > 5

    last: tuple[Any, list[tuple[Choice, Hit]]] = (None, [])

    def shown() -> list[tuple[Choice, Hit]]:
        """What's listed now. Kept until it changes, since there can be thousands."""
        nonlocal last
        if last[0] != (query.text, len(in_view)):
            last = (query.text, len(in_view)), find()
        return last[1]

    def find() -> list[tuple[Choice, Hit]]:
        found = search(query.text, choices if query.text else in_view)
        if not query.text and (left := len(choices) - len(in_view)):
            found_one = not many and any(choice.tucked for choice in in_view)
            count = (
                f"{left} more"
                if found_one
                else f"all {left}"
                if start is MORE or not in_view
                else str(left)
            )
            found.append((Choice(MORE, f"Show {count} {more}"), Hit(EXACT, [], [])))
        if special := letters.get(query.text.strip().lower()):
            found.insert(0, (special, Hit(EXACT, [], [])))
        return found

    def typed(_: Buffer) -> None:
        nonlocal index, top
        # Clearing a search goes back to where the list opened, not to its first line.
        index, top = 0 if query.text else home, 0

    query = Buffer(multiline=False, on_text_changed=typed)

    def height() -> int:
        return _height(used, beside)

    def draw() -> Fragments:
        nonlocal index, top
        found, rows, room = shown(), height(), _room(beside) - indent
        if not found:
            return [("class:note", " " * indent + "  No match")]
        index = max(0, min(index, len(found) - 1))
        top = max(min(top, index), index - rows + 1, 0)
        window = found[top : top + rows]
        mark = 2 + (2 if many else 0)
        longest = max(len(choice.label) for choice, _ in window)
        # Names matter more than notes, so in a narrow window the notes give way.
        column = min(longest, room - mark if room < 60 else max(12, room - mark - 14))
        out: Fragments = []
        for offset, (choice, hit) in enumerate(window):
            here = top + offset == index
            out.append(("", " " * indent))
            out.append(("class:pointer", f"{glyph('pointer')} " if here else "  "))
            if many and choice.value is not MORE:
                on = choice in chosen
                out.append(("class:on" if on else "class:note", glyph("on" if on else "off") + " "))
            label = fit(choice.label, min(column, room - mark))
            base = (
                "class:current"
                if here
                else "class:note"
                if choice.rank or choice.value is MORE
                else ""
            )
            for at, char in enumerate(label):
                out.append((f"{base} class:match" if at in hit.label else base, char))
            left = room - mark - column - 2
            # Beside a description, a few letters of the same thing are only noise.
            if choice.note and left >= (min(14, len(choice.note)) if beside else 8):
                out.append(("", " " * (column - len(label) + 2)))
                for at, char in enumerate(fit(choice.note, left)):
                    out.append(("class:match" if at in hit.note else "class:note", char))
            out.append(("", "\n"))
        out.pop()
        return out

    def detail() -> Fragments:
        found = shown()
        if not found:
            return []
        room = terminal.width() - 4
        lines = textwrap.wrap(" ".join(found[index][0].detail.split()), room)
        if len(lines) > about:
            lines = [*lines[: about - 1], fit(" ".join(lines[about - 1 :]), room)]
        return [("class:note", "\n".join(f"  {line}" for line in lines))]

    described: dict[tuple[int, int], ANSI] = {}

    def alongside(room: int) -> Any:
        found = shown()
        choice = found[min(index, len(found) - 1)][0] if found else None
        if choice is None or choice.value in (Back, Quit, MORE):
            return []
        if side is None:
            return "\n".join(textwrap.wrap(" ".join(choice.detail.split()), room))
        if (id(choice), room) not in described:
            described[id(choice), room] = ANSI(side(choice.value, room))
        return described[id(choice), room]

    def chosen_so_far() -> Fragments:
        said = summary([choice.value for choice in chosen]) if summary else ""
        return [("class:on", f"  {fit(said, _room(beside) - 3)}")]

    def hint() -> Fragments:
        found = shown()
        parts = [f"{len(found)} found"] if query.text else []
        if not query.text and top + height() < len(found):
            parts.append(f"{glyph('down')} more")
        if found and found[min(index, len(found) - 1)][0].value is MORE:
            parts += ["type to search", "enter show them"]
        elif many:
            if not query.text:
                done = "enter choose" if needed and not chosen else "enter done"
                parts += ["type to search", "space on/off", done]
            elif found:
                parts.append("enter turn off" if found[index][0] in chosen else "enter turn on")
        else:
            parts += ["type to search"] if searchable and not query.text else []
            parts.append("enter open" if menu else "enter select")
        leave = "esc cancel" if place else "esc back" if crumbs() else "q quit"
        parts.append("esc clear search" if query.text else leave)
        return _hint(*parts)

    keys = _keys()

    @keys.add("escape", eager=True, filter=Condition(lambda: bool(query.text)))
    def _(event: Any) -> None:
        query.text = ""

    def move(by: int) -> Callable[[Any], None]:
        def moved(_: Any) -> None:
            nonlocal index
            count = len(shown())
            if count:
                step = index + by
                index = step % count if abs(by) == 1 else max(0, min(step, count - 1))

        return moved

    for key, by in {"up": -1, "down": 1, "c-p": -1, "c-n": 1}.items():
        keys.add(key)(move(by))
    keys.add("pageup")(lambda event: move(-height())(event))
    keys.add("pagedown")(lambda event: move(height())(event))

    @keys.add("left", filter=Condition(lambda: menu and not query.text))
    def _(event: Any) -> None:
        event.app.exit(exception=Back())

    def on_more() -> bool:
        found = shown()
        return bool(found) and found[index][0].value is MORE

    def show_more() -> None:
        """Put the rest in the list, with the pointer on the first of them."""
        nonlocal index
        rest = [choice for choice in choices if choice not in in_view]
        in_view[:] = choices
        index = in_view.index(rest[0])

    def toggle() -> None:
        """Turn the one under the pointer on or off, and keep the pointer on it."""
        nonlocal index
        if on_more():
            show_more()
        elif found := shown():
            choice = found[index][0]
            if choice in chosen:
                chosen.remove(choice)
            else:
                if clash:
                    chosen[:] = [c for c in chosen if not clash(c.value, choice.value)]
                chosen.append(choice)
            if query.text:
                query.text = ""
                if choice not in in_view:
                    in_view[:] = [c for c in choices if c in in_view or c is choice]
                index = in_view.index(choice)

    @keys.add("tab")
    def _(event: Any) -> None:
        if many:
            toggle()
        else:
            move(1)(event)

    if menu and not crumbs():

        @keys.add("q", filter=Condition(lambda: not query.text))
        def _(event: Any) -> None:
            event.app.exit(exception=Quit())

        # Pressing Esc to climb out of a form shouldn't end up closing the whole menu.
        for name in ("escape", "left"):
            keys.add(name, eager=True, filter=Condition(lambda: not query.text))(lambda _: None)

    @keys.add("space", filter=Condition(lambda: many and not query.text))
    def _(event: Any) -> None:
        toggle()

    @keys.add("right", filter=Condition(lambda: menu and not query.text))
    @keys.add("enter")
    def _(event: Any) -> None:
        found = shown()
        if on_more():
            show_more()
        elif many:
            # Searching for one and pressing Enter means that one.
            if query.text:
                toggle()
            elif needed and not chosen:
                event.app.exit(result=[found[index][0]])
            else:
                event.app.exit(result=list(chosen))
        elif found:
            event.app.exit(result=found[index][0])

    lead: Fragments = [("class:question", f"{question} ")]
    if place:
        label = place.rows[place.at].label.ljust(place.pad)
        lead = [("class:pointer", f"{glyph('pointer')} "), ("class:question", label)]
    elif framed:
        lead = [("class:question", f" {question} ")]
    ask_row = Window(BufferControl(query, input_processors=[BeforeInput(lead)]), height=1)
    above, below = _around(place, beside)
    rows = [
        *above,
        ask_row,
        Window(FormattedTextControl(draw), height=lambda: max(1, min(height(), len(shown())))),
        *below,
    ]
    if about:
        rows.append(Window(FormattedTextControl(detail), height=about))
    if summary:
        rows.append(Window(FormattedTextControl(chosen_so_far), height=1))
    result = _run(Body(rows, ask_row, keys, hint, alongside if beside else None, used + 3))
    if many:
        if record:
            names = ", ".join(choice.label for choice in result)
            answered(question, (summary([c.value for c in result]) if summary else names) or "none")
        return [choice.value for choice in result]
    if result.value in (Back, Quit):
        raise result.value()
    if record:
        answered(question, result.label)
    return result.value


def crumbs() -> bool:
    """Whether there's a screen before this one."""
    return not terminal.frame or bool(terminal.frame.crumbs)


# --- a form --------------------------------------------------------------------------


def form(
    rows: Sequence[Row],
    *,
    at: Any = 0,
    save: str = "",
    actions: Sequence[Choice] = (),
    leave: str = "",
) -> tuple[str, Any]:
    """What to do next on a form: ``("edit", row number)``, ``("save", None)`` or
    ``("action", value)``.

    ``at`` is where the pointer starts: a row number, or an action's value. ``save`` is what its
    last line says, once there's something to save. ``leave`` is asked
    before Esc throws answers away.
    """
    fields = len(rows)
    lines: list[tuple[str, Any, Row]] = [("edit", i, row) for i, row in enumerate(rows)]
    if save:
        lines.append(("save", None, Row(save, style="class:on")))
    lines += [("action", each.value, Row(each.label, each.note, "class:note")) for each in actions]
    index = next((i for i, (_, value, _row) in enumerate(lines) if value == at), 0)
    if at == fields and save:
        index = fields
    leaving = False
    first = fields + bool(save)
    groups = [lines[fields:first], lines[first:]]
    """What's under the fields, each set after a blank line."""

    pad = Place(rows, 0).pad
    tall = [len(row.in_full(max(4, _room() - pad - 2))) for row in rows]
    height = sum(tall) + len(lines) - fields + sum(bool(group) for group in groups)
    whole = height <= (terminal.frame.height(side=False) if terminal.frame else 0)
    """Whether there's room for every value in full. If not, each gets a line."""
    if not whole:
        tall = [1] * fields
        height = len(lines) + sum(bool(group) for group in groups)

    def draw() -> Fragments:
        out = _rows(rows, pad, _room(), index, whole)
        for start, group in zip((fields, first), groups, strict=True):
            if group:
                shown = [row for _, _, row in group]
                wide = max(len(row.label) for row in shown) + 2
                out += [("", "\n\n"), *_rows(shown, wide, _room(), index - start)]
        return out

    def hint() -> Fragments:
        if leaving:
            return _hint(f"{leave} (y/N)", style="class:question")
        verb = "edit" if index < fields else "open" if lines[index][0] == "action" else "select"
        return _hint(f"{glyph('keys')} move", f"enter {verb}", "s save" if save else "", "esc back")

    keys = _keys()
    calm = Condition(lambda: not leaving)

    def move(by: int) -> Callable[[Any], None]:
        def moved(_: Any) -> None:
            nonlocal index
            index = (index + by) % len(lines)

        return moved

    for names, by in ((("up", "c-p", "s-tab"), -1), (("down", "c-n", "tab"), 1)):
        for name in names:
            keys.add(name, filter=calm)(move(by))

    @keys.add("enter", filter=calm)
    @keys.add("right", filter=calm)
    def _(event: Any) -> None:
        event.app.exit(result=lines[index][:2])

    @keys.add("s", filter=calm & Condition(lambda: bool(save)))
    def _(event: Any) -> None:
        event.app.exit(result=("save", None))

    @keys.add("left", filter=calm)
    @keys.add("escape", eager=True, filter=calm)
    def _(event: Any) -> None:
        nonlocal leaving
        if leave:
            leaving = True
        else:
            event.app.exit(exception=Back())

    @keys.add("y", filter=~calm)
    @keys.add("Y", filter=~calm)
    def _(event: Any) -> None:
        event.app.exit(exception=Back())

    @keys.add("<any>", filter=~calm)
    @keys.add("enter", filter=~calm)
    @keys.add("escape", eager=True, filter=~calm)
    def _(event: Any) -> None:
        nonlocal leaving
        leaving = False

    def pointer() -> Point:
        """Where the pointer is, so that a window too short for the form scrolls to it."""
        above = sum(tall[:index]) + max(0, index - fields)
        return Point(0, above + (index >= fields) + (index >= first > fields))

    window = Window(
        FormattedTextControl(draw, focusable=True, show_cursor=False, get_cursor_position=pointer),
        height=Dimension(min=1, preferred=height, max=height),
    )
    return _run(Body([window], window, keys, hint, needs=height))


# --- a line of text ------------------------------------------------------------------


class _Selected(Processor):
    """Shows the text as selected while typing would replace it."""

    def __init__(self, when: Callable[[], bool]) -> None:
        self.when = when

    def apply_transformation(self, ti: Any) -> Transformation:
        if not self.when():
            return Transformation(ti.fragments)
        return Transformation([(f"{f[0]} class:selected", f[1]) for f in ti.fragments])


def text(
    question: str,
    *,
    check: Callable[[str], Any] = str,
    explain: Callable[[Any], str] | None = None,
    default: str = "",
    optional: bool = False,
    secret: bool = False,
    hint: str = "",
    skip: str = "enter to skip",
    now: str = "",
    nudge: Callable[[str, int], str] | None = None,
    record: bool = True,
    place: Place | None = None,
) -> Any:
    """What ``check`` returns for the line typed. ``check`` raises ``ValueError`` to refuse it.

    ``explain`` says what the answer means as it's typed, such as the day a date falls on.
    ``now`` is the value being replaced, shown above the new one. ``nudge`` moves the answer
    up or down with the arrow keys, and makes typing replace what's there.
    """
    error = ""
    selected = bool(nudge and default)

    def changed(_: Buffer) -> None:
        nonlocal error, selected
        error, selected = "", False

    line = Buffer(
        multiline=False,
        on_text_changed=changed,
        on_cursor_position_changed=changed,
        document=Document(default, len(default)),
    )

    def meaning() -> str:
        if explain and line.text.strip():
            try:
                return explain(check(line.text.strip()))
            except ValueError:
                pass
        return ""

    def fits() -> bool:
        """Whether the meaning can go on the same line as the answer."""
        return len(line.text) + len(meaning()) + 4 <= _room() - indent

    def after_it() -> Fragments:
        return [("class:hint", f"   {meaning()}")] if meaning() and fits() else []

    def wrap(said: str) -> str:
        return "\n".join(textwrap.wrap(terminal.clean(said), max(10, _room() - indent)))

    def below() -> Fragments:
        return _hint(
            f"{glyph('keys')} a day" if nudge else "",
            hint,
            "" if nudge or not (default and line.text) else "ctrl-u clear",
            skip if optional else "enter keep" if place else "",
            "esc cancel" if place else "esc back",
        )

    keys = _keys()

    @keys.add("enter")
    def _(event: Any) -> None:
        nonlocal error
        value = line.text if secret else line.text.strip()
        if not value:
            if optional:
                event.app.exit(result=("", None))
            else:
                error = "This one is needed"
            return
        try:
            event.app.exit(result=(value, check(value)))
        except ValueError as problem:
            error = str(problem)

    def replace(value: str) -> None:
        if selected:
            line.text = ""
        line.insert_text(value)

    @keys.add("<any>", filter=Condition(lambda: selected))
    def _(event: Any) -> None:
        if event.data.isprintable():
            replace(event.data)

    @keys.add(Keys.BracketedPaste)
    def _(event: Any) -> None:
        replace(" ".join(event.data.split()))

    if nudge:

        def step(by: int) -> Callable[[Any], None]:
            def stepped(_: Any) -> None:
                nonlocal selected
                moved = nudge(line.text, by)
                line.document = Document(moved, len(moved))
                selected = True

            return stepped

        for name, by in {"up": 1, "down": -1, "pageup": 7, "pagedown": -7}.items():
            keys.add(name)(step(by))

    above, after = _around(place, False)
    # What comes before the answer has a column of its own, so that a long one wraps under itself.
    lead: Fragments = [("class:question", f"{question} ")]
    if place:
        label = place.rows[place.at].label.ljust(place.pad)
        lead = [("class:pointer", f"{glyph('pointer')} "), ("class:question", label)]
    elif terminal.frame:
        lead = [("class:question", f" {question} ")]
    rows: list[Any] = [*above]
    if now:
        if not place:
            rows.append(Window(FormattedTextControl(lead), height=1))
            lead = [("", "  ")]
        blank = " " * _width(lead)
        told = FormattedTextControl(lambda: wrap(now))
        rows.append(_labelled([*lead, ("class:note", "Now  ")], told))
        lead = [("", blank), ("class:question", "New  ")]
    entry = BufferControl(
        line,
        input_processors=[
            *([PasswordProcessor()] if secret else []),
            _Selected(lambda: selected),
            AfterInput(after_it),
        ],
    )
    indent = _width(lead)
    under = FormattedTextControl(lambda: [("class:hint", wrap(meaning()))])
    wrong = FormattedTextControl(lambda: [("class:error", wrap(error))])
    rows += [
        _labelled(lead, entry),
        ConditionalContainer(
            _labelled([("", " " * indent)], under),
            Condition(lambda: bool(meaning()) and not fits()),
        ),
        ConditionalContainer(
            _labelled([("", " " * indent)], wrong), Condition(lambda: bool(error))
        ),
        *after,
    ]
    body = Body(rows, entry, keys, below, needs=len(place.rows) + 3 if place else 1)
    # On its own it only takes a line or two, so what's above it can have the rest.
    value, result = _run(body, **({"said_room": 3} if terminal.frame and not place else {}))
    if record:
        said = "•" * 8 if secret else value
        if explain and result is not None:
            said = explain(result)
        answered(question, said or "none")
    return result


# --- yes or no, and only reading --------------------------------------------------------


def confirm(question: str) -> bool:
    """One key: y for yes; n or Enter for no."""
    keys = _keys()
    keys.add("y")(lambda event: event.app.exit(result=True))
    keys.add("Y")(lambda event: event.app.exit(result=True))
    for key in ("n", "N", "enter"):
        keys.add(key)(lambda event: event.app.exit(result=False))
    keys.add("<any>")(lambda event: None)
    lead = " " if terminal.frame else ""
    asked: Fragments = [("class:question", lead + question), ("", " (y/N) ")]
    row = Window(BufferControl(Buffer(multiline=False), input_processors=[BeforeInput(asked)]))
    row.height = 1  # type: ignore[assignment]
    body = Body([row], row, keys, lambda: _hint("y yes", "n no", "esc back"))
    yes = _run(body, **({"said_room": 2} if terminal.frame else {}))
    answered(question, "yes" if yes else "no")
    return yes


def view(text: str) -> None:
    """Something to read in the menu's window, scrolled when it's long."""
    lines, top = text.strip("\n").splitlines(), 0

    def height() -> int:
        return terminal.frame.height(side=False)

    def move(by: int) -> Callable[[Any], None]:
        def moved(_: Any) -> None:
            nonlocal top
            top = max(0, min(top + by, len(lines) - height()))

        return moved

    keys = _keys()
    for name, by in {"up": -1, "down": 1}.items():
        keys.add(name)(move(by))
    keys.add("pageup")(lambda event: move(-height())(event))
    for name in ("pagedown", "space"):
        keys.add(name)(lambda event: move(height())(event))
    for name in ("enter", "left", "q", "b"):
        keys.add(name)(lambda event: event.app.exit(result=None))

    def draw() -> ANSI:
        return ANSI("\n".join(f" {line}" for line in lines[top : top + height()]))

    def hint() -> Fragments:
        long = len(lines) > height()
        last = min(top + height(), len(lines))
        return _hint(
            f"{last} of {len(lines)}" if long else "",
            f"{glyph('keys')} scroll" if long else "",
            "esc back",
        )

    window = Window(FormattedTextControl(draw, focusable=True, show_cursor=False))
    _run(Body([window], window, keys, hint))
