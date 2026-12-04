"""Public API for project plugins in bcome/plugins/*.py.

    from bcome.plugins import command

    @command("item", "Look up an item by SKU", group="Catalog", namespace="store")
    def item(ctx):
        sku = ctx.value("sku", prompt="SKU", required=True)
        with ctx.port_forward("service/catalog-api", 8080) as port:
            ctx.show(ctx.http(port, "GET", f"/items/{sku}"))
"""
from __future__ import annotations

import importlib
import json
import sys
import types
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from rich.console import RenderableType
from rich.rule import Rule

from bcome.commands.table import MANY_MODES, PER_LEVELS, Check, Command, CommandTable, Param
from bcome.config import ClusterConfig
from bcome.errors import Aborted, ConfigError, KubectlError, NotFoundError, UsageError
from bcome.http import Response, response_view
from bcome.http import request as http_request
from bcome.k8s.model import Finding, Health, Resource, Status, parse_time, resolve_kind
from bcome.portforward import port_forward
from bcome.tree import (
    AppNode,
    AppsNode,
    ClusterNode,
    ContainerNode,
    KindNode,
    NamespaceNode,
    Node,
    ResourceNode,
    ViewNode,
    ViewsNode,
)
from bcome.ui import render

__all__ = ["check", "command", "Ctx", "Param", "Selector", "VALUES", "load_plugins", "Response"]

PACKAGE = "bcome_plugins"
VALUES = Param("values", "key=value arguments", positional=True, rest=True, optional=True)

_PENDING: list[Command] = []
_PENDING_CHECKS: list[Check] = []


def _node_kinds(node: Node) -> set[str]:
    if isinstance(node, ResourceNode):
        return node.resource.kind.tokens
    labels = {AppNode: "app", AppsNode: "apps", NamespaceNode: "namespace", ClusterNode: "cluster",
              ContainerNode: "container", KindNode: "kind", ViewsNode: "views", ViewNode: "view"}
    return {label for cls, label in labels.items() if isinstance(node, cls)}


@dataclass(frozen=True)
class Selector:
    """Where a plugin command is available. Every field is optional; strings are globs."""

    env: str | None = None
    namespace: str | None = None
    kind: str | tuple[str, ...] | None = None
    name: str | None = None
    labels: dict[str, str] | None = None

    def describe(self) -> str:
        """Where this selector matches, in words: what `help COMMAND` shows for a plugin command."""
        parts: list[str] = []
        if self.kind:
            kinds = (self.kind,) if isinstance(self.kind, str) else self.kind
            parts.append("a " + " or ".join(kinds))
        if self.name:
            parts.append(f"named {self.name}")
        if self.labels:
            parts.append("labelled " + ", ".join(f"{key}={value}" for key, value in self.labels.items()))
        if self.namespace:
            parts.append(f"in namespace {self.namespace}")
        if self.env:
            parts.append(f"in environment {self.env}")
        return ", ".join(parts) if parts else "inside a cluster"

    def matches(self, node: Node) -> bool:
        cluster = node.cluster_node
        if cluster is None:
            return False
        if self.env and not fnmatch(cluster.path.lstrip("/"), self.env):
            return False
        namespace = node.namespace_node
        if self.namespace and (namespace is None or not fnmatch(namespace.segment, self.namespace)):
            return False
        if self.kind:
            wanted = {self.kind} if isinstance(self.kind, str) else set(self.kind)
            tokens = {t.lower() for t in wanted}
            tokens |= {k.short for t in wanted if (k := resolve_kind(t)) is not None}
            if not tokens & _node_kinds(node):
                return False
        if self.name and not fnmatch(node.segment, self.name):
            return False
        if self.labels:
            if not isinstance(node, ResourceNode):
                return False
            if any(node.resource.labels.get(k) != v for k, v in self.labels.items()):
                return False
        return True


UI_MODES = ("pane", "panel", "terminal")  # how `bcome ui` runs a plugin command (D54, D58)


