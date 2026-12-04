"""`bcome ui`: the full-screen view, a node page over the tree (D38, D39, D53).

This module imports Textual (the `ui` extra) and is only imported when `ui` runs, so the core install and the
shell never load it. A page is one place: its facts at the top, what is below it in the middle, the commands
that apply there in a bar. Loading what is below runs in a worker thread, so the screen never waits.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.theme import Theme
from textual.widgets import DataTable, Static

from bcome.errors import BcomeError
from bcome.k8s.model import Health, Status
from bcome.tree import Node
from bcome.ui.page import Row, commands_at, facts_of, rows_of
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
#commands { height: auto; background: $raised; padding: 0 2; margin: 1 1 0 1; }
#keys { height: 1; padding: 0 2; margin-top: 1; color: $muted; }
"""


class NodePage(App[Node]):
    """One place at a time, as the shell is: `enter` goes in, `esc` goes up, `-` goes back, `q` returns."""

    CSS = CSS
    TITLE = "bcome ui"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("escape", "up", "up"), Binding("minus", "previous", "back"),
        Binding("t", "theme", "light/dark"), Binding("q", "leave", "back to the shell"),
    ]

    def __init__(self, session: Any, start: Node, mode: str | None = None) -> None:
        super().__init__()
        self.session, self.place, self.previous = session, start, None
        self.mode = mode or terminal_background()
        for each in ("dark", "light"):
            self.register_theme(Theme(**ui_theme(each)))
        self.theme = f"bcome-{self.mode}"
        self._token = 0
        self._rows: list[Row] = []

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return dict(UI_ROLES["dark"])  # the stylesheet is read before a theme is chosen

    def role(self, name: str) -> str:
        return UI_ROLES[self.mode][name]

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Static(id="here")
        yield Static(id="below-title")
        yield DataTable(id="table", cursor_type="row", show_row_labels=False)
        yield Static(id="commands")
        yield Static(id="keys")

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_column("NAME", key="name")
        table.add_column("STATUS", key="status")
        table.add_column("INFO", key="info")
        self.query_one("#keys", Static).update(Text.assemble(*[
            part for key, words in (("enter", "go in"), ("esc", "up"), ("-", "back"), ("t", "light/dark"),
                                    ("q", "back to the shell"))
            for part in ((key, f"bold {PALETTE['blue']}"), f" {words}    ")]))
        self.go(self.place, record=False)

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
        self.query_one("#below-title", Static).update(Text.assemble(("◌ ", PALETTE["blue"]), "loading…"))
        self._token += 1
        self.run_worker(partial(self._load, node, self._token, select), thread=True, exclusive=True, group="load")

    def _load(self, node: Node, token: int, select: str | None) -> None:
        """In a worker thread: what is below may be a kubectl call away."""
        try:
            rows, error = rows_of(node), None
        except BcomeError as exc:
            rows, error = [], exc
        self.call_from_thread(self._fill, token, rows, error, select)

    def _fill(self, token: int, rows: list[Row], error: BcomeError | None, select: str | None) -> None:
        if token != self._token:
            return  # the user moved on
        self._rows = rows
        table = self.query_one(DataTable)
        table.clear()
        for row in rows:
            name = Text(row.segment, style=self.role("emph") if row.opens else self.role("body"))
            if row.opens:
                name.append(" ›", style=self.role("muted"))
            table.add_row(name, self._status(row.status), Text(row.info, style=self.role("muted")), key=row.segment)
        title = self.query_one("#below-title", Static)
        if error is not None:
            title.update(Text(f"✗ {error.message}" + (f" → {error.hint}" if error.hint else ""), style=PALETTE["red"]))
        elif rows:
            title.update(Text(f"BELOW · {len(rows)}", style=f"bold {self.role('muted')}"))
        else:
            title.update(Text("NOTHING BELOW · its commands are in the bar", style=self.role("muted")))
        segments = [row.segment for row in rows]
        if select in segments:
            table.move_cursor(row=segments.index(select))
        table.focus()

    def _status(self, status: Status | None) -> Text:
        if status is None or not status.text:
            return Text("")
        colour = ACCENT.get(status.health, self.role("muted"))
        return Text.assemble((GLYPH[status.health], colour), " ",
                             (status.text, colour if status.health in (Health.WARN, Health.BAD) else self.role("body")))

    def _draw_top(self) -> None:
        top = self.query_one("#top", Static)
        protected = bool(getattr(self.place, "protected", False))
        top.set_class(protected, "protected")
        text = Text(self.place.path, style="bold" if protected else self.role("emph"))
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
        text.append("  ".join(names) if names else "nothing to run here", style=self.role("body"))
        self.query_one("#commands", Static).update(text)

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

    def action_leave(self) -> None:
        self.exit(self.place)

    def _highlighted(self) -> str | None:
        table = self.query_one(DataTable)
        if not self._rows or table.cursor_row >= len(self._rows):
            return None
        return self._rows[table.cursor_row].segment


def run_page(session: Any, start: Node) -> Node | None:
    """Open the page at `start` on this terminal; returns the place the user left it at."""
    return NodePage(session, start).run()
