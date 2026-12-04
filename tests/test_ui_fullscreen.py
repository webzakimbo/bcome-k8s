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


def output_of(app: NodePage) -> str:
    from textual.widgets import RichLog
    return "\n".join(strip.text for strip in app.query_one("#output", RichLog).lines)


async def settle(pilot: Any, app: NodePage) -> None:
    for _ in range(40):
        await pilot.pause(0.05)
        if app.running is None and not app.workers._workers:
            break
    await pilot.pause(0.2)


class TestRunningCommands:
    """The bar and `:` run commands at the page's place; output goes to a pane beside what is below (D54)."""

    def test_colon_runs_a_command_into_the_output_pane(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await pilot.press("colon")
            for key in "describe":
                await pilot.press(key)
            await pilot.press("enter")
            await settle(pilot, app)
            return [app.query_one("#output").has_class("shown"), output_of(app), app.place.path]
        (shown, text, place), _, _ = drive(h, "/prod/shop/deploy/checkout", steps)
        assert shown and "❯ describe" in text and "describe" in str(h.backend.text_calls) and \
            place == "/prod/shop/deploy/checkout"

    def test_typing_q_or_t_in_the_line_types_them(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await pilot.press("colon", "q", "t", "minus")
            return [app.query_one("#line").value, app.is_running, app.theme]
        (value, running, theme), _, _ = drive(h, "/prod", steps)
        assert value == "qt-" and running and theme == "bcome-dark"

    def test_esc_closes_the_line_and_stays(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await pilot.press("colon", "s", "escape")
            return [app.query_one("#line").has_class("shown"), app.place.path]
        (shown, place), _, _ = drive(h, "/prod/shop", steps)
        assert not shown and place == "/prod/shop"

    def test_cd_moves_the_page(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("cd deploy")
            await settle(pilot, app)
            return app.place.path
        place, _, _ = drive(h, "/prod/shop", steps)
        assert place == "/prod/shop/deploy" and h.cwd == "/"  # the shell moves only when the page closes

    def test_clicking_the_bar_runs_a_command(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            bar = str(app.query_one("#commands").render())
            await pilot.click("#commands", offset=(2 + bar.index("describe") + 1, 0))
            await settle(pilot, app)
            return output_of(app)
        text, _, _ = drive(h, "/prod/shop/deploy/checkout", steps)
        assert "❯ describe" in text

    def test_a_command_that_needs_words_opens_the_line(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.action_bar("scale")
            await pilot.pause(0.1)
            line = app.query_one("#line")
            return [line.has_class("shown"), line.value]
        (shown, value), _, _ = drive(h, "/prod/shop/deploy/checkout", steps)
        assert shown and value == "scale "

    def test_a_protected_change_asks_in_a_dialog(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("restart")
            for _ in range(40):
                await pilot.pause(0.05)
                if app.screen.__class__.__name__ == "AskScreen":
                    break
            asked = str(app.screen.query_one("Static").render())
            for key in "prod":
                await pilot.press(key)
            await pilot.press("enter")
            await settle(pilot, app)
            return [asked, output_of(app)]
        (asked, text), _, _ = drive(h, "/prod/shop/deploy/checkout", steps)
        assert "PROTECTED" in asked and "exit status" not in text
        assert h.backend.stream_calls[-1][0] == [["rollout", "restart", "deployment/checkout"]]

    def test_esc_in_the_dialog_changes_nothing(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("restart")
            for _ in range(40):
                await pilot.pause(0.05)
                if app.screen.__class__.__name__ == "AskScreen":
                    break
            await pilot.press("escape")
            await settle(pilot, app)
            return output_of(app)
        text, _, _ = drive(h, "/prod/shop/deploy/checkout", steps)
        assert "Not confirmed" in text and not h.backend.stream_calls

    def test_a_command_that_needs_the_terminal_steps_aside(self, h: Harness,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
        import contextlib
        from bcome.ui import fullscreen
        ran: list[str] = []
        monkeypatch.setattr(fullscreen, "run_in_terminal",
                            lambda session, place, line: ran.append(line) or fullscreen.Outcome(place, 0))
        monkeypatch.setattr("builtins.input", lambda prompt="": "")

        async def steps(app: NodePage, pilot: Any) -> str:
            monkeypatch.setattr(app, "suspend", contextlib.nullcontext)
            app.run_line("k get pods")
            await settle(pilot, app)
            return output_of(app)
        text, _, _ = drive(h, "/prod/shop", steps)
        assert ran == ["k get pods"] and "ran in the terminal" in text

    def test_exit_leaves(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> bool:
            app.run_line("exit")
            await settle(pilot, app)
            return app.is_running
        running, _, app = drive(h, "/prod", steps)
        assert not running and app.return_value.path == "/prod"

    def test_one_at_a_time(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            app.running = "logs"
            app.run_line("status")
            await pilot.pause(0.2)
            return [n.message for n in app._notifications]
        notes, _, _ = drive(h, "/prod", steps)
        assert any("Wait for 'logs'" in str(n) for n in notes)

    def test_o_shows_and_hides_the_output(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[bool]:
            await pilot.press("o")
            shown = app.query_one("#output").has_class("shown")
            await pilot.press("o")
            return [shown, app.query_one("#output").has_class("shown")]
        (first, then), _, _ = drive(h, "/prod", steps)
        assert first and not then


async def _move(app: NodePage, pilot: Any) -> bool:
    from textual.widgets import DataTable
    await pilot.press("down")
    return app.query_one(DataTable).cursor_row == 1 and app.place.path == "/prod/shop"


async def _enter(app: NodePage, pilot: Any) -> bool:
    await pilot.press("enter")
    await pilot.pause(0.3)
    return app.place.path == "/prod/shop/app"


async def _esc(app: NodePage, pilot: Any) -> bool:
    await pilot.press("escape")
    await pilot.pause(0.3)
    return app.place.path == "/prod"


async def _back(app: NodePage, pilot: Any) -> bool:
    await pilot.press("escape")
    await pilot.pause(0.3)
    await pilot.press("minus")
    await pilot.pause(0.3)
    return app.place.path == "/prod/shop"


async def _colon(app: NodePage, pilot: Any) -> bool:
    await pilot.press("colon")
    return app.query_one("#line").has_class("shown") and app.focused is app.query_one("#line")


async def _output(app: NodePage, pilot: Any) -> bool:
    await pilot.press("o")
    return app.query_one("#output").has_class("shown")


async def _theme(app: NodePage, pilot: Any) -> bool:
    await pilot.press("t")
    return app.theme == "bcome-light"


async def _keys(app: NodePage, pilot: Any) -> bool:
    await pilot.press("question_mark")
    await pilot.pause(0.1)
    shown = type(app.screen).__name__ == "KeysScreen" and "list these keys" in str(app.screen.query_one("Static").render())
    await pilot.press("escape")
    await pilot.pause(0.1)
    return shown and type(app.screen).__name__ != "KeysScreen" and app.place.path == "/prod/shop"


async def _leave(app: NodePage, pilot: Any) -> bool:
    await pilot.press("q")
    await pilot.pause(0.1)
    return not app.is_running


async def _refresh(app: NodePage, pilot: Any) -> bool:
    calls = len(app.session.root.child("prod").backend.calls)
    await pilot.press("r")
    await pilot.pause(0.3)
    return len(app.session.root.child("prod").backend.calls) > calls


EFFECTS = {"r": _refresh, "↑ ↓": _move, "enter": _enter, "esc": _esc, "-": _back, ":": _colon, "o": _output, "t": _theme,
           "?": _keys, "q": _leave}


class TestContract:
    """A Pilot test for each row of page.KEYS: what the guide and `?` promise, the page does."""

    def test_every_row_has_a_test(self) -> None:
        from bcome.ui.page import KEYS
        assert set(EFFECTS) == {k.label for k in KEYS}

    @pytest.mark.parametrize("label", list(EFFECTS))
    def test_the_key_does_what_it_says(self, h: Harness, label: str) -> None:
        done, _, _ = drive(h, "/prod/shop", EFFECTS[label])
        assert done

    def test_the_key_bar_comes_from_the_contract(self, h: Harness) -> None:
        from bcome.ui.page import KEYS

        async def steps(app: NodePage, pilot: Any) -> str:
            return text_of(app, "#keys")
        bar, _, _ = drive(h, "/prod", steps)
        assert all(f"{k.label} {k.short}" in bar for k in KEYS if k.bar) and "move" not in bar


class TestHeader:
    """What the page says about what is below: problems, how fresh it is, and the path to click (D55)."""

    def test_problems_below_are_counted(self, h: Harness) -> None:
        _, screen, _ = drive(h, "/prod/shop/po", nothing)
        assert "✗ 1" in screen.texts["#below-title"] and "updated" in screen.texts["#below-title"]

    def test_clicking_the_path_goes_there(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            top = text_of(app, "#top")
            await pilot.click("#top", offset=(1 + top.index("prod") + 1, 0))
            await pilot.pause(0.3)
            return app.place.path
        place, _, _ = drive(h, "/prod/shop/deploy", steps)
        assert place == "/prod"

    def test_it_refreshes_on_its_own(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> int:
            before = len(h.backend.calls)
            await pilot.pause(1.0)
            return len(h.backend.calls) - before
        app_refresh = 0.2
        from bcome.ui import fullscreen
        original = fullscreen.NodePage.__init__

        def init(self: NodePage, *args: Any, **kwargs: Any) -> None:
            original(self, *args, **{**kwargs, "refresh": app_refresh})
        fullscreen.NodePage.__init__ = init  # type: ignore[method-assign]
        try:
            more, _, _ = drive(h, "/prod/shop/po", steps)
        finally:
            fullscreen.NodePage.__init__ = original  # type: ignore[method-assign]
        assert more >= 2

    def test_r_refreshes_now(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> int:
            before = len(h.backend.calls)
            await pilot.press("r")
            await pilot.pause(0.3)
            return len(h.backend.calls) - before
        more, _, _ = drive(h, "/prod/shop/po", steps)
        assert more >= 1

    def test_a_failed_refresh_keeps_the_rows_and_says_stale(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> None:
            def broken(*args: Any, **kwargs: Any) -> Any:
                raise KubectlError("connection refused")
            h.backend.get_json = broken  # type: ignore[method-assign]
            await pilot.press("r")
            await pilot.pause(0.4)
        _, screen, _ = drive(h, "/prod/shop/po", steps)
        assert "checkout-def" in screen.segments and "stale" in screen.texts["#below-title"] and \
            "connection refused" in screen.texts["#below-title"]

    def test_a_place_that_went_away_falls_back_to_its_parent(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            h.backend.namespaces["shop"] = [o for o in h.backend.namespaces["shop"]
                                            if o["metadata"]["name"] != "checkout-abc"]
            await pilot.press("r")
            await pilot.pause(0.4)
            return app.place.path
        place, _, _ = drive(h, "/prod/shop/po/checkout-abc", steps)
        assert place == "/prod/shop/po"

    def test_a_refresh_leaves_the_command_line_alone(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await pilot.press("colon", "s")
            app.action_refresh()
            await pilot.pause(0.4)
            return [app.focused is app.query_one("#line"), app.query_one("#line").value]
        (focused, value), _, _ = drive(h, "/prod/shop/po", steps)
        assert focused and value == "s"
