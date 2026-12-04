"""The tools `bcome mcp` serves to agents, without the MCP SDK: definitions, calls and limits (D36, D48).

The limits are bcome's own, not left to the client or to tool annotations: only the environments listed
under `mcp: environments` exist for the server (it builds its own tree from them, so others can't be
reached at all), every tool only reads, and sensitive data is hidden unless the project allows it.
"""
from __future__ import annotations

import copy
import io
import threading
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Callable, Sequence

from bcome.commands import builtin
from bcome.commands.table import Command, CommandTable, Param
from bcome.config import ClusterConfig, Project
from bcome.errors import ConfigError, UsageError
from bcome.fields import compile_fields, value
from bcome.session import Session
from bcome.tree import BackendFactory, ContainerNode, ResourceNode, RootNode, build_tree
from bcome.ui.theme import make_console

HIDDEN = "<hidden: mcp sensitive is off>"
LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"
PATHS = ("Paths are like a filesystem: /ENV/NAMESPACE, then app/NAME for an app, or a kind's short name and "
         "an object's name (deploy/x, po/x, svc/x, cj/x, ing/x, hpa/x, secret/x); a container is po/POD/NAME; "
         "views are view/NAME/... .")
FIELDS = ("Fields are bcome's (path, name, kind, namespace, env, status, health, reason, since, age) or JSONPath "
          "as kubectl writes it (.spec.replicas, .spec.template.spec.containers[*].image).")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]


