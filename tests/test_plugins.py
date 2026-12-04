from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, Iterator

import pytest

from bcome.commands.builtin import build_table
from bcome.errors import Aborted, NotFoundError, UsageError
from bcome.plugins import Ctx, Selector, command, load_plugins
from tests.fakes import cluster_backend
from tests.test_session import Harness


def plugin_dir(project_dir: Path, files: dict[str, str]) -> Path:
    path = project_dir / "bcome" / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (path / name).write_text(body)
    return path


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class TestSelector:
    @pytest.fixture
    def nodes(self, h: Harness) -> dict[str, Any]:
        r = h.session.resolve
        return {
            "root": r("/"), "prod": r("/prod"), "ns": r("/prod/shop"), "dev_ns": r("/dev/shop"),
            "svc": r("/prod/shop/svc/checkout"), "deploy": r("/prod/shop/deploy/checkout"),
            "app": r("/prod/shop/app/checkout"), "pod": r("/prod/shop/po/checkout-abc"),
            "container": r("/prod/shop/po/checkout-abc/app"), "kong": r("/prod/kong"),
        }

    def test_empty_selector_matches_anything_inside_a_cluster(self, nodes: dict[str, Any]) -> None:
        sel = Selector()
        assert not sel.matches(nodes["root"])
        assert sel.matches(nodes["prod"]) and sel.matches(nodes["container"])

    def test_env_and_namespace_globs(self, nodes: dict[str, Any]) -> None:
        sel = Selector(env="pr*", namespace="shop")
        assert sel.matches(nodes["ns"]) and sel.matches(nodes["svc"])
        assert not sel.matches(nodes["dev_ns"]) and not sel.matches(nodes["kong"]) and not sel.matches(nodes["prod"])

    def test_kind_and_name(self, nodes: dict[str, Any]) -> None:
        sel = Selector(kind=("svc", "app"), name="check*")
        assert sel.matches(nodes["svc"]) and sel.matches(nodes["app"])
        assert not sel.matches(nodes["deploy"]) and not sel.matches(nodes["ns"])

    def test_kind_aliases_and_node_kinds(self, nodes: dict[str, Any]) -> None:
        assert Selector(kind="Service").matches(nodes["svc"])
        assert Selector(kind="namespace").matches(nodes["ns"])
        assert Selector(kind="cluster").matches(nodes["prod"])
        assert Selector(kind="container").matches(nodes["container"])

    def test_labels(self, nodes: dict[str, Any]) -> None:
        assert Selector(labels={"app": "checkout"}).matches(nodes["pod"])
        assert not Selector(labels={"app": "other"}).matches(nodes["pod"])
        assert not Selector(labels={"app": "checkout"}).matches(nodes["ns"])


