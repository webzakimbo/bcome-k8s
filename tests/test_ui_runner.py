from __future__ import annotations

from pathlib import Path

import pytest

from bcome.ui.page import commands_at, needs_words
from bcome.ui.runner import needs_terminal, run_captured
from tests.fakes import cluster_backend
from tests.test_session import Harness


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


def captured(h: Harness, place: str, line: str, answers: list[str] | None = None):
    lines: list[str] = []
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        if not answers:
            raise EOFError
        return answers.pop(0)
    outcome = run_captured(h.session, h.session.resolve(place), line, lines.append, ask, width=100)
    return outcome, lines, asked


class TestCaptured:
    """A command run from `ui`: at the page's place, its output as lines for a pane, the shell left as it was."""

    def test_runs_at_the_place_and_gives_lines(self, h: Harness) -> None:
        outcome, lines, _ = captured(h, "/prod/shop/deploy/checkout", "describe")
        assert outcome.exit == 0 and outcome.place.path == "/prod/shop/deploy/checkout"
        assert lines and all("\n" not in line for line in lines)

    def test_colour_is_kept(self, h: Harness) -> None:
        _, lines, _ = captured(h, "/prod/shop", "ls")
        assert any("\x1b[" in line for line in lines)

    def test_the_shell_is_left_as_it_was(self, h: Harness) -> None:
        console, ask, cwd = h.session.console, h.session.ask, h.session.cwd
        captured(h, "/prod/shop", "ls")
        assert (h.session.console, h.session.ask, h.session.cwd) == (console, ask, cwd)

    def test_errors_come_as_lines_and_status_1(self, h: Harness) -> None:
        outcome, lines, _ = captured(h, "/prod/shop", "nonsense")
        assert outcome.exit == 1 and any("Unknown command" in line for line in lines)

    def test_cd_and_go_move_the_page(self, h: Harness) -> None:
        outcome, _, _ = captured(h, "/prod/shop", "cd deploy")
        assert outcome.place.path == "/prod/shop/deploy"

    def test_a_protected_change_asks_through_the_dialog(self, h: Harness) -> None:
        outcome, _, asked = captured(h, "/prod/shop/deploy/checkout", "restart", answers=["prod"])
        assert "PROTECTED" in asked[0] and outcome.exit == 0
        assert h.backend.captured_calls[-1] == ("kubectl", ["rollout", "restart", "deployment/checkout"], "shop", None)
        assert not h.backend.interactive_calls  # no terminal: kubectl's output comes back as lines

    def test_not_confirmed_changes_nothing(self, h: Harness) -> None:
        outcome, lines, _ = captured(h, "/prod/shop/deploy/checkout", "restart", answers=["no"])
        assert outcome.exit == 1 and not h.backend.captured_calls and any("Not confirmed" in x for x in lines)

    def test_exit_asks_to_leave(self, h: Harness) -> None:
        outcome, _, _ = captured(h, "/prod", "exit")
        assert outcome.leave

    def test_tunnels_are_held_in_the_background(self, h: Harness) -> None:
        _, lines, _ = captured(h, "/prod/shop/po/checkout-abc", "tunnel 9000:8080")
        assert any("Tunnel 1" in line for line in lines) and len(h.session.tunnels) == 1
        assert h.session.holds_tunnels is False  # as it was


class TestTerminal:
    """Some commands need the terminal: `ui` steps aside for them (Command.terminal)."""

    @pytest.mark.parametrize("line, place, wanted", [
        ("shell", "/prod/shop/po/checkout-abc", True),
        ("exec ls", "/prod/shop/po/checkout-abc", True),
        ("k get pods", "/prod/shop", False),  # the kubectl pane (D57)
        ("k exec -it p -- sh", "/prod/shop", True),
        ("helm list", "/prod/shop", False),
        ("logs -f", "/prod/shop/po/checkout-abc", False),  # the logs pane follows (D56)
        ("logs", "/prod/shop/po/checkout-abc", False),
        ("login", "/prod", True),
        ("status", "/prod", False),
        ("nonsense", "/prod", False),
        ("", "/prod", False),
    ])
    def test_which(self, h: Harness, line: str, place: str, wanted: bool) -> None:
        assert needs_terminal(h.session, h.session.resolve(place), line) is wanted