def command(
    name: str,
    summary: str = "",
    group: str = "Plugins",
    *,
    env: str | None = None,
    namespace: str | None = None,
    kind: str | tuple[str, ...] | None = None,
    named: str | None = None,
    labels: dict[str, str] | None = None,
    params: Sequence[Param] | None = None,
    writes: bool = False,
    many: str = "each",
    per: str = "node",
    mcp: bool = False,
    sensitive: bool = False,
    ui: str | Callable[[dict[str, Any]], str] = "pane",
) -> Callable[[Callable[[Ctx], None]], Callable[[Ctx], None]]:
    """Register a plugin command. By default it takes key=value arguments, available as ctx.values.

    `many` says what it does with a `workon` selection: "each" (default: once per target), "together"
    (once, with every target in ctx.targets), "one" (refuse) or "ignore" (run where the user is).
    `per` takes each target at its own level ("node"), or at its namespace or cluster, once each.
    `mcp=True` serves it to agents through `bcome mcp` (read-only commands only); `sensitive=True` only
    when the project's `mcp: sensitive` is true, for output that holds secrets or text from the cluster.
    `ui` says how `bcome ui` runs it: "pane" (default: its output in the page's output pane, questions in a
    dialog), "panel" (a full-height panel of its own, with a prompt for `ctx.lines`: consoles such as a SQL
    client written as a plugin) or "terminal" (the page steps aside, for `ctx.attach` or another program).
    It can be a function of the parsed arguments (`ctx.args`) returning one of those, for a command whose
    actions differ: `ui=lambda args: "terminal" if args["action"] == "psql" else "pane"`.
    """
    if mcp and writes:
        raise ValueError(f"mcp=True is for commands that only read; '{name}' writes")
    if not callable(ui) and ui not in UI_MODES:
        raise ValueError(f"ui must be one of {', '.join(UI_MODES)}, not {ui!r}")

    def surface(args: dict[str, Any]) -> str:
        chosen = ui(args) if callable(ui) else ui
        if chosen not in UI_MODES:
            raise UsageError(f"'{name}': its ui returned {chosen!r}, not one of {', '.join(UI_MODES)}",
                             hint="Fix the plugin's @command(..., ui=...).")
        return chosen
    if many not in MANY_MODES:
        raise ValueError(f"many must be one of {', '.join(MANY_MODES)}, not {many!r}")
    if per not in PER_LEVELS:
        raise ValueError(f"per must be one of {', '.join(PER_LEVELS)}, not {per!r}")
    selector = Selector(env=env, namespace=namespace, kind=kind, name=named, labels=labels)

    def decorator(fn: Callable[[Ctx], None]) -> Callable[[Ctx], None]:
        def handler(session: Any, node: Node, args: dict[str, Any]) -> None:
            fn(Ctx(session, node, args, command=name))
        doc = (fn.__doc__ or "").strip().splitlines()
        _PENDING.append(Command(
            name, summary or (doc[0] if doc else ""), group, handler,
            params=tuple(params) if params is not None else (VALUES,),
            applies=selector.matches, writes=writes, scoped=True, where=selector.describe(), many=many, per=per,
            mcp=mcp, sensitive=sensitive,
            terminal=(lambda args: surface(args) == "terminal") if callable(ui) else ui == "terminal",
            panel=(lambda args: surface(args) == "panel") if callable(ui) else ui == "panel",
        ))
        return fn
    return decorator


def check(
    name: str,
    summary: str = "",
    *,
    env: str | None = None,
    namespace: str | None = None,
    kind: str | tuple[str, ...] | None = None,
    named: str | None = None,
    labels: dict[str, str] | None = None,
) -> Callable[[Callable[[Ctx], Any]], Callable[[Ctx], Any]]:
    """Add findings to `status` (D46). The function gets a `Ctx` at each place the selector matches, within
    what `status` looks at, and returns a list of `ctx.finding(...)`. Without `kind` it runs once per
    namespace; `kind="app"` runs on apps; resource kinds (`"svc"`, `"deploy"`, …) on those resources."""
    kinds = (kind,) if isinstance(kind, str) else tuple(kind or ("namespace",))
    visits = frozenset(t.lower() if t.lower() in ("namespace", "app") else
                       (k.short if (k := resolve_kind(t)) is not None else t.lower()) for t in kinds)
    selector = Selector(env=env, namespace=namespace, kind=kinds, name=named, labels=labels)

    def decorator(fn: Callable[[Ctx], Any]) -> Callable[[Ctx], Any]:
        def run(session: Any, node: Node) -> list[Any]:
            return list(fn(Ctx(session, node, {}, command=f"check {name}")) or [])
        doc = (fn.__doc__ or "").strip().splitlines()
        _PENDING_CHECKS.append(Check(name, summary or (doc[0] if doc else ""), run, selector.matches, visits,
                                     selector.describe()))
        return fn
    return decorator