class TestDecoratorAndLoading:
    def test_loads_commands_from_plugin_files(self, h: Harness, project_dir: Path) -> None:
        path = plugin_dir(project_dir, {"hello.py": (
            "from bcome.plugins import command\n"
            "@command('hello', 'Say hello', group='Demo', namespace='shop')\n"
            "def hello(ctx):\n"
            "    ctx.info(f'hello {ctx.node.path} {ctx.values}')\n"
        )})
        assert load_plugins(path, h.session.table) == []
        h.run("cd prod/shop")
        assert "hello /prod/shop {'who': 'me'}" in h.run("hello who=me")
        assert "DEMO" in h.run("help")

    def test_same_name_on_different_scopes(self, h: Harness, project_dir: Path) -> None:
        path = plugin_dir(project_dir, {"scoped.py": (
            "from bcome.plugins import command\n"
            "@command('where', namespace='shop')\n"
            "def a(ctx): ctx.info('in shop')\n"
            "@command('where', namespace='kong')\n"
            "def b(ctx): ctx.info('in kong')\n"
        )})
        load_plugins(path, h.session.table)
        assert "in shop" in h.run("where prod/shop") or "in shop" in self._at(h, "/prod/shop", "where")
        assert "in kong" in self._at(h, "/prod/kong", "where")

    @staticmethod
    def _at(h: Harness, path: str, line: str) -> str:
        h.run(f"cd {path}")
        return h.run(line)

    def test_broken_plugin_is_reported_and_others_still_load(self, h: Harness, project_dir: Path) -> None:
        path = plugin_dir(project_dir, {
            "a_broken.py": "raise RuntimeError('nope')\n",
            "b_ok.py": "from bcome.plugins import command\n@command('ok')\ndef ok(ctx): ctx.success('fine')\n",
        })
        errors = load_plugins(path, h.session.table)
        assert len(errors) == 1
        assert "a_broken.py" in errors[0].message and "nope" in errors[0].message
        assert h.session.table.get("ok") is not None

    def test_clash_with_a_built_in_is_reported(self, h: Harness, project_dir: Path) -> None:
        path = plugin_dir(project_dir, {"clash.py": "from bcome.plugins import command\n@command('ls')\ndef x(ctx): pass\n"})
        (error,) = load_plugins(path, h.session.table)
        assert "'ls'" in error.message

    def test_underscore_files_are_helpers_importable_by_plugins(self, h: Harness, project_dir: Path) -> None:
        path = plugin_dir(project_dir, {
            "_shared.py": "GREETING = 'hi from helper'\n",
            "user.py": ("from bcome.plugins import command\nfrom bcome_plugins._shared import GREETING\n"
                        "@command('greet')\ndef g(ctx): ctx.info(GREETING)\n"),
        })
        assert load_plugins(path, h.session.table) == []
        h.run("cd prod")
        assert "hi from helper" in h.run("greet")

    def test_missing_directory_loads_nothing(self, h: Harness, tmp_path: Path) -> None:
        assert load_plugins(tmp_path / "nope", h.session.table) == []

    def test_decorator_returns_the_function(self) -> None:
        def f(ctx: Ctx) -> None:
            pass
        assert command("x")(f) is f


