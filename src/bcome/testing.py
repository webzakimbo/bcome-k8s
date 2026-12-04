"""Helpers for testing a project's plugins against an in-memory cluster.

    from bcome.testing import PluginSession, service

    def test_order(tmp_path):
        s = PluginSession(PROJECT_ROOT, {"store": [service("catalog-api")]}, answers=["SKU123"])
        with s.tunnels(local_test_server_port) as opened:
            out = s.run_at("/dev/store/svc/catalog-api", "order")
        assert "200 OK" in out

Everything runs in-process: no kubectl, aws or network calls, except HTTP to a port you choose.
"""
from __future__ import annotations

import io
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from unittest import mock

from bcome.commands.builtin import build_table
from bcome.config import load_project
from bcome.errors import KubectlError, NotFoundError
from bcome.k8s.model import resolve_kind
from bcome.plugins import load_plugins
from bcome.session import Session
from bcome.tree import build_tree
from bcome.ui.theme import make_console

__all__ = ["FakeBackend", "PluginSession", "item", "service", "deployment", "pod"]

Raw = dict[str, Any]


def item(kind: str, name: str, namespace: str = "default", **fields: Any) -> Raw:
    """A Kubernetes object: kind, metadata and whatever top-level fields you pass (spec=…, status=…)."""
    metadata = {"name": name, "namespace": namespace, **fields.pop("metadata", {})}
    return {"kind": kind, "metadata": metadata, **fields}


def service(name: str, namespace: str = "default", port: int = 8080, selector: dict[str, str] | None = None) -> Raw:
    return item("Service", name, namespace, spec={
        "type": "ClusterIP", "selector": selector if selector is not None else {"app": name},
        "ports": [{"name": "http", "port": port, "targetPort": port, "protocol": "TCP"}],
    })


def deployment(name: str, namespace: str = "default", replicas: int = 1, image: str | None = None) -> Raw:
    return item("Deployment", name, namespace,
                spec={"replicas": replicas, "selector": {"matchLabels": {"app": name}},
                      "template": {"spec": {"containers": [{"name": "app", "image": image or f"{name}:latest"}]}}},
                status={"readyReplicas": replicas, "replicas": replicas})


def pod(name: str, namespace: str = "default", labels: dict[str, str] | None = None) -> Raw:
    return item("Pod", name, namespace, metadata={"labels": labels or {}},
                spec={"containers": [{"name": "app", "image": "app:latest"}]},
                status={"phase": "Running",
                        "containerStatuses": [{"name": "app", "ready": True, "restartCount": 0,
                                               "state": {"running": {}}}]})


class FakeBackend:
    """Answers bcome's kubectl calls from `namespaces` ({namespace: [objects]}) and records the rest."""

    def __init__(self, namespaces: dict[str, list[Raw]], crd_kinds: Iterable[str] = ()) -> None:
        self.namespaces = namespaces
        self.crd_kinds = {k.lower() for k in crd_kinds}
        self.calls: list[tuple[list[str], str | None]] = []
        self.text_calls: list[tuple[list[str], str | None]] = []
        self.text_inputs: list[str] = []
        self.interactive_calls: list[tuple[list[str], str | None]] = []
        self.piped_calls: list[tuple[list[str], str, str | None]] = []
        self.helm_calls: list[tuple[list[str], str | None, str | None]] = []
        self.stream_calls: list[tuple[list[list[str]], str | None]] = []
        self.captured_calls: list[tuple[str, list[str], str | None, str | None]] = []
        self.captured_lines: list[str] = []
        self.stream_lines: dict[str, list[str]] = {}
        self.aws_calls: list[list[str]] = []
        self.aws_results: dict[str, Any] = {}
        self.text_result = ""
        self.exit_code = 0
        self.pipe_exit_code = 0
        self.logins = 0

    def get_json(self, args: list[str], namespace: str | None = None) -> dict[str, Any]:
        self.calls.append((list(args), namespace))
        if args[:2] == ["get", "namespaces"]:
            return {"items": [item("Namespace", n, "") for n in self.namespaces]}
        wanted = args[1].split(",") if len(args) > 1 else []
        return {"items": [i for i in self.namespaces.get(namespace or "", []) if self._wanted(i["kind"], wanted)]}

    def _wanted(self, kind: str, tokens: list[str]) -> bool:
        for token in tokens:
            known = resolve_kind(token)
            if known is not None:
                if known.name == kind:
                    return True
            elif token.lower() not in self.crd_kinds:
                raise NotFoundError(f'the server doesn\'t have a resource type "{token}"')
            elif kind.lower() == token.lower():
                return True
        return False

    def text(self, args: list[str], namespace: str | None = None, input: str | None = None) -> str:
        self.text_calls.append((list(args), namespace))
        if input is not None:
            self.text_inputs.append(input)
        return self.text_result

    def aws(self, args: list[str]) -> str:
        """Answers from `aws_results`, keyed by the first two words (e.g. "rds describe-db-clusters").
        A value can be a dict/list (returned as JSON), a string, or a function of the arguments."""
        self.aws_calls.append(list(args))
        key = " ".join(args[:2])
        if key not in self.aws_results:
            raise KubectlError(f"No scripted aws result for '{key}'",
                               hint=f"Set backend.aws_results[{key!r}] in the test.")
        value = self.aws_results[key]
        if callable(value):
            value = value(list(args))
        return json.dumps(value) if isinstance(value, (dict, list)) else str(value)

    def interactive(self, args: list[str], namespace: str | None = None) -> int:
        self.interactive_calls.append((list(args), namespace))
        return self.exit_code

    def piped(self, args: list[str], pipeline: str, namespace: str | None = None) -> tuple[int, int]:
        """A kubectl shell line with a pipe: records (args, pipeline, namespace) without running either."""
        self.piped_calls.append((list(args), pipeline, namespace))
        return self.exit_code, self.pipe_exit_code

    def helm(self, args: list[str], namespace: str | None = None, pipeline: str | None = None) -> tuple[int, int]:
        """A helm command: records (args, namespace, pipeline) without running it."""
        self.helm_calls.append((list(args), namespace, pipeline))
        return self.exit_code, self.pipe_exit_code if pipeline else 0

    def stream(self, arg_lists: list[list[str]], on_line: Callable[[int, str], None],
               namespace: str | None = None, stop: Any = None) -> list[int]:
        """Several kubectl commands at once (logs of many pods): records them, and plays back
        `stream_lines`, keyed by each command's target, e.g. {"pod/catalog-api-1": ["ready"]}."""
        self.stream_calls.append(([list(args) for args in arg_lists], namespace))
        for index, args in enumerate(arg_lists):
            for line in self.stream_lines.get(args[1] if len(args) > 1 else "", []):
                on_line(index, line)
        return [self.exit_code] * len(arg_lists)

    def captured(self, tool: str, args: list[str], on_line: Callable[[str], None], namespace: str | None = None,
                 pipeline: str | None = None, stop: Any = None) -> int:
        """kubectl or helm with its output as lines (`ui`'s panes): records (tool, args, namespace, pipeline)
        and plays back `captured_lines`."""
        self.captured_calls.append((tool, list(args), namespace, pipeline))
        for line in self.captured_lines:
            on_line(line)
        return self.pipe_exit_code if pipeline else self.exit_code

    def argv(self, args: list[str], namespace: str | None = None, timeout: bool = True) -> list[str]:
        return ["kubectl", *(["-n", namespace] if namespace else []), *args]

    def login(self) -> int:
        self.logins += 1
        return 0

    def spawn(self, args: list[str], namespace: str | None = None) -> Any:
        raise AssertionError("port-forward was called for real; wrap the call in PluginSession.tunnels(port)")


