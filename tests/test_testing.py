"""bcome.testing: the public helpers projects use to test their own plugins."""
from __future__ import annotations

from pathlib import Path

import pytest

from bcome.http import request
from bcome.testing import PluginSession, deployment, item, pod, service

NETWORKS = """\
dev:
  type: eks-k8s-cluster
  cluster_name: c
  region: eu-west-1
  account_id: "111122223333"
prod:
  type: eks-k8s-cluster
  cluster_name: p
  region: eu-west-1
  account_id: "444455556666"
  protected: true
"""

PLUGIN = """\
from bcome.plugins import command

@command("hello", "Greet", namespace="store")
def hello(ctx):
    name = ctx.value("name", prompt="Name", required=True)
    ctx.success(f"hello {name} from {ctx.node.path}")

@command("ping", "Call the service", kind="svc")
def ping(ctx):
    with ctx.port_forward(f"service/{ctx.node.segment}", 8080) as port:
        ctx.show(ctx.http(port, "GET", "/ping"))

@command("wipe", "Change something", kind="namespace", writes=True)
def wipe(ctx):
    ctx.success("wiped")
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "bcome" / "plugins").mkdir(parents=True)
    (tmp_path / "bcome" / "networks.yml").write_text(NETWORKS)
    (tmp_path / "bcome" / "plugins" / "demo.py").write_text(PLUGIN)
    return tmp_path


CLUSTER = {"store": [deployment("catalog-api"), pod("catalog-api-1", labels={"app": "catalog-api"}),
                      service("catalog-api")]}


class TestBuilders:
    def test_shapes(self) -> None:
        assert item("ConfigMap", "c", "ns", data={"a": "1"}) == {
            "kind": "ConfigMap", "metadata": {"name": "c", "namespace": "ns"}, "data": {"a": "1"}}
        svc = service("s", port=9000, selector={"tier": "web"})
        assert svc["spec"]["ports"][0]["port"] == 9000 and svc["spec"]["selector"] == {"tier": "web"}
        assert service("s")["spec"]["selector"] == {"app": "s"}
        assert deployment("d", replicas=3)["status"]["readyReplicas"] == 3
        assert pod("p", labels={"a": "b"})["status"]["phase"] == "Running"


class TestPluginSession:
    def test_loads_the_projects_plugins(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        assert s.load_errors == []
        s.run("cd dev/store")
        assert s.cwd == "/dev/store"
        assert "hello me from /dev/store" in s.run("hello name=me")

    def test_answers_feed_prompts(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER, answers=["you"])
        assert "hello you" in s.run_at("/dev/store", "hello")
        assert s.prompts == ["Name: "]

    def test_running_out_of_answers_cancels(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        s.run("cd dev/store")
        assert "Cancelled" in s.run("hello")

    def test_load_errors_are_reported(self, project: Path) -> None:
        (project / "bcome" / "plugins" / "broken.py").write_text("raise ValueError('bad plugin')\n")
        s = PluginSession(project, CLUSTER)
        assert len(s.load_errors) == 1 and "bad plugin" in s.load_errors[0]

    def test_protected_environments_ask(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER, answers=["prod"])
        assert "wiped" in s.run_at("/prod/store", "wipe")
        assert len(s.prompts) == 1 and "PROTECTED" in s.prompts[0]

    def test_run_at(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        assert "hello x from /dev/store" in s.run_at("/dev/store", "hello name=x")

    def test_kubectl_calls_are_recorded(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        s.run("cd dev/store")
        s.run("k get pods")
        assert s.backend.interactive_calls == [(["get", "pods"], "store")]
        s.backend.text_result = "Name: catalog-api"
        assert "Name: catalog-api" in s.run("describe deploy/catalog-api")

    def test_piped_kubectl_calls_are_recorded(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER, answers=["get pods | grep api"])
        s.backend.pipe_exit_code = 1
        s.run_at("/dev/store", "k")
        assert s.backend.piped_calls == [(["get", "pods"], "grep api", "store")]
        assert s.session.last_exit == 1

    def test_helm_calls_are_recorded(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER, answers=["status api | grep STATUS"])
        s.run_at("/dev/store", "helm ls")
        s.run("helm")
        assert s.backend.helm_calls == [(["ls"], "store", None), (["status", "api"], "store", "grep STATUS")]

    def test_streamed_logs_are_recorded_and_can_be_scripted(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        s.backend.stream_lines = {"pod/catalog-api-1": ["ready"]}
        out = s.run_at("/dev/store", "logs")
        assert s.backend.stream_calls[0][1] == "store"
        assert "ready" in out

    def test_tunnels_go_to_a_local_server(self, project: Path) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading

        class Pong(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", "4")
                self.end_headers()
                self.wfile.write(b"pong")

            def log_message(self, *args: object) -> None:
                pass
        server = HTTPServer(("127.0.0.1", 0), Pong)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            s = PluginSession(project, CLUSTER)
            with s.tunnels(server.server_address[1]) as opened:
                out = s.run_at("/dev/store/svc/catalog-api", "ping")
            assert opened == [("service/catalog-api", 8080, "store")]
            assert "200" in out and "pong" in out
        finally:
            server.shutdown()

    def test_tunnels_are_restored_afterwards(self, project: Path) -> None:
        import bcome.plugins
        original = bcome.plugins.port_forward
        s = PluginSession(project, CLUSTER)
        with s.tunnels(1):
            assert bcome.plugins.port_forward is not original
        assert bcome.plugins.port_forward is original

    def test_crd_kinds(self, project: Path) -> None:
        s = PluginSession(project, {"store": [item("KongPlugin", "rate-limit", "store")]}, crd_kinds=("KongPlugin",))
        assert "rate-limit" in s.run("ls /dev/store/kongplugin")

    def test_unknown_kind_is_not_found(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        assert "No 'widget'" in s.run("ls /dev/store/widget")

    def test_spawn_and_login(self, project: Path) -> None:
        s = PluginSession(project, CLUSTER)
        with pytest.raises(AssertionError, match="tunnels"):
            s.backend.spawn(["port-forward", "x", "1:2"], "store")
        s.run_at("/dev", "login")
        assert s.backend.logins == 1
        assert s.backend.argv(["get", "x"], "ns") == ["kubectl", "-n", "ns", "get", "x"]


def test_request_helper_still_importable() -> None:
    assert callable(request)


AWS_PLUGIN = """\
from bcome.plugins import command

