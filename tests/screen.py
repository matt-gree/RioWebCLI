"""A real terminal for tests: runs ``rio`` in a pty, presses keys and reads the screen."""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Mapping

import pexpect
import pyte

KEYS = {
    "enter": "\r", "esc": "\x1b", "up": "\x1b[A", "down": "\x1b[B", "left": "\x1b[D",
    "right": "\x1b[C", "tab": "\t", "ctrl-c": "\x03", "ctrl-d": "\x04", "back": "\x7f",
    "pagedown": "\x1b[6~",
}  # fmt: skip


class Terminal:
    def __init__(
        self,
        args: list[str],
        env: Mapping[str, str],
        *,
        columns: int = 100,
        rows: int = 40,
        module: tuple[str, ...] = ("-m", "rio_cli"),
    ) -> None:
        self.main = self.screen = pyte.Screen(columns, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.raw = b""
        self.child = pexpect.spawn(
            sys.executable, [*module, *args], env=dict(env), dimensions=(rows, columns)
        )

    def _read(self, wait: float) -> bool:
        if self.child.closed:
            return False
        try:
            data = self.child.read_nonblocking(65536, timeout=wait)
        except pexpect.TIMEOUT:
            return False
        except pexpect.EOF:
            self.child.wait()
            return False
        self.raw += data
        self._feed(data)
        for _ in re.findall(rb"\x1b\[6n", data):
            self.child.send(f"\x1b[{self.screen.cursor.y + 1};{self.screen.cursor.x + 1}R")
        return True

    def _feed(self, data: bytes) -> None:
        """pyte has no alternate screen, so keep one here, as full-screen programs expect."""
        for part in re.split(rb"(\x1b\[\?1049[hl])", data):
            if part == b"\x1b[?1049h":
                self.screen = pyte.Screen(self.main.columns, self.main.lines)
            elif part == b"\x1b[?1049l":
                self.screen = self.main
            else:
                self.stream.feed(part)
                continue
            self.stream = pyte.ByteStream(self.screen)

    @property
    def full_screen(self) -> bool:
        return self.screen is not self.main

    def resize(self, columns: int, rows: int) -> None:
        for screen in {id(self.main): self.main, id(self.screen): self.screen}.values():
            screen.resize(rows, columns)
        self.child.setwinsize(rows, columns)

    def text(self) -> str:
        return "\n".join(line.rstrip() for line in self.screen.display).rstrip()

    def see(self, wanted: str, timeout: float = 10) -> str:
        """Wait until the screen shows ``wanted``, and return the screen."""
        until = time.time() + timeout
        while time.time() < until:
            if wanted in self.text():
                while self._read(0.05):
                    pass
                if wanted in self.text():
                    return self.text()
            self._read(0.05)
        raise AssertionError(f"never saw {wanted!r}. The screen:\n{self.text()}")

    def settle(self, quiet: float = 0.15) -> str:
        """Wait until nothing more is drawn, and return the screen."""
        while self._read(quiet):
            pass
        return self.text()

    def press(self, *keys: str) -> None:
        for key in keys:
            self.child.send(KEYS.get(key, key))
            time.sleep(0.12 if key == "esc" else 0.03)
            self._read(0.05)

    def finish(self, timeout: float = 10) -> int:
        until = time.time() + timeout
        while self.child.isalive() and time.time() < until:
            self._read(0.05)
        while self._read(0.05):
            pass
        assert not self.child.isalive(), f"still running:\n{self.text()}"
        self.child.close()
        return self.child.exitstatus if self.child.exitstatus is not None else -1
