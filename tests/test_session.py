from __future__ import annotations

import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml

from bcome.commands.builtin import build_table
from bcome.config import load_project
from bcome.errors import KubectlError
from bcome.session import Session
from bcome.tunnels import Tunnels
from bcome.tree import build_tree
from bcome.ui.theme import make_console
from tests import factories as f
from tests.fakes import FakeBackend, FakeProc, cluster_backend

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class Harness:
    def __init__(self, project_dir: Path, backend: FakeBackend, answers: list[str] | None = None,
                 terminal: bool = False) -> None:
        self.backend = backend
        self.buf = io.StringIO()
        self.answers = list(answers or [])
        self.prompts: list[str] = []
        root = build_tree(load_project(project_dir), backend_factory=lambda cluster: backend)
        self.session = Session(root, make_console(file=self.buf, force_terminal=terminal, width=160),
                               build_table(), ask=self.ask, now=lambda: NOW)
        # port-forwards: recorded, always ready; a one-shot tunnel's foreground wait ends at once, as Ctrl-C would
        self.spawned: list[tuple[list[str], str | None]] = []
        self.procs: list[FakeProc] = []
        backend.spawn = self.spawn  # type: ignore[method-assign]
        self.session.tunnels = Tunnels(connect=lambda port: True, is_free=lambda port: True, now=lambda: NOW,
                                       sleep=self.interrupt)

    def spawn(self, args: list[str], namespace: str | None = None) -> FakeProc:
        self.spawned.append((list(args), namespace))
        self.procs.append(FakeProc())
        return self.procs[-1]

    @staticmethod
    def interrupt(seconds: float) -> None:
        raise KeyboardInterrupt

    def ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def run(self, line: str) -> str:
        self.buf.seek(0)
        self.buf.truncate()
        self.session.run_line(line)
        return self.buf.getvalue()

    @property
    def cwd(self) -> str:
        return self.session.cwd.path


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class TestRunLine:
    def test_blank_line_does_nothing(self, h: Harness) -> None:
        assert h.run("   ") == ""

    def test_unknown_command_suggests(self, h: Harness) -> None:
        out = h.run("lss")
        assert "Unknown command 'lss'" in out
        assert "Did you mean: ls" in out

    def test_unbalanced_quotes(self, h: Harness) -> None:
        assert "No closing quotation" in h.run('ls "prod')

    def test_usage_errors_show_usage(self, h: Harness) -> None:
        out = h.run("ls --nope")
        assert "unrecognized arguments: --nope" in out
        assert "usage: ls" in out

    def test_bcome_errors_are_rendered_not_raised(self, h: Harness) -> None:
        def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise KubectlError("cluster on fire", hint="call someone")
        h.backend.get_json = boom  # type: ignore[method-assign]
        out = h.run("ls prod")
        assert "✗ cluster on fire" in out and "→ call someone" in out
        assert h.session.last_exit == 1

    def test_unexpected_errors_are_contained(self, h: Harness) -> None:
        def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("bug")
        h.backend.get_json = boom  # type: ignore[method-assign]
        out = h.run("ls prod")
        assert "Internal error: RuntimeError: bug" in out
        assert "Traceback" not in out

    def test_keyboard_interrupt_is_contained(self, h: Harness) -> None:
        def interrupt(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise KeyboardInterrupt
        h.backend.get_json = interrupt  # type: ignore[method-assign]
        assert "Interrupted" in h.run("ls prod")

    def test_exit_and_quit(self, h: Harness) -> None:
        assert h.session.run_line("exit") is False
        assert h.session.run_line("quit") is False
        assert h.session.run_line("ls") is True

    def test_typing_a_path_navigates(self, h: Harness) -> None:
        h.run("prod/shop")
        assert h.cwd == "/prod/shop"
        h.run("deploy")
        assert h.cwd == "/prod/shop/deploy"


class TestNavigation:
    def test_cd_relative_absolute_and_back(self, h: Harness) -> None:
        h.run("cd prod/shop")
        assert h.cwd == "/prod/shop"
        h.run("cd deploy/checkout")
        assert h.cwd == "/prod/shop/deploy/checkout"
        h.run("cd ..")
        assert h.cwd == "/prod/shop/deploy"
        h.run("cd -")
        assert h.cwd == "/prod/shop/deploy/checkout"
        h.run("cd")
        assert h.cwd == "/"

    def test_cd_not_found_keeps_location(self, h: Harness) -> None:
        h.run("cd prod")
        out = h.run("cd nowhere")
        assert "No 'nowhere' in /prod" in out
        assert "Available: default, kong, shop" in out
        assert h.cwd == "/prod"

    def test_cd_into_a_container_or_other_leaf(self, h: Harness) -> None:
        h.run("cd /prod/shop/po/checkout-abc/app")
        assert h.cwd == "/prod/shop/po/checkout-abc/app"
        assert "repo/app:1.0" in h.run("ls")
        h.run("logs")
        assert h.backend.interactive_calls[-1] == (["logs", "pod/checkout-abc", "--tail", "100", "-c", "app"], "shop")
        h.run("shell")
        assert h.backend.interactive_calls[-1][0][:5] == ["exec", "-it", "checkout-abc", "-c", "app"]
        h.run("cd ..")
        assert h.cwd == "/prod/shop/po/checkout-abc"
        h.run("cd /prod/shop/secret/db-creds")
        assert h.cwd == "/prod/shop/secret/db-creds"

    def test_nothing_is_below_a_leaf(self, h: Harness) -> None:
        h.run("cd /prod/shop/po/checkout-abc/app")
        out = h.run("cd deeper")
        assert "No 'deeper' in /prod/shop/po/checkout-abc/app" in out
        assert "has nothing below it" in out

    def test_container_table_shows_short_images(self, project_dir: Path) -> None:
        from tests import factories as f
        long = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/mirror/vendor/agent-init:v1.28.0"
        raw = f.pod("p", labels={"app": "x"})
        raw["spec"]["containers"][0]["image"] = long
        h2 = Harness(project_dir, FakeBackend({"shop": [raw]}))
        table = h2.run("ls /prod/shop/po/p")
        assert "agent-init:v1.28.0" in table and "mirror/vendor" not in table
        assert long in h2.run("ls /prod/shop/po/p/app")


class TestLs:
    def test_root_lists_environments(self, h: Harness) -> None:
        out = h.run("ls")
        assert "ENV" in out and "demo-prod-cluster" in out and "210987654321" in out
        assert "protected" in out

    def test_cluster_lists_namespaces(self, h: Harness) -> None:
        out = h.run("ls prod")
        assert "▐▆   cluster   /prod" in out
        for name in ("default", "kong", "shop"):
            assert name in out

    def test_namespace_lists_kinds_with_health(self, h: Harness) -> None:
        out = h.run("ls prod/shop")
        assert "KIND" in out and "deploy" in out
        pods_line = next(line for line in out.splitlines() if line.strip().startswith("po "))
        assert "2 ok" in pods_line or "1 ok" in pods_line
        assert "1 bad" in pods_line

    def test_kinds_without_health_show_no_summary(self, h: Harness) -> None:
        out = h.run("ls prod/shop")
        svc_line = next(line for line in out.splitlines() if line.strip().startswith("svc "))
        assert "idle" not in svc_line

    def test_kind_lists_resources(self, h: Harness) -> None:
        out = h.run("ls prod/shop/po")
        assert "checkout-def" in out and "CrashLoopBackOff" in out
        assert "2h" in out

    def test_resource_shows_summary_and_related(self, h: Harness) -> None:
        out = h.run("ls prod/shop/deploy/checkout")
        assert "checkout:1.4.2" in out
        assert "checkout-abc" in out and "checkout-def" in out

    def test_pod_lists_containers(self, h: Harness) -> None:
        out = h.run("ls prod/shop/po/checkout-abc")
        assert "app" in out and "app:1.0" in out
        assert "repo/app:1.0" in h.run("ls prod/shop/po/checkout-abc/app")

    def test_container_details(self, h: Harness) -> None:
        out = h.run("ls prod/shop/po/checkout-abc/app")
        assert "image" in out and "repo/app:1.0" in out

    def test_json_output(self, h: Harness) -> None:
        data = json.loads(h.run("ls prod/shop/deploy -o json"))
        assert [i["metadata"]["name"] for i in data] == ["checkout"]

    def test_yaml_output_for_namespace(self, h: Harness) -> None:
        data = yaml.safe_load(h.run("ls prod/shop -o yaml"))
        assert data["deploy"] == ["checkout"]

    def test_json_output_for_root_and_cluster(self, h: Harness) -> None:
        assert json.loads(h.run("ls -o json"))[1]["name"] == "prod"
        assert json.loads(h.run("ls prod -o json")) == ["default", "kong", "shop"]

    def test_json_output_for_resource_and_container(self, h: Harness) -> None:
        assert json.loads(h.run("ls prod/shop/svc/checkout -o json"))["kind"] == "Service"
        assert json.loads(h.run("ls prod/shop/po/checkout-abc/app -o json"))["name"] == "app"

    def test_empty_kind(self, h: Harness) -> None:
        assert "nothing here" in h.run("ls prod/shop/sts")


class TestTree:
    def test_tree_of_namespace(self, h: Harness) -> None:
        out = h.run("tree prod/shop")
        assert "├───╸" in out and "deploy" in out and "checkout-abc" in out

    def test_tree_depth(self, h: Harness) -> None:
        out = h.run("tree prod/shop --depth 1")
        assert "checkout-abc" not in out


class TestInspect:
    def test_describe_runs_kubectl_describe(self, h: Harness) -> None:
        h.backend.text_result = "Name: checkout"
        assert "Name: checkout" in h.run("describe prod/shop/deploy/checkout")
        assert h.backend.text_calls[-1] == (["describe", "deployments", "checkout"], "shop")

    def test_describe_container_describes_pod(self, h: Harness) -> None:
        h.run("describe prod/shop/po/checkout-abc/app")
        assert h.backend.text_calls[-1] == (["describe", "pods", "checkout-abc"], "shop")

    def test_describe_does_not_apply_to_namespace(self, h: Harness) -> None:
        assert "'describe' doesn't apply to /prod/shop" in h.run("describe prod/shop")

    def test_yaml_strips_managed_fields(self, h: Harness) -> None:
        h.run("cd prod/shop/svc/checkout")
        h.session.cwd.resource.raw["metadata"]["managedFields"] = [{"x": 1}]  # type: ignore[attr-defined]
        out = h.run("yaml")
        assert "kind: Service" in out and "managedFields" not in out

    def test_env(self, h: Harness) -> None:
        out = h.run("env prod/shop/po/checkout-abc/app")
        assert "A" in out and "1" in out

    def test_env_on_pod_uses_first_container(self, h: Harness) -> None:
        assert "A" in h.run("env prod/shop/po/checkout-abc")

    def test_events_for_namespace_and_resource(self, h: Harness) -> None:
        events = {"items": [
            {"type": "Warning", "reason": "BackOff", "message": "Back-off restarting",
             "involvedObject": {"kind": "Pod", "name": "checkout-def"}, "lastTimestamp": "2026-12-01T11:58:00Z"},
            {"type": "Normal", "reason": "Pulled", "message": "pulled image",
             "involvedObject": {"kind": "Pod", "name": "checkout-abc"}, "lastTimestamp": "2026-12-01T11:00:00Z"},
        ]}
        original = h.backend.get_json

        def get_json(args: list[str], namespace: str | None = None) -> dict[str, Any]:
            if args[:2] == ["get", "events"]:
                h.backend.calls.append((list(args), namespace))
                return events
            return original(args, namespace)
        h.backend.get_json = get_json  # type: ignore[method-assign]
        out = h.run("events prod/shop")
        assert out.index("Pulled") < out.index("BackOff")
        assert "pod/checkout-def" in out
        out = h.run("events prod/shop --warnings")
        assert "Pulled" not in out
        h.run("events prod/shop/po/checkout-def")
        assert "--field-selector" in h.backend.calls[-1][0]
        assert "involvedObject.name=checkout-def,involvedObject.kind=Pod" in h.backend.calls[-1][0]
        h.run("events prod")
        assert "-A" in h.backend.calls[-1][0]

    def test_no_events(self, h: Harness) -> None:
        original = h.backend.get_json
        h.backend.get_json = lambda args, namespace=None: {"items": []} if args[1] == "events" else original(args, namespace)  # type: ignore[method-assign]
        assert "No events" in h.run("events prod/shop")


EVENTS = {"items": [
    {"type": "Warning", "reason": "BackOff", "message": "Back-off restarting", "count": 7,
     "metadata": {"namespace": "shop"},
     "involvedObject": {"kind": "Pod", "name": "checkout-def"}, "lastTimestamp": "2026-12-01T11:58:00Z"},
    {"type": "Normal", "reason": "Pulled", "message": "pulled image\n",
     "metadata": {"namespace": "shop"},
     "involvedObject": {"kind": "Pod", "name": "checkout-abc"}, "lastTimestamp": "2026-12-01T11:00:00Z"},
    {"type": "Normal", "reason": "Synced", "message": "synced", "metadata": {"namespace": "kong"},
     "involvedObject": {"kind": "KongPlugin", "name": "auth"}, "lastTimestamp": "2026-12-01T10:30:00Z"},
]}


class TestDataOutput:
    """`-o json|yaml` gives the data a command draws from, so scripts and agents see what people see (D43)."""

    @pytest.fixture()
    def events(self, h: Harness) -> Harness:
        original = h.backend.get_json
        h.backend.get_json = (lambda args, namespace=None:  # type: ignore[method-assign]
                              EVENTS if args[:2] == ["get", "events"] else original(args, namespace))
        return h

    def test_ls_adds_bcomes_view_beside_the_kubernetes_fields(self, h: Harness) -> None:
        (item,) = json.loads(h.run("ls prod/shop/deploy -o json"))
        assert item["metadata"]["name"] == "checkout"
        assert item["bcome"]["path"] == "/prod/shop/deploy/checkout"
        assert set(item["bcome"]["status"]) == {"text", "health", "reason", "since"}

    def test_ls_of_one_resource_and_of_a_container(self, h: Harness) -> None:
        assert json.loads(h.run("ls prod/shop/svc/checkout -o json"))["bcome"]["path"] == "/prod/shop/svc/checkout"
        container = json.loads(h.run("ls prod/shop/po/checkout-abc/app -o json"))
        assert container["name"] == "app"
        assert container["bcome"] == {"path": "/prod/shop/po/checkout-abc/app",
                                      "status": {"text": "Running", "health": "ok", "reason": "", "since": None}}

    def test_ls_of_an_app_uses_paths_below_the_app(self, h: Harness) -> None:
        paths = [i["bcome"]["path"] for i in json.loads(h.run("ls prod/shop/app/checkout -o json"))]
        assert "/prod/shop/app/checkout/deploy/checkout" in paths

    def test_ls_yaml_has_the_same_data(self, h: Harness) -> None:
        (item,) = yaml.safe_load(h.run("ls prod/shop/deploy -o yaml"))
        assert item["bcome"]["path"] == "/prod/shop/deploy/checkout"

    def test_events_as_data(self, events: Harness) -> None:
        records = json.loads(events.run("events prod/shop -o json"))
        assert [r["reason"] for r in records] == ["Synced", "Pulled", "BackOff"]
        assert records[2] == {"time": "2026-12-01T11:58:00Z", "namespace": "shop", "type": "Warning",
                              "reason": "BackOff", "object": "pod/checkout-def", "path": "/prod/shop/po/checkout-def",
                              "message": "Back-off restarting", "count": 7}
        assert records[1]["message"] == "pulled image"

    def test_events_of_a_kind_bcome_does_not_list_have_no_path(self, events: Harness) -> None:
        records = json.loads(events.run("events prod -o json"))
        assert records[0]["object"] == "kongplugin/auth" and records[0]["path"] is None

    def test_events_data_honours_warnings_only(self, events: Harness) -> None:
        assert [r["reason"] for r in yaml.safe_load(events.run("events prod/shop -w -o yaml"))] == ["BackOff"]

    def test_no_events_is_an_empty_list(self, h: Harness) -> None:
        original = h.backend.get_json
        h.backend.get_json = lambda args, namespace=None: {"items": []} if args[1] == "events" else original(args, namespace)  # type: ignore[method-assign]
        assert json.loads(h.run("events prod/shop -o json")) == []

    def test_env_as_data(self, h: Harness) -> None:
        assert json.loads(h.run("env prod/shop/po/checkout-abc/app -o json")) == {
            "container": "app", "path": "/prod/shop/po/checkout-abc/app", "env": [{"name": "A", "value": "1"}]}

    def test_help_offers_output(self, h: Harness) -> None:
        assert "-o" in h.run("help events") and "-o" in h.run("help env")


class TestTunnels:
    """In the shell, tunnels run in the background, held by bcome until stopped or bcome exits (D40)."""

    @pytest.fixture()
    def held(self, h: Harness) -> Harness:
        h.session.holds_tunnels = True
        return h

    def test_tunnel_in_the_shell_runs_in_the_background(self, held: Harness) -> None:
        out = held.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert held.spawned == [(["port-forward", "service/checkout", "9000:8080"], "shop")]
        assert "Tunnel 1: localhost:9000 → service/checkout:8080" in out
        assert "tunnels stop 1" in out
        assert len(held.session.tunnels) == 1 and not held.procs[0].terminated

    def test_tunnels_lists_them(self, held: Harness) -> None:
        held.run("tunnel prod/shop/svc/checkout 9000:8080")
        held.run("tunnel prod/shop/po/checkout-abc 9001:8080")
        out = held.run("tunnels")
        assert "localhost:9000" in out and "/prod/shop/svc/checkout" in out
        assert "localhost:9001" in out and "/prod/shop/po/checkout-abc" in out and "up" in out

    def test_no_tunnels(self, held: Harness) -> None:
        assert "No tunnels" in held.run("tunnels")

    def test_tunnels_as_data(self, held: Harness) -> None:
        held.run("tunnel prod/shop/svc/checkout 9000:8080")
        (record,) = json.loads(held.run("tunnels -o json"))
        assert (record["id"], record["address"], record["status"]) == (1, "localhost:9000", "up")

    def test_stop_one_then_all(self, held: Harness) -> None:
        held.run("tunnel prod/shop/svc/checkout 9000:8080")
        held.run("tunnel prod/shop/svc/checkout 9001:8080")
        assert "Stopped tunnel 1" in held.run("tunnels stop 1")
        assert held.procs[0].terminated and not held.procs[1].terminated
        assert "Stopped 1 tunnel" in held.run("tunnels stop all")
        assert len(held.session.tunnels) == 0

    def test_stop_needs_a_number(self, held: Harness) -> None:
        assert "No tunnel 7" in held.run("tunnels stop 7")
        assert "Which tunnel" in held.run("tunnels stop")

    def test_restart(self, held: Harness) -> None:
        held.run("tunnel prod/shop/po/checkout-abc 9000:8080")
        held.procs[0].exit_code = 1
        assert "down" in held.run("tunnels")
        assert "Restarted tunnel 1" in held.run("tunnels restart 1")
        assert len(held.spawned) == 2 and "up" in held.run("tunnels")

    def test_the_same_local_port_twice_is_refused(self, held: Harness) -> None:
        held.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert "already tunnel 1" in held.run("tunnel prod/shop/po/checkout-abc 9000:8080")

    def test_closing_the_session_stops_them_and_says_so(self, held: Harness) -> None:
        held.run("tunnel prod/shop/svc/checkout 9000:8080")
        held.buf.seek(0)
        held.buf.truncate()
        held.session.close()
        assert "Closed 1 tunnel" in held.buf.getvalue() and held.procs[0].terminated

    def test_a_workload_opens_one_tunnel_per_pod_that_can_serve(self, held: Harness) -> None:
        held.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        out = held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert held.spawned == [(["port-forward", "pod/checkout-abc", "9000:8080"], "shop"),
                                (["port-forward", "pod/checkout-ghi", "9001:8080"], "shop")]
        assert "Tunnel 1: localhost:9000 → pod/checkout-abc:8080" in out
        assert "Tunnel 2: localhost:9001 → pod/checkout-ghi:8080" in out
        assert "Skipped checkout-def: CrashLoopBackOff" in out
        paths = [t.path for t in held.session.tunnels.all()]
        assert paths == ["/prod/shop/deploy/checkout/checkout-abc", "/prod/shop/deploy/checkout/checkout-ghi"]

    def test_an_app_opens_one_per_pod(self, held: Harness) -> None:
        held.run("tunnel prod/shop/app/checkout 9000:8080")
        assert [a[0][1] for a in held.spawned] == ["pod/checkout-abc"]
        assert held.session.tunnels.all()[0].path == "/prod/shop/app/checkout/po/checkout-abc"

    def test_local_ports_count_up_past_ones_already_held(self, held: Harness) -> None:
        held.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        held.run("tunnel prod/shop/svc/checkout 9001:8080")
        held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert [a[0][2] for a in held.spawned] == ["9001:8080", "9000:8080", "9002:8080"]

    def test_without_ports_each_pod_uses_its_own_port_from_the_remote_up(self, held: Harness) -> None:
        held.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        held.backend.namespaces["shop"][1]["spec"]["containers"][0]["ports"] = [{"containerPort": 8080}]
        held.backend.namespaces["shop"][-1]["spec"]["containers"][0]["ports"] = [{"containerPort": 8080}]
        held.run("tunnel prod/shop/deploy/checkout")
        assert [a[0][2] for a in held.spawned] == ["8080:8080", "8081:8080"]

    def test_a_selection_opens_a_tunnel_for_each_target(self, held: Harness) -> None:
        held.run("workon prod/shop/po/checkout-abc prod/shop/svc/checkout")
        held.run("tunnel 9000:8080")
        assert sorted(a[0][1] for a in held.spawned) == ["pod/checkout-abc", "service/checkout"]

    def test_nothing_that_can_serve(self, held: Harness) -> None:
        held.backend.namespaces["shop"] = [p for p in held.backend.namespaces["shop"]
                                           if p["metadata"]["name"] != "checkout-abc"]
        out = held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert "No pods to tunnel to" in out and "checkout-def: CrashLoopBackOff" in out
        assert held.spawned == []

    def test_one_pod_failing_does_not_stop_the_others(self, held: Harness) -> None:
        held.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        original = held.spawn

        def spawn(args: list[str], namespace: str | None = None) -> FakeProc:
            proc = original(args, namespace)
            if args[1] == "pod/checkout-abc":
                proc.exit_code, proc.stderr = 1, io.StringIO("error: pod not ready\n")
            return proc
        held.backend.spawn = spawn  # type: ignore[method-assign]
        held.session.tunnels = Tunnels(connect=lambda port: False, is_free=lambda port: True, now=lambda: NOW, wait=0.2)
        out = held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert "No tunnel to /prod/shop/deploy/checkout/checkout-abc" in out and "pod not ready" in out

    def test_too_many_pods(self, held: Harness) -> None:
        held.backend.namespaces["shop"] += [f.pod(f"checkout-{i:02d}", labels={"app": "checkout"}) for i in range(21)]
        out = held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert "22 pods" in out and "20 at most" in out and held.spawned == []

    def test_one_shot_holds_them_all_in_the_foreground(self, h: Harness) -> None:
        h.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        out = h.run("tunnel prod/shop/deploy/checkout 9000:8080")
        assert "Forwarding localhost:9000 → pod/checkout-abc:8080" in out
        assert "Forwarding localhost:9001 → pod/checkout-ghi:8080" in out and "Ctrl-C to stop" in out
        assert len(h.session.tunnels) == 0 and all(p.terminated for p in h.procs)

    def test_restarting_a_tunnel_whose_pod_is_gone_moves_it_to_a_sibling(self, held: Harness) -> None:
        held.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        held.run("tunnel prod/shop/deploy/checkout 9000:8080")
        shop = held.backend.namespaces["shop"]
        held.backend.namespaces["shop"] = [p for p in shop if p["metadata"]["name"] != "checkout-abc"]
        held.backend.namespaces["shop"].append(f.pod("checkout-jkl", labels={"app": "checkout"}))
        held.procs[0].exit_code = 1
        out = held.run("tunnels restart 1")
        assert "checkout-abc is gone: tunnel 1 now reaches checkout-jkl" in out
        assert held.spawned[-1] == (["port-forward", "pod/checkout-jkl", "9000:8080"], "shop")
        t = held.session.tunnels.get("1")
        assert (t.target, t.path, t.status) == ("pod/checkout-jkl", "/prod/shop/deploy/checkout/checkout-jkl", "up")

    def test_a_pod_opened_on_its_own_finds_its_workload(self, held: Harness) -> None:
        held.run("tunnel prod/shop/po/checkout-abc 9000:8080")
        shop = held.backend.namespaces["shop"]
        held.backend.namespaces["shop"] = [p for p in shop if p["metadata"]["name"] != "checkout-abc"]
        held.backend.namespaces["shop"].append(f.pod("checkout-jkl", labels={"app": "checkout"}))
        held.procs[0].exit_code = 1
        assert "now reaches checkout-jkl" in held.run("tunnels restart 1")

    def test_no_sibling_to_move_to(self, held: Harness) -> None:
        held.run("tunnel prod/shop/po/checkout-abc 9000:8080")
        held.backend.namespaces["shop"] = [p for p in held.backend.namespaces["shop"]
                                           if p["metadata"]["name"] != "checkout-abc"]
        held.procs[0].exit_code = 1
        out = held.run("tunnels restart 1")
        assert "checkout-abc is gone" in out and "no other pod" in out

    def test_a_plugins_tunnel_is_listed_but_not_stopped_from_here(self, held: Harness) -> None:
        held.session.tunnels.record("service/db", "/prod/shop/app/payments", "shop", 5432, 15432, "plugin rds")
        assert "plugin rds" in held.run("tunnels")
        assert "held by plugin rds" in held.run("tunnels stop 1")
        assert "Stopped 0 tunnels" in held.run("tunnels stop all") and len(held.session.tunnels) == 1

    def fixed(self, project_dir: Path, ports: str) -> Harness:
        (project_dir / "bcome" / "bcome-eks.yml").write_text(f"tunnel_ports:\n{ports}")
        h = Harness(project_dir, cluster_backend())
        h.session.holds_tunnels = True
        return h

    def test_a_fixed_local_port_from_the_settings(self, project_dir: Path) -> None:
        h = self.fixed(project_dir, "  '*/shop/svc/checkout': 18080\n")
        h.run("tunnel prod/shop/svc/checkout")
        assert h.spawned[-1][0][-1] == "18080:8080"

    def test_ports_given_on_the_command_line_win(self, project_dir: Path) -> None:
        h = self.fixed(project_dir, "  '*/shop/svc/checkout': 18080\n")
        h.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert h.spawned[-1][0][-1] == "9000:8080"

    def test_a_fixed_port_for_a_workload_starts_its_pods(self, project_dir: Path) -> None:
        h = self.fixed(project_dir, "  prod/shop/deploy/checkout: 19000\n")
        h.backend.namespaces["shop"].append(f.pod("checkout-ghi", labels={"app": "checkout"}))
        h.backend.namespaces["shop"][1]["spec"]["containers"][0]["ports"] = [{"containerPort": 8080}]
        h.backend.namespaces["shop"][-1]["spec"]["containers"][0]["ports"] = [{"containerPort": 8080}]
        h.run("tunnel prod/shop/deploy/checkout")
        assert [a[0][2] for a in h.spawned] == ["19000:8080", "19001:8080"]

    def test_one_shot_stays_in_the_foreground_until_ctrl_c(self, h: Harness) -> None:
        out = h.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert "Forwarding localhost:9000 → service/checkout:8080" in out and "Ctrl-C to stop" in out
        assert len(h.session.tunnels) == 0 and h.procs[0].terminated and h.session.last_exit == 0

    def test_one_shot_reports_a_tunnel_that_goes_down(self, h: Harness) -> None:
        h.session.tunnels = Tunnels(connect=lambda port: True, is_free=lambda port: True, now=lambda: NOW,
                                    sleep=lambda seconds: setattr(h.procs[-1], "exit_code", 1))
        out = h.run("tunnel prod/shop/po/checkout-abc 9000:8080")
        assert "went down" in out and h.session.last_exit == 1


class TestStatus:
    """`status` reports only what isn't OK, at and below a place, worst first, each with its path (D45)."""

    def test_a_namespace(self, h: Harness) -> None:
        out = h.run("status prod/shop")
        assert "CrashLoopBackOff" in out and "/prod/shop/po/checkout-def" in out
        assert "checkout-abc" not in out and "1 problem in 1 namespace" in out

    def test_as_data(self, h: Harness) -> None:
        data = json.loads(h.run("status prod/shop -o json"))
        assert (data["path"], data["namespaces"], data["unreadable"]) == ("/prod/shop", 1, [])
        (only,) = data["findings"]
        assert (only["path"], only["kind"], only["health"], only["reason"]) == (
            "/prod/shop/po/checkout-def", "Pod", "bad", "CrashLoopBackOff")

    def test_the_whole_estate(self, h: Harness) -> None:
        data = json.loads(h.run("status / -o json"))
        assert [x["path"] for x in data["findings"]] == ["/dev/shop/po/checkout-def", "/prod/shop/po/checkout-def"]
        assert data["namespaces"] == 6

    def test_a_workload_and_the_pods_it_selects(self, h: Harness) -> None:
        paths = [x["path"] for x in json.loads(h.run("status prod/shop/deploy/checkout -o json"))["findings"]]
        assert paths == ["/prod/shop/po/checkout-def"]

    def test_an_app(self, h: Harness) -> None:
        assert "/prod/shop/po/checkout-def" in h.run("status prod/shop/app/checkout")

    def test_nothing_wrong(self, h: Harness) -> None:
        assert "Nothing wrong in /prod/kong" in h.run("status prod/kong")

    def test_an_environment_that_cant_be_read_is_reported_and_the_rest_go_on(self, h: Harness) -> None:
        def unreadable() -> list[Any]:
            raise KubectlError("cluster unreachable", hint="check the VPN")
        h.session.resolve("/dev").children = unreadable  # type: ignore[method-assign]
        data = json.loads(h.run("status / -o json"))
        assert data["unreadable"] == [{"path": "/dev", "error": "cluster unreachable", "hint": "check the VPN"}]
        assert [x["path"] for x in data["findings"]] == ["/prod/shop/po/checkout-def"]
        out = h.run("status /")
        assert "Couldn't read /dev: cluster unreachable" in out and "/prod/shop/po/checkout-def" in out

    def test_a_selection(self, h: Harness) -> None:
        h.run("workon /dev/kong /prod/shop/deploy/checkout")
        paths = [x["path"] for x in json.loads(h.run("status -o json"))["findings"]]
        assert paths == ["/prod/shop/po/checkout-def"]

    def test_the_projects_thresholds(self, project_dir: Path) -> None:
        (project_dir / "bcome" / "bcome-eks.yml").write_text("status:\n  ignore: [CrashLoopBackOff]\n")
        assert "Nothing wrong" in Harness(project_dir, cluster_backend()).run("status prod/shop")


class TestExplain:
    """`explain` gathers everything about one thing: status, conditions, rollout, pods, events, logs, relations."""

    @pytest.fixture()
    def ex(self, h: Harness) -> Harness:
        events = {"items": [
            {"type": "Warning", "reason": "BackOff", "message": "Back-off restarting failed container", "count": 9,
             "metadata": {"namespace": "shop"}, "involvedObject": {"kind": "Pod", "name": "checkout-def"},
             "lastTimestamp": "2026-12-01T11:58:00Z"},
            {"type": "Normal", "reason": "Pulled", "message": "pulled", "metadata": {"namespace": "shop"},
             "involvedObject": {"kind": "Pod", "name": "nightly-123-x"}, "lastTimestamp": "2026-12-01T11:00:00Z"},
        ]}
        original = h.backend.get_json
        h.backend.get_json = (lambda args, namespace=None:  # type: ignore[method-assign]
                              events if args[:2] == ["get", "events"] else original(args, namespace))
        h.backend.text_result = "panic: connection refused\nexit 1"
        return h

    def test_a_failing_pod(self, ex: Harness) -> None:
        data = json.loads(ex.run("explain prod/shop/po/checkout-def -o json"))
        assert (data["path"], data["kind"], data["status"]["reason"]) == (
            "/prod/shop/po/checkout-def", "Pod", "CrashLoopBackOff")
        (container,) = data["containers"]
        assert (container["pod"], container["container"], container["state"]) == ("checkout-def", "app", "CrashLoopBackOff")
        assert [e["reason"] for e in data["events"]] == ["BackOff"]
        assert data["logs"] == [{"pod": "checkout-def", "container": "app", "previous": False,
                                 "lines": ["panic: connection refused", "exit 1"]}]
        assert ex.backend.text_calls[-1] == (["logs", "pod/checkout-def", "-c", "app", "--tail", "20"], "shop")

    def test_the_previous_run_of_a_container_that_restarted(self, ex: Harness) -> None:
        ex.backend.namespaces["shop"][2]["status"]["containerStatuses"][0]["restartCount"] = 4
        data = json.loads(ex.run("explain prod/shop/po/checkout-def -o json"))
        assert data["logs"][0]["previous"] is True
        assert "--previous" in ex.backend.text_calls[-1][0]

    def test_a_healthy_pod_reads_no_logs(self, ex: Harness) -> None:
        data = json.loads(ex.run("explain prod/shop/po/checkout-abc -o json"))
        assert data["logs"] == [] and ex.backend.text_calls == []

    def test_a_workload(self, ex: Harness) -> None:
        data = json.loads(ex.run("explain prod/shop/deploy/checkout -o json"))
        assert data["rollout"]["desired"] == 2 and data["rollout"]["ready"] == 2
        assert [c["pod"] for c in data["containers"]] == ["checkout-abc", "checkout-def"]
        assert [e["object"] for e in data["events"]] == ["pod/checkout-def"]
        assert "/prod/shop/deploy/checkout/checkout-def" in [r["path"] for r in data["related"]]
        assert [x["pod"] for x in data["logs"]] == ["checkout-def"]

    def test_conditions(self, ex: Harness) -> None:
        ex.backend.namespaces["shop"][0]["status"]["conditions"] = [
            f.condition("Progressing", "False", "ProgressDeadlineExceeded", since="2026-12-01T11:30:00Z")]
        data = json.loads(ex.run("explain prod/shop/deploy/checkout -o json"))
        assert data["conditions"] == [{"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded",
                                       "message": "", "since": "2026-12-01T11:30:00+00:00"}]
        assert data["rollout"]["progress"] == "ProgressDeadlineExceeded"

    def test_events_that_cant_be_read_are_a_note_not_an_error(self, h: Harness) -> None:
        data = json.loads(h.run("explain prod/shop/po/checkout-abc -o json"))
        assert data["events"] == [] and "events" in data["unavailable"]

    def test_for_people(self, ex: Harness) -> None:
        out = ex.run("explain prod/shop/deploy/checkout")
        for heading in ("ROLLOUT", "CONTAINERS", "EVENTS", "LOGS", "RELATED"):
            assert heading in out
        assert "panic: connection refused" in out and "BackOff" in out

    def test_for_people_shows_conditions_and_what_couldnt_be_read(self, h: Harness) -> None:
        h.backend.namespaces["shop"][0]["status"]["conditions"] = [
            f.condition("Progressing", "False", "ProgressDeadlineExceeded", since="2026-12-01T11:30:00Z")]
        out = h.run("explain prod/shop/deploy/checkout")
        assert "CONDITIONS" in out and "ProgressDeadlineExceeded" in out and "30m" in out
        assert "Couldn't read: events" in out and "stalled" in out

    def test_a_container_explains_its_pod_and_its_own_logs(self, ex: Harness) -> None:
        data = json.loads(ex.run("explain prod/shop/po/checkout-def/app -o json"))
        assert data["path"] == "/prod/shop/po/checkout-def" and data["logs"][0]["container"] == "app"

    def test_where_it_applies(self, h: Harness) -> None:
        assert "where: anywhere" in h.run("help explain")


class TestExplainAPlace:
    """At a place, `explain` explains the worst problems `status` finds there, each object once (D51)."""

    def test_an_environment(self, h: Harness) -> None:
        data = json.loads(h.run("explain dev -o json"))
        assert data["path"] == "/dev" and [x["path"] for x in data["findings"]] == ["/dev/shop/po/checkout-def"]
        (item,) = data["explained"]
        assert (item["path"], item["status"]["reason"]) == ("/dev/shop/po/checkout-def", "CrashLoopBackOff")
        assert data["more"] == 0

    def test_a_namespace_and_an_app(self, h: Harness) -> None:
        for place in ("dev/shop", "dev/shop/app/checkout"):
            assert [x["path"] for x in json.loads(h.run(f"explain {place} -o json"))["explained"]] == [
                "/dev/shop/po/checkout-def"]

    def test_a_workload_covers_its_own_pods(self, h: Harness) -> None:
        h.backend.namespaces["shop"][0]["status"]["readyReplicas"] = 1
        data = json.loads(h.run("explain dev/shop -o json"))
        assert [x["path"] for x in data["findings"]] == ["/dev/shop/po/checkout-def", "/dev/shop/deploy/checkout"]
        assert [x["path"] for x in data["explained"]] == ["/dev/shop/po/checkout-def"]

    def test_a_limit_and_what_is_left(self, h: Harness) -> None:
        h.backend.namespaces["shop"] += [f.pod(f"broken-{i}", waiting="CrashLoopBackOff") for i in range(3)]
        data = json.loads(h.run("explain dev/shop --limit 2 -o json"))
        assert len(data["explained"]) == 2 and data["more"] == 2
        out = h.run("explain dev/shop --limit 2")
        assert "2 more" in out and "--limit" in out

    def test_nothing_wrong(self, h: Harness) -> None:
        assert "Nothing wrong in /dev/kong" in h.run("explain dev/kong")

    def test_for_people(self, h: Harness) -> None:
        out = h.run("explain dev")
        assert "1 problem" in out and "/dev/shop/po/checkout-def" in out and "CONTAINERS" in out

    @pytest.mark.parametrize("place", ["/", "/dev", "/dev/shop", "/dev/shop/app/checkout", "/dev/shop/deploy/checkout"])
    def test_offered_wherever_it_works(self, h: Harness, place: str) -> None:
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        from bcome.shell import BcomeCompleter
        h.run(f"cd {place}")
        assert re.search(r"^\s*explain\b", h.run("help"), re.MULTILINE)
        offered = [c.text for c in BcomeCompleter(h.session).get_completions(Document("ex"), CompleteEvent())]
        assert "explain" in offered


class TestFind:
    """`find` turns part of a name into paths, across environments, with what each is and how it is (D47)."""

    def test_across_environments(self, h: Harness) -> None:
        data = json.loads(h.run("find checkout -o json"))
        paths = [m["path"] for m in data["matches"]]
        assert paths[:2] == ["/dev/shop/app/checkout", "/prod/shop/app/checkout"]
        assert "/prod/shop/deploy/checkout" in paths and "/dev/shop/po/checkout-def" in paths
        pod = next(m for m in data["matches"] if m["path"] == "/prod/shop/po/checkout-def")
        assert (pod["type"], pod["kind"], pod["status"]["reason"]) == ("po", "Pod", "CrashLoopBackOff")

    def test_below_a_place(self, h: Harness) -> None:
        paths = [m["path"] for m in json.loads(h.run("find checkout prod/shop -o json"))["matches"]]
        assert paths and all(p.startswith("/prod/shop/") for p in paths)

    def test_for_people(self, h: Harness) -> None:
        out = h.run("find nightly")
        assert "/prod/shop/cj/nightly" in out and "PATH" in out and "TYPE" in out

    def test_nothing_matches(self, h: Harness) -> None:
        assert "Nothing matches 'zzz'" in h.run("find zzz")
        assert json.loads(h.run("find zzz -o json"))["matches"] == []

    def test_a_limit(self, h: Harness) -> None:
        data = json.loads(h.run("find checkout --limit 2 -o json"))
        assert len(data["matches"]) == 2 and data["total"] > 2
        assert "2 of" in h.run("find checkout --limit 2")

    def test_an_environment_that_cant_be_read(self, h: Harness) -> None:
        def unreadable() -> list[Any]:
            raise KubectlError("cluster unreachable")
        h.session.resolve("/dev").children = unreadable  # type: ignore[method-assign]
        data = json.loads(h.run("find checkout -o json"))
        assert data["unreadable"][0]["path"] == "/dev"
        assert all(m["path"].startswith("/prod") for m in data["matches"])


class TestGet:
    """`get` gives one object as data, or just the fields asked for (D47)."""

    def test_one_field_prints_just_its_value(self, h: Harness) -> None:
        assert h.run("get prod/shop/deploy/checkout .spec.replicas").strip() == "2"

    def test_bcomes_own_fields(self, h: Harness) -> None:
        assert h.run("get prod/shop/deploy/checkout status").strip() == "2/2"
        assert h.run("get prod/shop/po/checkout-def reason").strip() == "CrashLoopBackOff"
        assert h.run("get prod/shop/po/checkout-def health").strip() == "bad"

    def test_several_fields_as_data(self, h: Harness) -> None:
        data = json.loads(h.run("get prod/shop/deploy/checkout .spec.replicas status path -o json"))
        assert data == {".spec.replicas": 2, "status": "2/2", "path": "/prod/shop/deploy/checkout"}

    @pytest.mark.parametrize("field", [".spec.replicas", "spec.replicas", "$.spec.replicas", "{.spec.replicas}"])
    def test_jsonpath_as_kubectl_writes_it_or_without_the_dot(self, h: Harness, field: str) -> None:
        assert h.run(f"get prod/shop/deploy/checkout '{field}'").strip() == "2"

    def test_one_match_is_a_value_several_are_a_list_none_is_null(self, h: Harness) -> None:
        h.backend.namespaces["shop"][1] = f.pod("checkout-abc", labels={"app": "checkout"}, containers=("app", "envoy"))
        images = ".spec.template.spec.containers[*].image"
        assert json.loads(h.run(f"get prod/shop/deploy/checkout {images} -o json"))[images] == \
            "registry.example/team/checkout:1.4.2"
        assert json.loads(h.run("get prod/shop/po/checkout-abc .spec.containers[*].name -o json")) == {
            ".spec.containers[*].name": ["app", "envoy"]}
        assert json.loads(h.run("get prod/shop/deploy/checkout .spec.nope -o json")) == {".spec.nope": None}

    def test_the_whole_object(self, h: Harness) -> None:
        data = yaml.safe_load(h.run("get prod/shop/deploy/checkout"))
        assert data["kind"] == "Deployment" and data["bcome"]["path"] == "/prod/shop/deploy/checkout"

    def test_a_container(self, h: Harness) -> None:
        assert h.run("get prod/shop/po/checkout-abc/app .image").strip() == "repo/app:1.0"
        assert h.run("get prod/shop/po/checkout-abc/app status").strip() == "Running"

    def test_a_broken_field(self, h: Harness) -> None:
        out = h.run("get prod/shop/deploy/checkout '.spec['")
        assert "isn't a field" in out and "JSONPath" in out


class TestQuery:
    """`query` gives one row per match of a pattern, across environments, with the fields asked for (D47)."""

    IMAGES = ".spec.template.spec.containers[*].image"

    def test_the_same_thing_in_every_environment(self, h: Harness) -> None:
        data = json.loads(h.run(f"query '/*/shop/deploy/checkout' {self.IMAGES} -o json"))
        assert data["rows"] == [
            {"path": "/dev/shop/deploy/checkout", self.IMAGES: "registry.example/team/checkout:1.4.2"},
            {"path": "/prod/shop/deploy/checkout", self.IMAGES: "registry.example/team/checkout:1.4.2"}]
        assert data["unreadable"] == []

    def test_status_when_no_field_is_given(self, h: Harness) -> None:
        rows = json.loads(h.run("query '/prod/shop/po/*' -o json"))["rows"]
        assert {"path": "/prod/shop/po/checkout-def", "status": "CrashLoopBackOff"} in rows

    def test_relative_to_where_you_are(self, h: Harness) -> None:
        h.run("cd prod/shop")
        assert json.loads(h.run("query 'deploy/*' .spec.replicas -o json"))["rows"] == [
            {"path": "/prod/shop/deploy/checkout", ".spec.replicas": 2}]

    def test_a_kind_list_gives_its_objects(self, h: Harness) -> None:
        rows = json.loads(h.run("query /prod/shop/svc name -o json"))["rows"]
        assert rows == [{"path": "/prod/shop/svc/checkout", "name": "checkout"}]

    def test_containers(self, h: Harness) -> None:
        rows = json.loads(h.run("query '/prod/shop/po/checkout-*/app' .image -o json"))["rows"]
        assert [r[".image"] for r in rows] == ["repo/app:1.0", "repo/app:1.0"]

    def test_for_people(self, h: Harness) -> None:
        out = h.run(f"query '/*/shop/deploy/checkout' {self.IMAGES} status")
        assert "PATH" in out and self.IMAGES.upper() not in out and self.IMAGES in out
        assert "/dev/shop/deploy/checkout" in out and "checkout:1.4.2" in out and "2 rows" in out

    def test_nothing_matches(self, h: Harness) -> None:
        assert "Nothing matches /prod/nope" in h.run("query /prod/nope")
        assert json.loads(h.run("query /prod/nope -o json"))["rows"] == []

    def test_a_branch_that_cant_be_read(self, h: Harness) -> None:
        def unreadable() -> list[Any]:
            raise KubectlError("cluster unreachable")
        h.session.resolve("/dev").children = unreadable  # type: ignore[method-assign]
        data = json.loads(h.run("query '/*/shop/deploy/checkout' name -o json"))
        assert [r["path"] for r in data["rows"]] == ["/prod/shop/deploy/checkout"]
        assert data["unreadable"] == [{"path": "/dev", "error": "cluster unreachable", "hint": ""}]

    def test_a_broken_field(self, h: Harness) -> None:
        assert "isn't a field" in h.run("query '/prod/shop/po/*' '.spec['")


class TestEnvironmentsThatDontAnswer:
    """Commands that read many environments skip one that doesn't answer in time, and kill its calls (D50)."""

    @pytest.fixture()
    def slow(self, project_dir: Path) -> Any:
        import threading
        (project_dir / "bcome" / "bcome-eks.yml").write_text("environment_timeout: 1s\n")
        h = Harness(project_dir, cluster_backend())
        release = threading.Event()
        cancelled: list[bool] = []

        def stalls() -> list[Any]:
            release.wait(10)
            raise KubectlError("killed")
        h.session.resolve("/dev").children = stalls  # type: ignore[method-assign]
        h.backend.cancel = lambda: cancelled.append(True)  # type: ignore[attr-defined]
        yield h, cancelled
        release.set()

    def timed(self, h: Harness, line: str) -> tuple[Any, float]:
        import time
        started = time.monotonic()
        out = h.run(line)
        return out, time.monotonic() - started

    @pytest.mark.parametrize("line", ["find checkout -o json", "status / -o json"])
    def test_skipped_named_and_cancelled(self, slow: Any, line: str) -> None:
        h, cancelled = slow
        out, took = self.timed(h, line)
        data = json.loads(out)
        assert took < 4
        assert data["unreadable"][0]["path"] == "/dev"
        assert "didn't answer within 1s" in data["unreadable"][0]["error"]
        assert "bcome dev login" in data["unreadable"][0]["hint"] and cancelled

    def test_query_across_environments(self, slow: Any) -> None:
        h, cancelled = slow
        out, took = self.timed(h, "query '/*/shop/deploy/checkout' name -o json")
        data = json.loads(out)
        assert took < 4 and [r["path"] for r in data["rows"]] == ["/prod/shop/deploy/checkout"]
        assert data["unreadable"][0]["path"] == "/dev" and cancelled

    def test_for_people_it_says_so(self, slow: Any) -> None:
        h, _ = slow
        out, _ = self.timed(h, "find checkout")
        assert "Couldn't read /dev: dev didn't answer within 1s, so it was skipped" in out
        assert "/prod/shop/app/checkout" in out


class TestInteractive:
    def test_logs_targets(self, h: Harness) -> None:
        h.run("logs prod/shop/po/checkout-abc -f --tail 10")
        assert h.backend.interactive_calls[-1] == (
            ["logs", "pod/checkout-abc", "--tail", "10", "-c", "app", "-f"], "shop")
        h.run("logs prod/shop/po/checkout-abc/app")
        assert h.backend.interactive_calls[-1] == (["logs", "pod/checkout-abc", "--tail", "100", "-c", "app"], "shop")
        h.run("logs prod/shop/deploy/checkout --previous")
        assert h.backend.interactive_calls[-1] == (
            ["logs", "deployment/checkout", "--tail", "100", "-c", "app", "--previous"], "shop")

    def test_logs_follow_by_default_at_a_terminal(self, project_dir: Path) -> None:
        h2 = Harness(project_dir, cluster_backend(), terminal=True)
        h2.run("logs prod/shop/po/checkout-abc")
        assert h2.backend.interactive_calls[-1][0][-1] == "-f"
        h2.run("logs prod/shop/po/checkout-abc --no-follow")
        assert "-f" not in h2.backend.interactive_calls[-1][0]

    def test_logs_do_not_follow_when_piped(self, h: Harness) -> None:
        h.run("logs prod/shop/po/checkout-abc")
        assert "-f" not in h.backend.interactive_calls[-1][0]

    def test_logs_all_containers(self, h: Harness) -> None:
        h.run("logs prod/shop/po/checkout-abc -a -f")
        assert h.backend.interactive_calls[-1][0] == [
            "logs", "pod/checkout-abc", "--tail", "100", "--all-containers", "--prefix",
            "--max-log-requests", "20", "-f"]
        h.run("logs prod/shop/po/checkout-abc -a")
        assert "--max-log-requests" not in h.backend.interactive_calls[-1][0]

    def test_logs_pick_the_app_container_over_sidecars(self, project_dir: Path) -> None:
        from tests import factories as f
        raw = f.pod("p", containers=("app",))
        raw["spec"]["initContainers"] = [{"name": "kuma-sidecar", "image": "kuma-dp", "restartPolicy": "Always"}]
        h2 = Harness(project_dir, FakeBackend({"shop": [raw]}))
        h2.run("logs prod/shop/po/p")
        assert h2.backend.interactive_calls[-1][0][-2:] == ["-c", "app"]

    def test_logs_default_container_annotation(self, project_dir: Path) -> None:
        from tests import factories as f
        raw = f.pod("p", containers=("web", "worker"),
                    annotations={"kubectl.kubernetes.io/default-container": "worker"})
        h2 = Harness(project_dir, FakeBackend({"shop": [raw]}))
        h2.run("logs prod/shop/po/p")
        assert h2.backend.interactive_calls[-1][0][-2:] == ["-c", "worker"]

    def test_logs_several_app_containers_show_all(self, project_dir: Path) -> None:
        from tests import factories as f
        h2 = Harness(project_dir, FakeBackend({"shop": [f.pod("p", containers=("web", "worker"))]}))
        h2.run("logs prod/shop/po/p")
        assert "--all-containers" in h2.backend.interactive_calls[-1][0]

    def test_logs_container_option_wins(self, h: Harness) -> None:
        h.run("logs prod/shop/po/checkout-abc -c other")
        assert h.backend.interactive_calls[-1][0][-2:] == ["-c", "other"]

    def test_logs_not_for_services(self, h: Harness) -> None:
        assert "doesn't apply" in h.run("logs prod/shop/svc/checkout")

    def test_shell_into_container(self, h: Harness) -> None:
        h.run("shell prod/shop/po/checkout-abc/app")
        assert h.backend.interactive_calls[-1] == (
            ["exec", "-it", "checkout-abc", "-c", "app", "--", "/bin/sh"], "shop")

    def test_shell_into_deployment_picks_a_ready_pod(self, h: Harness) -> None:
        h.run("shell prod/shop/deploy/checkout --command bash")
        assert h.backend.interactive_calls[-1] == (
            ["exec", "-it", "checkout-abc", "-c", "app", "--", "bash"], "shop")

    def test_shell_deployment_without_pods(self, project_dir: Path) -> None:
        from tests import factories as f
        h2 = Harness(project_dir, FakeBackend({"shop": [f.deployment("lonely")]}))
        assert "No running pod" in h2.run("shell prod/shop/deploy/lonely")

    def test_exec(self, h: Harness) -> None:
        h.run("cd prod/shop/po/checkout-abc")
        h.run("exec -- ls -la /tmp")
        assert h.backend.interactive_calls[-1] == (
            ["exec", "-i", "checkout-abc", "-c", "app", "--", "ls", "-la", "/tmp"], "shop")

    def test_tunnel(self, h: Harness) -> None:
        out = h.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert h.spawned[-1] == (["port-forward", "service/checkout", "9000:8080"], "shop")
        assert "localhost:9000" in out

    def test_tunnel_defaults_to_first_service_port(self, h: Harness) -> None:
        h.run("cd prod/shop/svc/checkout")
        h.run("tunnel")
        assert h.spawned[-1][0][-1] == "8080:8080"

    def test_tunnel_bad_ports(self, h: Harness) -> None:
        assert "PORTS must look like" in h.run("tunnel prod/shop/svc/checkout abc")

    def test_kubectl_passthrough_uses_current_namespace(self, h: Harness) -> None:
        h.run("cd prod/shop")
        h.run("k get pods -o wide")
        assert h.backend.interactive_calls[-1] == (["get", "pods", "-o", "wide"], "shop")

    def test_kubectl_passthrough_needs_a_cluster(self, h: Harness) -> None:
        assert "doesn't apply" in h.run("k get pods")

    def test_non_zero_exit_is_reported(self, h: Harness) -> None:
        h.backend.exit_code = 2
        h.run("cd prod/shop")
        assert "exited with status 2" in h.run("k get nope")
        assert h.session.last_exit == 2

    def test_login(self, h: Harness) -> None:
        h.run("cd prod/shop")
        h.run("login")
        assert h.backend.logins == 1


class TestChanges:
    def test_restart_on_unprotected_env_runs_without_asking(self, h: Harness) -> None:
        h.run("restart dev/shop/deploy/checkout")
        assert h.backend.interactive_calls[-1] == (["rollout", "restart", "deployment/checkout"], "shop")
        assert h.prompts == []

    def test_protected_env_requires_typing_the_env_name(self, project_dir: Path) -> None:
        h2 = Harness(project_dir, cluster_backend(), answers=["prod"])
        h2.run("scale prod/shop/deploy/checkout 3")
        assert "PROTECTED" in h2.prompts[0]
        assert h2.backend.interactive_calls[-1] == (["scale", "deployment/checkout", "--replicas", "3"], "shop")

    def test_protected_env_wrong_answer_aborts(self, project_dir: Path) -> None:
        h2 = Harness(project_dir, cluster_backend(), answers=["yes"])
        out = h2.run("restart prod/shop/deploy/checkout")
        assert "Not confirmed" in out
        assert h2.backend.interactive_calls == []

    def test_protected_env_with_no_answer_aborts(self, h: Harness) -> None:
        assert "Not confirmed" in h.run("restart prod/shop/deploy/checkout")
        assert h.backend.interactive_calls == []

    def test_trigger_cronjob(self, h: Harness) -> None:
        h.run("trigger dev/shop/cj/nightly")
        args, namespace = h.backend.interactive_calls[-1]
        assert args[:4] == ["create", "job", "--from", "cronjob/nightly"]
        assert args[4] == "nightly-manual-20261201120000"

    def test_scale_negative(self, h: Harness) -> None:
        assert "must be 0 or more" in h.run("scale dev/shop/deploy/checkout -1")


class TestSessionCommands:
    def test_reload_keeps_location(self, h: Harness) -> None:
        h.run("cd prod/shop/deploy/checkout")
        calls = len(h.backend.calls)
        h.run("reload")
        assert h.cwd == "/prod/shop/deploy/checkout"
        assert len(h.backend.calls) > calls

    def test_reload_falls_back_when_resource_disappears(self, h: Harness) -> None:
        h.run("cd prod/shop/deploy/checkout")
        h.backend.namespaces["shop"] = []
        out = h.run("reload")
        assert h.cwd == "/prod/shop/deploy"
        assert "no longer exists" in out

    def test_help_lists_commands_for_location(self, h: Harness) -> None:
        out = h.run("help")
        assert "NAVIGATE" in out and "ls" in out
        offered = re.compile(r"^\s*restart\b", re.MULTILINE)  # the command, not the word in another summary
        assert not offered.search(out)
        h.run("cd prod/shop/deploy/checkout")
        assert offered.search(h.run("help"))

    def test_help_for_command(self, h: Harness) -> None:
        out = h.run("help scale")
        assert "usage: scale [PATH] REPLICAS" in out
        assert "confirmation" in out

    def test_help_unknown(self, h: Harness) -> None:
        assert "Unknown command 'nope'" in h.run("help nope")


class TestApps:
    def test_namespace_listing_includes_apps(self, h: Harness) -> None:
        out = h.run("ls prod/shop")
        app_line = next(line for line in out.splitlines() if line.strip().startswith("app "))
        assert "1" in app_line

    def test_apps_listing(self, h: Harness) -> None:
        out = h.run("ls prod/shop/app")
        line = next(line for line in out.splitlines() if "checkout" in line)
        assert "1 deploy" in line and "2 po" in line and "1 svc" in line
        assert "1 bad" in line

    def test_app_listing_shows_every_member(self, h: Harness) -> None:
        out = h.run("ls prod/shop/app/checkout")
        for name in ("checkout-abc", "public", "CrashLoopBackOff"):
            assert name in out
        assert "KIND" in out

    def test_app_machine_output(self, h: Harness) -> None:
        apps = json.loads(h.run("ls prod/shop/app -o json"))
        assert {"kind": "Ingress", "name": "public"} in apps["checkout"]
        members = json.loads(h.run("ls prod/shop/app/checkout -o json"))
        assert len(members) == 6

    def test_tree_of_apps(self, h: Harness) -> None:
        out = h.run("tree prod/shop/app --depth 3")
        assert "checkout" in out and "deploy" in out and "checkout-abc" in out

    def test_cd_and_prompt_path(self, h: Harness) -> None:
        h.run("cd prod/shop/app/checkout/svc/checkout")
        assert h.cwd == "/prod/shop/app/checkout/svc/checkout"
        h.run("tunnel 9000:8080")
        assert h.spawned[-1] == (["port-forward", "service/checkout", "9000:8080"], "shop")


class TestHealthSummary:
    def test_kinds_without_health_are_not_counted(self, h: Harness) -> None:
        line = next(line for line in h.run("ls prod/shop/app").splitlines() if "checkout" in line)
        assert "idle" not in line  # the service, ingress and autoscaler have no health
        assert "2 ok" in line and "1 bad" in line


class TestErrorStream:
    """Errors and warnings are diagnostics: they go to the error console, so piped output stays clean."""

    @pytest.fixture
    def split(self, project_dir: Path) -> tuple[Session, io.StringIO, io.StringIO, FakeBackend]:
        backend = cluster_backend()
        out, err = io.StringIO(), io.StringIO()
        root = build_tree(load_project(project_dir), backend_factory=lambda cluster: backend)
        session = Session(root, make_console(file=out, force_terminal=False, width=160), build_table(),
                          ask=lambda prompt: "", now=lambda: NOW,
                          err=make_console(file=err, force_terminal=False, width=160))
        return session, out, err, backend

    def test_errors_go_to_the_error_console(self, split: tuple[Session, io.StringIO, io.StringIO, FakeBackend]) -> None:
        session, out, err, _ = split
        session.run_line("ls nowhere")
        session.run_line('ls "x')
        session.run_line("nope")
        assert out.getvalue() == ""
        for text in ("No 'nowhere' in /", "No closing quotation", "Unknown command 'nope'"):
            assert text in err.getvalue()

    def test_output_stays_on_the_output_console(self, split: tuple[Session, io.StringIO, io.StringIO, FakeBackend]) -> None:
        session, out, err, _ = split
        session.run_line("ls prod/shop/deploy -o json")
        assert json.loads(out.getvalue())[0]["metadata"]["name"] == "checkout"
        assert err.getvalue() == ""

    def test_warnings_go_to_the_error_console(self, split: tuple[Session, io.StringIO, io.StringIO, FakeBackend]) -> None:
        session, out, err, backend = split
        backend.exit_code = 2
        session.run_line("cd dev/shop")
        session.run_line("k get nope")
        session.run_line("cd deploy/checkout")
        backend.namespaces["shop"] = []
        session.run_line("reload")
        assert "kubectl exited with status 2" in err.getvalue()
        assert "no longer exists" in err.getvalue()
        assert "Reloaded." in out.getvalue() and "no longer exists" not in out.getvalue()

    def test_one_console_serves_both_when_no_error_console_is_given(self, h: Harness) -> None:
        assert "No 'nowhere' in /" in h.run("ls nowhere")


class TestHelpFlag:
    """Every command answers --help and -h, as command-line tools are expected to."""

    def test_help_flag_explains_the_command_instead_of_running_it(self, h: Harness) -> None:
        out = h.run("ls --help")
        assert "usage: ls [PATH] [-o {json,yaml}]" in out
        assert "ENV" not in out
        assert h.run("ls -h") == out

    def test_it_works_where_the_command_does_not_apply(self, h: Harness) -> None:
        h.run("cd prod/shop")
        out = h.run("logs -h")
        assert "usage: logs" in out and "doesn't apply" not in out and "unrecognized" not in out
        assert h.session.last_exit == 0

    def test_it_never_asks_for_confirmation_or_changes_anything(self, h: Harness) -> None:
        out = h.run("scale prod/shop/deploy/checkout 3 --help")
        assert "usage: scale [PATH] REPLICAS" in out and "Set the replica count" in out
        assert h.prompts == [] and h.backend.interactive_calls == []

    def test_a_flag_meant_for_a_passed_on_command_is_left_alone(self, h: Harness) -> None:
        h.run("cd dev/shop/po/checkout-abc")
        h.run("exec -- ls --help")
        h.run("exec ls -h")
        assert [c[0][-2:] for c in h.backend.interactive_calls] == [["ls", "--help"], ["ls", "-h"]]
        assert "usage: exec" in h.run("exec --help")
        h.run("k --help")
        assert h.backend.interactive_calls[-1] == (["--help"], "shop")

    def test_a_command_with_its_own_h_option_keeps_it(self, h: Harness) -> None:
        from bcome.commands.table import Command, Param
        seen: list[dict[str, Any]] = []
        h.session.table.register(Command("hosts", "List hosts", "Plugins", lambda s, n, a: seen.append(a), scoped=True,
                                         params=(Param("human", flag=True, short="-h"),)))
        h.run("hosts -h")
        assert seen == [{"human": True}]
        assert "usage: hosts" in h.run("hosts --help")

    def test_help_points_at_the_flag(self, h: Harness) -> None:
        assert "--help" in h.run("help")


class TestDecode:
    """`decode` shows a Secret's values as they are used, not base64."""

    def test_every_value_decoded(self, h: Harness) -> None:
        out = h.run("decode prod/shop/secret/db-creds")
        assert "password" in out and "secret" in out and "c2VjcmV0" not in out

    def test_one_key_prints_just_the_value(self, h: Harness) -> None:
        assert h.run("decode prod/shop/secret/db-creds -k password") == "secret\n"

    def test_unknown_key_lists_the_keys(self, h: Harness) -> None:
        out = h.run("decode prod/shop/secret/db-creds -k nope")
        assert "No key 'nope' in secret db-creds" in out and "Keys: password" in out

    def test_machine_readable(self, h: Harness) -> None:
        assert json.loads(h.run("decode prod/shop/secret/db-creds -o json")) == {"password": "secret"}
        assert yaml.safe_load(h.run("decode prod/shop/secret/db-creds -o yaml")) == {"password": "secret"}

    def test_binary_values_are_described_not_printed(self, project_dir: Path) -> None:
        from tests import factories as f
        raw = f.item("Secret", "tls", type="Opaque", data={"cert": "//4=", "note": "aGk="})
        h2 = Harness(project_dir, FakeBackend({"shop": [raw]}))
        out = h2.run("decode dev/shop/secret/tls")
        assert "<binary, 2 bytes>" in out and "hi" in out
        assert "is binary" in h2.run("decode dev/shop/secret/tls -k cert")

    def test_a_secret_without_data(self, project_dir: Path) -> None:
        from tests import factories as f
        h2 = Harness(project_dir, FakeBackend({"shop": [f.item("Secret", "empty", type="Opaque")]}))
        assert "no data" in h2.run("decode dev/shop/secret/empty")

    def test_only_for_secrets(self, h: Harness) -> None:
        assert "'decode' doesn't apply" in h.run("decode prod/shop/deploy/checkout")

    def test_read_is_the_old_name_for_it(self, h: Harness) -> None:
        h.run("cd prod/shop/secret/db-creds")
        assert h.run("read") == h.run("decode")


class TestFreshAfterChanges:
    """After bcome changes something, what it cached about that namespace is dropped, lazily."""

    @staticmethod
    def no_replicas_ready(h: Harness) -> None:
        """The cluster now reports the deployment differently (a new object, as a fresh fetch would give)."""
        import copy
        items = h.backend.namespaces["shop"]
        index = next(i for i, item in enumerate(items) if item["kind"] == "Deployment")
        items[index] = copy.deepcopy(items[index])
        items[index]["status"]["readyReplicas"] = 0

    def test_the_next_listing_after_a_write_is_fresh(self, h: Harness) -> None:
        h.run("cd dev/shop/deploy/checkout")
        assert "2/2" in h.run("ls")
        fetched = len(h.backend.calls)
        self.no_replicas_ready(h)
        h.run("restart")
        assert len(h.backend.calls) == fetched  # nothing is fetched until it is needed
        assert "0/2" in h.run("ls")
        assert h.cwd == "/dev/shop/deploy/checkout"

    def test_reads_and_failed_writes_keep_the_cache(self, h: Harness) -> None:
        h.run("cd dev/shop/deploy/checkout")
        h.run("ls")
        fetched = len(h.backend.calls)
        h.run("k get pods")
        h.backend.exit_code = 1
        h.run("restart")
        h.run("k delete pod checkout-abc")
        h.backend.exit_code = 0
        h.run("ls")
        assert len(h.backend.calls) == fetched

    def test_kubectl_changes_count(self, h: Harness) -> None:
        h.run("cd dev/shop/po/checkout-abc")
        h.backend.namespaces["shop"] = [i for i in h.backend.namespaces["shop"] if i["metadata"]["name"] != "checkout-abc"]
        h.run("k delete pod checkout-abc")
        out = h.run("ls")
        assert "/dev/shop/po/checkout-abc no longer exists; moved to /dev/shop/po" in out
        assert "checkout-def" in out and out.count("checkout-abc") == 1  # only in the notice

    def test_changes_at_a_cluster_refresh_its_namespaces(self, h: Harness) -> None:
        h.run("cd dev")
        h.run("ls")
        h.backend.namespaces["fresh"] = []
        h.run("k create namespace fresh")
        assert "fresh" in h.run("ls")

    def test_cd_back_survives_a_refresh(self, h: Harness) -> None:
        h.run("cd dev/kong")
        h.run("cd /dev/shop/deploy/checkout")
        h.run("restart")
        h.run("cd -")
        assert h.cwd == "/dev/kong"

    def test_an_unreachable_cluster_after_a_write_does_not_block_commands(self, h: Harness) -> None:
        from bcome.errors import AuthError
        h.run("cd dev/shop/deploy/checkout")
        h.run("restart")
        real = h.backend.get_json

        def expired(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise AuthError("token expired", hint="Run 'login'.")
        h.backend.get_json = expired  # type: ignore[method-assign]
        assert "NAVIGATE" in h.run("help")
        h.run("login")
        assert h.backend.logins == 1
        h.backend.get_json = real  # type: ignore[method-assign]
        assert "checkout" in h.run("ls")

    def test_reload_itself_still_reports_an_unreachable_cluster(self, h: Harness) -> None:
        from bcome.errors import NetworkError
        h.run("cd dev/shop/deploy/checkout")

        def down(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise NetworkError("dial tcp: i/o timeout", hint="Check your VPN or network.")
        h.backend.get_json = down  # type: ignore[method-assign]
        out = h.run("reload")
        assert "i/o timeout" in out and "Reloaded" not in out

    def test_a_previous_place_that_cannot_be_checked_is_forgotten(self, h: Harness) -> None:
        from bcome.errors import NetworkError
        h.run("cd prod/shop/deploy/checkout")
        h.run("cd /dev/shop/deploy/checkout")
        h.run("restart")
        real = h.backend.get_json
        loads = 0

        def flaky(args: list[str], namespace: str | None = None) -> dict[str, Any]:
            nonlocal loads
            loads += 1
            if loads == 2:  # the first load re-reads where we are; the second would re-read where we were
                raise NetworkError("dial tcp: i/o timeout")
            return real(args, namespace)
        h.session.previous.namespace_node.reload()  # type: ignore[union-attr]
        h.backend.get_json = flaky  # type: ignore[method-assign]
        h.run("ls")
        h.run("cd -")
        assert h.cwd == "/dev/shop/deploy/checkout"

    def test_plugin_commands_that_write_count(self, h: Harness) -> None:
        from bcome.commands.table import Command
        h.session.table.register(Command("wipe", "", "Plugins", lambda s, n, a: None, scoped=True, writes=True))
        h.run("cd dev/shop/deploy")
        h.run("ls")
        fetched = len(h.backend.calls)
        h.run("wipe")
        h.run("ls")
        assert len(h.backend.calls) > fetched


class TestLogsOfManyPods:
    """On a namespace, an app or the pod list, `logs` streams every pod at once, each line marked with its pod."""

    def test_a_namespace_streams_each_pod_that_is_not_finished(self, h: Harness) -> None:
        h.backend.stream_lines = {"pod/checkout-abc": ["hello"], "pod/checkout-def": ["boom", "again"]}
        out = h.run("logs dev/shop")
        ((arg_lists, namespace),) = h.backend.stream_calls
        assert namespace == "shop"
        assert arg_lists == [["logs", "pod/checkout-abc", "--tail", "10", "-c", "app"],
                             ["logs", "pod/checkout-def", "--tail", "10", "-c", "app"]]  # not the completed job pod
        assert "checkout-abc │ hello" in out
        assert "checkout-def │ boom" in out and "checkout-def │ again" in out
        assert h.backend.interactive_calls == []

    def test_an_app_and_the_pod_list_work_the_same(self, h: Harness) -> None:
        h.run("logs dev/shop/app/checkout")
        h.run("cd dev/shop/po")
        h.run("logs")
        h.run("logs /dev/shop/app/checkout/po")
        targets = [[args[1] for args in call[0]] for call in h.backend.stream_calls]
        assert targets == [["pod/checkout-abc", "pod/checkout-def"]] * 3

    def test_follows_at_a_terminal_like_logs_of_one_pod(self, project_dir: Path) -> None:
        h2 = Harness(project_dir, cluster_backend(), terminal=True)
        h2.run("logs dev/shop")
        assert all(args[-1] == "-f" for args in h2.backend.stream_calls[-1][0])
        h2.run("logs dev/shop --no-follow")
        assert not any("-f" in args for args in h2.backend.stream_calls[-1][0])

    def test_options_apply_to_every_pod(self, h: Harness) -> None:
        h.run("logs dev/shop --tail 5 -p -c web -f")
        assert h.backend.stream_calls[-1][0][0] == ["logs", "pod/checkout-abc", "--tail", "5", "-c", "web",
                                                    "--previous", "-f"]
        h.run("logs dev/shop -a -f")
        assert h.backend.stream_calls[-1][0][1] == ["logs", "pod/checkout-def", "--tail", "10", "--all-containers",
                                                    "--prefix", "--max-log-requests", "20", "-f"]

    def test_with_all_containers_each_line_names_its_container(self, h: Harness) -> None:
        h.backend.stream_lines = {"pod/checkout-abc": ["[pod/checkout-abc/app] started", "plain line"]}
        out = h.run("logs dev/shop -a")
        assert "checkout-abc app │ started" in out
        assert "checkout-abc │ plain line" in out

    def test_log_text_is_printed_as_it_is(self, h: Harness) -> None:
        long = "x" * 400
        h.backend.stream_lines = {"pod/checkout-abc": ["[bold]not markup[/bold]", long]}
        out = h.run("logs dev/shop")
        assert "[bold]not markup[/bold]" in out and long in out

    def test_more_pods_than_the_limit_is_refused_with_a_way_forward(self, h: Harness) -> None:
        out = h.run("logs dev/shop --max-pods 1")
        assert "/dev/shop has 2 pods to show; logs streams 1 at most" in out
        assert "--max-pods 2" in out
        assert h.backend.stream_calls == []

    def test_nothing_to_show(self, h: Harness) -> None:
        assert "No running pods in /dev/kong" in h.run("logs dev/kong")

    def test_failures_are_summed_up(self, h: Harness) -> None:
        h.backend.exit_code = 1
        assert "logs failed for 2 of 2 pods" in h.run("logs dev/shop")
        assert h.session.last_exit == 1

    def test_one_pod_keeps_its_hundred_lines(self, h: Harness) -> None:
        h.run("logs dev/shop/po/checkout-abc")
        assert h.backend.interactive_calls[-1][0][2:4] == ["--tail", "100"]
        assert h.backend.stream_calls == []

    def test_help_says_where(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert "logs" in h.run("help")
        assert "--max-pods" in h.run("help logs")


class TestHelpSaysWhere:
    """`help COMMAND` tells you where the command can be used; the "doesn't apply" error points there."""

    def test_where_a_command_can_be_used(self, h: Harness) -> None:
        assert "where: a pod, container, workload or job; or a namespace, app, pod list or view" in h.run("help logs")
        assert "where: a secret" in h.run("help decode")
        assert "where: anywhere" in h.run("help ls")
        assert "where: inside a cluster" in h.run("help helm")

    def test_the_error_that_points_at_help_is_true(self, h: Harness) -> None:
        out = h.run("decode prod/shop")
        assert "help decode shows where it can be used" in out
        assert "where: a secret" in h.run("help decode")

    def test_every_built_in_says_where(self, h: Harness) -> None:
        for command in h.session.table.commands():
            assert command.where, command.name

    def test_the_help_flag_is_listed_with_the_options(self, h: Harness) -> None:
        assert "-h, --help" in h.run("help ls")
        assert "-h, --help" in h.run("help exec")
        h.run("cd prod/shop")
        assert "-h, --help" not in h.run("help k")  # everything after k belongs to kubectl

    def test_tool_commands_say_when_they_ask_for_confirmation(self, h: Harness) -> None:
        h.run("cd prod/shop")
        for name in ("k", "helm"):
            assert "changes the cluster asks for confirmation in protected environments" in h.run(f"help {name}")

    def test_logs_summary_mentions_several_pods(self, h: Harness) -> None:
        h.run("cd prod/shop")
        line = next(l for l in h.run("help").splitlines() if l.strip().startswith("logs "))
        assert "every pod" in line