@command("whoami", "Account check", kind="cluster")
def whoami(ctx):
    ident = ctx.aws(["sts", "get-caller-identity"])
    ctx.info(f"{ctx.cluster.name} {ctx.cluster.account_id} {ident['Account']} {ctx.cluster.profile or '-'}")
    ctx.info(ctx.aws(["rds", "generate-db-auth-token"], parse=False))

@command("feed", "Send stdin", kind="namespace")
def feed(ctx):
    ctx.kubectl(["exec", "-i", "p", "--", "cat"], input="secret-value")
    code = ctx.attach(["exec", "-it", "p", "--", "sh"])
    ctx.info(f"exit {code}")
"""


class TestAwsAndStdinInTests:
    def test_aws_results_and_recorded_calls(self, project: Path) -> None:
        (project / "bcome" / "plugins" / "aws_demo.py").write_text(AWS_PLUGIN)
        s = PluginSession(project, CLUSTER)
        s.backend.aws_results["sts get-caller-identity"] = {"Account": "111122223333"}
        s.backend.aws_results["rds generate-db-auth-token"] = lambda args: "token-for-" + args[0]
        out = s.run_at("/dev", "whoami")
        assert "dev 111122223333 111122223333 -" in out
        assert "token-for-rds" in out
        assert s.backend.aws_calls == [["sts", "get-caller-identity", "--output", "json"],
                                       ["rds", "generate-db-auth-token"]]

    def test_unscripted_aws_call_fails_clearly(self, project: Path) -> None:
        (project / "bcome" / "plugins" / "aws_demo.py").write_text(AWS_PLUGIN)
        out = PluginSession(project, CLUSTER).run_at("/dev", "whoami")
        assert "No scripted aws result for 'sts get-caller-identity'" in out

    def test_stdin_input_is_recorded_separately(self, project: Path) -> None:
        (project / "bcome" / "plugins" / "aws_demo.py").write_text(AWS_PLUGIN)
        s = PluginSession(project, CLUSTER)
        s.backend.exit_code = 3
        out = s.run_at("/dev/store", "feed")
        assert s.backend.text_calls[-1] == (["exec", "-i", "p", "--", "cat"], "store")
        assert s.backend.text_inputs == ["secret-value"]
        assert s.backend.interactive_calls[-1] == (["exec", "-it", "p", "--", "sh"], "store")
        assert "exit 3" in out


DB_PLUGIN = """\
from bcome.plugins import Param, VALUES, command

