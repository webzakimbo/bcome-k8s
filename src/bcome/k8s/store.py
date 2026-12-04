from __future__ import annotations

import threading
from typing import Any, Callable, Protocol

from bcome.errors import NotFoundError
from bcome.k8s.model import BULK_KINDS, Kind, Resource, dynamic_kind, resolve_kind


class Backend(Protocol):
    """What bcome needs from a cluster: implemented by `Kubectl`, and by `bcome.testing.FakeBackend`.

    `get_json` and `text` capture kubectl's output; `interactive`, `piped`, `stream` and `helm` run on
    the terminal; `spawn` starts a background kubectl (port-forward); `aws` runs the aws CLI.
    """

    def get_json(self, args: list[str], namespace: str | None = None) -> dict[str, Any]: ...
    def text(self, args: list[str], namespace: str | None = None, input: str | None = None) -> str: ...
    def aws(self, args: list[str]) -> str: ...
    def interactive(self, args: list[str], namespace: str | None = None) -> int: ...
    def piped(self, args: list[str], pipeline: str, namespace: str | None = None) -> tuple[int, int]: ...
    def helm(self, args: list[str], namespace: str | None = None, pipeline: str | None = None) -> tuple[int, int]: ...
    def stream(self, arg_lists: list[list[str]], on_line: Callable[[int, str], None],
               namespace: str | None = None, stop: Any = None) -> list[int]: ...
    def captured(self, tool: str, args: list[str], on_line: Callable[[str], None], namespace: str | None = None,
                 pipeline: str | None = None, stop: Any = None) -> int: ...
    def argv(self, args: list[str], namespace: str | None = None, timeout: bool = True) -> list[str]: ...
    def login(self) -> int: ...
    def spawn(self, args: list[str], namespace: str | None = None) -> Any: ...


def to_resources(data: dict[str, Any]) -> list[Resource]:
    return [Resource(i) for i in data.get("items") or [] if isinstance(i, dict)]


class NamespaceStore:
    """Cached resources of one namespace: bulk kinds in one call, everything else on demand."""

    def __init__(self, backend: Backend, namespace: str) -> None:
        self.backend = backend
        self.namespace = namespace
        self._lock = threading.RLock()
        self.invalidate()

    def invalidate(self) -> None:
        with self._lock:
            self._bulk: dict[str, list[Resource]] | None = None
            self._extra: dict[str, tuple[Kind, list[Resource]]] = {}
            self._aliases: dict[str, str] = {}

    @property
    def loaded(self) -> bool:
        return self._bulk is not None

    def _load_bulk(self) -> dict[str, list[Resource]]:
        with self._lock:
            if self._bulk is None:
                kinds = ",".join(k.plural for k in BULK_KINDS)
                grouped: dict[str, list[Resource]] = {}
                for resource in to_resources(self.backend.get_json(["get", kinds], namespace=self.namespace)):
                    grouped.setdefault(resource.kind.name, []).append(resource)
                self._bulk = grouped
            return self._bulk

    def resources(self, kind: Kind) -> list[Resource]:
        if kind.bulk and resolve_kind(kind.name) is kind:
            return self._load_bulk().get(kind.name, [])
        return self.fetch(kind.short)[1]

    def fetch(self, token: str) -> tuple[Kind, list[Resource]]:
        """Resources for any kind token; raises NotFoundError if the API has no such type."""
        known = resolve_kind(token)
        if known is not None and known.bulk:
            return known, self.resources(known)
        with self._lock:
            alias = self._aliases.get(token.lower())
            if alias is not None:
                return self._extra[alias]
            items = to_resources(self.backend.get_json(["get", known.plural if known else token],
                                                       namespace=self.namespace))
            kind = known or (items[0].kind if items else dynamic_kind(token))
            self._extra[kind.name] = (kind, items)
            for name in (token.lower(), kind.short, kind.name.lower()):
                self._aliases[name] = kind.name
            return kind, items

    def fetch_or_empty(self, token: str) -> list[Resource]:
        try:
            return self.fetch(token)[1]
        except NotFoundError:
            return []

    def present(self) -> list[tuple[Kind, list[Resource]]]:
        bulk = self._load_bulk()
        result = [(k, bulk[k.name]) for k in BULK_KINDS if bulk.get(k.name)]
        with self._lock:
            result += [(k, items) for k, items in self._extra.values() if items]
        return result
