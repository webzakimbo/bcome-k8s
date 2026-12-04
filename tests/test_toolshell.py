"""The tool shells: `k` and `helm` with no arguments open a prompt for kubectl or helm command lines."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from bcome.errors import AuthError
from bcome.shell import ToolCompleter, tool_prompt_fragments, tool_toolbar_fragments
from bcome.toolshell import HELM, KUBECTL, changes_cluster, helm_changes, kubectl_candidates, run_tool_shell, split_pipe
from tests.fakes import cluster_backend
from tests.test_session import Harness


class Typed(Harness):
    out = ""  # what the kubectl shell printed


def shell(project_dir: Path, *lines: str, at: str = "dev/shop", terminal: bool = False) -> Typed:
    """Enter the kubectl shell at a path and type `lines`; Ctrl-D follows the last one."""
    h = Typed(project_dir, cluster_backend(), answers=list(lines), terminal=terminal)
    h.run(f"cd {at}")
    h.out = h.run("k")
    return h


def kubectl_calls(h: Harness) -> list[tuple[list[str], str | None]]:
    return h.backend.interactive_calls


class TestSplitPipe:
    def test_no_pipe(self) -> None:
        assert split_pipe("get pods -o wide") == ("get pods -o wide", None)

    def test_first_unquoted_pipe_splits(self) -> None:
        assert split_pipe("get pods | grep api | wc -l") == ("get pods ", " grep api | wc -l")

    def test_quoted_and_escaped_pipes_stay(self) -> None:
        assert split_pipe("get pods -l 'a|b'") == ("get pods -l 'a|b'", None)
        assert split_pipe('get pods -l "a|b" | cat') == ('get pods -l "a|b" ', " cat")
        assert split_pipe(r"get a\|b") == (r"get a\|b", None)
        assert split_pipe(r'get "a\"|b"') == (r'get "a\"|b"', None)


class TestChangesCluster:
    @pytest.mark.parametrize("line", [
        "get pods", "describe deploy/x", "logs -f x", "top pods", "explain pod", "api-resources",
        "rollout status deploy/x", "rollout history deploy/x", "auth can-i delete pods", "exec -it x -- sh",
        "port-forward svc/x 8080", "config view", "version", "-n kube-system get pods", "--namespace other get po",
        "diff -f x.yaml", "wait --for=condition=Ready pod/x", "cp x:/tmp/a .", "--help", "",
    ])
    def test_reads_and_interaction(self, line: str) -> None:
        assert changes_cluster(line.split()) is False

    @pytest.mark.parametrize("line", [
        "delete pod x", "apply -f x.yaml", "edit deploy/x", "scale deploy/x --replicas 0", "rollout restart deploy/x",
        "rollout undo deploy/x", "rollout", "patch svc x -p {}", "label pod x a=b", "run tmp --image busybox",
        "debug x --image busybox", "drain node-1", "-n kube-system delete pod x", "auth reconcile -f x.yaml",
        "some-plugin do-things", "create job x --image y", "delete pod x --dry-run=none",
    ])
    def test_changes_and_anything_unknown(self, line: str) -> None:
        assert changes_cluster(line.split()) is True

    @pytest.mark.parametrize("line", ["delete pod x --dry-run=client", "apply -f x --dry-run", "delete --help",
                                      "scale -h"])
    def test_dry_runs_and_help_change_nothing(self, line: str) -> None:
        assert changes_cluster(line.split()) is False


class TestEnteringAndLeaving:
    def test_k_without_arguments_opens_the_shell_and_lines_go_to_kubectl(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods -o wide", "top pods", "\\q", "get never")
        assert kubectl_calls(h) == [(["get", "pods", "-o", "wide"], "shop"), (["top", "pods"], "shop")]
        assert h.cwd == "/dev/shop"

    def test_scope_is_the_namespace_from_anywhere_inside_it(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods", at="dev/shop/deploy/checkout/checkout-abc/app")
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_scope_at_a_cluster_has_no_namespace(self, project_dir: Path) -> None:
        h = shell(project_dir, "get nodes", at="dev")
        assert kubectl_calls(h) == [(["get", "nodes"], None)]

    def test_does_not_apply_outside_a_cluster(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get pods"])
        assert "doesn't apply" in h.run("k")
        assert kubectl_calls(h) == []

    def test_ctrl_d_leaves(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods")
        assert h.session.run_line("ls") is True

    @pytest.mark.parametrize("word", ["exit", "quit", "\\q", "\\exit", "\\quit"])
    def test_exit_words_leave_the_shell_but_not_bcome(self, project_dir: Path, word: str) -> None:
        h = Harness(project_dir, cluster_backend(), answers=[word, "get never"])
        h.run("cd dev/shop")
        assert h.session.run_line("k") is True
        assert kubectl_calls(h) == []

    def test_ctrl_c_at_the_prompt_clears_the_line(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        events: list[object] = [KeyboardInterrupt(), "get pods", EOFError()]

        def read_line() -> str:
            event = events.pop(0)
            if isinstance(event, BaseException):
                raise event
            return str(event)
        run_tool_shell(h.session, KUBECTL, read_line=read_line)
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_kubectl_alias(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get pods"])
        h.run("cd dev/shop")
        h.run("kubectl")
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_banner_names_the_scope_at_a_terminal(self, project_dir: Path) -> None:
        h = shell(project_dir, at="dev/shop/deploy", terminal=True)
        assert "kubectl" in h.out and "/dev/shop" in h.out
        assert "namespace shop" in h.out and "demo-dev-cluster" in h.out
        assert "\\q" in h.out and "\\?" in h.out

    def test_banner_at_a_cluster_says_there_is_no_namespace(self, project_dir: Path) -> None:
        h = shell(project_dir, at="dev", terminal=True)
        assert "no namespace" in h.out

    def test_banner_in_a_protected_environment_warns(self, project_dir: Path) -> None:
        h = shell(project_dir, at="prod/shop", terminal=True)
        assert "confirmation" in h.out

    def test_no_banner_when_output_is_piped(self, project_dir: Path) -> None:
        h = shell(project_dir)
        assert h.out == ""

    def test_a_person_at_a_terminal_gets_the_full_prompt(self, project_dir: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
        lines = iter(["get pods", "\\q"])
        monkeypatch.setattr("bcome.shell.tool_reader", lambda session, tool: lambda: next(lines))
        h = Harness(project_dir, cluster_backend())
        h.session.interactive = True
        h.run("cd dev/shop")
        h.run("k")
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]
        assert h.prompts == []


class TestLines:
    def test_blank_lines_and_comments_do_nothing(self, project_dir: Path) -> None:
        h = shell(project_dir, "", "   ", "# a note", "get pods")
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_a_hash_inside_a_command_is_not_a_comment(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods -l note=a#b")
        assert kubectl_calls(h) == [(["get", "pods", "-l", "note=a#b"], "shop")]

    def test_a_leading_kubectl_or_k_is_dropped(self, project_dir: Path) -> None:
        h = shell(project_dir, "kubectl get pods", "k get svc", "kubectl")
        assert [c[0] for c in kubectl_calls(h)] == [["get", "pods"], ["get", "svc"]]

    def test_quoting_is_kept(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods -l 'app in (a, b)' -o jsonpath='{.items[*].metadata.name}'")
        assert kubectl_calls(h)[0][0] == ["get", "pods", "-l", "app in (a, b)", "-o",
                                          "jsonpath={.items[*].metadata.name}"]

    def test_flags_first_and_double_dash_pass_through(self, project_dir: Path) -> None:
        h = shell(project_dir, "-n kube-system get pods", "exec checkout-abc -- ls -la /tmp")
        assert [c[0] for c in kubectl_calls(h)] == [
            ["-n", "kube-system", "get", "pods"], ["exec", "checkout-abc", "--", "ls", "-la", "/tmp"]]

    def test_unbalanced_quotes_are_reported_and_the_shell_continues(self, project_dir: Path) -> None:
        h = shell(project_dir, 'get "pods', "get svc")
        assert "No closing quotation" in h.out
        assert [c[0] for c in kubectl_calls(h)] == [["get", "svc"]]

    def test_non_zero_exit_is_reported(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get nope"])
        h.backend.exit_code = 3
        h.run("cd dev/shop")
        assert "kubectl exited with status 3" in h.run("k")
        assert h.session.last_exit == 3

    def test_a_bcome_command_typed_by_mistake_gets_a_hint(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["ls", "describe pod x"])
        h.backend.exit_code = 1
        h.run("cd dev/shop")
        out = h.run("k")
        assert "\\ls" in out
        assert "\\describe" not in out  # describe is a kubectl verb too

    def test_backend_errors_are_shown_and_the_shell_continues(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get pods", "get svc"])
        h.run("cd dev/shop")
        real = h.backend.interactive
        failures = [AuthError("token expired", hint="Run 'login'.")]

        def interactive(args: list[str], namespace: str | None = None) -> int:
            if failures:
                raise failures.pop()
            return real(args, namespace)
        h.backend.interactive = interactive  # type: ignore[method-assign]
        out = h.run("k")
        assert "✗ token expired" in out and "\\r" in out
        assert kubectl_calls(h) == [(["get", "svc"], "shop")]


class TestPipes:
    def test_output_is_piped_through_a_local_command(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods -o name | grep check | wc -l")
        assert h.backend.piped_calls == [(["get", "pods", "-o", "name"], "grep check | wc -l", "shop")]
        assert kubectl_calls(h) == []

    def test_pipeline_failure_sets_the_status_without_blaming_kubectl(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get pods | grep nothing"])
        h.backend.pipe_exit_code = 1
        h.run("cd dev/shop")
        assert "kubectl exited" not in h.run("k")
        assert h.session.last_exit == 1

    def test_kubectl_failure_in_a_pipeline_is_reported(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["get nope | cat"])
        h.backend.exit_code = 1
        h.run("cd dev/shop")
        assert "kubectl exited with status 1" in h.run("k")

    def test_nothing_on_either_side_of_the_pipe(self, project_dir: Path) -> None:
        h = shell(project_dir, "| grep x", "get pods |")
        assert h.out.count("✗") == 2
        assert h.backend.piped_calls == []


class TestMetaCommands:
    def test_help(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\?")
        for text in ("\\q", "\\r", "\\cd", "|", "namespace shop"):
            assert text in h.out

    def test_reauthenticate(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\r")
        assert h.backend.logins == 1

    def test_bcome_commands_run_behind_a_backslash(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\ls deploy")
        assert "checkout" in h.out
        assert kubectl_calls(h) == []

    def test_cd_moves_the_scope(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods", "\\cd ../kong", "get pods", "\\cd /prod/shop", "get pods")
        assert kubectl_calls(h) == [(["get", "pods"], "shop"), (["get", "pods"], "kong"), (["get", "pods"], "shop")]
        assert h.cwd == "/prod/shop"

    def test_leaving_the_cluster_closes_the_shell(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\cd /", "get never")
        assert kubectl_calls(h) == []
        assert h.cwd == "/"
        assert "closed" in h.out

    def test_no_shell_inside_the_shell(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\k", "\\kubectl get pods", "get svc")
        assert h.out.count("already in the kubectl shell") == 2
        assert [c[0] for c in kubectl_calls(h)] == [["get", "svc"]]

    def test_errors_in_bcome_commands_keep_the_shell_open(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\cd nowhere", "\\nope", '\\ls "x', "\\", "get pods")
        assert "No 'nowhere' in /dev/shop" in h.out
        assert "Unknown command 'nope'" in h.out
        assert "No closing quotation" in h.out
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]


class TestFreshAfterChanges:
    def test_a_change_made_in_the_shell_shows_in_bcome_straight_away(self, project_dir: Path) -> None:
        h = Typed(project_dir, cluster_backend(), answers=["get pods", "\\ls po", "delete pod checkout-abc", "\\ls po"])
        h.run("cd dev/shop")
        h.run("ls po")
        fetched = len(h.backend.calls)
        gone = [i for i in h.backend.namespaces["shop"] if i["metadata"]["name"] != "checkout-abc"]
        real = h.backend.interactive

        def interactive(args: list[str], namespace: str | None = None) -> int:
            if args[0] == "delete":
                h.backend.namespaces["shop"] = gone
            return real(args, namespace)
        h.backend.interactive = interactive  # type: ignore[method-assign]
        out = h.run("k")
        before, after = out.split("checkout-def", 1)
        assert "checkout-abc" in before and "checkout-abc" not in after
        assert len(h.backend.calls) == fetched + 1

    def test_helm_release_changes_count_too(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        h.run("ls")
        fetched = len(h.backend.calls)
        h.run("helm status api")
        h.run("ls")
        assert len(h.backend.calls) == fetched
        h.run("helm upgrade api repo/chart")
        h.run("ls")
        assert len(h.backend.calls) > fetched


class TestProtectedEnvironments:
    def test_changes_need_the_environment_name(self, project_dir: Path) -> None:
        h = shell(project_dir, "delete pod checkout-abc", "prod", at="prod/shop")
        assert "'kubectl delete pod checkout-abc' in PROTECTED environment 'prod'" in h.prompts[1]
        assert kubectl_calls(h) == [(["delete", "pod", "checkout-abc"], "shop")]

    def test_wrong_answer_runs_nothing_and_the_shell_continues(self, project_dir: Path) -> None:
        h = shell(project_dir, "delete pod checkout-abc", "yes", "get pods", at="prod/shop")
        assert "Not confirmed" in h.out
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_reads_are_not_questioned(self, project_dir: Path) -> None:
        h = shell(project_dir, "get pods", "logs checkout-abc", at="prod/shop")
        assert len(kubectl_calls(h)) == 2
        assert not any("PROTECTED" in p for p in h.prompts)

    def test_piped_changes_are_questioned_too(self, project_dir: Path) -> None:
        h = shell(project_dir, "delete pod x | cat", "no", at="prod/shop")
        assert h.backend.piped_calls == []

    def test_unprotected_environments_do_not_ask(self, project_dir: Path) -> None:
        h = shell(project_dir, "delete pod checkout-abc")
        assert kubectl_calls(h) == [(["delete", "pod", "checkout-abc"], "shop")]


class TestOneCommand:
    def test_arguments_reach_kubectl_untouched(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        h.run("k -n kube-system get pods")
        h.run("k exec checkout-abc -- ls -la /tmp")
        h.run("k -- get pods")
        assert [c[0] for c in kubectl_calls(h)] == [
            ["-n", "kube-system", "get", "pods"],
            ["exec", "checkout-abc", "--", "ls", "-la", "/tmp"],
            ["get", "pods"],
        ]

    def test_changes_in_a_protected_environment_ask_first(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["nope"])
        h.run("cd prod/shop")
        assert "Not confirmed" in h.run("k delete pod checkout-abc")
        assert kubectl_calls(h) == []
        h.run("k get pods")
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_help_explains_both_forms(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        out = h.run("help k")
        assert "usage: k [ARGS...]" in out
        assert "shell" in out and "kubectl" in out


class TestPromptAndToolbar:
    def test_prompt_shows_environment_namespace_and_mode(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop/deploy/checkout")
        assert tool_prompt_fragments(h.session, KUBECTL) == [
            ("class:env", "dev"), ("class:path", " shop"), ("class:subshell", " kubectl"), ("class:arrow", " ❯ ")]

    def test_prompt_at_a_protected_cluster_after_a_failure(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd prod")
        h.run("nope")
        assert tool_prompt_fragments(h.session, KUBECTL) == [
            ("class:env-protected", "prod ⚠"), ("class:subshell", " kubectl"), ("class:env-protected", " ✗"),
            ("class:arrow", " ❯ ")]

    def test_toolbar_says_how_to_get_help_and_out(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        text = "".join(t for _, t in tool_toolbar_fragments(h.session, KUBECTL))
        assert "kubectl" in text and "\\?" in text and "\\q" in text and "Tab" in text


class TestCompletion:
    @pytest.fixture
    def h(self, project_dir: Path) -> Harness:
        harness = Harness(project_dir, cluster_backend())
        harness.run("cd dev/shop")
        return harness

    @staticmethod
    def complete(h: Harness, text: str) -> list[str]:
        completer = ToolCompleter(h.session, KUBECTL)
        return [c.text for c in completer.get_completions(Document(text), CompleteEvent())]

    def test_verbs_first(self, h: Harness) -> None:
        assert {"get", "describe", "logs", "rollout"} <= set(self.complete(h, ""))
        assert self.complete(h, "ge") == ["get"]
        assert self.complete(h, "kubectl de") == ["debug", "delete", "describe"]

    def test_kinds_after_a_verb_put_what_is_here_first(self, h: Harness) -> None:
        offered = self.complete(h, "get ")
        assert offered[:3] == ["po", "deploy", "svc"]
        assert "sts" in offered and "ns" in offered
        assert self.complete(h, "get dep") == ["deploy", "deployments"]

    def test_names_after_a_kind(self, h: Harness) -> None:
        assert self.complete(h, "get po checkout-a") == ["checkout-abc"]
        assert self.complete(h, "describe pods checkout-abc check") == ["checkout-def"]
        assert self.complete(h, "get kongplugin ") == []  # an unopened custom kind is not fetched for completion

    def test_kind_slash_name(self, h: Harness) -> None:
        assert self.complete(h, "describe deploy/ch") == ["deploy/checkout"]
        assert self.complete(h, "logs deploy/") == ["deploy/checkout"]

    def test_pods_for_pod_verbs(self, h: Harness) -> None:
        assert self.complete(h, "logs checkout-d") == ["checkout-def"]
        assert self.complete(h, "exec -it checkout-a") == ["checkout-abc"]

    def test_rollout(self, h: Harness) -> None:
        assert self.complete(h, "rollout st") == ["status"]
        assert self.complete(h, "rollout status de") == ["deploy", "deployments"]
        assert self.complete(h, "rollout status deploy ") == ["checkout"]

    def test_nothing_after_several_kinds_a_kind_slash_name_or_a_double_dash(self, h: Harness) -> None:
        assert self.complete(h, "get po,svc ") == []
        assert self.complete(h, "get deploy/checkout ") == []
        assert self.complete(h, "exec checkout-abc -- l") == []

    def test_nothing_for_flags_their_values_pipes_or_unknown_verbs(self, h: Harness) -> None:
        assert self.complete(h, "get -") == []
        assert self.complete(h, "get pods -o ") == []
        assert self.complete(h, "get pods | gr") == []
        assert self.complete(h, "version ") == []
        assert self.complete(h, 'get "po') == []

    def test_backslash_completes_bcome_commands_and_paths(self, h: Harness) -> None:
        assert self.complete(h, "\\l") == ["login", "logs", "ls"]
        assert self.complete(h, "\\cd ../k") == ["../kong/"]

    def test_cluster_level_offers_kinds_but_no_names(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev")
        assert "ns" in self.complete(h, "get ")
        assert self.complete(h, "get po ") == []

    def test_an_unreachable_cluster_gives_nothing(self, h: Harness) -> None:
        def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise AuthError("expired")
        h.backend.get_json = boom  # type: ignore[method-assign]
        assert self.complete(h, "get po ") == []
        assert self.complete(h, "get p") == ["po", "pods", "pvc", "persistentvolumeclaims"]
        assert kubectl_candidates(h.session, [], "ge") == ["get"]


class TestReader:
    def test_each_tool_shell_keeps_its_own_history(self, project_dir: Path, tmp_path: Path) -> None:
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        from bcome.shell import HISTORY_PATH, tool_history_path, tool_reader
        paths = {HISTORY_PATH, tool_history_path(KUBECTL), tool_history_path(HELM)}
        assert len(paths) == 3 and {p.parent for p in paths} == {HISTORY_PATH.parent}
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        history = tmp_path / "cache" / "kubectl-history"
        with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
            typed.send_text("get pods\n")
            assert tool_reader(h.session, KUBECTL, history)() == "get pods"
        assert "get pods" in history.read_text()


def helm_calls(h: Harness) -> list[tuple[list[str], str | None, str | None]]:
    return h.backend.helm_calls


def helm_shell(project_dir: Path, *lines: str, at: str = "dev/shop", terminal: bool = False) -> Typed:
    h = Typed(project_dir, cluster_backend(), answers=list(lines), terminal=terminal)
    h.run(f"cd {at}")
    h.out = h.run("helm")
    return h


class TestHelmChanges:
    @pytest.mark.parametrize("line", [
        "list", "ls -A", "status api", "get values api", "history api", "show values repo/chart", "template x .",
        "lint .", "repo update", "search repo nginx", "version", "diff upgrade api repo/chart", "-n other ls",
        "--kube-context x list", "pull repo/chart", "dependency build", "env", "", "--help",
        "upgrade --install api repo/chart --dry-run", "install api repo/chart --dry-run=server", "uninstall -h",
    ])
    def test_reads_local_work_and_dry_runs(self, line: str) -> None:
        assert helm_changes(line.split()) is False

    @pytest.mark.parametrize("line", [
        "install api repo/chart", "upgrade --install api repo/chart -f values.yaml", "uninstall api", "delete api",
        "rollback api 3", "test api", "-n other upgrade api repo/chart", "secrets upgrade api repo/chart",
        "upgrade api repo/chart --dry-run=none",
    ])
    def test_releases_changing_and_anything_unknown(self, line: str) -> None:
        assert helm_changes(line.split()) is True


class TestHelm:
    def test_one_command(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        h.run("helm ls --all")
        h.run("helm -n kong get values gateway")
        assert helm_calls(h) == [(["ls", "--all"], "shop", None), (["-n", "kong", "get", "values", "gateway"], "shop", None)]
        assert kubectl_calls(h) == []

    def test_does_not_apply_outside_a_cluster(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        assert "doesn't apply" in h.run("helm ls")

    def test_the_shell_sends_lines_to_helm_in_the_namespace(self, project_dir: Path) -> None:
        h = helm_shell(project_dir, "list", "helm status api", "get values api | grep image", "\\q", "never")
        assert helm_calls(h) == [(["list"], "shop", None), (["status", "api"], "shop", None),
                                 (["get", "values", "api"], "shop", "grep image")]

    def test_at_a_cluster_there_is_no_namespace(self, project_dir: Path) -> None:
        h = helm_shell(project_dir, "list -A", at="dev", terminal=True)
        assert helm_calls(h) == [(["list", "-A"], None, None)]
        assert "helm" in h.out and "no namespace" in h.out and "helm uses 'default'" in h.out

    def test_banner_and_help_name_helm(self, project_dir: Path) -> None:
        h = helm_shell(project_dir, "\\?", terminal=True)
        assert "Each line runs as helm in namespace shop of demo-dev-cluster" in h.out
        assert "any helm command, without typing helm" in h.out
        assert "kubectl" not in h.out

    def test_non_zero_exit_names_helm(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["status nope"])
        h.backend.exit_code = 1
        h.run("cd dev/shop")
        assert "helm exited with status 1" in h.run("helm")

    def test_protected_environments_confirm_release_changes(self, project_dir: Path) -> None:
        h = helm_shell(project_dir, "list", "upgrade --install api repo/chart", "no", "uninstall api", "prod",
                       at="prod/shop")
        assert "'helm upgrade --install api repo/chart' in PROTECTED environment 'prod'" in "".join(h.prompts)
        assert helm_calls(h) == [(["list"], "shop", None), (["uninstall", "api"], "shop", None)]
        assert "Not confirmed" in h.out

    def test_one_shell_at_a_time(self, project_dir: Path) -> None:
        h = helm_shell(project_dir, "\\helm", "\\helm ls", "\\k", "\\k get pods", "list")
        assert h.out.count("already in the helm shell") == 2
        assert "Leave this shell first" in h.out
        assert helm_calls(h) == [(["list"], "shop", None)]
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_helm_one_command_from_the_kubectl_shell(self, project_dir: Path) -> None:
        h = shell(project_dir, "\\helm ls", "\\helm", "get pods")
        assert helm_calls(h) == [(["ls"], "shop", None)]
        assert "Leave this shell first" in h.out
        assert kubectl_calls(h) == [(["get", "pods"], "shop")]

    def test_a_bcome_command_typed_by_mistake_gets_a_hint_but_helm_words_do_not(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend(), answers=["tree", "ls"])
        h.backend.exit_code = 1
        h.run("cd dev/shop")
        out = h.run("helm")
        assert "\\tree" in out and "\\ls" not in out  # ls is helm's own

    def test_prompt_and_toolbar(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop/deploy")
        assert tool_prompt_fragments(h.session, HELM) == [
            ("class:env", "dev"), ("class:path", " shop"), ("class:subshell", " helm"), ("class:arrow", " ❯ ")]
        assert "helm shell" in "".join(t for _, t in tool_toolbar_fragments(h.session, HELM))

    def test_completion_of_commands_and_subcommands(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        completer = ToolCompleter(h.session, HELM)

        def complete(text: str) -> list[str]:
            return [c.text for c in completer.get_completions(Document(text), CompleteEvent())]
        assert complete("up") == ["upgrade"]
        assert complete("helm st") == ["status"]
        assert complete("get v") == ["values"]
        assert complete("repo ") == ["add", "index", "list", "remove", "update"]
        assert complete("status ") == [] and complete("get values ") == [] and complete("list -") == []
        assert complete("\\l") == ["login", "logs", "ls"]

    def test_help_for_the_command(self, project_dir: Path) -> None:
        h = Harness(project_dir, cluster_backend())
        h.run("cd dev/shop")
        out = h.run("help helm")
        assert "usage: helm [ARGS...]" in out and "shell" in out


class TestWantsTerminal:
    """In `ui`'s kubectl pane, a line that needs a TTY steps aside; the rest run in the pane (D57)."""

    @pytest.mark.parametrize("line", ["exec -it checkout-abc -- sh", "exec -ti p -- sh", "exec --stdin --tty p -- sh",
                                      "edit deploy/checkout", "attach p", "run debug --image busybox -it",
                                      "debug -it p --image busybox", "exec --tty=true -i p -- sh"])
    def test_needs_it(self, line: str) -> None:
        from bcome.toolshell import KUBECTL
        assert KUBECTL.wants_terminal(line.split())

    @pytest.mark.parametrize("line", ["get pods", "logs -f p", "exec p -- ls -i", "get pods -w", "describe po/x",
                                      "port-forward svc/checkout 8080:80", ""])
    def test_runs_in_the_pane(self, line: str) -> None:
        from bcome.toolshell import HELM, KUBECTL
        assert not KUBECTL.wants_terminal(line.split()) and not HELM.wants_terminal(line.split())
