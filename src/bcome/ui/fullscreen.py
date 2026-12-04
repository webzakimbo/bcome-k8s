"""`bcome ui`: the full-screen view, a node page over the tree (D38, D39, D53).

This module imports Textual (the `ui` extra) and is only imported when `ui` runs, so the core install and the
shell never load it. A page is one place: its facts at the top, what is below it in the middle, the commands
that apply there in a bar. Loading what is below runs in a worker thread, so the screen never waits.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from functools import partial
from typing import Any

from rich.style import Style
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.theme import Theme
from textual.widgets import DataTable, Input, RichLog, Static

from bcome.errors import BcomeError
from bcome.k8s.model import Health, Status
from bcome.tree import Node
from bcome.ui.page import KEYS, Row, commands_at, facts_of, needs_words, problems, rows_of
from bcome.ui.runner import Outcome, needs_terminal, run_captured, run_in_terminal
from bcome.ui.theme import PALETTE, UI_ROLES, terminal_background, ui_theme

GLYPH = {Health.OK: "✓", Health.WARN: "!", Health.BAD: "✗", Health.NEUTRAL: "·"}
ACCENT = {Health.OK: PALETTE["green"], Health.WARN: PALETTE["yellow"], Health.BAD: PALETTE["red"]}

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
#output { width: 55%; display: none; background: $raised; margin: 1 1 0 0; padding: 0 1; scrollbar-size-vertical: 1; }
#output.shown { display: block; }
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
            yield RichLog(id="output", wrap=False, markup=False, highlight=False, auto_scroll=True)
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
        if not refresh or self.focused is None:
            table.focus()  # a refresh never takes the cursor from the command line

    def _draw_title(self) -> None:
        """Above the list: how many, how many are broken or degraded, and how old the reading is."""
        title = self.query_one("#below-title", Static)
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
        if not isinstance(event.input, CommandLine):
            return
        text = event.value.strip()
        event.input.action_close()
        if text:
            self.run_line(text)

    def action_output(self) -> None:
        self.query_one("#output").toggle_class("shown")

    def run_line(self, line: str) -> None:
        """Run a command line at this place: into the output pane, or with the terminal when it needs it."""
        if self.running is not None:
            self.notify(f"Wait for '{self.running}' to finish.", severity="warning")
            return
        output = self.query_one("#output", RichLog)
        output.add_class("shown")
        output.write(Text.assemble(("❯ ", PALETTE["green"]), (line, f"bold {self.role('emph')}"),
                                   ("   at " + self.place.path, self.role("muted"))))
        if needs_terminal(self.session, self.place, line):
            self._step_aside(line)
            return
        self.running = line
        width = max(40, (self.size.width * 55) // 100 - 4)
        self.run_worker(partial(self._run_captured, line, self.place, width), thread=True, group="command")

    def _run_captured(self, line: str, place: Node, width: int) -> None:
        """In a worker thread: output arrives line by line, a question opens a dialog and waits for it."""
        output = self.query_one("#output", RichLog)
        try:
            outcome = run_captured(self.session, place, line,
                                   lambda text: self.call_from_thread(output.write, Text.from_ansi(text)),
                                   lambda prompt: self.call_from_thread(self._ask, prompt), width=width)
        finally:
            self.running = None
        self.call_from_thread(self._finished, outcome)

    async def _ask(self, prompt: str) -> str:
        answered: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.push_screen(AskScreen(prompt), callback=lambda answer: answered.set_result(answer or ""))
        return await answered

    def _step_aside(self, line: str) -> None:
        """Hand the terminal over for a command that needs it, as the shell would run it, then come back."""
        with self.suspend():
            outcome = run_in_terminal(self.session, self.place, line)
            try:
                input("\n↩  enter to go back to bcome ui ")
            except (EOFError, KeyboardInterrupt):
                pass
        self.query_one("#output", RichLog).write(Text("  ran in the terminal", style=self.role("muted")))
        self._finished(outcome)

    def _finished(self, outcome: Outcome) -> None:
        output = self.query_one("#output", RichLog)
        if outcome.exit:
            output.write(Text(f"✗ exit status {outcome.exit}", style=PALETTE["red"]))
        output.write(Text(""))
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