class TestCtx:
    def ctx(self, h: Harness, path: str = "/prod/shop/svc/checkout", tokens: tuple[str, ...] = ()) -> Ctx:
        return Ctx(h.session, h.session.resolve(path), {"values": list(tokens)})

    def test_values_and_positionals(self, h: Harness) -> None:
        ctx = self.ctx(h, tokens=("a=1", "loose", "b=x=y"))
        assert ctx.values == {"a": "1", "b": "x=y"}
        assert ctx.positionals == ["loose"]

    def test_location_helpers(self, h: Harness) -> None:
        ctx = self.ctx(h)
        assert (ctx.env, ctx.namespace) == ("prod", "shop")
        assert ctx.resource is not None and ctx.resource.name == "checkout"
        assert ctx.protected is True
        assert self.ctx(h, "/prod/shop").resource is None

    def test_value_supplied_asked_default_and_required(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["typed", "", "", "again"])
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {"values": ["given=1"]})
        assert ctx.value("given") == "1"
        assert ctx.value("asked", prompt="Asked") == "typed"
        assert ctx.value("optional") is None
        assert ctx.value("must", required=True) == "again"
        assert h.prompts[-1] == "must: "

    def test_value_default_and_choices(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["", "z"])
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {"values": []})
        assert ctx.value("market", default="UK") == "UK"
        with pytest.raises(UsageError, match="must be one of: a, b"):
            ctx.value("pick", choices=("a", "b"))

    def test_ask_end_of_input_aborts(self, h: Harness) -> None:
        with pytest.raises(Aborted):
            self.ctx(h).ask("x? ")

    def test_confirm_uses_protected_flag(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["prod"])
        Ctx(h.session, h.session.resolve("/prod/shop"), {}).confirm("POST /store")
        assert "PROTECTED" in h.prompts[0]
        h2 = Harness(project_dir, cluster_backend())
        Ctx(h2.session, h2.session.resolve("/dev/shop"), {}).confirm("POST /store")
        assert h2.prompts == []

    def test_kubectl_and_get_json_default_to_the_namespace(self, h: Harness) -> None:
        ctx = self.ctx(h)
        h.backend.text_result = "ok"
        assert ctx.kubectl(["get", "pods"]) == "ok"
        assert h.backend.text_calls[-1] == (["get", "pods"], "shop")
        assert ctx.get_json(["get", "deploy"])["items"][0]["metadata"]["name"] == "checkout"

    def test_service_lookup(self, h: Harness) -> None:
        assert self.ctx(h).service().name == "checkout"
        assert self.ctx(h, "/prod/shop").service("checkout").name == "checkout"
        with pytest.raises(NotFoundError, match="No service 'nope' in shop"):
            self.ctx(h).service("nope")
        with pytest.raises(UsageError, match="Which service"):
            self.ctx(h, "/prod/shop").service()

    def test_port_forward_goes_through_the_cluster_backend(self, h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, Any] = {}

        @contextlib.contextmanager
        def fake(backend: Any, namespace: str, target: str, remote: int, **kwargs: Any) -> Iterator[int]:
            seen.update(backend=backend, namespace=namespace, target=target, remote=remote)
            yield 5555
        monkeypatch.setattr("bcome.plugins.port_forward", fake)
        with self.ctx(h).port_forward("service/checkout", 8080) as port:
            assert port == 5555
        assert seen == {"backend": h.backend, "namespace": "shop", "target": "service/checkout", "remote": 8080}
        assert "localhost:5555" in h.buf.getvalue()

    def test_a_plugins_tunnel_is_in_the_registry_while_it_runs(self, h: Harness,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
        @contextlib.contextmanager
        def fake(backend: Any, namespace: str, target: str, remote: int, **kwargs: Any) -> Iterator[int]:
            yield 5555
        monkeypatch.setattr("bcome.plugins.port_forward", fake)
        ctx = Ctx(h.session, h.session.resolve("/prod/shop/svc/checkout"), {}, command="orders")
        with ctx.port_forward("service/checkout", 8080):
            (held,) = h.session.tunnels.all()
            assert (held.address, held.target, held.held_by, held.status) == (
                "localhost:5555", "service/checkout", "plugin orders", "up")
            assert held.path == "/prod/shop/svc/checkout"
        assert h.session.tunnels.all() == []

    def test_a_plugin_asking_for_a_port_bcome_holds_is_refused(self, h: Harness) -> None:
        h.session.holds_tunnels = True
        h.run("tunnel prod/shop/svc/checkout 9000:8080")
        with pytest.raises(UsageError, match="localhost:9000 is already tunnel 1"):
            with self.ctx(h).port_forward("service/checkout", 8080, local_port=9000):
                pass

    def test_http_and_show(self, h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        from bcome.http import Response
        calls: list[tuple[Any, ...]] = []

        def fake_request(method: str, url: str, **kwargs: Any) -> Response:
            calls.append((method, url, kwargs))
            return Response(201, "Created", {}, '{"id": 1}', elapsed_ms=3)
        monkeypatch.setattr("bcome.plugins.http_request", fake_request)
        ctx = self.ctx(h)
        resp = ctx.http(4000, "POST", "/store", query={"a": "1"}, headers={"h": "v"}, body={"x": 1})
        ctx.show(resp)
        assert calls == [("POST", "http://127.0.0.1:4000/store",
                          {"query": {"a": "1"}, "headers": {"h": "v"}, "body": {"x": 1}, "timeout": 60.0})]
        assert "201 Created" in h.buf.getvalue()

    def test_repeat_runs_until_interrupted(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["", ""])
        runs: list[int] = []
        Ctx(h.session, h.session.resolve("/prod/shop"), {}).repeat(lambda: runs.append(1))
        assert len(runs) == 3
        assert "Request 3" in h.buf.getvalue()

    def test_repeat_stops_on_quit_word(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["q"])
        runs: list[int] = []
        Ctx(h.session, h.session.resolve("/prod/shop"), {}).repeat(lambda: runs.append(1))
        assert len(runs) == 1

    def test_messages_and_out(self, h: Harness) -> None:
        ctx = self.ctx(h)
        ctx.warning("careful")
        ctx.success("done")
        ctx.table(["A"], [["row"]])
        ctx.out("raw")
        out = h.buf.getvalue()
        assert "careful" in out and "done" in out and "row" in out and "raw" in out


class TestBuiltTable:
    def test_plugins_register_scoped(self, h: Harness, project_dir: Path) -> None:
        table = build_table()
        path = plugin_dir(project_dir, {"p.py": "from bcome.plugins import command\n@command('p')\ndef p(ctx): pass\n"})
        load_plugins(path, table)
        cmd = table.get("p")
        assert cmd is not None and cmd.scoped and cmd.group == "Plugins"


class TestOutIsLiteral:
    def test_strings_are_not_read_as_markup(self, h: Harness) -> None:
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {})
        ctx.out("[bold]not markup[/bold] and [red]")
        assert "[bold]not markup[/bold] and [red]" in h.buf.getvalue()


class TestClusterAwsAttach:
    def test_cluster_is_the_environments_config(self, h: Harness) -> None:
        ctx = Ctx(h.session, h.session.resolve("/prod/shop/svc/checkout"), {})
        assert ctx.cluster.name == "prod"
        assert ctx.cluster.cluster_name == "demo-prod-cluster"
        assert ctx.cluster.account_id == "210987654321"
        assert ctx.cluster.profile == "prod-admin"
        assert ctx.cluster.region == "eu-west-1" and ctx.cluster.protected is True

    def test_aws_parses_json_by_default(self, h: Harness) -> None:
        h.backend.aws_results["sts get-caller-identity"] = {"Account": "210987654321"}
        ctx = Ctx(h.session, h.session.resolve("/prod"), {})
        assert ctx.aws(["sts", "get-caller-identity"]) == {"Account": "210987654321"}
        assert h.backend.aws_calls[-1] == ["sts", "get-caller-identity", "--output", "json"]

    def test_aws_text_output(self, h: Harness) -> None:
        h.backend.aws_results["rds generate-db-auth-token"] = "token\n"
        ctx = Ctx(h.session, h.session.resolve("/prod"), {})
        assert ctx.aws(["rds", "generate-db-auth-token"], parse=False) == "token"
        assert h.backend.aws_calls[-1] == ["rds", "generate-db-auth-token"]

    def test_aws_non_json_is_an_error(self, h: Harness) -> None:
        from bcome.errors import KubectlError
        h.backend.aws_results["sts get-caller-identity"] = "not json"
        with pytest.raises(KubectlError, match="aws returned non-JSON output"):
            Ctx(h.session, h.session.resolve("/prod"), {}).aws(["sts", "get-caller-identity"])

    def test_attach_runs_on_the_terminal_and_returns_the_exit_code(self, h: Harness) -> None:
        h.backend.exit_code = 2
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {})
        assert ctx.attach(["exec", "-it", "p", "--", "sh"]) == 2
        assert h.backend.interactive_calls[-1] == (["exec", "-it", "p", "--", "sh"], "shop")
        assert ctx.attach(["get", "pods"], namespace="kong") == 2
        assert h.backend.interactive_calls[-1] == (["get", "pods"], "kong")

    def test_attach_inside_a_ui_pane_says_how_to_fix_it(self, h: Harness) -> None:
        h.session.captured = True  # `ui` is running the command into its output pane (D54)
        with pytest.raises(UsageError, match="needs the terminal") as caught:
            Ctx(h.session, h.session.resolve("/prod/shop"), {}).attach(["exec", "-it", "p", "--", "sh"])
        assert 'ui="terminal"' in (caught.value.hint or "") and not h.backend.interactive_calls

    def test_ui_terminal_declares_a_command_that_needs_the_terminal(self) -> None:
        from bcome import plugins
        before = len(plugins._PENDING)
        try:
            command("psql", ui="terminal")(lambda ctx: None)
            command("rows")(lambda ctx: None)
            psql, rows = plugins._PENDING[before:]
            assert psql.needs_terminal({}) and not rows.needs_terminal({})
            with pytest.raises(ValueError, match="ui must be one of"):
                command("odd", ui="window")
        finally:
            del plugins._PENDING[before:]

    def test_ui_panel_declares_a_full_height_panel(self) -> None:
        from bcome import plugins
        before = len(plugins._PENDING)
        try:
            command("sql", ui="panel")(lambda ctx: None)
            (sql,) = plugins._PENDING[before:]
            assert sql.panel and not sql.needs_terminal({})
        finally:
            del plugins._PENDING[before:]

    def test_ui_can_depend_on_the_arguments(self) -> None:
        from bcome import plugins
        before = len(plugins._PENDING)
        try:
            command("db", ui=lambda args: "terminal" if args.get("action") == "psql" else "pane")(lambda ctx: None)
            command("odd", ui=lambda args: "window")(lambda ctx: None)
            db, odd = plugins._PENDING[before:]
            assert db.needs_terminal({"action": "psql"}) and not db.needs_terminal({"action": "check"})
            assert not db.needs_panel({"action": "check"})
            with pytest.raises(UsageError, match="ui returned 'window'"):
                odd.needs_terminal({})
        finally:
            del plugins._PENDING[before:]

    def test_lines_reads_until_the_user_leaves(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["select 1", "", "   ", "  select 2 ", "\\q", "never"])
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {})
        assert list(ctx.lines("sql> ")) == ["select 1", "select 2"] and h.prompts[0] == "sql> "

    @pytest.mark.parametrize("last", ["exit", "quit"])
    def test_lines_end_on_exit_or_quit_or_eof(self, project_dir: Path, last: str) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["a", last, "b"])
        assert list(Ctx(h.session, h.session.resolve("/prod"), {}).lines()) == ["a"]
        h = Harness(project_dir, cluster_backend(), answers=["a"])  # then EOF
        assert list(Ctx(h.session, h.session.resolve("/prod"), {}).lines()) == ["a"]

    def test_kubectl_input_goes_to_stdin(self, h: Harness) -> None:
        ctx = Ctx(h.session, h.session.resolve("/prod/shop"), {})
        ctx.kubectl(["exec", "-i", "p", "--", "cat"], input="s3cr3t")
        assert h.backend.text_calls[-1] == (["exec", "-i", "p", "--", "cat"], "shop")
        assert h.backend.text_inputs[-1] == "s3cr3t"


