from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from bcome.plugins import load_plugins
from bcome.ui.runner import run_captured, surface_for
from tests.fakes import cluster_backend
from tests.test_session import Harness

SQL_PLUGIN = '''
from bcome.plugins import command

@command("sql", "A SQL console for this namespace's database", ui="panel", namespace="*")
def sql(ctx):
    ctx.info(f"connected to {ctx.namespace}")
    for line in ctx.lines("sql> "):
        ctx.table(["QUERY", "ROWS"], [[line, "1"]])
    ctx.success("bye")
'''


@pytest.fixture
def h(project_dir: Path) -> Harness:
    harness = Harness(project_dir, cluster_backend())
    path = project_dir / "bcome" / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    (path / "sql.py").write_text(SQL_PLUGIN)
    assert load_plugins(path, harness.session.table) == []
    return harness


class TestPanelRun:
    """A `ui="panel"` command: its output to the panel, its lines from the panel's prompt (D58)."""

    def test_surface(self, h: Harness) -> None:
        assert surface_for(h.session, h.session.resolve("/prod/shop"), "sql") == "panel"

    def test_lines_come_from_the_panel_and_the_session_is_free_while_it_waits(self, h: Harness) -> None:
        lock = threading.Lock()
        out: list[str] = []
        seen: list[Any] = []
        answers = ["select 1", "select 2"]

        def read_line(prompt: str) -> str:
            seen.append((prompt, h.session.captured, lock.locked(), h.session.console is h.session.console))
            if not answers:
                raise EOFError
            return answers.pop(0)
        outcome = run_captured(h.session, h.session.resolve("/prod/shop"), "sql", out.append, lambda p: "", width=100,
                               lock=lock, read_line=read_line)
        text = "\n".join(out)
        assert outcome.exit == 0 and "connected to shop" in text and "select 2" in text and "bye" in text
        assert [s[0] for s in seen] == ["sql> "] * 3
        assert all(not captured and not locked for _, captured, locked, _ in seen)  # released while waiting
        assert not h.session.captured and not lock.locked() and h.session.read_line is None

    def test_in_the_shell_it_reads_from_the_prompt(self, project_dir: Path, h: Harness) -> None:
        h.answers[:] = ["select 1"]
        h.run("cd prod/shop")
        out = h.run("sql")
        assert "select 1" in out and "bye" in out and h.prompts == ["sql> ", "sql> "]
