from __future__ import annotations

from pathlib import Path

import pytest
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from bcome.shell import BcomeCompleter, prompt_fragments, run_shell, toolbar_fragments
from tests.test_session import Harness
from tests.fakes import cluster_backend


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


def completions(h: Harness, text: str) -> list[str]:
    completer = BcomeCompleter(h.session)
    return [c.text for c in completer.get_completions(Document(text), CompleteEvent())]


class TestPrompt:
    def test_root_prompt(self, h: Harness) -> None:
        assert prompt_fragments(h.session) == [("class:muted", "bcome"), ("class:arrow", " ❯ ")]

    def test_env_and_path(self, h: Harness) -> None:
        h.run("cd dev/shop/deploy")
        assert prompt_fragments(h.session) == [
            ("class:env", "dev"), ("class:path", " shop/deploy"), ("class:arrow", " ❯ ")]

    def test_protected_env_is_marked(self, h: Harness) -> None:
        h.run("cd prod")
        assert prompt_fragments(h.session)[0] == ("class:env-protected", "prod ⚠")

    def test_long_paths_are_shortened(self, h: Harness) -> None:
        h.run("cd dev/shop/deploy/checkout/checkout-abc")
        path = prompt_fragments(h.session)[1][1]
        assert path == " …/checkout/checkout-abc"

    def test_failed_last_command_shows_status(self, h: Harness) -> None:
        h.run("nope")
        assert prompt_fragments(h.session)[-2] == ("class:env-protected", " ✗")


class TestToolbar:
    def test_shows_location_type_and_hints(self, h: Harness) -> None:
        h.run("cd prod/shop/deploy/checkout")
        text = "".join(t for _, t in toolbar_fragments(h.session))
        assert "deploy" in text and "help" in text and "Tab" in text

    def test_shows_the_tunnels_held_and_any_down(self, h: Harness) -> None:
        h.session.holds_tunnels = True
        assert "tunnel" not in "".join(t for _, t in toolbar_fragments(h.session))
        h.run("tunnel prod/shop/svc/checkout 9000:8080")
        h.run("tunnel prod/shop/po/checkout-abc 9001:8080")
        assert "⇄ 2 tunnels" in "".join(t for _, t in toolbar_fragments(h.session))
        h.procs[0].exit_code = 1
        h.procs[1].exit_code = 1
        assert "1 down, 1 reconnecting" in "".join(t for _, t in toolbar_fragments(h.session))


class TestCompleter:
    def test_first_word_offers_commands_for_this_location_and_children(self, h: Harness) -> None:
        offered = completions(h, "")
        assert "ls" in offered and "prod/" in offered
        assert "restart" not in offered

    def test_command_prefix(self, h: Harness) -> None:
        assert completions(h, "tr") == ["tree"]

    def test_tunnels_completes_actions_then_the_tunnels_held(self, h: Harness) -> None:
        h.session.holds_tunnels = True
        h.run("tunnel prod/shop/svc/checkout 9000:8080")
        assert completions(h, "tunnels ") == ["stop", "restart"]
        assert completions(h, "tunnels stop ") == ["1", "all"]
        assert completions(h, "tunnels restart ") == ["1"]

    def test_path_argument(self, h: Harness) -> None:
        assert completions(h, "cd pr") == ["prod/"]
        assert completions(h, "ls prod/s") == ["prod/shop/"]

    def test_options(self, h: Harness) -> None:
        offered = completions(h, "logs --")
        assert "--follow" in offered and "--tail" in offered
        assert "--help" in offered
        h.run("cd dev/shop")
        assert completions(h, "k --") == []  # everything after k belongs to kubectl

    def test_view_paths(self, h: Harness, project_dir: Path) -> None:
        fixture = Path(__file__).parent / "fixtures" / "k8_hierarchy.yml"
        (project_dir / "bcome" / "k8_hierarchy.yml").write_text(fixture.read_text())
        h2 = Harness(project_dir, cluster_backend())
        assert completions(h2, "cd prod/shop/view/wo") == ["prod/shop/view/workloads/"]

    def test_help_completes_command_names(self, h: Harness) -> None:
        assert completions(h, "help sc") == ["scale"]

    def test_option_values_are_skipped_when_counting_positionals(self, h: Harness) -> None:
        assert completions(h, "logs --tail 5 pr") == ["prod/"]

    def test_unknown_command_or_rest_gives_nothing(self, h: Harness) -> None:
        assert completions(h, "nope x") == []
        h.run("cd prod/shop")
        assert completions(h, "k get po") == []

    def test_unbalanced_quotes_give_nothing(self, h: Harness) -> None:
        assert completions(h, 'cd "pr') == []