class PluginSession:
    """A bcome session over a real project directory (its networks.yml and plugins) and a fake cluster."""

    def __init__(
        self,
        project_root: Path,
        namespaces: dict[str, list[Raw]],
        answers: Iterable[str] = (),
        crd_kinds: Iterable[str] = (),
        now: datetime | None = None,
    ) -> None:
        self.backend = FakeBackend(namespaces, crd_kinds)
        self.answers = list(answers)
        self.prompts: list[str] = []
        self._buffer = io.StringIO()
        project = load_project(Path(project_root))
        table = build_table()
        self.load_errors = [e.message for e in load_plugins(project.root / "bcome" / "plugins", table)]
        root = build_tree(project, backend_factory=lambda cluster: self.backend)
        fixed = now or datetime.now(timezone.utc)
        self.session = Session(root, make_console(file=self._buffer, force_terminal=False, width=200),
                               table, ask=self._ask, now=lambda: fixed)

    def _ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    @property
    def cwd(self) -> str:
        return self.session.cwd.path

    def run(self, line: str) -> str:
        """Run one line as if typed at the prompt; returns what it printed."""
        self._buffer.seek(0)
        self._buffer.truncate()
        self.session.run_line(line)
        return self._buffer.getvalue()

    def ui_surface(self, line: str) -> str:
        """Where `bcome ui` would run this line, here: "pane" (the output pane), "panel", "terminal", "logs",
        "kubectl" or "helm"."""
        from bcome.ui.runner import surface_for
        return surface_for(self.session, self.session.cwd, line)

    def run_in_ui(self, line: str) -> str:
        """Run one line here as `bcome ui` would, and return what it printed: in the output pane or a panel
        (questions and `ctx.lines` answered from `answers`, `ctx.attach` refused), or on the terminal for a
        "terminal" command. kubectl and helm lines run as in their pane; `logs` runs once, as in the output pane."""
        from rich.text import Text

        from bcome.toolshell import TOOLS
        from bcome.ui.runner import run_captured, tool_words
        surface = self.ui_surface(line)
        if surface == "terminal":
            return self.run(line)
        tool = next((t for t in TOOLS.values() if t.name == surface), None)
        printed: list[str] = []
        run_captured(self.session, self.session.cwd, tool_words(line) if tool else line,
                     lambda text: printed.append(Text.from_ansi(text).plain), self._ask, width=200, tool=tool,
                     read_line=self._ask if surface == "panel" else None)
        return "\n".join(printed) + ("\n" if printed else "")

    def workon(self, *patterns: str) -> str:
        """Select paths, as `workon` does; commands run afterwards without a path act on them."""
        import shlex
        return self.run("workon " + shlex.join(patterns))

    def run_at(self, path: str, line: str) -> str:
        self.run(f"cd {path}")
        return self.run(line)

    @contextmanager
    def tunnels(self, local_port: int) -> Iterator[list[tuple[str, int, str | None]]]:
        """Make every ctx.port_forward yield `local_port`; collects (target, remote_port, namespace)."""
        opened: list[tuple[str, int, str | None]] = []

        @contextmanager
        def fake(backend: Any, namespace: str | None, target: str, remote_port: int, **kwargs: Any) -> Iterator[int]:
            opened.append((target, remote_port, namespace))
            yield local_port

        with mock.patch("bcome.plugins.port_forward", fake):
            yield opened
