from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bcome.k8s.model import Container, Health, Resource, Status, selector_matches
from bcome.k8s.store import NamespaceStore
from bcome.views.spec import Element, Retrieval, View, jsonpath

Raw = dict[str, Any]


@dataclass
class ViewItem:
    label: str
    name: str
    raw: Raw
    status: Status | None = None
    decorators: list[tuple[str, str]] = field(default_factory=list)
    children: list[ViewItem] = field(default_factory=list)


def build_view(view: View, store: NamespaceStore) -> list[ViewItem]:
    first, rest = view.elements[0], view.elements[1:]
    roots = [r.raw for token in first.kinds for r in store.fetch_or_empty(token)]
    return [_build(first, raw, None, rest, store) for raw in roots]


def _build(element: Element, raw: Raw, parent: Raw | None, rest: tuple[Element, ...], store: NamespaceStore) -> ViewItem:
    item = ViewItem(
        label=element.label,
        name=str((raw.get("metadata") or {}).get("name") or raw.get("name") or ""),
        raw=raw,
        status=_status(element, raw, parent),
        decorators=[(name, value) for name, path in element.decorators if (value := _first(path, raw)) is not None],
    )
    if rest:
        child, below = rest[0], rest[1:]
        assert child.retrieval is not None
        item.children = [_build(child, c, raw, below, store) for c in _retrieve(child, child.retrieval, raw, store)]
    return item


def _status(element: Element, raw: Raw, parent: Raw | None) -> Status | None:
    if element.label == "container" and parent is not None:
        status = Container(pod=Resource(parent), spec=raw, state_data=raw).status
    elif "kind" in raw:
        status = Resource(raw).status
    else:
        return None
    return None if not status.text and status.health == Health.NEUTRAL else status


def _first(path: str, raw: Raw) -> str | None:
    matches = jsonpath(path).find(raw)
    return str(matches[0].value) if matches else None


def _values(path: str, raw: Raw) -> list[Any]:
    values: list[Any] = []
    for match in jsonpath(path).find(raw):
        values.extend(match.value if isinstance(match.value, list) else [match.value])
    return values


def _candidates(element: Element, store: NamespaceStore) -> list[Raw]:
    return [r.raw for token in element.kinds for r in store.fetch_or_empty(token)]


def _retrieve(element: Element, retrieval: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    handler = _HANDLERS[retrieval.type]
    return handler(element, retrieval, parent, store)


def _json_path(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    items = [v if isinstance(v, dict) else {"value": v} for path in r.paths for v in _values(path, parent)]
    merges = [v for path in r.merge_paths for v in _values(path, parent) if isinstance(v, dict)]
    merged = [{**item, **merges[i]} if i < len(merges) else item for i, item in enumerate(items)]
    picked = {key: m[0].value for key, path in r.cherry_pick if (m := jsonpath(path).find(parent))}
    return [{**item, **picked} for item in merged]


def _by_selector(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    selector = (parent.get("spec") or {}).get("selector") or parent.get("selector") or {}
    if not isinstance(selector, dict):
        return []
    return [c for c in _candidates(element, store) if selector_matches(selector, Resource(c).labels)]


def _by_reference(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    names = {str(v) for v in _values(r.reference, parent)}
    return [c for c in _candidates(element, store) if Resource(c).name in names]


def _by_annotation_names(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    value = str(Resource(parent).annotations.get(r.annotation, ""))
    names = {n.strip() for n in value.split(",") if n.strip()}
    return [c for c in _candidates(element, store) if Resource(c).name in names]


def _by_label(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    expected = _first(r.parent_path, parent)
    if expected is None:
        return []
    return [c for c in _candidates(element, store) if Resource(c).labels.get(r.label) == expected]


def _by_reverse_reference(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    expected = _first(r.parent_path, parent)
    if expected is None:
        return []
    return [c for c in _candidates(element, store) if _first(r.match_path, c) == expected]


def _by_owner_reference(element: Element, r: Retrieval, parent: Raw, store: NamespaceStore) -> list[Raw]:
    owner = Resource(parent)
    return [c for c in _candidates(element, store) if Resource(c).owned_by(owner.kind.name, owner.name)]


_HANDLERS = {
    "json_path": _json_path,
    "by_selector": _by_selector,
    "by_reference": _by_reference,
    "by_annotation_names": _by_annotation_names,
    "by_label": _by_label,
    "by_reverse_reference": _by_reverse_reference,
    "by_owner_reference": _by_owner_reference,
}
