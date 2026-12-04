"""`bcome ui`: the full-screen view, a node page over the tree (D38, D39, D53).

This module imports Textual (the `ui` extra) and is only imported when `ui` runs, so the core install and the
shell never load it. A page is one place: its facts at the top, what is below it in the middle, the commands
that apply there in a bar. Loading what is below runs in a worker thread, so the screen never waits.
"""
from __future__ import annotations

import asyncio
import queue
import threading
import time
from datetime import datetime, timezone
from functools import partial
from types import SimpleNamespace
from typing import Any

from rich.style import Style
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList, Suggester
from textual.theme import Theme
from textual.widgets import DataTable, Input, RichLog, Static

from bcome.errors import BcomeError
from bcome.k8s.model import Health, Status
from bcome.tree import Node
from bcome.ui.page import KEYS, Row, commands_at, facts_of, needs_words, problems, rows_of
from bcome.toolshell import TOOLS, Tool, tool_scope
from bcome.ui.runner import (Outcome, follow_logs, run_captured, run_in_terminal, surface_for, tool_line_wants_terminal,
                             tool_words)
from bcome.ui.theme import PALETTE, UI_ROLES, terminal_background, ui_theme

GLYPH = {Health.OK: "✓", Health.WARN: "!", Health.BAD: "✗", Health.NEUTRAL: "·"}
ACCENT = {Health.OK: PALETTE["green"], Health.WARN: PALETTE["yellow"], Health.BAD: PALETTE["red"]}

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS.values()}  # "kubectl", "helm"
LOG_LINES = 5000  # the logs pane keeps this many lines
LOG_HELD = 20000  # and holds at most this many while paused

CSS = """
Screen { color: $body; }
#top { height: 1; padding: 0 1; }
#top.protected { background: $error; color: $page; text-style: bold; }
#here { height: auto; background: $raised; padding: 1 2; margin: 1 1 0 1; }
#below-title { height: 1; color: $muted; padding: 0 2; margin-top: 1; }
DataTable { height: 1fr; margin: 0 1; background: $page; scrollbar-size-vertical: 1; }
DataTable:focus { background-tint: $page 0%; }
DataTable > .datatable--header { background: $page; color: $muted; text-style: bold; }
#middle { height: 1fr; }
#left { width: 1fr; }
#middle.with-panel #left { width: 34; }
#here.with-panel { display: none; }
#middle.with-panel #side { width: 40%; }
#panel { width: 1fr; display: none; margin: 1 1 0 0; }
#panel.shown { display: block; }
#panel-title { height: 1; background: $raised; padding: 0 1; }
#panel-out { height: 1fr; background: $page; padding: 0 1; scrollbar-size-vertical: 1; }
#panel-line { display: none; border: tall $border-blurred; background: $page; }
#panel-line.shown { display: block; }
#panel-line:focus { border: tall $border; }
#side { width: 55%; display: none; margin: 1 1 0 0; }
#side.shown { display: block; }
#output { height: 1fr; display: none; background: $raised; padding: 0 1; scrollbar-size-vertical: 1; }
#output.shown { display: block; }
#logs-pane { height: 1fr; display: none; margin-top: 1; }
#logs-pane.shown { display: block; }
#logs-title, #tool-title { height: 1; background: $raised; padding: 0 1; }
#tool-pane { height: 1fr; display: none; margin-top: 1; }
#tool-pane.shown { display: block; }
#tool-out { height: 1fr; background: $page; padding: 0 1; scrollbar-size-vertical: 1; }
#tool-line { border: tall $border-blurred; background: $page; }
#tool-line:focus { border: tall $border; }
#logs { height: 1fr; background: $page; padding: 0 1; scrollbar-size-vertical: 1; }
#commands { height: auto; background: $raised; padding: 0 2; margin: 1 1 0 1; }
#line { display: none; margin: 1 1 0 1; border: tall $border; background: $page; }
#line.shown { display: block; }
#keys { height: 1; padding: 0 2; margin-top: 1; color: $muted; }
AskScreen, KeysScreen { align: center middle; }
#keys-help { width: 80; height: auto; background: $raised; padding: 1 2; border: tall $border; }
#ask { width: 70; height: auto; background: $raised; padding: 1 2; border: tall $error; }
#ask Input { margin-top: 1; background: $page; }
"""



class CommandLine(Input):
    """`:` at the foot of the page: a command for this place. `esc` closes it without going up."""

    BINDINGS = [Binding("escape", "close", "close", priority=True)]

    def action_close(self) -> None:
        self.value = ""
        self.remove_class("shown")
        self.app.query_one(DataTable).focus()


