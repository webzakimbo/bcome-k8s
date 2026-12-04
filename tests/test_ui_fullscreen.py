from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

import pytest

from bcome.errors import KubectlError
from tests.fakes import cluster_backend
from tests.test_session import Harness

textual = pytest.importorskip("textual")  # the ui extra; skipped where it isn't installed
from bcome.ui.fullscreen import NodePage  # noqa: E402


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class Screen:
    """What the page showed just before it closed: its widgets are gone afterwards."""

    def __init__(self, app: NodePage) -> None:
        self.segments = segments(app)
        self.texts = {s: text_of(app, s) for s in ("#top", "#here", "#below-title", "#commands")}
        self.protected = app.query_one("#top").has_class("protected")


def drive(h: Harness, start: str, steps: Callable[[NodePage, Any], Awaitable[Any]],
          mode: str = "dark") -> tuple[Any, Screen, NodePage]:
    app = NodePage(h.session, h.session.resolve(start), mode=mode)

    async def main() -> tuple[Any, Screen | None]:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.3)
            result = await steps(app, pilot)
            await pilot.pause(0.1)
            return result, (Screen(app) if app.is_running else None)
    result, screen = asyncio.run(main())
    return result, screen, app  # type: ignore[return-value]


def text_of(app: NodePage, selector: str) -> str:
    return str(app.query_one(selector).render())


def segments(app: NodePage) -> list[str]:
    from textual.widgets import DataTable
    table = app.query_one(DataTable)
    return [str(key.value) for key in table.rows]


async def nothing(app: NodePage, pilot: Any) -> None:
    return None


class TestNodePage:
    def test_opens_at_a_place_and_shows_what_is_below(self, h: Harness) -> None:
        _, screen, _ = drive(h, "/prod/shop", nothing)
        assert {"app", "deploy", "po"} <= set(screen.segments)
        assert "/prod/shop" in screen.texts["#top"] and "BELOW" in screen.texts["#below-title"]

    def test_enter_goes_in_and_esc_comes_back_to_where_it_was(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            from textual.widgets import DataTable
            table = app.query_one(DataTable)
            table.move_cursor(row=segments(app).index("deploy"))
            await pilot.press("enter")
            await pilot.pause(0.3)
            inside = app.place.path
            await pilot.press("escape")
            await pilot.pause(0.3)
            return [inside, app.place.path, segments(app)[table.cursor_row]]
        (inside, back, highlighted), _, _ = drive(h, "/prod/shop", steps)
        assert (inside, back, highlighted) == ("/prod/shop/deploy", "/prod/shop", "deploy")

    def test_minus_goes_back_and_q_returns_the_place(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            await pilot.press("escape")
            await pilot.pause(0.3)
            await pilot.press("minus")
            await pilot.pause(0.3)
            here = app.place.path
            await pilot.press("q")
            return here
        here, _, app = drive(h, "/prod/shop/deploy", steps)
        assert here == "/prod/shop/deploy" and app.return_value.path == "/prod/shop/deploy"

    def test_a_protected_environment_is_marked(self, h: Harness) -> None:
        _, screen, _ = drive(h, "/prod", nothing)
        assert screen.protected and "PROTECTED" in screen.texts["#top"]
        _, screen, _ = drive(h, "/dev", nothing)
        assert not screen.protected

    def test_the_commands_that_apply_here(self, h: Harness) -> None:
        _, screen, _ = drive(h, "/prod/shop/deploy/checkout", nothing)
        bar = screen.texts["#commands"]
        assert "restart" in bar and "explain" in bar and " ui " not in f" {bar} "
        assert "2/2" in screen.texts["#here"]

    def test_a_place_that_cant_be_read_says_so(self, h: Harness) -> None:
        def unreadable() -> list[Any]:
            raise KubectlError("cluster unreachable")
        h.session.resolve("/dev").children = unreadable  # type: ignore[method-assign]
        _, screen, _ = drive(h, "/dev", nothing)
        assert "cluster unreachable" in screen.texts["#below-title"] and screen.segments == []

    def test_light_and_dark(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            first = app.theme
            await pilot.press("t")
            return [first, app.theme]
        (first, then), _, _ = drive(h, "/prod", steps)
        assert (first, then) == ("bcome-dark", "bcome-light")
        (first, _), _, _ = drive(h, "/prod", steps, mode="light")
        assert first == "bcome-light"


class TestCommand:
    def test_the_shell_moves_to_where_ui_ended(self, h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        from bcome.ui import fullscreen
        h.session.interactive = True
        monkeypatch.setattr(fullscreen, "run_page", lambda session, node: session.resolve("/prod/shop/deploy"))
        h.run("ui prod")
        assert h.cwd == "/prod/shop/deploy"

    def test_needs_a_terminal(self, h: Harness) -> None:
        assert "bcome ui needs a terminal" in h.run("ui")

    def test_without_the_extra(self, h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        h.session.interactive = True
        monkeypatch.setitem(sys.modules, "bcome.ui.fullscreen", None)
        out = h.run("ui")
        assert "bcome ui needs the ui extra" in out and "pipx inject bcome-eks" in out

    def test_offered_everywhere(self, h: Harness) -> None:
        for place in ("/", "/prod", "/prod/shop/deploy/checkout"):
            h.run(f"cd {place}")
            assert "ui" in h.run("help")