class TestOutKeepsLinesWhole:
    def test_long_plain_lines_are_not_broken(self, h: Harness) -> None:
        line = "aws rds generate-db-auth-token " + " ".join(f"--opt{i} value{i}" for i in range(30))
        Ctx(h.session, h.session.resolve("/prod/shop"), {}).out(line)
        assert line in h.buf.getvalue()  # the console is 160 wide; the line is longer


class TestWhere:
    """A plugin command's help says where it is available, from the selector it was registered with."""

    def test_selector_describes_itself(self) -> None:
        from bcome.plugins import Selector
        assert Selector().describe() == "inside a cluster"
        assert Selector(kind="svc", namespace="store").describe() == "a svc, in namespace store"
        assert Selector(kind=("deploy", "sts"), name="check*", env="prod*", labels={"tier": "api"}).describe() == \
            "a deploy or sts, named check*, labelled tier=api, in environment prod*"

    def test_registered_commands_carry_it(self) -> None:
        from bcome import plugins
        plugins._PENDING.clear()

        @plugins.command("flags", "Show feature flags", kind="namespace", namespace="store")
        def flags(ctx: plugins.Ctx) -> None:
            pass
        (registered,) = plugins._PENDING
        plugins._PENDING.clear()
        assert registered.where == "a namespace, in namespace store"


