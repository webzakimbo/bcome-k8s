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

from bcome.errors import BcomeError, UsageError
from bcome.toolshell import TOOLS, Tool, run_tool_line, split_pipe
from bcome.tree import Node
from bcome.ui import render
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


def tool_line_wants_terminal(tool: Tool, line: str) -> bool:
    """Whether a line typed in a tool's pane needs the terminal (`-it`, `edit`); never with a pipe."""
    head, pipeline = split_pipe(line)
    try:
        argv = shlex.split(head)
    except ValueError:
        return False
    if argv and argv[0] in tool.own_names:
        argv = argv[1:]
    return pipeline is None and tool.wants_terminal(argv)


def tool_words(line: str) -> str:
    """What follows `k`/`kubectl`/`helm` on a `:` line: the line for the tool's pane."""
    words = line.strip().split(None, 1)
    return words[1] if len(words) > 1 else ""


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


class _Capture:
    """The session pointed at a pane for one command, and put back afterwards. Holding `lock` while it is
    applied keeps two commands from sharing the session; a panel's command lets go of both while it waits for
    the user's next line (`pause`/`resume`), so other commands run meanwhile (D58)."""

    def __init__(self, session: object, place: Node, console: object, ask: AskFn, stop: threading.Event | None,
                 lock: threading.Lock, read_line: Callable[[str], str] | None) -> None:
        self.session, self.place, self.console, self.ask = session, place, console, ask
        self.stop, self.lock, self.read_line = stop, lock, read_line
        self.saved: tuple[object, ...] = ()

    def apply(self) -> None:
        s = self.session
        self.saved = (s.console, s.err, s.ask, s.cwd, s.previous, s.holds_tunnels)  # type: ignore[attr-defined]
        s.console = s.err = self.console  # type: ignore[attr-defined]
        s.ask, s.captured, s.holds_tunnels, s.stop = self.ask, True, True, self.stop  # type: ignore[attr-defined]
        s.read_line = self._read if self.read_line is not None else None  # type: ignore[attr-defined]
        s.cwd = self.place  # type: ignore[attr-defined]

    def restore(self) -> Node:
        s = self.session
        here = s.cwd  # type: ignore[attr-defined]
        s.console, s.err, s.ask, s.cwd, s.previous, s.holds_tunnels = self.saved  # type: ignore[attr-defined]
        s.captured, s.stop, s.read_line = False, None, None  # type: ignore[attr-defined]
        return here

    def _read(self, prompt: str) -> str:
        assert self.read_line is not None
        self.place = self.restore()  # where the command had got to
        self.lock.release()
        try:
            return self.read_line(prompt)
        finally:
            self.lock.acquire()
            self.apply()


_SESSION = threading.Lock()  # one command at a time in the session, whatever runs it


def run_captured(session: object, place: Node, line: str, write: LineFn, ask: AskFn, width: int,
                 stop: threading.Event | None = None, tool: Tool | None = None, lock: threading.Lock | None = None,
                 read_line: Callable[[str], str] | None = None) -> Outcome:
    """Run one command line at `place`, its output and errors as lines to `write`, prompts through `ask`.
    Setting `stop` ends what it streams (`ctrl+c` in `ui`). With `tool`, the line is one typed in that
    tool's pane, under the tool shell's rules (`\\` for bcome, pipes, confirmations; D57)."""
    from bcome.session import Session
    assert isinstance(session, Session)
    lines = _Lines(write)
    console = make_console(file=lines, width=width)  # type: ignore[arg-type]
    console._color_system = make_console(force_terminal=True)._color_system  # colour, without being a terminal
    capture = _Capture(session, place, console, ask, stop, lock or _SESSION, read_line)
    capture.lock.acquire()
    capture.apply()
    try:
        going_on = _run(session, line, tool)
    finally:
        lines.close()
        after = capture.restore()
        capture.lock.release()
    return Outcome(after, session.last_exit, leave=not going_on)


def _run(session: object, line: str, tool: Tool | None) -> bool:
    from bcome.session import Session
    assert isinstance(session, Session)
    if tool is None:
        return session.run_line(line)
    if session.cwd.cluster_node is None:
        session.report(render.error(UsageError(f"No cluster here for {tool.name}",
                                               hint="Go into an environment first.")))
        session.last_exit = 1
        return True
    return run_tool_line(session, tool, line)


def run_in_terminal(session: object, place: Node, line: str, tool: Tool | None = None) -> Outcome:
    """Run one command line at `place` on the terminal, as the shell does; the page has stepped aside."""
    from bcome.session import Session
    assert isinstance(session, Session)
    saved = (session.cwd, session.previous)
    session.cwd = place
    try:
        going_on = _run(session, line, tool)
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
    """Where `ui` runs a line (D56, D57): "logs" (the logs pane, following), "kubectl" or "helm" (that tool's
    pane), "panel" (a plugin's full-height panel), "terminal", or "pane" (the output pane). A plugin's `ui`
    function that returns something else raises UsageError."""
    parsed = _parsed(session, place, line)
    if parsed is None:
        return "pane"
    command, args = parsed
    if command.name == "logs" and not args.get("no_follow"):  # type: ignore[attr-defined]
        return "logs"
    if command.needs_panel(args):  # type: ignore[attr-defined]
        return "panel"
    tool = TOOLS.get(command.name)  # type: ignore[attr-defined]
    if tool is not None:  # the tool's pane, unless the line wants a TTY
        return "terminal" if tool.wants_terminal(args.get("args") or []) else tool.name
    return "terminal" if command.needs_terminal(args) else "pane"  # type: ignore[attr-defined]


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

