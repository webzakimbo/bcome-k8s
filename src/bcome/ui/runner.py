"""Running a command from `bcome ui` (D54), without Textual: at the page's place, into lines for a pane.

The page shares the shell's session. For one command it points the session's output at the pane, its
prompts at a dialog, and kubectl's output (`run_interactive`) at lines, then puts everything back. Commands
that need the terminal (`Command.terminal`) are run by the page with the terminal handed over instead.
"""
from __future__ import annotations

import shlex
import threading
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


def run_captured(session: object, place: Node, line: str, write: LineFn, ask: AskFn, width: int,
                 stop: threading.Event | None = None) -> Outcome:
    """Run one command line at `place`, its output and errors as lines to `write`, prompts through `ask`.
    Setting `stop` ends what it streams (`ctrl+c` in `ui`)."""
    from bcome.session import Session
    assert isinstance(session, Session)
    lines = _Lines(write)
    console = make_console(file=lines, width=width)  # type: ignore[arg-type]
    console._color_system = make_console(force_terminal=True)._color_system  # colour, without being a terminal
    saved = (session.console, session.err, session.ask, session.cwd, session.previous, session.holds_tunnels)
    session.console = session.err = console
    session.ask, session.captured, session.holds_tunnels, session.stop = ask, True, True, stop
    session.cwd = place
    try:
        going_on = session.run_line(line)
        after = session.cwd
    finally:
        lines.close()
        session.console, session.err, session.ask, session.cwd, session.previous, held = saved
        session.holds_tunnels, session.captured, session.stop = held, False, None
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


def _parsed(session: object, place: Node, line: str) -> tuple[object, dict] | None:
    """The command and its arguments for a line, or None when it doesn't parse (the output pane says why)."""
    from bcome.session import Session
    assert isinstance(session, Session)
    try:
        argv = shlex.split(line)
    except ValueError:
        return None
    if not argv:
        return None
    command = session.table.get(argv[0], place) or session.table.get(argv[0])
    if command is None:
        return None
    try:
        return command, session.table.parse(command, argv[1:])
    except BcomeError:
        return None


def surface_for(session: object, place: Node, line: str) -> str:
    """Where `ui` runs a line (D56): "logs" (the logs pane, following), "terminal", or "output"."""
    parsed = _parsed(session, place, line)
    if parsed is None:
        return "output"
    command, args = parsed
    if command.name == "logs" and not args.get("no_follow"):  # type: ignore[attr-defined]
        return "logs"
    return "terminal" if command.needs_terminal(args) else "output"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class Followed:
    pods: int
    codes: list[int]


def follow_logs(session: object, place: Node, line: str, on_line: Callable[[int, str], None],
                stop: threading.Event, width: int, started: Callable[[int], None] | None = None) -> Followed:
    """Follow `logs` at `place` until the streams end or `stop` is set: every line, rendered with its pod's
    colour, to on_line(pod index, ANSI text). Needs nothing of the session's console, so it runs beside
    other commands. Raises what `logs` would raise where there is nothing to follow."""
    from bcome.commands.builtin import log_plan
    from bcome.session import Session
    assert isinstance(session, Session)
    parsed = _parsed(session, place, line)
    if parsed is None:
        raise BcomeError(f"Not a logs command: {line}")
    command, args = parsed
    session.check_applies(command, place)  # type: ignore[arg-type]
    plan = log_plan([place], args, follow=True, single_tail=True)
    if started is not None:
        started(plan.pods)
    console = make_console(width=width)
    console._color_system = make_console(force_terminal=True)._color_system

    def show(index: int, raw: str) -> None:
        with console.capture() as capture:
            console.print(plan.line(index, raw), soft_wrap=True, end="")
        on_line(index, capture.get())
    offsets = [sum(len(g[1]) for g in plan.groups[:i]) for i in range(len(plan.groups))]
    codes = [0] * plan.pods
    lock = threading.Lock()

    def follow(index: int) -> None:  # a view can span environments: each cluster's streams run side by side
        node, arg_lists, namespace = plan.groups[index]
        cluster = node.cluster_node
        assert cluster is not None

        def line(i: int, raw: str) -> None:
            with lock:
                show(offsets[index] + i, raw)
        try:
            result = cluster.backend.stream(arg_lists, line, namespace=namespace, stop=stop)
        except BcomeError as exc:
            with lock:
                on_line(offsets[index], f"✗ {exc.message}")
            result = [1] * len(arg_lists)
        codes[offsets[index]:offsets[index] + len(arg_lists)] = result
    threads = [threading.Thread(target=follow, args=(i,), daemon=True) for i in range(len(plan.groups))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return Followed(plan.pods, codes)