class ToolLine(Input):
    """The kubectl (or Helm) pane's prompt: `esc` goes back to the list, `↑` `↓` recall what was typed."""

    BINDINGS = [Binding("escape", "leave", "back to the list", priority=True),
                Binding("up", "older", "older", priority=True), Binding("down", "newer", "newer", priority=True)]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.history: list[str] = []
        self._at = 0

    def remember(self, line: str) -> None:
        if not self.history or self.history[-1] != line:
            self.history.append(line)
        self._at = len(self.history)

    def action_leave(self) -> None:
        self.app.query_one(DataTable).focus()

    def action_older(self) -> None:
        if self._at > 0:
            self._at -= 1
            self.value = self.history[self._at]
            self.cursor_position = len(self.value)

    def action_newer(self) -> None:
        if self._at < len(self.history):
            self._at += 1
            self.value = self.history[self._at] if self._at < len(self.history) else ""
            self.cursor_position = len(self.value)


class ToolSuggester(Suggester):
    """The tool shell's own completion, as a suggestion to accept with `→`; scoped to where the page is."""

    def __init__(self, page: NodePage) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self.page = page

    async def get_suggestion(self, value: str) -> str | None:
        tool = self.page.tool
        if tool is None or not value or self.page.place.cluster_node is None:
            return None
        tokens = value.split(" ")
        current, before = tokens[-1], [t for t in tokens[:-1] if t]
        try:  # it may read the namespace, so off the event loop
            found = await asyncio.to_thread(tool.candidates, SimpleNamespace(cwd=self.page.place), before, current)  # type: ignore[arg-type]
        except BcomeError:
            return None
        found = [word for word in found if word != current]
        return value[:len(value) - len(current)] + found[0] if found else None


class PanelLine(Input):
    """A plugin panel's prompt, shown while its command waits for a line (`ctx.lines`). `esc` goes to the list."""

    BINDINGS = [Binding("escape", "leave", "back to the list", priority=True)]

    def action_leave(self) -> None:
        self.app.query_one(DataTable).focus()


class AskScreen(ModalScreen[str]):
    """A command's question (a protected environment's name, a choice), answered without leaving the page."""

    BINDINGS = [Binding("escape", "cancel", "cancel")]

    def __init__(self, prompt: str) -> None:
        super().__init__()
        self.prompt = prompt

    def compose(self) -> ComposeResult:
        with Vertical(id="ask"):
            yield Static(Text(self.prompt.strip()))
            yield Input(id="answer")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss("")


class KeysScreen(ModalScreen[None]):
    """`?`: the behaviour contract, as the page's own reference."""

    BINDINGS = [Binding("escape,question_mark,q", "dismiss", "close")]

    def __init__(self, roles: dict[str, str]) -> None:
        super().__init__()
        self.roles = roles

    def compose(self) -> ComposeResult:
        text = Text("KEYS\n\n", style=f"bold {self.roles['muted']}")
        width = max(len(k.label) for k in KEYS) + 3
        for k in KEYS:
            text.append(f"{k.label:<{width}}", style=f"bold {PALETTE['blue']}")
            text.append(k.words, style=self.roles["body"])
            if k.mouse:
                text.append(f"   mouse: {k.mouse}", style=self.roles["muted"])
            text.append("\n")
        text.append("\nesc closes", style=self.roles["muted"])
        with Vertical(id="keys-help"):
            yield Static(text)

    async def action_dismiss(self, result: None = None) -> None:
        self.dismiss(None)