CHECKS = """
from bcome.plugins import check


@check("queue-backlog", kind="app", named="checkout")
def backlog(ctx):
    \"\"\"The checkout queue's backlog.\"\"\"
    return [ctx.finding("queue backlog 1500", health="warn", reason="QueueBacklog")]


@check("tls-expiry")
def tls(ctx):
    if ctx.namespace == "shop" and ctx.env == "prod":
        return [ctx.finding("certificate expires in 3 days", health="bad", reason="CertificateExpiring")]
    return []


@check("broken", kind="svc")
def broken(ctx):
    raise RuntimeError("boom")


@check("careless", kind="deploy")
def careless(ctx):
    return [ctx.finding("oops", health="fine")]
"""


class TestChecks:
    """Plugins add findings to `status` with @check: what a team knows that bcome can't (D46)."""

    @pytest.fixture
    def s(self, project_dir: Path) -> Any:
        from bcome.testing import PluginSession
        from tests.fakes import xp_namespace
        plugin_dir(project_dir, {"checks.py": CHECKS})
        return PluginSession(project_dir, {"shop": xp_namespace(), "kong": [], "default": []})

    def status(self, s: Any, path: str) -> dict[str, Any]:
        import json
        return json.loads(s.run(f"status {path} -o json"))

    def test_checks_join_bcomes_own_findings(self, s: Any) -> None:
        found = {(x["path"], x["reason"], x["source"]) for x in self.status(s, "prod/shop")["findings"]}
        assert ("/prod/shop/app/checkout", "QueueBacklog", "check queue-backlog") in found
        assert ("/prod/shop", "CertificateExpiring", "check tls-expiry") in found
        assert ("/prod/shop/po/checkout-def", "CrashLoopBackOff", "bcome") in found

    def test_a_failing_check_is_reported_and_skipped(self, s: Any) -> None:
        data = self.status(s, "prod/shop")
        errors = {(e["check"], e["path"], e["error"]) for e in data["check_errors"]}
        assert ("broken", "/prod/shop/svc/checkout", "RuntimeError: boom") in errors
        assert ("careless", "/prod/shop/deploy/checkout",
                "health must be 'warn' or 'bad', not 'fine'") in errors
        out = s.run("status prod/shop")
        assert "Check broken failed at /prod/shop/svc/checkout: RuntimeError: boom" in out
        assert "QueueBacklog" in out
        assert "checks: queue-backlog, tls-expiry, broken, careless" in out

    def test_checks_run_only_within_what_status_looks_at(self, s: Any) -> None:
        sources = {x["source"] for x in self.status(s, "prod/shop/app/checkout")["findings"]}
        assert "check queue-backlog" in sources and "check tls-expiry" not in sources
        assert {x["source"] for x in self.status(s, "prod/kong")["findings"]} == set()

    def test_a_selector_limits_where_a_check_runs(self, s: Any) -> None:
        found = {x["reason"] for x in self.status(s, "dev/shop")["findings"]}
        assert "QueueBacklog" in found and "CertificateExpiring" not in found

    def test_the_projects_ignore_applies_to_checks(self, project_dir: Path) -> None:
        from bcome.testing import PluginSession
        from tests.fakes import xp_namespace
        plugin_dir(project_dir, {"checks.py": CHECKS})
        (project_dir / "bcome" / "bcome-eks.yml").write_text("status:\n  ignore: [QueueBacklog]\n")
        s = PluginSession(project_dir, {"shop": xp_namespace(), "kong": [], "default": []})
        assert "QueueBacklog" not in {x["reason"] for x in self.status(s, "prod/shop")["findings"]}

    def test_a_check_name_can_only_be_used_once(self, project_dir: Path) -> None:
        from bcome.testing import PluginSession
        twice = "from bcome.plugins import check\n\n@check('x')\ndef a(ctx):\n    return []\n\n@check('x')\ndef b(ctx):\n    return []\n"
        plugin_dir(project_dir, {"twice.py": twice})
        s = PluginSession(project_dir, {"shop": [], "kong": [], "default": []})
        assert any("check 'x' is defined twice" in e for e in s.load_errors)

