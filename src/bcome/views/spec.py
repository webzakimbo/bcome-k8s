from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonpath_ng import parse as _jsonpath_parse
from jsonpath_ng.jsonpath import JSONPath

from bcome.errors import ConfigError, NotFoundError

# Retrieval type -> (required keys, optional keys). Every type also accepts 'type'.
# 'klass' is accepted and ignored on json_path, so view files that carry one still load.
RETRIEVAL_KEYS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "json_path": (("paths",), ("mergePaths", "cherryPick", "klass")),
    "by_selector": ((), ()),
    "by_owner_reference": ((), ()),
    "by_reference": (("reference",), ()),
    "by_annotation_names": (("annotation",), ()),
    "by_label": (("label", "parent_path"), ()),
    "by_reverse_reference": (("match_path", "parent_path"), ()),
}
_JSONPATH_KEYS = ("reference", "parent_path", "match_path")
_ELEMENT_KEYS = {"resource", "abstract", "resources", "decorators", "retrieval"}
_VIEW_KEYS = {"name", "description", "tree"}
_TOP_KEYS = {"views", "default_view"}


@lru_cache(maxsize=512)
def jsonpath(expression: str) -> JSONPath:
    return _jsonpath_parse(expression)


@dataclass(frozen=True)
class Retrieval:
    type: str
    paths: tuple[str, ...] = ()
    merge_paths: tuple[str, ...] = ()
    cherry_pick: tuple[tuple[str, str], ...] = ()
    reference: str = ""
    annotation: str = ""
    label: str = ""
    parent_path: str = ""
    match_path: str = ""


@dataclass(frozen=True)
class Element:
    resource: str | None = None
    abstract: str | None = None
    resources: tuple[str, ...] = ()
    decorators: tuple[tuple[str, str], ...] = ()
    retrieval: Retrieval | None = None

    @property
    def label(self) -> str:
        return self.resource or self.abstract or ""

    @property
    def kinds(self) -> tuple[str, ...]:
        return self.resources or ((self.resource,) if self.resource else ())


@dataclass(frozen=True)
class View:
    name: str
    description: str
    elements: tuple[Element, ...]


@dataclass(frozen=True)
class ViewsConfig:
    views: tuple[View, ...]
    default_view: str | None

    @property
    def names(self) -> list[str]:
        return [v.name for v in self.views]

    def get(self, name: str) -> View:
        for view in self.views:
            if view.name == name:
                return view
        raise NotFoundError(f"Unknown view '{name}'. Available: {', '.join(self.names)}")


def load_views(path: Path) -> ViewsConfig:
    from bcome.config import read_yaml

    data = read_yaml(path)
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping with a 'views' list")
    # Other top-level mappings/lists are YAML anchor templates; unknown scalars are typos.
    scalars = {k: v for k, v in data.items() if not isinstance(v, (dict, list))}
    _reject_unknown(path, "top level", scalars, _TOP_KEYS)
    raw_views = data.get("views")
    if not isinstance(raw_views, list):
        raise ConfigError(f"{path}: 'views' must be a list")
    views: list[View] = []
    for index, raw in enumerate(raw_views, start=1):
        view = _parse_view(path, index, raw)
        if any(v.name == view.name for v in views):
            raise ConfigError(f"{path}: duplicate view '{view.name}'")
        views.append(view)
    default = data.get("default_view")
    if default is not None and default not in [v.name for v in views]:
        raise ConfigError(f"{path}: default_view '{default}' is not one of the defined views")
    return ViewsConfig(views=tuple(views), default_view=default)


def _parse_view(path: Path, index: int, raw: Any) -> View:
    if not isinstance(raw, dict) or not raw.get("name"):
        raise ConfigError(f"{path}: view #{index} needs a 'name'")
    name = str(raw["name"])
    where = f"view '{name}'"
    _reject_unknown(path, where, raw, _VIEW_KEYS)
    tree = raw.get("tree")
    if not isinstance(tree, list) or not tree:
        raise ConfigError(f"{path}: {where}: 'tree' must be a non-empty list")
    elements = tuple(
        _parse_element(path, f"{where} element #{i}", item, first=(i == 1))
        for i, item in enumerate(tree, start=1)
    )
    return View(name=name, description=str(raw.get("description", "")), elements=elements)