class TestRunShell:
    def test_runs_lines_until_exit(self, h: Harness) -> None:
        lines = iter(["cd prod", "", "exit", "ls"])
        run_shell(h.session, read_line=lambda: next(lines), banner=False)
        assert h.cwd == "/prod"

    def test_ctrl_c_clears_the_line_and_ctrl_d_exits(self, h: Harness) -> None:
        events: list[object] = [KeyboardInterrupt(), "cd dev", EOFError()]

        def read_line() -> str:
            event = events.pop(0)
            if isinstance(event, BaseException):
                raise event
            return str(event)
        run_shell(h.session, read_line=read_line, banner=False)
        assert h.cwd == "/dev"

    def test_banner(self, h: Harness) -> None:
        run_shell(h.session, read_line=lambda: "exit", banner=True)
        assert "bcome" in h.buf.getvalue() and "help" in h.buf.getvalue()

    def test_tunnels_run_in_the_background_and_close_on_exit(self, h: Harness) -> None:
        lines = iter(["tunnel prod/shop/svc/checkout 9000:8080", "ls", "exit"])
        run_shell(h.session, read_line=lambda: next(lines), banner=False)
        out = h.buf.getvalue()
        assert "Tunnel 1: localhost:9000" in out and "Forwarding" not in out
        assert "Closed 1 tunnel" in out and h.procs[0].terminated


class TestDisplayPath:
    def test_home_is_shortened(self) -> None:
        from bcome.shell import display_path
        assert display_path(Path.home() / "workspace" / "x") == "~/workspace/x"

    def test_other_paths_are_unchanged(self) -> None:
        from bcome.shell import display_path
        assert display_path(Path("/opt/x")) == "/opt/x"


class TestPluginCompletion:
    def test_callable_completion_and_scoped_lookup(self, h: Harness) -> None:
        from bcome.commands.table import Command, Param
        from bcome.errors import KubectlError

        def endpoints(session: object, node: object) -> list[str]:
            return ["get_item", "get_items", "create_item"]

        def broken(session: object, node: object) -> list[str]:
            raise KubectlError("down")
        h.session.table.register(Command("api", "", "Plugins", lambda *a: None, scoped=True,
                                         applies=lambda n: n.path == "/prod/shop",
                                         params=(Param("endpoint", positional=True, optional=True, completes=endpoints),)))
        h.session.table.register(Command("api", "", "Plugins", lambda *a: None, scoped=True,
                                         applies=lambda n: n.path == "/prod/kong",
                                         params=(Param("endpoint", positional=True, optional=True, completes=broken),)))
        h.run("cd prod/shop")
        assert completions(h, "api get") == ["get_item", "get_items"]
        h.run("cd /prod/kong")
        assert completions(h, "api get") == []


class TestCompletionSeesEarlierWords:
    def test_three_argument_completer_receives_previous_positionals(self, h: Harness) -> None:
        from bcome.commands.table import Command, Param
        seen: list[list[str]] = []

        def endpoints(session: object, node: object, words: list[str]) -> list[str]:
            seen.append(list(words))
            return {"store": ["get_item"], "payments": ["get_payment"]}.get(words[0] if words else "", [])
        h.session.table.register(Command("call", "", "Plugins", lambda *a: None, scoped=True, params=(
            Param("service", positional=True, optional=True, completes=lambda s, n: ["store", "payments"]),
            Param("endpoint", positional=True, optional=True, completes=endpoints),
        )))
        assert completions(h, "call pay") == ["payments"]
        assert completions(h, "call payments get") == ["get_payment"]
        assert seen[-1] == ["payments"]


