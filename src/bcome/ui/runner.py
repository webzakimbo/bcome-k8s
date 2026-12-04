"""Running a command from `bcome ui` (D54), without Textual: at the page's place, into lines for a pane.

The page shares the shell's session. For one command it points the session's output at the pane, its
prompts at a dialog, and kubectl's output (`run_interactive`) at lines, then puts everything back. Commands
that need the terminal (`Command.terminal`) are run by the page with the terminal handed over instead.
"""
from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Callable

from bcome.errors import BcomeError
from bcome.tree import Node
from bcome.ui.theme import make_console

LineFn = Callable[[str], None]
AskFn = Callable[[str], str]


@dataclass(frozen=True)
class Outcome:
    place: Node  # where the session is afterwards: `cd` and `go` move the page
    exit: int
    leave: bool = False  # `exit` was typed


class _Lines:
    """A file for a rich Console that hands on whole lines."""

    def __init__(self, write: LineFn) -> None:
        self._write, self._partial = write, ""

    def write(self, text: str) -> int:
        self._partial += text
        *done, self._partial = self._partial.split("\n")
        for line in done:
            self._write(line)
        return len(text)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if self._partial:
            self._write(self._partial)
            self._partial = ""


def needs_terminal(session: object, place: Node, line: str) -> bool:
    """Whether this command line needs the terminal; a line that doesn't parse runs captured, to say why."""
    from bcome.session import Session
    assert isinstance(session, Session)
    try:
        argv = shlex.split(line)
    except ValueError:
        return False
    if not argv:
        return False
    command = session.table.get(argv[0], place) or session.table.get(argv[0])
    if command is None:
        return False
    try:
        args = session.table.parse(command, argv[1:])
    except BcomeError:
        return False
    return command.needs_terminal(args)


def run_captured(session: object, place: Node, line: str, write: LineFn, ask: AskFn, width: int) -> Outcome:
    """Run one command line at `place`, its output and errors as lines to `write`, prompts through `ask`."""
    from bcome.session import Session
    assert isinstance(session, Session)
    lines = _Lines(write)
    console = make_console(file=lines, width=width)  # type: ignore[arg-type]
    console._color_system = make_console(force_terminal=True)._color_system  # colour, without being a terminal
    saved = (session.console, session.err, session.ask, session.cwd, session.previous, session.holds_tunnels)
    session.console = session.err = console
    session.ask, session.captured, session.holds_tunnels = ask, True, True
    session.cwd = place
    try:
        going_on = session.run_line(line)
        after = session.cwd
    finally:
        lines.close()
        session.console, session.err, session.ask, session.cwd, session.previous, held = saved
        session.holds_tunnels, session.captured = held, False
    return Outcome(after, session.last_exit, leave=not going_on)


def run_in_terminal(session: object, place: Node, line: str) -> Outcome:
    """Run one command line at `place` on the terminal, as the shell does; the page has stepped aside."""
    from bcome.session import Session
    assert isinstance(session, Session)
    saved = (session.cwd, session.previous)
    session.cwd = place
    try:
        going_on = session.run_line(line)
        after = session.cwd
    finally:
        session.cwd, session.previous = saved
    return Outcome(after, session.last_exit, leave=not going_on)
