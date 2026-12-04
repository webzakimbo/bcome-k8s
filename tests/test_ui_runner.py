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
        assert h.backend.stream_calls[-1][0] == [["rollout", "restart", "deployment/checkout"]]
        assert not h.backend.interactive_calls  # no terminal: kubectl's output comes back as lines

    def test_not_confirmed_changes_nothing(self, h: Harness) -> None:
        outcome, lines, _ = captured(h, "/prod/shop/deploy/checkout", "restart", answers=["no"])
        assert outcome.exit == 1 and not h.backend.stream_calls and any("Not confirmed" in x for x in lines)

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
        ("k get pods", "/prod/shop", True),
        ("helm list", "/prod/shop", True),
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
