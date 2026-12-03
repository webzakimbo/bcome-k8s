from __future__ import annotations

from typing import TYPE_CHECKING

from bcome.tree import (
    AppNode,
    ClusterNode,
    CollectionNode,
    GroupNode,
    KindNode,
    NamespaceNode,
    Node,
    ResourceNode,
    ViewsNode,
)

if TYPE_CHECKING:
    from bcome.session import Session

_WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet")


def score(term: str, target: str) -> int | None:
    """Higher is better: exact > prefix > substring > in-order letters. None if no match."""
    t, s = term.lower(), target.lower()
    if t == s:
        return 1000
    if s.startswith(t):
        return 800 - (len(s) - len(t))
    if t in s:
        return 600 - s.index(t)
    position, gaps = 0, 0
    for char in t:
        found = s.find(char, position)
        if found < 0:
            return None
        gaps += found - position
        position = found + 1
    return 300 - gaps


def priority(node: Node) -> int:
    """Tie-break between equally good matches: an app beats its deployment, which beats its pods."""
    if isinstance(node, AppNode):
        return 0
    if isinstance(node, (ClusterNode, CollectionNode)):
        return 1
    if isinstance(node, NamespaceNode):
        return 2
    if isinstance(node, ResourceNode):
        kind = node.resource.kind.name
        return 3 if kind in _WORKLOADS else 4 if kind == "Service" else 7 if kind == "Pod" else 6
    return 9


def candidates(session: Session) -> list[Node]:
    """What `go` searches: environments, the current cluster's namespaces, and every namespace already loaded."""
    found: list[Node] = []
    current_cluster = session.cwd.cluster_node
    current_namespace = session.cwd.namespace_node
    stack: list[Node] = list(session.root.children())
    while stack:
        node = stack.pop(0)
        found.append(node)
        if isinstance(node, GroupNode):
            stack[:0] = node.children()
        elif isinstance(node, ClusterNode):
            for ns in node.children() if node is current_cluster else node.loaded_namespaces():
                found.append(ns)
                assert isinstance(ns, NamespaceNode)
                if ns is current_namespace or ns.store.loaded:
                    found += _namespace_contents(ns)
    return [n for n in found if not n.is_leaf]


def _namespace_contents(ns: NamespaceNode) -> list[Node]:
    nodes: list[Node] = []
    for child in ns.children():
        if isinstance(child, ViewsNode):
            continue  # views reach the same objects again; go finds them at their own paths
        if isinstance(child, KindNode):
            nodes += child.children()
        else:
            nodes += child.children()  # apps
    return nodes


def rank(term: str, nodes: list[Node]) -> list[Node]:
    scored = []
    for node in nodes:
        value = score(term, node.path.lstrip("/") if "/" in term else node.segment)
        if value is not None:
            scored.append((-value, priority(node), node.path, node))
    return [entry[-1] for entry in sorted(scored, key=lambda e: e[:3])]


def best_is_clear(term: str, ranked: list[Node]) -> bool:
    if len(ranked) < 2:
        return True
    def key(node: Node) -> tuple[int, int]:
        target = node.path.lstrip("/") if "/" in term else node.segment
        return (score(term, target) or 0, -priority(node))
    return key(ranked[0]) > key(ranked[1])
