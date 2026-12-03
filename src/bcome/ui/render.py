from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from rich.cells import cell_len
from rich.console import Console, Group, RenderableType
from rich.table import Table
from rich.text import Text

from bcome.errors import BcomeError
from bcome.k8s.model import Health, Status
from bcome.ui.theme import STREAM_STYLES

# Tree glyphs.
BLIP = "▐▆"
BRANCH = "│"
MID = "├───╸"
LAST = "└───╸"
PAD = " " * 4

Cell = str | Text

_HEALTH_STYLE = {
    Health.OK: "bc.ok",
    Health.WARN: "bc.warn",
    Health.BAD: "bc.bad",
    Health.NEUTRAL: "bc.neutral",
}


def status_text(status: Status) -> Text:
    return Text(status.text, style=_HEALTH_STYLE[status.health])


@dataclass
class Branch:
    label: Text
    children: list[Branch] = field(default_factory=list)


def title(label: str, path: str) -> Text:
    return Text.assemble(PAD, (BLIP, "bc.hierarchy"), "   ", (label, "bc.info"), "   ", (path, "bc.key"))


def tree(label: str, path: str, branches: Sequence[Branch]) -> RenderableType:
    lines: list[Text] = [title(label, path), Text.assemble(PAD, (BRANCH, "bc.hierarchy"))]
    if not branches:
        lines.append(Text.assemble(PAD, (LAST, "bc.hierarchy"), " ", ("(empty)", "bc.muted")))
    _branch_lines(branches, PAD, lines)
    return Group(*lines)


def _branch_lines(branches: Sequence[Branch], prefix: str, lines: list[Text]) -> None:
    for index, branch in enumerate(branches):
        last = index == len(branches) - 1
        lines.append(Text.assemble(prefix, (LAST if last else MID, "bc.hierarchy"), " ", branch.label))
        if branch.children:
            below = prefix + ("    " if last else f"{BRANCH}   ")
            _branch_lines(branch.children, below, lines)


def _cell(value: Cell) -> Text:
    return value if isinstance(value, Text) else Text(str(value))


def table(headers: Sequence[str], rows: Iterable[Sequence[Cell]]) -> RenderableType:
    """Identifier columns never wrap or truncate; only the last (free-text) column wraps."""
    cells = [[_cell(c) for c in row] for row in rows]
    grid = Table(box=None, header_style="bc.header", pad_edge=False, show_edge=False, padding=(0, 3, 0, 0))
    for index, header in enumerate(headers):
        if index == len(headers) - 1:
            grid.add_column(header, overflow="fold")
            continue
        widest = max([cell_len(header), *(cell_len(row[index].plain) for row in cells if index < len(row))])
        grid.add_column(header, no_wrap=True, min_width=widest)
    for row in cells:
        grid.add_row(*row)
    return Group(Text(""), _indented(grid), Text(""))


def _indented(renderable: RenderableType) -> RenderableType:
    from rich.padding import Padding
    return Padding(renderable, (0, 0, 0, len(PAD)), expand=False)


def key_values(pairs: Iterable[tuple[str, Cell]]) -> RenderableType:
    grid = Table.grid(padding=(0, 3))
    grid.add_column(style="bc.key", no_wrap=True)
    grid.add_column(style="bc.value")
    for key, value in pairs:
        grid.add_row(Text(key), _cell(value))
    return _indented(grid)


def error(err: BcomeError) -> Text:
    text = Text.assemble(("✗ ", "bc.error"), (err.message, "bc.error"))
    if err.hint:
        text.append_text(Text("\n").append_text(hint(err.hint)))
    return text


def target_heading(path: str) -> Text:
    """The line above each target's output when a command runs on several (a `workon` selection)."""
    return Text.assemble(("\n── ", "bc.muted"), (path, "bc.header"), (" ──", "bc.muted"))


def hint(message: str) -> Text:
    """The `→ what to do next` line: under an error, or on its own after another program's failure."""
    return Text.assemble("  ", ("→ ", "bc.instruct"), (message, "bc.instruct"))


def success(message: str) -> Text:
    return Text.assemble(("✓ ", "bc.success"), (message, "bc.success"))


def warning(message: str) -> Text:
    return Text.assemble(("! ", "bc.warning"), (message, "bc.warning"))


def info(message: str) -> Text:
    return Text(message, style="bc.info")


def stream_line(index: int, source: str, detail: str, line: str) -> Text:
    """One line from one of several sources shown together: the source in its own colour, then the line."""
    text = Text.assemble((source, f"bc.stream{index % STREAM_STYLES}"))
    if detail:
        text.append(f" {detail}", "bc.muted")
    return text.append(" │ ", "bc.muted").append(line)


def busy(console: Console) -> Callable[[str], AbstractContextManager[object]]:
    """A "waiting for …" line with a spinner that disappears when the wait ends. Silent off a terminal."""
    def show(label: str) -> AbstractContextManager[object]:
        if not console.is_terminal:
            return nullcontext()
        return console.status(Text(label, "bc.muted"), spinner="dots", spinner_style="bc.info")
    return show
