"""What a `bcome ui` node page shows (D39, D53), as data: no Textual here, so it is tested without the extra."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from bcome.commands.table import Command, CommandTable
from bcome.k8s.model import Status, short_image
from bcome.tree import ClusterNode, ContainerNode, Node, ResourceNode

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


def needs_words(command: Command) -> bool:
    """Whether a command can't run without something typed after it: the bar then opens the command line."""
    return any(p.positional and not p.optional and p.default is None and not p.flag for p in command.params)


def commands_at(table: CommandTable, node: Node) -> list[str]:
    """The commands that apply here, as `help` lists them: the page's command bar."""
    return [c.name for c in table.for_node(node) if c.name not in NOT_IN_THE_BAR]