class NodePage(App[Node]):
    """One place at a time, as the shell is: `enter` goes in, `esc` goes up, `-` goes back, `q` returns."""

    CSS = CSS
    TITLE = "bcome ui"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = "DataTable"  # not the first Input, hidden until it is wanted
    BINDINGS = [Binding(key, k.action, k.short) for k in KEYS for key in k.keys]  # the contract (page.KEYS)

    def __init__(self, session: Any, start: Node, mode: str | None = None, refresh: float | None = None) -> None:
        super().__init__()
        settings = session.root.project.settings.ui
        self.refresh_seconds = refresh if refresh is not None else settings.refresh.total_seconds()
        self._loaded_at: float | None = None  # when what is below was last read
        self._stale: BcomeError | None = None  # why the last refresh failed, while the rows shown are older
        self.session, self.place, self.previous = session, start, None
        self.mode = mode or terminal_background()
        for each in ("dark", "light"):
            self.register_theme(Theme(**ui_theme(each)))
        self.theme = f"bcome-{self.mode}"
        self._token = 0
        self._rows: list[Row] = []
        self._error: BcomeError | None = None  # why what is below couldn't be read at all
        self.running: str | None = None  # the command line running into the output pane
        self._stop_command = threading.Event()  # ctrl+c: stop what the running command streams
        self._log_stop: threading.Event | None = None  # the logs being followed; set to stop them
        self._log_line_text = ""  # the logs command line
        self._log_where = ""  # the place they follow
        self._log_pods = 0
        self._log_state = ""  # following, paused, ended, stopped, or an error
        self._log_held: list[Text] = []  # what arrived while paused
        self.tool: Tool | None = None  # the tool whose pane is open: kubectl or helm (D57)
        self.panel_state = ""  # a plugin's panel (D58): starting, waiting (for a line), busy, ended
        self._panel_name = ""
        self._panel_where = ""
        self._panel_lines: queue.Queue[str | None] | None = None  # the lines typed, to the command's thread

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return dict(UI_ROLES["dark"])  # the stylesheet is read before a theme is chosen

    def role(self, name: str) -> str:
        return UI_ROLES[self.mode][name]

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Static(id="here")
        with Horizontal(id="middle"):
            with Vertical(id="left"):
                yield Static(id="below-title")
                yield DataTable(id="table", cursor_type="row", show_row_labels=False)
            with Vertical(id="panel"):
                yield Static(id="panel-title")
                yield RichLog(id="panel-out", wrap=False, markup=False, highlight=False, auto_scroll=True,
                              max_lines=LOG_LINES)
                yield PanelLine(id="panel-line")
            with Vertical(id="side"):
                yield RichLog(id="output", wrap=False, markup=False, highlight=False, auto_scroll=True)
                with Vertical(id="logs-pane"):
                    yield Static(id="logs-title")
                    yield RichLog(id="logs", wrap=False, markup=False, highlight=False, auto_scroll=True,
                                  max_lines=LOG_LINES)
                with Vertical(id="tool-pane"):
                    yield Static(id="tool-title")
                    yield RichLog(id="tool-out", wrap=False, markup=False, highlight=False, auto_scroll=True,
                                  max_lines=LOG_LINES)
                    yield ToolLine(id="tool-line", suggester=ToolSuggester(self))
        yield Static(id="commands")
        yield CommandLine(id="line")
        yield Static(id="keys")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("NAME", key="name")
        table.add_column("STATUS", key="status")
        table.add_column("INFO", key="info")
        self.query_one("#keys", Static).update(Text.assemble(*[
            part for k in KEYS if k.bar for part in ((k.label, f"bold {PALETTE['blue']}"), f" {k.short}   ")]))
        self.go(self.place, record=False)
        self.set_interval(1, self._draw_title)  # the age ticks
        if self.refresh_seconds > 0:
            self.set_interval(self.refresh_seconds, self.action_refresh)

    # ── where you are ──
    def go(self, node: Node, record: bool = True, select: str | None = None) -> None:
        if record and node is not self.place:
            self.previous = self.place
        came_from, self.place = self.place, node
        if select is None and came_from.parent is node:
            select = came_from.segment  # going up: the cursor lands where you came from
        self._draw_top()
        self._draw_here()
        self._draw_commands()
        self._draw_tool_title()
        self.query_one(DataTable).clear()
        self._rows, self._loaded_at, self._stale, self._error = [], None, None, None
        self.query_one("#below-title", Static).update(Text.assemble(("◌ ", PALETTE["blue"]), "loading…"))
        self._token += 1
        self.run_worker(partial(self._load, node, self._token, select), thread=True, exclusive=True, group="load")

    def action_refresh(self) -> None:
        """Read what is below again, keeping the highlight; skipped while a command or a dialog has the page."""
        if self.running is not None or len(self.screen_stack) > 1 or self._loaded_at is None:
            return
        self._token += 1
        self.run_worker(partial(self._load, self.place, self._token, self._highlighted(), True), thread=True,
                        exclusive=True, group="load")

    def _load(self, node: Node, token: int, select: str | None, refresh: bool = False) -> None:
        """In a worker thread: what is below may be a kubectl call away. A refresh forgets what is cached
        first, as after a change, and falls back to the nearest place above if this one has gone."""
        place, rows, error = node, [], None
        try:
            if refresh:
                self.session.changed(node)
                place = self.session.nearest(node.path)
            rows = rows_of(place)
        except BcomeError as exc:
            error = exc
        self.call_from_thread(self._fill, token, rows, error, select, place, refresh)

    def _fill(self, token: int, rows: list[Row], error: BcomeError | None, select: str | None,
              place: Node | None = None, refresh: bool = False) -> None:
        if token != self._token:
            return  # the user moved on
        if refresh and error is not None:
            self._stale = error  # keep what is shown, and say it is old
            self._draw_title()
            return
        if place is not None and place is not self.place:
            if place.path != self.place.path:
                self.notify(f"{self.place.path} no longer exists; moved to {place.path}", severity="warning")
            self.place = place
            self._draw_top()
            self._draw_here()
            self._draw_commands()
        self._rows, self._error, self._stale = rows, error, None
        self._loaded_at = time.monotonic() if error is None else None
        table = self.query_one(DataTable)
        table.clear()
        for row in rows:
            name = Text(row.segment, style=self.role("emph") if row.opens else self.role("body"))
            if row.opens:
                name.append(" ›", style=self.role("muted"))
            table.add_row(name, self._status(row.status), Text(row.info, style=self.role("muted")), key=row.segment)
        self._draw_title()
        segments = [row.segment for row in rows]
        if select in segments:
            table.move_cursor(row=segments.index(select))
        if not self._typing():
            table.focus()  # never taken from a prompt in use: the command line, or the kubectl pane's

    def _typing(self) -> bool:
        """Whether the cursor is in a prompt that is showing."""
        focused = self.focused
        return (isinstance(focused, (CommandLine, PanelLine)) and focused.has_class("shown")) or \
            (isinstance(focused, ToolLine) and self.tool is not None)

    def _draw_title(self) -> None:
        """Above the list: how many, how many are broken or degraded, and how old the reading is."""
        try:
            title = self.query_one("#below-title", Static)
        except NoMatches:
            return  # the page is closing; the age timer fired once more
        error = getattr(self, "_error", None)
        if error is not None:
            title.update(Text(f"✗ {error.message}" + (f" → {error.hint}" if error.hint else ""), style=PALETTE["red"]))
            return
        if self._loaded_at is None:
            return  # still loading
        rows = self._rows
        text = Text(f"BELOW · {len(rows)}" if rows else "NOTHING BELOW · its commands are in the bar",
                    style=f"bold {self.role('muted')}" if rows else self.role("muted"))
        bad, warn = problems(rows)
        if bad:
            text.append(f"   ✗ {bad} broken", style=PALETTE["red"])
        if warn:
            text.append(f"   ! {warn} degraded", style=PALETTE["yellow"])
        age = _age(time.monotonic() - self._loaded_at)
        if self._stale is not None:
            text.append(f"   stale: {self._stale.message} · read {age} ago", style=PALETTE["yellow"])
        else:
            text.append(f"   updated {age} ago", style=self.role("muted"))
        title.update(text)

    def _status(self, status: Status | None) -> Text:
        if status is None or not status.text:
            return Text("")
        colour = ACCENT.get(status.health, self.role("muted"))
        return Text.assemble((GLYPH[status.health], colour), " ",
                             (status.text, colour if status.health in (Health.WARN, Health.BAD) else self.role("body")))

    def _draw_top(self) -> None:
        """The path as a breadcrumb: each part goes there when clicked."""
        top = self.query_one("#top", Static)
        protected = bool(getattr(self.place, "protected", False))
        top.set_class(protected, "protected")
        style = Style(bold=True) if protected else Style(color=self.role("emph"))
        text = Text()
        node: Node | None = self.place
        crumbs: list[Node] = []
        while node is not None:
            crumbs.insert(0, node)
            node = node.parent
        for crumb in crumbs:
            if crumb.parent is None:
                text.append("/", style=style + Style(meta={"@click": "app.goto('/')"}))
                continue
            text.append(crumb.segment, style=style + Style(meta={"@click": f"app.goto({crumb.path!r})"}))
            if crumb is not self.place:
                text.append("/", style=style)
        if protected:
            text.append("   PROTECTED: changes ask for the name")
        top.update(text)

    def _draw_here(self) -> None:
        node = self.place
        label = node.segment if node.parent is not None else "your estate"
        text = Text.assemble((label, f"bold {self.role('emph')}"), "   ", (node.type_label, self.role("muted")))
        facts = facts_of(node, datetime.now(timezone.utc))
        if facts:
            width = max(len(key) for key, _ in facts) + 2
            text.append("\n\n")
            for key, value in facts:
                text.append(f"{key:<{width}}", style=self.role("muted"))
                text.append(f"{value}\n", style=self.role("body"))
            text.rstrip()
        self.query_one("#here", Static).update(text)

    def _draw_commands(self) -> None:
        names = commands_at(self.session.table, self.place)
        text = Text("AT " + (self.place.segment.upper() if self.place.parent is not None else "/") + "   ",
                    style=f"bold {self.role('muted')}")
        if not names:
            text.append("nothing to run here", style=self.role("body"))
        for i, name in enumerate(names):  # each one runs when clicked
            text.append(name, style=Style(color=self.role("body"), meta={"@click": f"app.bar({name!r})"}))
            if i < len(names) - 1:
                text.append("  ")
        self.query_one("#commands", Static).update(text)
        line = self.query_one(CommandLine)
        line.placeholder = f"a command at {self.place.path}   enter runs it · esc closes"
        line.suggester = SuggestFromList([f"{n} " for n in names], case_sensitive=True)

    # ── running commands (D54) ──
    def action_bar(self, name: str) -> None:
        """A command clicked in the bar: run it, or open the command line when it needs more words."""
        command = self.session.table.get(name, self.place) or self.session.table.get(name)
        if command is not None and needs_words(command):
            self.action_command_line(f"{name} ")
        else:
            self.run_line(name)

    def action_command_line(self, text: str = "") -> None:
        line = self.query_one(CommandLine)
        line.add_class("shown")
        line.value = text
        line.cursor_position = len(text)
        line.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if isinstance(event.input, ToolLine):
            self.on_input_submitted_tool(event)
            return
        if isinstance(event.input, PanelLine):
            text = event.value
            event.input.value = ""
            self.submit_panel_line(text)
            return
        if not isinstance(event.input, CommandLine):
            return
        text = event.value.strip()
        event.input.action_close()
        if text:
            self.run_line(text)

    def action_output(self) -> None:
        self.query_one("#output").toggle_class("shown")
        self._side()

    def _side(self) -> None:
        """The column beside the list is there while one of its panes is."""
        shown = any(self.query_one(pane).has_class("shown") for pane in ("#output", "#logs-pane", "#tool-pane"))
        self.query_one("#side").set_class(shown, "shown")

    def action_stop(self) -> None:
        if self.running is not None:
            self._stop_command.set()

    # ── the logs pane (D56) ──
    def open_logs(self, line: str) -> None:
        """Follow `logs` at this place in the logs pane, replacing what it followed before."""
        if self._log_stop is not None:
            self._log_stop.set()
        stop = self._log_stop = threading.Event()
        self._log_line_text, self._log_where, self._log_pods = line, self.place.path, 0
        self._log_state, self._log_held = "starting", []
        pane = self.query_one("#logs-pane")
        pane.add_class("shown")
        self._side()
        self.query_one("#logs", RichLog).clear()
        self._draw_logs_title()
        width = max(40, (self.size.width * 55) // 100 - 4)
        self.run_worker(partial(self._follow, line, self.place, stop, width), thread=True, group="logs")

    def _follow(self, line: str, place: Node, stop: threading.Event, width: int) -> None:
        """In a worker thread, until the streams end or `stop` is set."""
        def call(*args: Any) -> None:
            try:
                self.call_from_thread(*args)
            except RuntimeError:  # the page has closed
                stop.set()
        try:
            follow_logs(self.session, place, line, lambda i, ansi: call(self._log_line, stop, Text.from_ansi(ansi)),
                        stop, width, started=lambda pods: call(self._log_started, stop, pods))
            call(self._log_ended, stop, None)
        except BcomeError as exc:
            call(self._log_ended, stop, exc)

    def _log_started(self, stop: threading.Event, pods: int) -> None:
        if stop is self._log_stop:
            self._log_pods, self._log_state = pods, "following"
            self._draw_logs_title()

    def _log_line(self, stop: threading.Event | None, text: Text) -> None:
        if stop is not self._log_stop:
            return  # from logs already replaced
        if self._log_state == "paused":
            self._log_held.append(text)
            del self._log_held[:-LOG_HELD]
            self._draw_logs_title()
            return
        self.query_one("#logs", RichLog).write(text)

    def _log_ended(self, stop: threading.Event, error: BcomeError | None) -> None:
        if stop is not self._log_stop:
            return
        if error is not None:
            self._log_state = f"✗ {error.message}" + (f" → {error.hint}" if error.hint else "")
        elif self._log_state != "stopped":
            self._flush_held()
            self._log_state = "stopped" if stop.is_set() else "ended"
        self._draw_logs_title()

    def _flush_held(self) -> None:
        logs = self.query_one("#logs", RichLog)
        for text in self._log_held:
            logs.write(text)
        self._log_held = []

    def action_pause_logs(self) -> None:
        if self._log_state == "following":
            self._log_state = "paused"
        elif self._log_state == "paused":
            self._flush_held()
            self._log_state = "following"
        self._draw_logs_title()

    def action_close_logs(self) -> None:
        if self._log_stop is not None:
            self._log_stop.set()
        self._log_stop, self._log_state, self._log_held = None, "", []
        self.query_one("#logs-pane").remove_class("shown")
        self._side()

    def _draw_logs_title(self) -> None:
        state = self._log_state
        text = Text.assemble(("LOGS  ", f"bold {self.role('muted')}"), (self._log_where, self.role("emph")))
        if self._log_pods:
            text.append(f" · {self._log_pods} pod{'s' if self._log_pods != 1 else ''}", style=self.role("muted"))
        if state.startswith("✗"):
            text.append(f"   {state}", style=PALETTE["red"])
        elif state == "paused":
            text.append("   paused", style=PALETTE["yellow"])
            if self._log_held:
                text.append(f" · ↓ {len(self._log_held)} new", style=f"bold {PALETTE['yellow']}")
            text.append("   p resumes · x closes", style=self.role("muted"))
        elif state == "following":
            text.append("   following", style=PALETTE["green"])
            text.append("   p pauses · x closes", style=self.role("muted"))
        elif state:
            text.append(f"   {state}", style=self.role("muted"))
            text.append("   x closes", style=self.role("muted"))
        self.query_one("#logs-title", Static).update(text)

    def on_unmount(self) -> None:
        self._end_panel()  # a panel's command waiting for a line ends
        if self._log_stop is not None:
            self._log_stop.set()  # leaving the page stops what it follows
        self._stop_command.set()

    def run_line(self, line: str) -> None:
        """Run a command line at this place: into the output pane, or with the terminal when it needs it."""
        if self.running is not None:
            self.notify(f"Wait for '{self.running}' to finish.", severity="warning")
            return
        try:
            surface = surface_for(self.session, self.place, line)
        except BcomeError as exc:
            surface = "pane"  # the line runs into the output pane, after saying what is wrong
            self.query_one("#output", RichLog).write(Text(f"✗ {exc.message}", style=PALETTE["red"]))
        if surface == "logs":
            self.open_logs(line)
            return
        if surface in TOOLS_BY_NAME:
            self.open_tool(surface, tool_words(line))
            return
        if surface == "panel":
            self.open_panel(line)
            return
        output = self.query_one("#output", RichLog)
        output.add_class("shown")
        self._side()
        output.write(Text.assemble(("❯ ", PALETTE["green"]), (line, f"bold {self.role('emph')}"),
                                   ("   at " + self.place.path, self.role("muted"))))
        if surface == "terminal":
            self._step_aside(line)
            return
        self._start(line, "#output")

    def _start(self, line: str, target: str, tool: Tool | None = None) -> None:
        self.running = line
        self._stop_command = threading.Event()
        width = max(40, (self.size.width * 55) // 100 - 4)
        self.run_worker(partial(self._run_captured, line, self.place, width, self._stop_command, target, tool),
                        thread=True, group="command")

    def _run_captured(self, line: str, place: Node, width: int, stop: threading.Event, target: str = "#output",
                      tool: Tool | None = None) -> None:
        """In a worker thread: output arrives line by line, a question opens a dialog and waits for it."""
        output = self.query_one(target, RichLog)
        try:
            outcome = run_captured(self.session, place, line,
                                   lambda text: self.call_from_thread(output.write, Text.from_ansi(text)),
                                   lambda prompt: self.call_from_thread(self._ask, prompt), width=width, stop=stop,
                                   tool=tool)
        finally:
            self.running = None
        if stop.is_set():
            self.call_from_thread(output.write, Text("■ stopped", style=PALETTE["yellow"]))
        self.call_from_thread(self._finished, outcome, target, tool)

    # ── a plugin's panel (D58) ──
    def open_panel(self, line: str) -> None:
        """Run a `ui="panel"` command in a full-height panel beside a narrowed list, ending any before it."""
        if self.panel_state == "busy":
            self.notify(f"Wait for {self._panel_name} to finish.", severity="warning")
            return
        self._end_panel()
        lines: queue.Queue[str | None] = queue.Queue()
        self._panel_lines, self._panel_name, self._panel_where = lines, line.split()[0], self.place.path
        self.panel_state = "busy"
        self.query_one("#panel-out", RichLog).clear()
        self.query_one("#panel").add_class("shown")
        for widget in ("#middle", "#here"):
            self.query_one(widget).add_class("with-panel")
        self._draw_panel_title()
        width = max(40, self.size.width - 40)
        self.run_worker(partial(self._run_panel, line, self.place, width, lines), thread=True, group="panel")

    def _run_panel(self, line: str, place: Node, width: int, lines: queue.Queue[str | None]) -> None:
        """In a worker thread for as long as the command runs; it holds the session only between lines."""
        out = self.query_one("#panel-out", RichLog)

        def call(*args: Any) -> Any:
            try:
                return self.call_from_thread(*args)
            except RuntimeError:  # the page has closed
                return None

        def read_line(prompt: str) -> str:
            call(self._panel_prompt, lines, prompt)
            typed = lines.get()
            if typed is None:
                raise EOFError
            return typed
        outcome = run_captured(self.session, place, line, lambda text: call(out.write, Text.from_ansi(text)),
                               lambda prompt: call(self._ask, prompt), width=width, read_line=read_line)
        call(self._panel_finished, lines, outcome)

    def _panel_prompt(self, lines: queue.Queue[str | None], prompt: str) -> None:
        if lines is not self._panel_lines or not self.query_one("#panel").has_class("shown"):
            lines.put(None)  # a panel already closed: end its command
            return
        self.panel_state = "waiting"
        field = self.query_one(PanelLine)
        field.placeholder = f"{prompt}  enter sends · \\q ends · esc back to the list"
        field.add_class("shown")
        self._draw_panel_title()
        if not self._typing():
            field.focus()

    def submit_panel_line(self, text: str) -> None:
        if self.panel_state != "waiting" or self._panel_lines is None:
            return
        self.query_one("#panel-out", RichLog).write(
            Text.assemble(("❯ ", PALETTE["green"]), (text, f"bold {self.role('emph')}")))
        self.panel_state = "busy"
        self._draw_panel_title()
        self._panel_lines.put(text)

    def _panel_finished(self, lines: queue.Queue[str | None], outcome: Outcome) -> None:
        if lines is not self._panel_lines:
            return
        self.panel_state = "ended"
        field = self.query_one(PanelLine)
        field.remove_class("shown")
        if self.focused is field:
            self.query_one(DataTable).focus()  # a hidden prompt keeps no keys
        out = self.query_one("#panel-out", RichLog)
        if outcome.exit:
            out.write(Text(f"✗ exit status {outcome.exit}", style=PALETTE["red"]))
        self._draw_panel_title()
        self.go(self.place, record=False, select=self._highlighted())  # what it changed shows at once

    def _end_panel(self) -> None:
        """End the panel's command if it is waiting for a line; a busy one ends at its next line."""
        if self._panel_lines is not None:
            self._panel_lines.put(None)

    def close_panel(self) -> None:
        self._end_panel()
        if self.panel_state != "busy":
            self.panel_state = "ended"
        self._panel_lines = None if self.panel_state == "ended" else self._panel_lines
        self.query_one("#panel").remove_class("shown")
        self.query_one(PanelLine).remove_class("shown")
        for widget in ("#middle", "#here"):
            self.query_one(widget).remove_class("with-panel")
        self.query_one(DataTable).focus()

    def action_close(self) -> None:
        """`x`: the panel if one is open, else the logs pane."""
        if self.query_one("#panel").has_class("shown"):
            self.close_panel()
        else:
            self.action_close_logs()

    def _draw_panel_title(self) -> None:
        text = Text.assemble((self._panel_name.upper() + "  ", f"bold {self.role('muted')}"),
                             (self._panel_where, self.role("emph")))
        hints = {"busy": ("   working…", PALETTE["blue"]), "waiting": ("   x closes", self.role("muted")),
                 "ended": ("   ended · x closes", self.role("muted"))}
        words, style = hints.get(self.panel_state, ("", ""))
        text.append(words, style=style)
        self.query_one("#panel-title", Static).update(text)

    # ── the kubectl and Helm panes (D57) ──
    def action_kubectl(self) -> None:
        self.open_tool("kubectl")

    def open_tool(self, name: str, first: str = "") -> None:
        """Open the tool's pane at its prompt (replacing the other tool's), and run `first` if given."""
        tool = TOOLS_BY_NAME[name]
        pane = self.query_one("#tool-pane")
        if self.tool is not tool:
            self.query_one("#tool-out", RichLog).clear()
        self.tool = tool
        pane.add_class("shown")
        self._side()
        self._draw_tool_title()
        line = self.query_one(ToolLine)
        line.placeholder = f"a {tool.name} command, e.g. {tool.example}   \\? help · \\q closes · esc back to the list"
        line.focus()
        if first:
            self.submit_tool_line(first)

    def on_input_submitted_tool(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if text:
            self.submit_tool_line(text)

    def submit_tool_line(self, text: str) -> None:
        """A line typed in the tool's pane: run it there, at the page's place, or with the terminal for a TTY."""
        tool = self.tool
        if tool is None:
            return
        self.query_one(ToolLine).remember(text)
        if self.running is not None:
            self.notify(f"Wait for '{self.running}' to finish.", severity="warning")
            return
        out = self.query_one("#tool-out", RichLog)
        out.write(Text.assemble(("❯ ", PALETTE["green"]), (text, f"bold {self.role('emph')}")))
        if tool_line_wants_terminal(tool, text):
            self._step_aside(text, tool, "#tool-out")
            return
        self._start(text, "#tool-out", tool)

    def close_tool(self) -> None:
        self.tool = None
        self.query_one("#tool-pane").remove_class("shown")
        self._side()
        self.query_one(DataTable).focus()

    def _draw_tool_title(self) -> None:
        tool = self.tool
        if tool is None:
            return
        text = Text(tool.name.upper() + "  ", style=f"bold {self.role('muted')}")
        if self.place.cluster_node is None:
            text.append("no cluster here: go into an environment", style=PALETTE["yellow"])
        else:
            path, where = tool_scope(self.place, tool)
            text.append(path, style=self.role("emph"))
            text.append(f"  {where}", style=PALETTE["red"] if self.place.protected else self.role("muted"))
        self.query_one("#tool-title", Static).update(text)

    async def _ask(self, prompt: str) -> str:
        answered: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.push_screen(AskScreen(prompt), callback=lambda answer: answered.set_result(answer or ""))
        return await answered

    def _step_aside(self, line: str, tool: Tool | None = None, target: str = "#output") -> None:
        """Hand the terminal over for a command that needs it, as the shell would run it, then come back."""
        with self.suspend():
            outcome = (run_in_terminal(self.session, self.place, line, tool=tool) if tool is not None
                       else run_in_terminal(self.session, self.place, line))
            try:
                input("\n↩  enter to go back to bcome ui ")
            except (EOFError, KeyboardInterrupt):
                pass
        self.query_one(target, RichLog).write(Text("  ran in the terminal", style=self.role("muted")))
        self._finished(outcome, target, tool)

    def _finished(self, outcome: Outcome, target: str = "#output", tool: Tool | None = None) -> None:
        output = self.query_one(target, RichLog)
        if outcome.exit:
            output.write(Text(f"✗ exit status {outcome.exit}", style=PALETTE["red"]))
        output.write(Text(""))
        if outcome.leave and tool is not None:
            self.close_tool()  # `\q` closes the pane
            outcome = Outcome(outcome.place, outcome.exit)
        if outcome.leave:
            self.exit(self.place)
        elif outcome.place is not self.place:
            self.go(outcome.place)
        else:
            self.go(self.place, record=False, select=self._highlighted())  # what it changed shows at once

    # ── keys ──
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        child = self.place.child(str(event.row_key.value))
        if child is not None:
            self.go(child)

    def action_up(self) -> None:
        if self.place.parent is not None:
            self.go(self.place.parent)

    def action_previous(self) -> None:
        if self.previous is not None:
            self.go(self.previous)

    def action_theme(self) -> None:
        self.mode = "light" if self.mode == "dark" else "dark"
        self.theme = f"bcome-{self.mode}"
        self.go(self.place, record=False, select=self._highlighted())

    def action_goto(self, path: str) -> None:
        try:
            self.go(self.session.resolve(path))
        except BcomeError as exc:
            self.notify(exc.message, severity="error")

    def action_keys(self) -> None:
        self.push_screen(KeysScreen(UI_ROLES[self.mode]))

    def action_leave(self) -> None:
        self.exit(self.place)

    def _highlighted(self) -> str | None:
        table = self.query_one(DataTable)
        if not self._rows or table.cursor_row >= len(self._rows):
            return None
        return self._rows[table.cursor_row].segment


def _age(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds}s" if seconds < 60 else f"{seconds // 60}m" if seconds < 3600 else f"{seconds // 3600}h"


def run_page(session: Any, start: Node) -> Node | None:
    """Open the page at `start` on this terminal; returns the place the user left it at."""
    return NodePage(session, start).run()