class TestBar:
    def test_navigation_the_page_does_itself_is_not_in_the_bar(self, h: Harness) -> None:
        bar = commands_at(h.session.table, h.session.resolve("/prod/shop"))
        assert not {"ls", "cd", "ui", "exit"} & set(bar) and "status" in bar and "find" in bar

    def test_which_commands_need_words(self, h: Harness) -> None:
        table = h.session.table
        assert needs_words(table.get("find")) and needs_words(table.get("scale"))
        assert not needs_words(table.get("status")) and not needs_words(table.get("restart"))


class TestToolLines:
    """Lines typed in `ui`'s kubectl or Helm pane: the tool shell's rules, captured (D57)."""

    def tool_line(self, h: Harness, place: str, line: str, tool: str = "k", answers: list[str] | None = None):
        from bcome.toolshell import TOOLS
        lines: list[str] = []
        asked: list[str] = []

        def ask(prompt: str) -> str:
            asked.append(prompt)
            return (answers or [""]).pop(0)
        outcome = run_captured(h.session, h.session.resolve(place), line, lines.append, ask, width=100,
                               tool=TOOLS[tool])
        return outcome, lines, asked

    def test_a_kubectl_line_in_the_namespace(self, h: Harness) -> None:
        h.backend.captured_lines = ["NAME  READY", "checkout-abc  1/1"]
        outcome, lines, _ = self.tool_line(h, "/prod/shop/deploy", "get pods")
        assert h.backend.captured_calls == [("kubectl", ["get", "pods"], "shop", None)]
        assert outcome.exit == 0 and "checkout-abc  1/1" in lines and not outcome.leave

    def test_pipes_and_a_habitual_kubectl(self, h: Harness) -> None:
        self.tool_line(h, "/prod/shop", "kubectl get pods | grep api")
        assert h.backend.captured_calls[-1] == ("kubectl", ["get", "pods"], "shop", "grep api")

    def test_helm(self, h: Harness) -> None:
        self.tool_line(h, "/prod/shop", "list", tool="helm")
        assert h.backend.captured_calls[-1] == ("helm", ["list"], "shop", None)

    def test_a_protected_change_asks(self, h: Harness) -> None:
        _, _, asked = self.tool_line(h, "/prod/shop", "delete pod checkout-abc", answers=["prod"])
        assert "PROTECTED" in asked[0] and h.backend.captured_calls[-1][1] == ["delete", "pod", "checkout-abc"]

    def test_backslash_runs_bcome_and_cd_moves_the_scope(self, h: Harness) -> None:
        outcome, _, _ = self.tool_line(h, "/prod/shop", "\\cd deploy")
        assert outcome.place.path == "/prod/shop/deploy" and not h.backend.captured_calls

    def test_backslash_q_leaves_the_pane(self, h: Harness) -> None:
        outcome, _, _ = self.tool_line(h, "/prod/shop", "\\q")
        assert outcome.leave


class TestToolSurface:
    @pytest.mark.parametrize("line, wanted", [
        ("k", "kubectl"), ("k get pods", "kubectl"), ("kubectl get pods", "kubectl"),
        ("k exec -it checkout-abc -- sh", "terminal"), ("k edit deploy/checkout", "terminal"),
        ("helm", "helm"), ("helm list", "helm"),
    ])
    def test_which(self, h: Harness, line: str, wanted: str) -> None:
        from bcome.ui.runner import surface_for
        assert surface_for(h.session, h.session.resolve("/prod/shop"), line) == wanted
