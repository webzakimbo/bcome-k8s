"""What a `bcome ui` node page shows (D39, D53), as data: no Textual here, so it is tested without the extra."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from bcome.commands.table import Command, CommandTable
from bcome.k8s.model import Health, Status, short_image
from bcome.tree import ClusterNode, ContainerNode, Node, ResourceNode

@dataclass(frozen=True)
class Key:
    """One row of the behaviour contract: what a key (and the mouse) does on the page, everywhere it is told."""

    label: str  # as the key bar, `?` and the guide write it
    words: str  # what it does, in full (`?` and the guide)
    short: str  # in the key bar
    keys: tuple[str, ...] = ()  # Textual key names bound to `action`; none when a widget does it itself
    action: str = ""
    mouse: str = ""
    bar: bool = True


KEYS: tuple[Key, ...] = (
    Key("↑ ↓", "move the highlight; it never changes where you are", "move", mouse="scroll", bar=False),
    Key("enter", "go into the highlighted row", "go in", mouse="click a row twice"),
    Key("esc", "go up; the highlight lands on where you came from", "up", ("escape",), "up",
        mouse="click a part of the path at the top"),
    Key("-", "go back to the previous place", "back", ("minus",), "previous"),
    Key(":", "type a command to run here, as in the shell", "command", ("colon",), "command_line",
        mouse="click a command in the bar"),
    Key("o", "show or hide the output pane", "output", ("o",), "output"),
    Key("k", "open the kubectl pane, or go to its prompt (`\\q` there closes it)", "kubectl", ("k",), "kubectl"),
    Key("ctrl+c", "stop the command running into the output pane (what it streams)", "stop", ("ctrl+c",), "stop",
        bar=False),
    Key("p", "pause or resume the logs pane; what arrives meanwhile is counted, then shown", "pause logs", ("p",),
        "pause_logs", bar=False),
    Key("x", "close a plugin's panel (ending its command), or else stop following and close the logs pane",
        "close", ("x",), "close", bar=False),
    Key("r", "read what is below again now (it also refreshes on its own: `ui: refresh` in settings)", "refresh",
        ("r",), "refresh"),
    Key("t", "switch between light and dark", "light/dark", ("t",), "theme"),
    Key("?", "list these keys", "keys", ("question_mark",), "keys"),
    Key("q", "back to the shell, at the place you reached", "back to the shell", ("q",), "leave"),
)

NOT_IN_THE_BAR = {"ui", "ls", "cd", "exit"}  # you are in it; the page and its keys do the rest


@dataclass(frozen=True)
class Row:
    """One thing below the place: its segment, what it is, its health where it has one, and whether it opens."""

    segment: str
    kind: str
    status: Status | None
    info: str
    opens: bool


def rows_of(node: Node) -> list[Row]:
    rows = []
    for child in node.children():
        status, info = None, ""
        if isinstance(child, ResourceNode):
            status, info = child.resource.status, child.resource.info
        elif isinstance(child, ContainerNode):
            status, info = child.container.status, short_image(child.container.image)
        rows.append(Row(child.segment, child.type_label, status, info, not child.is_leaf))
    return rows


def facts_of(node: Node, now: datetime | None = None) -> list[tuple[str, str]]:
    """A few facts about the place itself, for the page's header."""
    if isinstance(node, ClusterNode):
        c = node.config
        return [("account", c.account_id), ("region", c.region), ("cluster", c.cluster_name),
                ("profile", c.profile or "-"), ("protected", "yes" if c.protected else "no")]
    if isinstance(node, ResourceNode):
        r = node.resource
        facts = [("kind", r.kind.name), ("status", r.status.text), ("age", r.age(now))]
        return facts + ([("info", r.info)] if r.info else [])
    if isinstance(node, ContainerNode):
        c = node.container
        return [("image", c.image), ("status", c.status.text), ("restarts", str(c.restarts))]
    return []


def problems(rows: list[Row]) -> tuple[int, int]:
    """How many things below are broken, and how many degraded: the page's header counts them."""
    health = [r.status.health for r in rows if r.status is not None]
    return health.count(Health.BAD), health.count(Health.WARN)


def needs_words(command: Command) -> bool:
    """Whether a command can't run without something typed after it: the bar then opens the command line."""
    return any(p.positional and not p.optional and p.default is None and not p.flag for p in command.params)


def commands_at(table: CommandTable, node: Node) -> list[str]:
    """The commands that apply here, as `help` lists them: the page's command bar."""
    return [c.name for c in table.for_node(node) if c.name not in NOT_IN_THE_BAR]