class TestHistoryFile:
    """History holds what was typed, which can include a secret on a command line: owner-only."""

    def test_a_new_history_file_is_private(self, tmp_path: Path) -> None:
        import stat

        from bcome.shell import private_history
        path = tmp_path / "cache" / "history"
        private_history(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_an_existing_history_file_is_tightened_and_kept(self, tmp_path: Path) -> None:
        import stat

        from bcome.shell import private_history
        path = tmp_path / "history"
        path.write_text("\n+ls\n")
        path.chmod(0o644)
        history = private_history(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert list(history.load_history_strings()) == ["ls"]


def described(h: Harness, text: str) -> dict[str, str]:
    completer = BcomeCompleter(h.session)
    return {c.text: c.display_meta_text for c in completer.get_completions(Document(text), CompleteEvent())}


class TestOptionValues:
    def test_container_names_of_the_target(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert completions(h, "logs deploy/checkout -c ") == ["app"]
        assert completions(h, "logs po/checkout-abc -c a") == ["app"]
        assert completions(h, "shell -c x") == []
        h.run("cd po/checkout-abc")
        assert completions(h, "logs -c ") == ["app"]
        h.run("cd app")
        assert completions(h, "logs -c ") == ["app"]

    def test_a_target_that_does_not_exist_gives_nothing(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert completions(h, "logs po/nope -c ") == []

    def test_choices(self, h: Harness) -> None:
        assert completions(h, "ls -o ") == ["json", "yaml"]
        assert completions(h, "ls -o y") == ["yaml"]

    def test_a_function_can_complete_an_option(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert completions(h, "decode secret/db-creds -k p") == ["password"]
        assert completions(h, "decode deploy/checkout -k ") == []

    def test_values_without_a_completer_give_nothing(self, h: Harness) -> None:
        h.run("cd dev/shop")
        assert completions(h, "logs --tail ") == []

    def test_nothing_after_a_double_dash_or_past_the_last_argument(self, h: Harness) -> None:
        h.run("cd dev/shop/po/checkout-abc")
        assert completions(h, "exec -- l") == []
        assert completions(h, "ls app extra") == []


class TestDescriptions:
    def test_commands_show_their_summary(self, h: Harness) -> None:
        assert described(h, "l")["ls"] == "List what is here, with health"

    def test_environments_show_their_cluster(self, h: Harness) -> None:
        metas = described(h, "")
        assert metas["dev/"] == "demo-dev-cluster"
        assert metas["prod/"] == "demo-prod-cluster  protected"

    def test_kinds_resources_and_containers_show_what_they_are(self, h: Harness) -> None:
        h.run("cd dev")
        assert described(h, "cd s")["shop/"] == "namespace"
        h.run("cd shop")
        metas = described(h, "cd ")
        assert metas["po/"] == "Pod" and metas["app/"] == "Applications"
        assert described(h, "cd po/checkout-d")["po/checkout-def/"] == "CrashLoopBackOff"
        assert described(h, "cd po/checkout-abc/")["po/checkout-abc/app"] == "Running"
        assert described(h, "cd app/")["app/checkout/"] == "app"

    def test_options_show_their_help(self, h: Harness) -> None:
        metas = described(h, "logs --")
        assert metas["--tail"].startswith("Lines of history")
        assert metas["--help"] == "Explain this command"

    def test_views_and_help_topics(self, h: Harness, project_dir: Path) -> None:
        fixture = Path(__file__).parent / "fixtures" / "k8_hierarchy.yml"
        (project_dir / "bcome" / "k8_hierarchy.yml").write_text(fixture.read_text())
        h2 = Harness(project_dir, cluster_backend())
        assert described(h2, "cd prod/shop/view/wo")["prod/shop/view/workloads/"] == "view"
        assert described(h2, "help sc")["scale"] == "Set the replica count"
