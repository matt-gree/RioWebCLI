"""The menu's full-screen window: where you are, the work, and the keys.

Every question is drawn inside it while it's open. What a command prints is kept in ``said``
instead of going to the terminal, and shown above the question or on a screen of its own.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import DynamicContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.output import ColorDepth, create_output
from prompt_toolkit.styles import Style

from rio_cli import terminal
from rio_cli.terminal import fit, glyph
from rio_cli.web import find_key, host

STYLE = Style.from_dict(
    {
        "question": "bold",
        "title": "bold",
        "pointer": "ansicyan bold",
        "current": "bold",
        "match": "ansicyan",
        "note": "ansibrightblack",
        "hint": "ansibrightblack",
        "rule": "ansibrightblack",
        "error": "ansired",
        "on": "ansigreen",
        "selected": "reverse",
    }
)
SIDE_BY_SIDE = 90
"""How wide the window must be for details to go beside the list, not under it."""
Fragments = list[tuple[str, str]]


@dataclass
class Body:
    """What a question draws."""

    rows: list[Any]
    focus: Any
    keys: KeyBindings
    hint: Callable[[], Fragments]
    side: Callable[[int], Any] | None = None
    """Details to show with it, laid out for the width it's given."""
    needs: int = 1
    """How many lines it can't do without. Details under it give way to them."""


def color_depth() -> ColorDepth | None:
    return ColorDepth.DEPTH_1_BIT if os.environ.get("NO_COLOR") else None


class Frame:
    def __init__(self) -> None:
        self.crumbs: list[str] = []
        self.flash: tuple[str, str] | None = None
        """A style and a message for the next screen, such as what was just saved."""
        self.said = terminal.Captured()
        self.log: list[tuple[str, str]] = []
        """What was changed, and the command that does the same."""

    def __enter__(self) -> Frame:
        self._streams = sys.stdout, sys.stderr
        self.out: Any = create_output(stdout=sys.stderr)
        self._leave = self.out.quit_alternate_screen
        self.out.enter_alternate_screen()
        self.out.flush()
        # Each question is its own prompt_toolkit app. They share one alternate screen, so
        # that moving between them doesn't flash the terminal underneath.
        self.out.enter_alternate_screen = lambda: self.out.cursor_goto(0, 0)
        self.out.quit_alternate_screen = lambda: None
        sys.stdout = sys.stderr = self.said
        terminal.frame = self
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        at: TracebackType | None,
    ) -> None:
        terminal.frame = None
        sys.stdout, sys.stderr = self._streams
        self._leave()
        self.out.show_cursor()
        self.out.flush()

    # --- space -----------------------------------------------------------------------

    def _columns(self) -> int:
        return shutil.get_terminal_size().columns

    def _lines(self) -> int:
        return shutil.get_terminal_size().lines

    def _beside(self) -> bool:
        return self._columns() >= SIDE_BY_SIDE

    def _under(self, needs: int) -> int:
        """How many lines details get when they go under the question."""
        spare = self._lines() - 5 - len(self._status()) - needs
        lines = min(8, self._lines() // 3 - 2, spare)
        return lines if lines >= 3 else 0

    def _status(self) -> list[str]:
        return self.flash[1].splitlines()[:2] if self.flash else []

    def room(self, *, side: bool) -> int:
        """How wide a question can be."""
        return int(self._columns() * 0.55) if side and self._beside() else self._columns()

    def height(self, *, side: bool, needs: int = 1) -> int:
        """How many lines a question can use."""
        used = 4 + len(self._status()) + len(self._said())
        if side and not self._beside():
            under = self._under(needs)
            used += under + 1 if under else 0
        return max(4, self._lines() - used)

    # --- what was printed --------------------------------------------------------------

    def clear(self) -> None:
        self.said.seek(0)
        self.said.truncate()

    def _said(self, room: int = 8) -> list[str]:
        """The end of what was printed, leaving ``room`` lines for the question."""
        lines = self.said.getvalue().splitlines()
        most = max(0, self._lines() - 4 - len(self._status()) - room)
        return lines[-most:] if most else []

    def loading(self, text: str) -> None:
        self.out.cursor_goto(self._lines(), 0)
        self.out.write_raw("\x1b[2K")
        self.out.write(f" {fit(text, self._columns() - 2)}")
        self.out.flush()

    # --- drawing -----------------------------------------------------------------------

    def _header(self) -> Fragments:
        here = f" {glyph('crumb')} ".join(["RioWebCLI", *self.crumbs])
        where = host() if find_key() else f"{host()} {glyph('dot')} no key"
        room = self._columns() - 2
        here = fit(terminal.clean(here), room)
        gap = room - len(here) - len(where)
        if gap < 2:
            return [("class:title", f" {here}")]
        return [("class:title", f" {here}"), ("class:note", " " * gap + where)]

    def run(self, body: Body, *, said_room: int = 8) -> Any:
        rule = FormattedTextControl(lambda: [("class:rule", glyph("rule") * self._columns())])
        work = HSplit([*body.rows, Window()])
        side = body.side

        def arranged() -> Any:
            """Chosen at each draw, so that it follows the window as it's resized."""
            if side is None:
                return work
            left, total = self.room(side=True), self._columns()
            if self._beside():
                details = FormattedTextControl(lambda: side(total - left - 3))
                line = Window(width=1, char=glyph("side"), style="class:rule")
                return VSplit([HSplit([work], width=left), line, Window(width=1), Window(details)])
            if not (under := self._under(body.needs)):
                return work
            details = FormattedTextControl(lambda: side(total - 2))
            shown = VSplit([Window(width=1), Window(details)], height=under)
            return HSplit([work, Window(rule, height=1), shown])

        rows = DynamicContainer(arranged)
        said, status = self._said(said_room), self._status()
        style = self.flash[0] if self.flash else ""
        parts: list[Any] = [
            Window(FormattedTextControl(self._header), height=1),
            Window(rule, height=1),
            *(
                [Window(FormattedTextControl(ANSI("\n".join(said))), height=len(said))]
                if said
                else []
            ),
            rows,
            Window(rule, height=1),
            *(
                Window(
                    FormattedTextControl([(style, f" {fit(line, self._columns() - 2)}")]), height=1
                )
                for line in status
            ),
            Window(FormattedTextControl(body.hint), height=1),
        ]
        app: Application[Any] = Application(
            layout=Layout(HSplit(parts), focused_element=body.focus),
            key_bindings=body.keys,
            style=STYLE,
            full_screen=True,
            output=self.out,
            color_depth=color_depth(),
        )
        app.ttimeoutlen = 0.05
        _keep_when_done(app)
        try:
            return app.run()
        finally:
            self.flash = None


def _keep_when_done(app: Application[Any]) -> None:
    """Leave the screen as it is when a question ends, for the next one to draw over."""
    draw = app.renderer.render

    def render(app: Any, layout: Any, is_done: bool = False) -> None:
        if not is_done:
            draw(app, layout)

    app.renderer.render = render  # type: ignore[method-assign]