def surface(args):
    return "terminal" if args["action"] in ("psql", "cli") else "pane"

@command("db", "A database: check, describe or psql", namespace="store",
         params=(Param("action", positional=True, choices=("check", "describe", "psql")), VALUES), ui=surface)
def db(ctx):
    ctx.info(f"{ctx.args['action']} on {ctx.namespace}")
    if ctx.args["action"] == "psql":
        ctx.attach(["exec", "-it", "deploy/catalog-api", "--", "psql"])

@command("attaches", "Attaches without saying so", namespace="store")
def attaches(ctx):
    ctx.info("prepared")
    ctx.attach(["exec", "-it", "deploy/catalog-api", "--", "sh"])

@command("sql", "A console", namespace="store", ui="panel")
def sql(ctx):
    for line in ctx.lines("sql> "):
        ctx.info(f"ran {line}")
"""


class TestTheFullScreenView:
    """How `bcome ui` would run a project's commands, without Textual (D59)."""

    @pytest.fixture
    def s(self, project: Path) -> PluginSession:
        (project / "bcome" / "plugins" / "db.py").write_text(DB_PLUGIN)
        session = PluginSession(project, CLUSTER)
        assert session.load_errors == []
        session.run("cd dev/store")
        return session

    @pytest.mark.parametrize("line, wanted", [("db check", "pane"), ("db psql", "terminal"), ("attaches", "pane"),
                                              ("sql", "panel"), ("logs", "logs"), ("k get pods", "kubectl"),
                                              ("shell", "terminal")])
    def test_where_each_line_runs(self, s: PluginSession, line: str, wanted: str) -> None:
        if line == "shell":
            s.run("cd deploy/catalog-api")
        assert s.ui_surface(line) == wanted

    def test_a_pane_command_runs_as_in_the_pane(self, s: PluginSession) -> None:
        assert "check on store" in s.run_in_ui("db check") and not s.backend.interactive_calls

    def test_attach_without_terminal_is_refused_after_what_came_before(self, s: PluginSession) -> None:
        out = s.run_in_ui("attaches")
        assert "prepared" in out and "needs the terminal" in out and 'ui="terminal"' in out
        assert not s.backend.interactive_calls

    def test_a_terminal_command_gets_the_terminal(self, s: PluginSession) -> None:
        s.run_in_ui("db psql")
        assert s.backend.interactive_calls[-1][0][:2] == ["exec", "-it"]

    def test_a_panel_reads_its_lines_from_the_answers(self, project: Path) -> None:
        (project / "bcome" / "plugins" / "db.py").write_text(DB_PLUGIN)
        s = PluginSession(project, CLUSTER, answers=["select 1", "\\q"])
        s.run("cd dev/store")
        out = s.run_in_ui("sql")
        assert "ran select 1" in out and s.prompts == ["sql> ", "sql> "]

    def test_questions_are_answered_as_in_a_dialog(self, s: PluginSession) -> None:
        s.answers[:] = ["Ada"]
        assert "hello Ada" in s.run_in_ui("hello")
