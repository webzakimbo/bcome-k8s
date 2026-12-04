"""`workon`: a selection of paths that commands with no path of their own act on."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bcome.errors import AuthError, BcomeError
from bcome.selection import absolute, covers, resolve_many
from bcome.shell import prompt_fragments, toolbar_fragments
from tests.fakes import FakeBackend, cluster_backend
from tests.test_session import Harness


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


def harness(project_dir: Path, *answers: str) -> Harness:
    return Harness(project_dir, cluster_backend(), answers=list(answers))


class TestPatterns:
    def test_relative_patterns_become_absolute(self) -> None:
        assert absolute("/dev/shop", "deploy/x") == "/dev/shop/deploy/x"
        assert absolute("/dev/shop", "../kong/app/*") == "/dev/kong/app/*"
        assert absolute("/dev/shop", "/prod/shop/./po") == "/prod/shop/po"
        assert absolute("/", "dev") == "/dev"
        assert absolute("/dev", "..") == "/"

    def test_resolve_expands_globs_one_segment_at_a_time(self, h: Harness) -> None:
        nodes, problems = resolve_many(h.session.root, ["/*/shop/deploy/checkout", "/dev/shop/po/checkout-*"])
        assert [n.path for n in nodes] == [
            "/dev/shop/deploy/checkout", "/prod/shop/deploy/checkout",
            "/dev/shop/po/checkout-abc", "/dev/shop/po/checkout-def",
        ]
        assert problems == []

    def test_duplicates_are_kept_once(self, h: Harness) -> None:
        nodes, _ = resolve_many(h.session.root, ["/dev/shop/app/*", "/dev/shop/app/checkout"])
        assert [n.path for n in nodes] == ["/dev/shop/app/checkout"]

    def test_a_cluster_that_cannot_be_reached_is_a_problem_not_a_stop(self, project_dir: Path) -> None:
        backends = {"dev": cluster_backend(), "prod": cluster_backend()}

        def expired(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise AuthError("token expired")
        backends["prod"].get_json = expired  # type: ignore[method-assign]
        from bcome.config import load_project
        from bcome.tree import build_tree
        root = build_tree(load_project(project_dir), backend_factory=lambda c: backends[c.name])
        nodes, problems = resolve_many(root, ["/*/shop"])
        assert [n.path for n in nodes] == ["/dev/shop"]
        ((where, error),) = problems
        assert where == "/prod" and isinstance(error, BcomeError)

    def test_covers_says_how_a_path_relates_to_the_selection(self) -> None:
        patterns = ["/dev/shop/app/check*", "/prod/shop/deploy/x"]
        assert covers(patterns, "/dev/shop/app/checkout") == "selected"
        assert covers(patterns, "/dev/shop/app/checkout/po/p") == "below"
        assert covers(patterns, "/dev/shop") == "above"
        assert covers(patterns, "/") == "above"
        assert covers(patterns, "/dev/kong") is None
        assert covers([], "/dev") is None


class TestWorkon:
    def test_set_show_add_drop_clear(self, h: Harness) -> None:
        h.run("cd dev/shop")
        h.run("workon app/checkout")
        assert h.session.selection == ["/dev/shop/app/checkout"]
        out = h.run("workon")
        assert "/dev/shop/app/checkout" in out and "app" in out
        h.run("workon --add po/checkout-*")
        assert h.session.selection == ["/dev/shop/app/checkout", "/dev/shop/po/checkout-*"]
        assert "/dev/shop/po/checkout-abc" in h.run("workon")
        h.run("workon --drop app/checkout")
        assert h.session.selection == ["/dev/shop/po/checkout-*"]
        h.run("workon /prod/shop/deploy/checkout")
        assert h.session.selection == ["/prod/shop/deploy/checkout"]
        h.run("workon --clear")
        assert h.session.selection == []
        assert "Nothing selected" in h.run("workon")

    def test_a_pattern_that_matches_nothing_is_refused(self, h: Harness) -> None:
        out = h.run("workon /dev/shop/app/nope")
        assert "Nothing matches /dev/shop/app/nope" in out
        assert h.session.selection == []

    def test_dropping_what_is_not_selected(self, h: Harness) -> None:
        h.run("workon /dev/shop/app/checkout")
        out = h.run("workon --drop /dev/kong")
        assert "/dev/kong is not in the selection" in out and "/dev/shop/app/checkout" in out

    def test_options_need_paths_and_do_not_mix(self, h: Harness) -> None:
        assert "needs PATHS" in h.run("workon --add")
        assert "one of --add, --drop and --clear" in h.run("workon --add --clear x")
        assert "--clear takes no PATHS" in h.run("workon --clear x")

    def test_it_spans_environments(self, h: Harness) -> None:
        h.run("workon /*/shop/app/checkout")
        out = h.run("workon")
        assert "/dev/shop/app/checkout" in out and "/prod/shop/app/checkout" in out

    def test_prompt_toolbar_and_help_show_the_selection(self, h: Harness) -> None:
        h.run("cd dev/shop")
        h.run("workon /*/shop/app/checkout")
        assert ("class:selection", " [2 selected]") in prompt_fragments(h.session)
        assert "workon" in "".join(t for _, t in toolbar_fragments(h.session))
        assert "A selection is set" in h.run("help")
        h.run("workon --clear")
        assert not any(c == "class:selection" for c, _ in prompt_fragments(h.session))

    def test_completes_paths(self, h: Harness) -> None:
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        from bcome.shell import BcomeCompleter
        h.run("cd dev/shop")
        found = [c.text for c in BcomeCompleter(h.session).get_completions(Document("workon --add app/ch"),
                                                                           CompleteEvent())]
        assert found == ["app/checkout/"]
        found = [c.text for c in BcomeCompleter(h.session).get_completions(Document("workon app/checkout de"),
                                                                           CompleteEvent())]
        assert found == ["deploy/"]


class TestNavigationStaysInside:
    def test_cd_refuses_to_leave_the_selection(self, h: Harness) -> None:
        h.run("workon /dev/shop/app/checkout")
        out = h.run("cd /dev/kong")
        assert "/dev/kong is outside the selection" in out and "workon --add" in out
        assert h.cwd == "/"

    def test_above_and_below_are_allowed(self, h: Harness) -> None:
        h.run("workon /dev/shop/app/checkout")
        for path in ("/dev", "/dev/shop", "/dev/shop/app/checkout", "/dev/shop/app/checkout/deploy", "/"):
            h.run(f"cd {path}")
            assert h.cwd == path

    def test_typing_a_path_and_go_obey_it_too(self, h: Harness) -> None:
        h.run("workon /dev/shop/app/checkout")
        assert "outside the selection" in h.run("/dev/kong")
        assert "outside the selection" in h.run("go kong")

    def test_ls_and_tree_mark_the_selection_and_are_never_redirected(self, h: Harness) -> None:
        h.run("cd dev/shop")
        h.run("workon po/checkout-abc")
        out = h.run("ls po")
        assert "● checkout-abc" in out and "● checkout-def" not in out
        assert "○ po" in h.run("ls")
        assert "● checkout-abc" in h.run("tree po")
        assert h.backend.interactive_calls == []


class TestEachTarget:
    def test_a_command_with_no_path_runs_on_each_selected_target(self, h: Harness) -> None:
        h.run("workon /*/shop/svc/checkout")
        h.backend.text_result = "Name: checkout"
        out = h.run("describe")
        assert h.backend.text_calls == [(["describe", "services", "checkout"], "shop")] * 2
        assert "/dev/shop/svc/checkout" in out and "/prod/shop/svc/checkout" in out

    def test_an_explicit_path_wins(self, h: Harness) -> None:
        h.run("workon /*/shop/svc/checkout")
        h.run("describe /dev/shop/deploy/checkout")
        assert h.backend.text_calls == [(["describe", "deployments", "checkout"], "shop")]

    def test_targets_where_the_command_does_not_apply_are_skipped(self, h: Harness) -> None:
        h.run("workon /dev/shop/deploy/checkout /dev/shop/svc/checkout")
        out = h.run("restart")
        assert h.backend.interactive_calls == [(["rollout", "restart", "deployment/checkout"], "shop")]
        assert "skipped 1 target where 'restart' doesn't apply: /dev/shop/svc/checkout" in out

    def test_nothing_applies(self, h: Harness) -> None:
        h.run("workon /dev/shop/svc/checkout")
        assert "'restart' applies to none of the 1 selected target" in h.run("restart")

    def test_failures_are_summed_up_and_reads_carry_on(self, h: Harness) -> None:
        h.run("workon /dev/shop /dev/kong")
        h.backend.exit_code = 1
        out = h.run("k get pods")
        assert len(h.backend.interactive_calls) == 2
        assert "'k' failed on 2 of 2 targets: /dev/shop, /dev/kong" in out
        assert h.session.last_exit == 1

    def test_changes_stop_at_the_first_failure_unless_told_to_keep_going(self, h: Harness) -> None:
        h.backend.namespaces["kong"] = h.backend.namespaces["shop"]
        h.run("workon /dev/shop/deploy/checkout /dev/kong/deploy/checkout")
        h.backend.exit_code = 1
        out = h.run("restart")
        assert len(h.backend.interactive_calls) == 1
        assert "stopped after the first failure; 1 target not run: /dev/kong/deploy/checkout" in out
        assert "--keep-going" in out
        h.run("restart --keep-going")
        assert len(h.backend.interactive_calls) == 3

    def test_keep_going_is_only_for_a_selection(self, h: Harness) -> None:
        assert "unrecognized arguments: --keep-going" in h.run("restart /dev/shop/deploy/checkout --keep-going")

    def test_one_target_has_no_heading_or_summary(self, h: Harness) -> None:
        h.run("workon /dev/shop/svc/checkout")
        h.backend.text_result = "Name: x"
        assert h.run("describe").strip() == "Name: x"

    def test_k_and_helm_run_once_for_each_selected_namespace(self, h: Harness) -> None:
        h.run("workon /dev/shop/app/checkout /dev/shop/deploy/checkout /prod/shop/svc/checkout")
        h.run("k get pods")
        h.run("helm ls")
        assert h.backend.interactive_calls == [(["get", "pods"], "shop")] * 2
        assert [c[1] for c in h.backend.helm_calls] == ["shop", "shop"]

    def test_login_runs_once_for_each_selected_environment(self, h: Harness) -> None:
        h.run("workon /*/shop/app/checkout /dev/kong")
        h.run("login")
        assert h.backend.logins == 2

    def test_exec_runs_in_every_selected_container(self, h: Harness) -> None:
        h.run("workon /dev/shop/po/checkout-*/app")
        h.run("exec -- env")
        assert [c[0][:3] for c in h.backend.interactive_calls] == [
            ["exec", "-i", "checkout-abc"], ["exec", "-i", "checkout-def"]]

    def test_machine_output_needs_a_single_target(self, project_dir: Path) -> None:
        from tests import factories as f
        h2 = Harness(project_dir, FakeBackend({"shop": [f.item("Secret", "a", data={}), f.item("Secret", "b", data={})]}))
        h2.run("workon /dev/shop/secret/*")
        assert "-o needs a single target" in h2.run("decode -o json")

    def test_cluster_problems_are_reported_and_the_rest_runs(self, project_dir: Path) -> None:
        backends = {"dev": cluster_backend(), "prod": cluster_backend()}
        from bcome.config import load_project
        from bcome.session import Session
        from bcome.tree import build_tree
        from bcome.commands.builtin import build_table
        import io
        from bcome.ui.theme import make_console
        buf = io.StringIO()
        root = build_tree(load_project(project_dir), backend_factory=lambda c: backends[c.name])
        session = Session(root, make_console(file=buf, force_terminal=False, width=160), build_table())
        session.run_line("workon /*/shop/svc/checkout")

        def expired(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise AuthError("token expired", hint="Run 'login'.")
        backends["prod"].get_json = expired  # type: ignore[method-assign]
        root.reload()
        session.run_line("describe")
        assert backends["dev"].text_calls and not backends["prod"].text_calls
        assert "token expired" in buf.getvalue()
        assert session.last_exit == 1


class TestConfirmation:
    def test_every_protected_environment_is_confirmed_before_anything_runs(self, project_dir: Path) -> None:
        h2 = harness(project_dir, "prod")
        h2.run("workon /*/shop/deploy/checkout")
        out = h2.run("restart")
        assert len(h2.prompts) == 1 and "'restart' on 1 target in PROTECTED environment 'prod'" in h2.prompts[0]
        assert [c[0] for c in h2.backend.interactive_calls] == [["rollout", "restart", "deployment/checkout"]] * 2
        assert "/dev/shop/deploy/checkout" in out and out.index("/dev/shop") < out.index("/prod/shop")

    def test_a_wrong_answer_runs_nothing_at_all(self, project_dir: Path) -> None:
        h2 = harness(project_dir, "no")
        h2.run("workon /*/shop/deploy/checkout")
        assert "Not confirmed" in h2.run("restart")
        assert h2.backend.interactive_calls == []

    def test_kubectl_changes_are_confirmed_once_and_reads_not_at_all(self, project_dir: Path) -> None:
        h2 = harness(project_dir, "prod")
        h2.run("workon /prod/shop /prod/kong")
        h2.run("k get pods")
        assert h2.prompts == []
        h2.run("k delete pod x")
        assert len(h2.prompts) == 1
        assert [c[1] for c in h2.backend.interactive_calls[-2:]] == ["shop", "kong"]


class TestTogether:
    def test_logs_of_every_selected_target_in_one_stream(self, h: Harness) -> None:
        h.backend.stream_lines = {"pod/checkout-abc": ["hello"]}
        h.run("workon /dev/shop/deploy/checkout /prod/shop/po/checkout-abc/app")
        out = h.run("logs")
        assert len(h.backend.stream_calls) == 2  # one batch for each cluster, run at the same time
        targets = sorted(args[1] for call in h.backend.stream_calls for args in call[0])
        assert targets == ["pod/checkout-abc", "pod/checkout-abc", "pod/checkout-def"]
        assert "dev/shop/checkout-abc" in out and "prod/shop/checkout-abc" in out
        prod_call = next(call for call in h.backend.stream_calls if len(call[0]) == 1)
        assert prod_call[0][0][4:6] == ["-c", "app"]

    def test_several_namespaces_of_one_cluster_share_a_batch(self, h: Harness) -> None:
        h.backend.namespaces["kong"] = [p for p in h.backend.namespaces["shop"] if p["kind"] == "Pod"]
        h.backend.stream_lines = {"pod/checkout-abc": ["a"], "pod/checkout-def": ["d"]}
        h.run("workon /dev/shop/po/checkout-abc /dev/kong/po/checkout-def")
        out = h.run("logs")
        ((arg_lists, namespace),) = h.backend.stream_calls
        assert namespace is None
        assert [args[-2:] for args in arg_lists] == [["-n", "shop"], ["-n", "kong"]]
        assert "shop/checkout-abc" in out and "kong/checkout-def" in out

    def test_one_namespace_keeps_the_short_form(self, h: Harness) -> None:
        h.run("workon /dev/shop/po/checkout-abc /dev/shop/po/checkout-def")
        h.run("logs")
        ((arg_lists, namespace),) = h.backend.stream_calls
        assert namespace == "shop" and all("-n" not in args for args in arg_lists)

    def test_one_selected_workload_is_logged_as_without_a_selection(self, h: Harness) -> None:
        h.run("workon /dev/shop/job/nightly-123")
        h.run("logs")
        assert h.backend.interactive_calls[-1][0][:2] == ["logs", "job/nightly-123"]
        assert h.backend.stream_calls == []

    def test_a_selected_job_brings_its_finished_pods(self, h: Harness) -> None:
        h.run("workon /dev/shop/job/nightly-123 /dev/shop/deploy/checkout")
        h.run("logs")
        ((arg_lists, _),) = h.backend.stream_calls
        assert sorted(args[1] for args in arg_lists) == [
            "pod/checkout-abc", "pod/checkout-def", "pod/nightly-123-x"]

    def test_the_pod_limit_counts_every_target(self, h: Harness) -> None:
        h.run("workon /*/shop/deploy/checkout")
        assert "4 pods to show" in h.run("logs --max-pods 3")


class TestOnePlace:
    @pytest.mark.parametrize("line", ["shell", "k", "helm"])
    def test_refused_while_a_selection_is_set(self, h: Harness, line: str) -> None:
        h.run("cd dev/shop/po/checkout-abc")
        h.run("workon /*/shop/po/checkout-abc")
        out = h.run(line)
        assert "works on one place" in out and "workon --clear" in out
        assert h.backend.interactive_calls == [] and h.backend.helm_calls == []

    def test_an_explicit_path_still_works(self, h: Harness) -> None:
        h.run("workon /*/shop/po/checkout-abc")
        h.run("shell /dev/shop/po/checkout-abc")
        assert h.backend.interactive_calls[-1][0][:3] == ["exec", "-it", "checkout-abc"]


class TestTunnelOnASelection:
    def test_one_tunnel_per_selected_pod_across_environments(self, h: Harness) -> None:
        h.run("workon /*/shop/po/checkout-abc")
        h.run("tunnel 9000:8080")
        assert [(args[2], ns) for args, ns in h.spawned] == [("9000:8080", "shop"), ("9001:8080", "shop")]
        assert len({id(p) for p in h.procs}) == 2


class TestHelp:
    def test_help_command_says_how_the_selection_is_used(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert "with a selection: runs on each selected target in turn" in h.run("help describe")
        assert "with a selection: runs on all selected targets at once" in h.run("help logs")
        assert "with a selection: refused; give a path" in h.run("help shell")
        assert "with a selection: ignores it" in h.run("help ls")
        assert "once for each selected namespace" in h.run("help k")


class TestPlugins:
    def test_plugins_run_on_each_target_by_default_and_can_take_them_together(self, h: Harness) -> None:
        from bcome import plugins
        seen: list[Any] = []
        plugins._PENDING.clear()

        @plugins.command("each-one")
        def each_one(ctx: plugins.Ctx) -> None:
            seen.append(("each", ctx.node.path, [t.path for t in ctx.targets]))

        @plugins.command("all-at-once", many="together")
        def all_at_once(ctx: plugins.Ctx) -> None:
            seen.append(("together", [t.path for t in ctx.targets]))

        @plugins.command("per-env", per="cluster")
        def per_env(ctx: plugins.Ctx) -> None:
            seen.append(("cluster", ctx.node.path))
        for cmd in list(plugins._PENDING):
            h.session.table.register(cmd)
        plugins._PENDING.clear()
        h.run("workon /*/shop/svc/checkout")
        h.run("each-one")
        h.run("all-at-once")
        h.run("per-env")
        assert seen == [
            ("each", "/dev/shop/svc/checkout", ["/dev/shop/svc/checkout"]),
            ("each", "/prod/shop/svc/checkout", ["/prod/shop/svc/checkout"]),
            ("together", ["/dev/shop/svc/checkout", "/prod/shop/svc/checkout"]),
            ("cluster", "/dev"), ("cluster", "/prod"),
        ]

    def test_a_bad_many_or_per_is_refused_at_registration(self) -> None:
        from bcome import plugins
        with pytest.raises(ValueError, match="many"):
            plugins.command("x", many="sometimes")
        with pytest.raises(ValueError, match="per"):
            plugins.command("x", per="pod")

    def test_the_testing_session_can_set_a_selection(self, tmp_path: Path) -> None:
        from bcome.testing import PluginSession, service
        (tmp_path / "bcome").mkdir()
        (tmp_path / "bcome" / "networks.yml").write_text(
            "dev:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n  account_id: '111122223333'\n")
        s = PluginSession(tmp_path, {"store": [service("a"), service("b")]})
        s.workon("/dev/store/svc/*")
        assert s.session.selection == ["/dev/store/svc/*"]


class TestResolveInParallel:
    def test_the_same_nodes_and_problems_in_the_same_order(self, h: Harness) -> None:
        from bcome.selection import resolve_many
        patterns = ["/*/shop/po/*", "/*/kong", "/prod/shop/deploy/checkout"]
        one = resolve_many(h.session.root, patterns)
        many = resolve_many(h.session.root, patterns, workers=4)
        assert [n.path for n in one[0]] == [n.path for n in many[0]] and one[1] == many[1] == []

