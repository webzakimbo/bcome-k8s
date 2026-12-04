"""The selection made with `workon`: path patterns, kept as typed and resolved each time they are used.

Patterns are absolute paths in which a segment may hold `*`, `?` or `[...]`, matching one segment of
the tree: `/*/shop/app/checkout` is the checkout app in every environment, `po/order-*` every pod
whose name starts with order-. They are kept as patterns, not nodes, because pods are renamed on
every rollout: resolving at each use keeps the selection current.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from typing import Literal

from bcome.errors import BcomeError
from bcome.parallel import too_slow, within
from bcome.tree import Node

Problem = tuple[str, BcomeError]  # (the path that could not be read, why)
Relation = Literal["selected", "above", "below"]

_GLOB = frozenset("*?[")


def has_glob(segment: str) -> bool:
    return bool(_GLOB & set(segment))


def absolute(cwd: str, pattern: str) -> str:
    """A pattern made absolute from where it was typed, with `.` and `..` worked out."""
    parts: list[str] = [] if pattern.startswith("/") else [p for p in cwd.split("/") if p]
    for part in pattern.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def _segments(path: str) -> list[str]:
    return [p for p in path.split("/") if p]


WORKERS = 8  # places read at the same time when resolving patterns


def resolve_many(root: Node, patterns: list[str], workers: int = 1,
                 seconds: float | None = None) -> tuple[list[Node], list[Problem]]:
    """Every node the patterns match, in pattern order and once each, and the places that couldn't be read.

    A cluster that can't be reached is a problem for that branch only; the other branches still resolve.
    With `workers` > 1 the places of each segment are expanded in parallel (each may be a kubectl call);
    with `seconds`, a place that doesn't answer in time is a problem too, and its calls are cancelled (D50).
    """
    found: dict[str, Node] = {}
    problems: list[Problem] = []
    for pattern in patterns:
        frontier = [root]
        for segment in _segments(pattern):
            def expand(node: Node, segment: str = segment) -> tuple[list[Node], Problem | None]:
                try:
                    if has_glob(segment):
                        return [c for c in node.children() if fnmatchcase(c.segment, segment)], None
                    child = node.child(segment)
                    return ([child] if child is not None else []), None
                except BcomeError as exc:
                    return [], (node.path, exc)
            if seconds is not None and workers > 1 and len(frontier) > 1:
                done, _, late = within(frontier, expand, workers, seconds)
                results = [done[n] if n in done else ([], (n.path, too_slow(n, seconds))) for n in frontier]
            elif workers > 1 and len(frontier) > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    results = list(pool.map(expand, frontier))
            else:
                results = [expand(node) for node in frontier]
            frontier = [n for nodes, _ in results for n in nodes]
            problems += [problem for _, problem in results if problem is not None]
        for node in frontier:
            found.setdefault(node.path, node)
    return list(found.values()), problems


def covers(patterns: list[str], path: str) -> Relation | None:
    """How a path relates to the selection: selected itself, above something selected, below it, or none."""
    target = _segments(path)
    best: Relation | None = None
    for pattern in patterns:
        wanted = _segments(pattern)
        shared = min(len(target), len(wanted))
        if not all(fnmatchcase(target[i], wanted[i]) for i in range(shared)):
            continue
        if len(target) == len(wanted):
            return "selected"
        best = best or ("above" if len(target) < len(wanted) else "below")
    return best