def _schema(properties: dict[str, Any], required: Sequence[str] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_STRING = {"type": "string"}
_FIELDS = {"type": "array", "items": {"type": "string"}, "description": FIELDS}


class AgentTools:
    """The five tools over a project, limited as its `mcp:` settings say. One call at a time."""

    def __init__(self, project: Project, table: CommandTable, backend_factory: BackendFactory,
                 only: Sequence[str] = (), now: Callable[[], datetime] | None = None) -> None:
        settings = project.settings.mcp
        if not settings.environments:
            raise ConfigError("No environments are served to agents",
                              hint="List them in bcome/bcome-eks.yml: mcp: {environments: [dev]}")
        allowed = set(settings.environments)
        for name in only:
            if name not in allowed:
                raise ConfigError(f"'{name}' isn't listed under 'mcp: environments' in bcome-eks.yml",
                                  hint="The command line can only narrow what the project serves.")
        wanted = set(only) or allowed
        clusters = [e for e in project.environments
                    if isinstance(e, ClusterConfig) and ({e.key, e.name} & wanted)]
        ancestors = {k for c in clusters for k in _ancestors(c.key)}
        kept = [e for e in project.environments if e in clusters or e.key in ancestors]
        self.project = replace(project, environments=kept)
        self.root: RootNode = build_tree(self.project, backend_factory)
        self.table = table
        self.sensitive = settings.sensitive
        self._now = now
        self._lock = threading.Lock()

    @property
    def environments(self) -> list[str]:
        """The paths of the environments served."""
        found = []
        waiting = list(self.root.children())
        while waiting:
            node = waiting.pop(0)
            if node.cluster_node is node:
                found.append(node.path)
            else:
                waiting += node.children()
        return found

    @property
    def instructions(self) -> str:
        """What the server tells an agent about itself, once."""
        return (f"bcome: read-only answers about Kubernetes environments as this team describes them "
                f"({', '.join(self.environments)}). When something is wrong, call status first, then explain "
                f"the paths it names. find turns a name into a path; query asks one question of many places.")

    def specs(self) -> list[ToolSpec]:
        served = f"Environments served: {', '.join(self.environments)}; nothing else exists here."
        return [
            ToolSpec("find", "Find by name",
                     f"Find things by part of their name, best match first, with what each is and its status. "
                     f"Use it to turn a name into a path. {served} {PATHS}",
                     _schema({"term": {**_STRING, "description": "Part of a name, or of a path"},
                              "path": {**_STRING, "description": "Search below this place (default /)"},
                              "limit": {"type": "integer", "minimum": 1, "maximum": 200}}, ["term"])),
            ToolSpec("get", "Get one object",
                     f"One object as data, or only the fields asked for. {served} {PATHS} {FIELDS}",
                     _schema({"path": _STRING, "fields": _FIELDS}, ["path"])),
            ToolSpec("query", "Query many objects",
                     f"One row per object a path pattern matches, across environments, with the fields asked for "
                     f"(status by default). * matches within one path segment: /*/shop/deploy/checkout reaches "
                     f"that deployment in every environment. {served} {PATHS} {FIELDS}",
                     _schema({"pattern": _STRING, "fields": _FIELDS}, ["pattern"])),
            ToolSpec("status", "What is wrong",
                     f"Only what isn't OK at and below a place, worst first: each finding has a path, a health "
                     f"(warn or bad), a reason code, a since time and a source (bcome, or a project's check). "
                     f"Start here when something is wrong, then explain a path. {served} {PATHS}",
                     _schema({"path": {**_STRING, "description": "Default /: everything served"}})),
            ToolSpec("explain", "Explain what is wrong",
                     f"At an object or container: everything about it: status, conditions, rollout, containers and "
                     f"their last exits, recent events, relations"
                     f"{', and the last log lines of failing containers' if self.sensitive else ''}. At a place (an "
                     f"environment, namespace or app): what status finds there, with the worst problems explained "
                     f"(limit, default 5). {served} {PATHS}",
                     _schema({"path": _STRING, "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                             ["path"])),
            *[self._plugin_spec(name, registrations, served) for name, registrations in self._plugins().items()],
        ]

    def _plugins(self) -> dict[str, list[Command]]:
        """The plugin commands served (D49): those that opted in, the sensitive ones only when allowed."""
        found: dict[str, list[Command]] = {}
        for command in self.table.commands():
            if command.mcp and (self.sensitive or not command.sensitive):
                found.setdefault(command.name, []).append(command)
        return found

    def _plugin_spec(self, name: str, registrations: list[Command], served: str) -> ToolSpec:
        first = registrations[0]
        properties: dict[str, Any] = {"path": {**_STRING, "description": "Where to run it"}}
        required = ["path"]
        for p in first.params:
            properties[p.name] = {**_param_schema(p), "description": p.help}
            if p.positional and not p.optional and not p.rest:
                required.append(p.name)
        where = " or ".join(dict.fromkeys(c.where for c in registrations))
        return ToolSpec(name, first.summary or name,
                        f"{first.summary}. A command of this project's, run at {where}; returns what it prints. "
                        f"{served} {PATHS}", _schema(properties, required))

    def session(self) -> Session:
        """A fresh session for one call: nothing from one call (place, selection) leaks into the next."""
        session = Session(self.root, make_console(file=io.StringIO()), self.table, ask=_no_prompt,
                          now=self._now)
        session.agent = True
        return session

    def call(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        specs = {s.name: s for s in self.specs()}
        if name not in specs:
            raise UsageError(f"No tool '{name}'", hint=f"Tools: {', '.join(specs)}")
        args = _checked(specs[name].input_schema, arguments or {})
        with self._lock:
            self.root.reload()  # every call reads the cluster afresh
            if name in self._plugins():
                return self._plugin(name, args)
            return getattr(self, f"_{name}")(self.session(), args)

    def _plugin(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Run a plugin command through the command table, as the shell would, and return what it printed."""
        out, err = io.StringIO(), io.StringIO()
        session = Session(self.root, make_console(file=out), self.table, ask=_no_prompt, now=self._now,
                          err=make_console(file=err))
        session.agent = True
        node = session.resolve(args["path"])
        session.cwd = node
        command = self._plugins()[name][0]
        options: list[str] = []
        positionals: list[str] = []
        for p in command.params:
            given = args.get(p.name)
            if given is None or given is False:
                continue
            if p.rest:
                positionals += [f"{k}={v}" for k, v in given.items()] if isinstance(given, dict) else list(given)
            elif p.positional:
                positionals.append(str(given))
            elif p.flag:
                options.append(p.long)
            else:
                options += [p.long, str(given)]
        session.run_argv([name, *options, *positionals])
        if session.last_exit != 0:
            raise UsageError(err.getvalue().strip() or f"'{name}' failed")
        return {"path": node.path, "command": name, "output": out.getvalue().rstrip("\n")}

    def _find(self, session: Session, args: dict[str, Any]) -> dict[str, Any]:
        node = session.resolve(args.get("path") or "/")
        return builtin._find_data(session, args["term"], node, args.get("limit") or builtin.FIND_LIMIT)

    def _get(self, session: Session, args: dict[str, Any]) -> dict[str, Any]:
        node = session.resolve(args["path"])
        if not isinstance(node, (ResourceNode, ContainerNode)):
            raise UsageError(f"{node.path} is a place, not an object", hint="Use find or query to list what is there.")
        fields = compile_fields(args.get("fields") or [])
        if not fields:
            return {"path": node.path, "object": self._redact(builtin._raw_of(node))}
        subject = builtin._subject(node, None if self.sensitive else self._redact)
        now = session.now()
        return {"path": node.path, "fields": {f.text: value(f, subject, now) for f in fields}}

    def _query(self, session: Session, args: dict[str, Any]) -> dict[str, Any]:
        return builtin._query_data(session, args["pattern"], args.get("fields") or [],
                                   None if self.sensitive else self._redact)

    def _status(self, session: Session, args: dict[str, Any]) -> dict[str, Any]:
        data = builtin._status_data(session, [session.resolve(args.get("path") or "/")])
        data.pop("_found")
        return data

    def _explain(self, session: Session, args: dict[str, Any]) -> dict[str, Any]:
        node = session.resolve(args["path"])
        if not isinstance(node, (ResourceNode, ContainerNode)):
            data = builtin._explain_place_data(session, [node], args.get("limit") or builtin.EXPLAIN_LIMIT,
                                               logs=self.sensitive)
            data["explained"] = [self._hide_messages(item) for item in data["explained"]]
            return data
        return self._hide_messages(builtin._explain_data(session, node, logs=self.sensitive))

    def _hide_messages(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.sensitive:  # event messages carry text from inside the cluster: where instructions get planted
            data["events"] = [{**e, "message": HIDDEN} for e in data["events"]]
        return data

    def _redact(self, raw: dict[str, Any]) -> dict[str, Any]:
        return raw if self.sensitive else redact(raw)


def redact(raw: dict[str, Any]) -> dict[str, Any]:
    """A copy without Secret values, container environment values or kubectl's last-applied annotation
    (which can hold both). References (valueFrom, secretKeyRef) stay: they name, they don't reveal."""
    copied = copy.deepcopy(raw)
    if copied.get("kind") == "Secret":
        for key in ("data", "stringData"):
            if isinstance(copied.get(key), dict):
                copied[key] = {k: HIDDEN for k in copied[key]}
    annotations = (copied.get("metadata") or {}).get("annotations")
    if isinstance(annotations, dict) and LAST_APPLIED in annotations:
        annotations[LAST_APPLIED] = HIDDEN
    _hide_env(copied)
    return copied


def _hide_env(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "env" and isinstance(item, list):
                for entry in item:
                    if isinstance(entry, dict) and "value" in entry:
                        entry["value"] = HIDDEN
            else:
                _hide_env(item)
    elif isinstance(value, list):
        for item in value:
            _hide_env(item)


def _param_schema(p: Param) -> dict[str, Any]:
    """A plugin parameter as JSON Schema (D49)."""
    if p.rest and p.name == "values":  # VALUES: key=value words
        return {"type": "object", "additionalProperties": {"type": "string"}}
    if p.rest:
        return {"type": "array", "items": {"type": "string"}}
    if p.flag:
        return {"type": "boolean"}
    if p.choices:
        return {"type": "string", "enum": list(p.choices)}
    if p.type is int:
        return {"type": "integer"}
    return {"type": "string"}


def _ancestors(key: str) -> list[str]:
    parts = key.split(":")
    return [":".join(parts[:i]) for i in range(1, len(parts))]


def _checked(schema: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    """The SDK doesn't validate arguments against the schema, so bcome does (D48)."""
    properties = schema["properties"]
    for key in arguments:
        if key not in properties:
            raise UsageError(f"unknown argument '{key}'", hint=f"Arguments: {', '.join(properties)}")
    for key in schema["required"]:
        if arguments.get(key) in (None, ""):
            raise UsageError(f"'{key}' is required")
    for key, given in arguments.items():
        kind = properties[key]["type"]
        if kind == "string" and not isinstance(given, str):
            raise UsageError(f"'{key}' must be a string")
        if "enum" in properties[key] and given not in properties[key]["enum"]:
            raise UsageError(f"'{key}' must be one of {', '.join(properties[key]['enum'])}")
        if kind == "boolean" and not isinstance(given, bool):
            raise UsageError(f"'{key}' must be true or false")
        if kind == "object" and not (isinstance(given, dict) and all(isinstance(v, str) for v in given.values())):
            raise UsageError(f"'{key}' must be an object of strings")
        if kind == "integer" and (not isinstance(given, int) or isinstance(given, bool) or given < 1):
            raise UsageError(f"'{key}' must be a whole number from 1")
        if kind == "array" and not (isinstance(given, list) and all(isinstance(v, str) for v in given)):
            raise UsageError(f"'{key}' must be a list of strings")
    return arguments


def _no_prompt(prompt: str) -> str:
    raise UsageError("An agent can't answer a prompt", hint="Pass the value as an argument instead.")