def _parse_element(path: Path, where: str, raw: Any, first: bool) -> Element:
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: {where} must be a mapping")
    _reject_unknown(path, where, raw, _ELEMENT_KEYS)
    resource, abstract = raw.get("resource"), raw.get("abstract")
    if bool(resource) == bool(abstract):
        raise ConfigError(f"{path}: {where} needs exactly one of 'resource' or 'abstract'")
    raw_retrieval = raw.get("retrieval")
    if first and (abstract or raw_retrieval is not None):
        raise ConfigError(f"{path}: {where}: the first element must be a 'resource' with no retrieval")
    if not first and raw_retrieval is None:
        raise ConfigError(f"{path}: {where} needs a 'retrieval' block")
    retrieval = _parse_retrieval(path, where, raw_retrieval) if raw_retrieval is not None else None
    if abstract and retrieval and retrieval.type != "json_path":
        raise ConfigError(f"{path}: {where}: abstract elements only support json_path retrieval")
    resources = raw.get("resources") or []
    if not isinstance(resources, list) or not all(isinstance(r, str) for r in resources):
        raise ConfigError(f"{path}: {where}: 'resources' must be a list of kinds")
    return Element(
        resource=str(resource) if resource else None,
        abstract=str(abstract) if abstract else None,
        resources=tuple(resources),
        decorators=_parse_decorators(path, where, raw.get("decorators") or []),
        retrieval=retrieval,
    )


def _parse_decorators(path: Path, where: str, raw: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, list):
        raise ConfigError(f"{path}: {where}: 'decorators' must be a list")
    result = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("name") or not item.get("json_path"):
            raise ConfigError(f"{path}: {where}: each decorator needs 'name' and 'json_path'")
        _compile(path, where, str(item["json_path"]))
        result.append((str(item["name"]), str(item["json_path"])))
    return tuple(result)


def _parse_retrieval(path: Path, where: str, raw: Any) -> Retrieval:
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: {where}: 'retrieval' must be a mapping")
    rtype = raw.get("type")
    if rtype not in RETRIEVAL_KEYS:
        raise ConfigError(
            f"{path}: {where}: unknown retrieval type '{rtype}' "
            f"(expected one of: {', '.join(RETRIEVAL_KEYS)})"
        )
    required, optional = RETRIEVAL_KEYS[rtype]
    _reject_unknown(path, f"{where} retrieval", raw, {"type", *required, *optional})
    for key in required:
        if not raw.get(key):
            raise ConfigError(f"{path}: {where}: retrieval type '{rtype}' requires '{key}'")
    for key in _JSONPATH_KEYS:
        if key in raw:
            _compile(path, where, str(raw[key]))
    paths = _string_list(path, where, raw, "paths")
    merge_paths = _string_list(path, where, raw, "mergePaths")
    for expression in (*paths, *merge_paths):
        _compile(path, where, expression)
    cherry = []
    for item in raw.get("cherryPick") or []:
        if not isinstance(item, dict) or not item.get("key") or not item.get("path"):
            raise ConfigError(f"{path}: {where}: each cherryPick entry needs 'key' and 'path'")
        _compile(path, where, str(item["path"]))
        cherry.append((str(item["key"]), str(item["path"])))
    return Retrieval(
        type=rtype,
        paths=paths,
        merge_paths=merge_paths,
        cherry_pick=tuple(cherry),
        reference=str(raw.get("reference", "")),
        annotation=str(raw.get("annotation", "")),
        label=str(raw.get("label", "")),
        parent_path=str(raw.get("parent_path", "")),
        match_path=str(raw.get("match_path", "")),
    )


def _string_list(path: Path, where: str, raw: dict[str, Any], key: str) -> tuple[str, ...]:
    value = raw.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{path}: {where}: '{key}' must be a list of JSONPath strings")
    return tuple(value)


def _compile(path: Path, where: str, expression: str) -> None:
    try:
        jsonpath(expression)
    except Exception as exc:  # jsonpath_ng raises several unrelated exception types
        raise ConfigError(f"{path}: {where}: invalid JSONPath '{expression}': {exc}") from exc


def _reject_unknown(path: Path, where: str, raw: dict[str, Any], allowed: set[str]) -> None:
    for key in raw:
        if key not in allowed:
            raise ConfigError(f"{path}: {where} has unknown key '{key}'")