def load_plugins(directory: Path, table: CommandTable) -> list[ConfigError]:
    """Import every bcome/plugins/*.py (files starting with _ are helpers). Returns load errors."""
    if not directory.is_dir():
        return []
    for key in [k for k in sys.modules if k == PACKAGE or k.startswith(PACKAGE + ".")]:
        del sys.modules[key]
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(directory)]
    sys.modules[PACKAGE] = package
    errors: list[ConfigError] = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        shown = f"{directory.parent.name}/{directory.name}/{path.name}"
        _PENDING.clear()
        _PENDING_CHECKS.clear()
        try:
            importlib.import_module(f"{PACKAGE}.{path.stem}")
        except Exception as exc:  # a broken plugin must not stop bcome
            errors.append(ConfigError(f"{shown}: plugin failed to load: {type(exc).__name__}: {exc}"))
            continue
        for cmd in list(_PENDING):
            try:
                table.register(cmd)
            except ValueError as exc:
                errors.append(ConfigError(f"{shown}: {exc}"))
        for found in list(_PENDING_CHECKS):
            try:
                table.register_check(found)
            except ValueError as exc:
                errors.append(ConfigError(f"{shown}: {exc}"))
    _PENDING.clear()
    _PENDING_CHECKS.clear()
    return errors


class Ctx:
    """What a plugin command gets: where it runs, its arguments, and helpers to talk to the cluster."""

    def __init__(self, session: Any, node: Node, args: dict[str, Any], command: str = "") -> None:
        self.session = session
        self.command = command  # the plugin command's name, for what it holds ("held by plugin NAME")
        self.node = node
        self.args = args
        self.values: dict[str, str] = {}
        self.positionals: list[str] = []
        for token in args.get("values") or []:
            key, sep, value = token.partition("=")
            if sep and key:
                self.values[key] = value
            else:
                self.positionals.append(token)

    # ------------------------------------------------------------------ location

    @property
    def env(self) -> str:
        cluster = self.node.cluster_node
        assert cluster is not None
        return cluster.path.lstrip("/")

    @property
    def namespace(self) -> str | None:
        ns = self.node.namespace_node
        return ns.segment if ns else None

    @property
    def resource(self) -> Resource | None:
        if isinstance(self.node, ResourceNode):
            return self.node.resource
        if isinstance(self.node, ContainerNode):
            return self.node.pod
        return None

    @property
    def targets(self) -> list[Node]:
        """What the command acts on: every selected target with many="together", otherwise just ctx.node."""
        return list(self.session.targets) or [self.node]

    @property
    def protected(self) -> bool:
        return self.node.protected

    @property
    def backend(self) -> Any:
        cluster = self.node.cluster_node
        assert cluster is not None
        return cluster.backend

    @property
    def cluster(self) -> ClusterConfig:
        """This environment's networks.yml entry: name, cluster_name, region, account_id, profile, protected."""
        cluster = self.node.cluster_node
        assert cluster is not None
        return cluster.config

    # ------------------------------------------------------------------ input

    def ask(self, prompt: str) -> str:
        try:
            return self.session.ask(prompt)
        except (EOFError, KeyboardInterrupt):
            raise Aborted("Cancelled.") from None

    def lines(self, prompt: str = "> ") -> Iterator[str]:
        """The lines the user types, one at a time, for a console-style command; blank lines are skipped.
        Ends on `\\q`, `exit`, `quit` or Ctrl-D. In the shell they come from the prompt; in `bcome ui`, a
        command declared with `ui="panel"` reads them from its panel's own prompt."""
        read = getattr(self.session, "read_line", None) or self.session.ask
        while True:
            try:
                line = read(prompt).strip()
            except (EOFError, KeyboardInterrupt):
                return
            if line in ("\\q", "exit", "quit"):
                return
            if line:
                yield line

    def value(
        self,
        name: str,
        prompt: str | None = None,
        required: bool = False,
        default: str | None = None,
        choices: Sequence[str] = (),
    ) -> str | None:
        """A key=value argument if given, otherwise asked for. Blank answers give `default` (or None)."""
        if name in self.values:
            result: str | None = self.values[name]
        else:
            label = prompt or name
            if choices:
                label += f" ({'|'.join(choices)})"
            if default is not None:
                label += f" [{default}]"
            while True:
                answer = self.ask(f"{label}: ").strip() or default or ""
                if answer or not required:
                    break
            result = answer or None
        if result is not None and choices and result not in choices:
            raise UsageError(f"{name} must be one of: {', '.join(choices)}")
        return result

    def confirm(self, action: str) -> None:
        """Ask before changing anything in a protected environment; raises Aborted if not confirmed."""
        self.session.confirm_write(self.node, action)

    # ------------------------------------------------------------------ cluster

    def kubectl(self, args: list[str], namespace: str | None = None, input: str | None = None) -> str:
        """Run kubectl and return its output. `input` is sent on stdin: use it for secrets, never argv."""
        return self.backend.text(args, namespace=namespace or self.namespace, input=input)

    def get_json(self, args: list[str], namespace: str | None = None) -> dict[str, Any]:
        return self.backend.get_json(args, namespace=namespace or self.namespace)

    def attach(self, args: list[str], namespace: str | None = None) -> int:
        """Run kubectl on the terminal (exec -it, logs -f, …) until it exits; returns its exit code."""
        if getattr(self.session, "agent", False):
            raise UsageError("This command needs a terminal, which an agent doesn't have",
                             hint="Serve agents commands that print their answer instead of attaching.")
        if getattr(self.session, "captured", False):
            raise UsageError(f"'{self.command}' needs the terminal, and bcome ui ran it in its output pane",
                             hint='Run it in the bcome shell. Its plugin can say so: @command(..., ui="terminal").')
        return int(self.backend.interactive(args, namespace=namespace or self.namespace))

    def aws(self, args: list[str], parse: bool = True) -> Any:
        """Run the aws CLI with this environment's profile and region. Parsed JSON by default."""
        if not parse:
            return str(self.backend.aws(list(args))).strip()
        out = self.backend.aws([*args, "--output", "json"])
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            raise KubectlError(f"aws returned non-JSON output: {out[:120]!r}") from None

    def service(self, name: str | None = None) -> Resource:
        node = self.node
        if name is None and isinstance(node, ResourceNode) and node.resource.kind.name == "Service":
            return node.resource
        if name is None and isinstance(node, (AppNode, ResourceNode)):
            name = node.segment
        if name is None:
            raise UsageError("Which service? Pass a name, or run this from a service or app.")
        ns = node.namespace_node
        assert ns is not None
        service_kind = resolve_kind("svc")
        assert service_kind is not None
        match = next((s for s in ns.store.resources(service_kind) if s.name == name), None)
        if match is None:
            raise NotFoundError(f"No service '{name}' in {ns.segment}")
        return match

    def finding(self, text: str, health: str = "warn", reason: str = "", since: Any = None) -> Finding:
        """A problem a @check found here, for `status`: `health` is "warn" or "bad", `reason` a short
        CamelCase code (default: the check's name), `since` a datetime or a Kubernetes timestamp."""
        if health not in ("warn", "bad"):
            raise UsageError(f"health must be 'warn' or 'bad', not '{health}'")
        when = since if isinstance(since, datetime) else parse_time(since)
        kind = self.node.resource.kind.name if isinstance(self.node, ResourceNode) else \
            type(self.node).__name__.removesuffix("Node")
        code = reason or self.command.removeprefix("check ")
        return Finding(self.node.path, kind, Status(text, Health(health), code, when), source=self.command or "a plugin")

    @contextmanager
    def port_forward(self, target: str, remote_port: int, local_port: int | None = None) -> Iterator[int]:
        tunnels = self.session.tunnels
        if local_port is not None:
            tunnels.ensure_unheld(local_port)
        with port_forward(self.backend, self.namespace, target, remote_port, local_port=local_port) as port:
            held = tunnels.record(target, self.node.path, self.namespace, remote_port, port,
                                  f"plugin {self.command}" if self.command else "a plugin")
            self.info(f"Tunnel localhost:{port} → {target}:{remote_port}")
            try:
                yield port
            finally:
                tunnels.forget(held)

    def http(
        self,
        port: int,
        method: str,
        path: str,
        query: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
        timeout: float = 60.0,
    ) -> Response:
        return http_request(method, f"http://127.0.0.1:{port}{path}", query=query, headers=headers,
                            body=body, timeout=timeout)

    # ------------------------------------------------------------------ output

    def out(self, *renderables: RenderableType) -> None:
        """Print text or Rich renderables. Plain strings are shown literally and never wrapped, so
        commands and paths stay copy-pasteable."""
        for r in renderables:
            if isinstance(r, str):
                self.session.out_raw(r)
            else:
                self.session.out(r)

    def info(self, message: str) -> None:
        self.out(render.info(message))

    def success(self, message: str) -> None:
        self.out(render.success(message))

    def warning(self, message: str) -> None:
        """A warning: goes to stderr, so it never mixes into output that is piped somewhere."""
        self.session.report(render.warning(message))

    def table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
        self.out(render.table(headers, rows))

    def show(self, response: Response) -> None:
        self.out(response_view(response))

    def repeat(self, fn: Callable[[], None], label: str = "Request") -> None:
        """Run fn, then offer to run it again (Enter) until q, Ctrl-C or Ctrl-D."""
        count = 1
        while True:
            self.out(Rule(f" {label} {count} ", style="bc.muted"))
            fn()
            try:
                answer = self.session.ask("Enter for another, q to stop: ")
            except (EOFError, KeyboardInterrupt):
                break
            if answer.strip().lower() in ("q", "quit", "exit"):
                break
            count += 1
