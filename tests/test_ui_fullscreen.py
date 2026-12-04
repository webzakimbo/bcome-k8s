from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

import pytest

from rich.text import Text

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
        assert h.backend.captured_calls[-1][1] == ["rollout", "restart", "deployment/checkout"]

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
        assert "Not confirmed" in text and not h.backend.captured_calls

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
            app.run_line("k exec -it checkout-abc -- sh")
            await settle(pilot, app)
            return output_of(app)
        text, _, _ = drive(h, "/prod/shop", steps)
        assert ran == ["k exec -it checkout-abc -- sh"] and "ran in the terminal" in text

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


async def _pause_logs(app: NodePage, pilot: Any) -> bool:
    blocking_stream_for(app)
    app.run_line("logs")
    await until(pilot, lambda: "following" in text_of(app, "#logs-title"))
    await pilot.press("p")
    return "paused" in text_of(app, "#logs-title")


async def _close_logs(app: NodePage, pilot: Any) -> bool:
    stops = blocking_stream_for(app)
    app.run_line("logs")
    await until(pilot, lambda: "following" in text_of(app, "#logs-title"))
    await pilot.press("x")
    await until(pilot, lambda: stops[0].is_set())
    return stops[0].is_set() and not app.query_one("#logs-pane").has_class("shown")


async def _stop(app: NodePage, pilot: Any) -> bool:
    import threading
    app.running, app._stop_command = "status", threading.Event()
    await pilot.press("ctrl+c")
    return app._stop_command.is_set()


def blocking_stream_for(app: NodePage) -> list[Any]:
    backend = app.session.root.child("prod").backend
    stops: list[Any] = []

    def stream(arg_lists: Any, on_line: Any, namespace: Any = None, stop: Any = None) -> list[int]:
        stops.append(stop)
        stop.wait(10)
        return [0] * len(arg_lists)
    backend.stream = stream
    return stops


async def _kubectl(app: NodePage, pilot: Any) -> bool:
    await pilot.press("k")
    await pilot.pause(0.2)
    return app.query_one("#tool-pane").has_class("shown") and app.focused is app.query_one("#tool-line")


EFFECTS = {"k": _kubectl, "p": _pause_logs, "x": _close_logs, "ctrl+c": _stop, "r": _refresh, "↑ ↓": _move, "enter": _enter, "esc": _esc, "-": _back, ":": _colon, "o": _output, "t": _theme,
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
            await until(pilot, lambda: app.place.path != "/prod/shop/po/checkout-abc")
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


def logs_text(app: NodePage) -> str:
    from textual.widgets import RichLog
    return "\n".join(strip.text for strip in app.query_one("#logs", RichLog).lines)


def blocking_stream(h: Harness, lines: list[str]) -> list[Any]:
    """A stream that prints its lines, then follows until it is stopped, as `kubectl logs -f` does."""
    stops: list[Any] = []

    def stream(arg_lists: Any, on_line: Any, namespace: Any = None, stop: Any = None) -> list[int]:
        stops.append(stop)
        for line in lines:
            on_line(0, line)
        stop.wait(10)
        return [0] * len(arg_lists)
    h.backend.stream = stream  # type: ignore[method-assign]
    return stops


async def until(pilot: Any, condition: Callable[[], bool]) -> None:
    for _ in range(60):
        if condition():
            break
        await pilot.pause(0.05)
    await pilot.pause(0.1)


class TestLogsPane:
    """`logs` in `ui` follows in a pane of its own, beside everything else (D56)."""

    def test_logs_follow_in_their_own_pane(self, h: Harness) -> None:
        h.backend.stream_lines["pod/checkout-abc"] = ["started", "ready"]

        async def steps(app: NodePage, pilot: Any) -> list[str]:
            app.run_line("logs")
            await until(pilot, lambda: "ended" in text_of(app, "#logs-title"))
            return [logs_text(app), text_of(app, "#logs-title")]
        (text, title), _, _ = drive(h, "/prod/shop/po/checkout-abc", steps)
        assert "checkout-abc" in text and "ready" in text
        assert "/prod/shop/po/checkout-abc" in title and "1 pod" in title

    def test_they_keep_following_while_you_move_and_run_commands(self, h: Harness) -> None:
        stops = blocking_stream(h, ["one"])

        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("logs")
            await until(pilot, lambda: "one" in logs_text(app))
            await pilot.press("escape")
            await pilot.pause(0.3)
            app.run_line("describe")
            await settle(pilot, app)
            following = "following" in text_of(app, "#logs-title")
            await pilot.press("x")
            await until(pilot, lambda: stops[0].is_set())
            return [following, app.place.path, stops[0].is_set(), app.query_one("#logs-pane").has_class("shown"),
                    output_of(app)]
        (following, place, stopped, shown, output), _, _ = drive(h, "/prod/shop/po/checkout-abc", steps)
        assert following and place == "/prod/shop/po" and stopped and not shown and "❯ describe" in output

    def test_p_pauses_and_counts_what_arrives(self, h: Harness) -> None:
        blocking_stream(h, ["one"])

        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("logs")
            await until(pilot, lambda: "one" in logs_text(app))
            await pilot.press("p")
            app._log_line(app._log_stop, Text("two"))
            app._log_line(app._log_stop, Text("three"))
            await pilot.pause(0.1)
            paused = [text_of(app, "#logs-title"), logs_text(app)]
            await pilot.press("p")
            await pilot.pause(0.1)
            return [*paused, logs_text(app), text_of(app, "#logs-title")]
        (title, held, after, resumed), _, _ = drive(h, "/prod/shop/po/checkout-abc", steps)
        assert "paused" in title and "↓ 2 new" in title and "two" not in held
        assert after.endswith("three") and "following" in resumed

    def test_new_logs_replace_the_old(self, h: Harness) -> None:
        stops = blocking_stream(h, ["one"])

        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("logs")
            await until(pilot, lambda: len(stops) == 1)
            await pilot.press("escape")
            await pilot.pause(0.3)
            app.run_line("cd checkout-def")
            await settle(pilot, app)
            app.run_line("logs")
            await until(pilot, lambda: len(stops) == 2)
            return [stops[0].is_set(), stops[1].is_set(), text_of(app, "#logs-title")]
        (first, second, title), _, _ = drive(h, "/prod/shop/po/checkout-abc", steps)
        assert first and not second and "checkout-def" in title

    def test_leaving_stops_them(self, h: Harness) -> None:
        stops = blocking_stream(h, ["one"])

        async def steps(app: NodePage, pilot: Any) -> None:
            app.run_line("logs")
            await until(pilot, lambda: len(stops) == 1)
            await pilot.press("q")
        drive(h, "/prod/shop/po/checkout-abc", steps)
        assert stops[0].is_set()

    def test_where_there_is_nothing_to_follow_it_says_so(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("logs")
            await until(pilot, lambda: "✗" in text_of(app, "#logs-title"))
            return text_of(app, "#logs-title")
        title, _, _ = drive(h, "/prod/kong", steps)
        assert "No running pods" in title

    def test_ctrl_c_stops_a_command_streaming_into_the_output(self, h: Harness,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
        from bcome.ui import fullscreen

        def run_captured(session: Any, place: Any, line: str, write: Any, ask: Any, width: int,
                         stop: Any = None, tool: Any = None) -> Any:
            write("streaming")
            stop.wait(10)
            return fullscreen.Outcome(place, 0)
        monkeypatch.setattr(fullscreen, "run_captured", run_captured)

        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("k get pods -w")  # any command; this one is captured by the stand-in
            await until(pilot, lambda: "streaming" in output_of(app))
            await pilot.press("ctrl+c")
            await settle(pilot, app)
            return [app.running, output_of(app)]
        monkeypatch.setattr(fullscreen, "surface_for", lambda session, place, line: "pane")
        (running, text), _, _ = drive(h, "/prod/shop", steps)
        assert running is None and "stopped" in text


def tool_text(app: NodePage) -> str:
    from textual.widgets import RichLog
    return "\n".join(strip.text for strip in app.query_one("#tool-out", RichLog).lines)


async def type_in(pilot: Any, text: str) -> None:
    for char in text:
        await pilot.press({" ": "space", "\\": "backslash", "-": "minus", "|": "vertical_line"}.get(char, char))


class TestToolPane:
    """`k` and `helm` in `ui`: a pane with its own prompt, scoped to where the page is (D57)."""

    def test_k_opens_the_kubectl_pane_at_its_prompt(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("k")
            await pilot.pause(0.2)
            return [app.query_one("#tool-pane").has_class("shown"), app.focused is app.query_one("#tool-line"),
                    text_of(app, "#tool-title")]
        (shown, focused, title), _, _ = drive(h, "/prod/shop/deploy", steps)
        assert shown and focused and "KUBECTL" in title and "namespace shop" in title

    def test_a_line_runs_in_the_namespace_into_the_pane(self, h: Harness) -> None:
        h.backend.captured_lines = ["NAME          READY", "checkout-abc  1/1"]

        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("k")
            await pilot.pause(0.2)
            await type_in(pilot, "get pods")
            await pilot.press("enter")
            await settle(pilot, app)
            return tool_text(app)
        text, _, _ = drive(h, "/prod/shop", steps)
        assert "❯ get pods" in text and "checkout-abc  1/1" in text
        assert h.backend.captured_calls == [("kubectl", ["get", "pods"], "shop", None)]

    def test_colon_k_with_a_command_opens_and_runs_it(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("k get pods | grep api")
            await settle(pilot, app)
            return tool_text(app)
        text, _, _ = drive(h, "/prod/shop", steps)
        assert "❯ get pods | grep api" in text and h.backend.captured_calls[-1][3] == "grep api"

    def test_helm_has_its_own_pane(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("helm list")
            await settle(pilot, app)
            return text_of(app, "#tool-title")
        title, _, _ = drive(h, "/prod/shop", steps)
        assert "HELM" in title and h.backend.captured_calls[-1][:2] == ("helm", ["list"])

    def test_the_scope_follows_the_page(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            app.run_line("k")
            await pilot.pause(0.2)
            await pilot.press("escape")  # back to the list; the pane stays
            await pilot.press("escape")  # up to the environment
            await pilot.pause(0.3)
            app.submit_tool_line("get ns")
            await settle(pilot, app)
            return [app.place.path, text_of(app, "#tool-title")]
        (place, title), _, _ = drive(h, "/prod/shop", steps)
        assert place == "/prod" and "no namespace" in title
        assert h.backend.captured_calls[-1] == ("kubectl", ["get", "ns"], None, None)

    def test_backslash_cd_moves_the_page_and_backslash_q_closes(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            app.run_line("k")
            await pilot.pause(0.2)
            app.submit_tool_line("\\cd deploy")
            await settle(pilot, app)
            moved = app.place.path
            app.submit_tool_line("\\q")
            await settle(pilot, app)
            return [moved, app.query_one("#tool-pane").has_class("shown"), app.is_running]
        (moved, shown, running), _, _ = drive(h, "/prod/shop", steps)
        assert moved == "/prod/shop/deploy" and not shown and running

    def test_up_recalls_what_was_typed(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("k")
            await pilot.pause(0.2)
            app.submit_tool_line("get pods")
            await settle(pilot, app)
            app.query_one("#tool-line").focus()
            await pilot.press("up")
            return app.query_one("#tool-line").value
        value, _, _ = drive(h, "/prod/shop", steps)
        assert value == "get pods"

    def test_a_line_that_wants_a_tty_steps_aside(self, h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        import contextlib
        from bcome.ui import fullscreen
        ran: list[Any] = []
        monkeypatch.setattr(fullscreen, "run_in_terminal",
                            lambda session, place, line, tool=None: ran.append((line, tool.name)) or
                            fullscreen.Outcome(place, 0))
        monkeypatch.setattr("builtins.input", lambda prompt="": "")

        async def steps(app: NodePage, pilot: Any) -> str:
            monkeypatch.setattr(app, "suspend", contextlib.nullcontext)
            app.run_line("k")
            await pilot.pause(0.2)
            app.submit_tool_line("exec -it checkout-abc -- sh")
            await settle(pilot, app)
            return tool_text(app)
        text, _, _ = drive(h, "/prod/shop", steps)
        assert ran == [("exec -it checkout-abc -- sh", "kubectl")] and "ran in the terminal" in text

    def test_completion_suggests_kubectl_words(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> str:
            app.run_line("k")
            await pilot.pause(0.2)
            await type_in(pilot, "get deploy che")
            await pilot.pause(0.5)
            return app.query_one("#tool-line")._suggestion
        suggestion, _, _ = drive(h, "/prod/shop", steps)
        assert suggestion == "get deploy checkout"

    def test_no_cluster_here(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            app.run_line("k")
            await pilot.pause(0.2)
            app.open_tool("kubectl")
            app.submit_tool_line("get pods")
            await settle(pilot, app)
            return [text_of(app, "#tool-title"), tool_text(app)]
        (title, text), _, _ = drive(h, "/", steps)
        assert "no cluster here" in title and "No cluster here" in text and not h.backend.captured_calls

    def test_the_prompt_keeps_the_cursor_between_lines(self, h: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await pilot.press("k")
            await pilot.pause(0.2)
            await type_in(pilot, "get pods")
            await pilot.press("enter")
            await settle(pilot, app)
            await type_in(pilot, "get svc")
            await pilot.press("enter")
            await settle(pilot, app)
            return [app.focused is app.query_one("#tool-line"), app.theme, h.backend.captured_calls]
        (focused, theme, calls), _, _ = drive(h, "/prod/shop", steps)
        assert focused and theme == "bcome-dark" and [c[1] for c in calls] == [["get", "pods"], ["get", "svc"]]


@pytest.fixture
def hp(project_dir: Path) -> Harness:
    """A harness whose project has a panel plugin: a SQL console (D58)."""
    from bcome.plugins import load_plugins
    from tests.test_ui_panel import SQL_PLUGIN
    harness = Harness(project_dir, cluster_backend())
    path = project_dir / "bcome" / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    (path / "sql.py").write_text(SQL_PLUGIN)
    assert load_plugins(path, harness.session.table) == []
    return harness


def panel_text(app: NodePage) -> str:
    from textual.widgets import RichLog
    return "\n".join(strip.text for strip in app.query_one("#panel-out", RichLog).lines)


async def open_sql(app: NodePage, pilot: Any) -> None:
    app.run_line("sql")
    await until(pilot, lambda: app.panel_state == "waiting")


class TestPanel:
    """A plugin's `ui="panel"`: full height beside a narrowed list, its own prompt, the page still usable."""

    def test_it_opens_full_height_at_its_prompt(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await open_sql(app, pilot)
            line = app.query_one("#panel-line")
            return [app.query_one("#panel").has_class("shown"), app.query_one("#middle").has_class("with-panel"),
                    app.query_one("#here").has_class("with-panel"), app.focused is line, line.placeholder,
                    panel_text(app), text_of(app, "#panel-title")]
        (shown, narrow, no_header, focused, placeholder, text, title), _, _ = drive(hp, "/prod/shop", steps)
        assert shown and narrow and no_header and focused and placeholder.startswith("sql> ")
        assert "connected to shop" in text and "SQL" in title and "/prod/shop" in title

    def test_lines_go_to_the_plugin(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await open_sql(app, pilot)
            await type_in(pilot, "select 1")
            await pilot.press("enter")
            await until(pilot, lambda: app.panel_state == "waiting" and "QUERY" in panel_text(app))
            return [panel_text(app), app.focused is app.query_one("#panel-line")]
        (text, focused), _, _ = drive(hp, "/prod/shop", steps)
        assert "❯ select 1" in text and "QUERY" in text and focused

    def test_the_page_works_while_it_waits(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await open_sql(app, pilot)
            app.run_line("help")
            await settle(pilot, app)
            await pilot.press("escape")  # the panel's prompt hands the cursor to the list
            await pilot.press("escape")  # and the list goes up
            await pilot.pause(0.3)
            return [output_of(app), app.place.path, app.panel_state]
        (output, place, state), _, _ = drive(hp, "/prod/shop", steps)
        assert "❯ help" in output and place == "/prod" and state == "waiting"

    def test_backslash_q_ends_it(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[str]:
            await open_sql(app, pilot)
            app.submit_panel_line("\\q")
            await until(pilot, lambda: app.panel_state == "ended")
            return [panel_text(app), text_of(app, "#panel-title")]
        (text, title), _, _ = drive(hp, "/prod/shop", steps)
        assert "bye" in text and "ended" in title

    def test_x_closes_it_and_ends_the_command(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await open_sql(app, pilot)
            await pilot.press("escape")
            await pilot.press("x")
            await until(pilot, lambda: app.panel_state == "ended")
            return [app.query_one("#panel").has_class("shown"), app.query_one("#middle").has_class("with-panel"),
                    app.panel_state]
        (shown, narrow, state), _, _ = drive(hp, "/prod/shop", steps)
        assert not shown and not narrow and state == "ended"

    def test_leaving_ends_it(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> None:
            await open_sql(app, pilot)
            await pilot.press("escape", "q")
        _, _, app = drive(hp, "/prod/shop", steps)
        assert not app.is_running
        import time
        for _ in range(50):
            if not hp.session.captured:
                break
            time.sleep(0.05)
        assert not hp.session.captured

    def test_closing_it_while_it_works_ends_it_at_its_next_line(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> list[Any]:
            await open_sql(app, pilot)
            app.submit_panel_line("select 1")  # busy now
            app.close_panel()
            await until(pilot, lambda: app.panel_state == "ended")
            return [app.panel_state, app.query_one("#panel-line").has_class("shown"),
                    app.focused is app.query_one("#panel-line")]
        (state, shown, focused), _, _ = drive(hp, "/prod/shop", steps)
        assert state == "ended" and not shown and not focused

    def test_after_it_ends_the_keys_are_the_pages_again(self, hp: Harness) -> None:
        async def steps(app: NodePage, pilot: Any) -> None:
            await open_sql(app, pilot)
            await type_in(pilot, "\\q")
            await pilot.press("enter")
            await until(pilot, lambda: app.panel_state == "ended")
            await pilot.press("q")
            await pilot.pause(0.2)
        _, _, app = drive(hp, "/prod/shop", steps)
        assert not app.is_running


def test_the_age_timer_after_the_page_has_closed(h: Harness) -> None:
    _, _, app = drive(h, "/prod", nothing)
    app._draw_title()  # its widgets are gone: nothing to draw, and no error


def test_a_plugins_ui_that_returns_nonsense_is_reported(project_dir: Path) -> None:
    from bcome.plugins import load_plugins
    h = Harness(project_dir, cluster_backend())
    path = project_dir / "bcome" / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    (path / "odd.py").write_text('from bcome.plugins import command\n\n'
                                 '@command("odd", ui=lambda args: "window")\n'
                                 'def odd(ctx):\n    ctx.info("ran")\n')
    assert load_plugins(path, h.session.table) == []

    async def steps(app: NodePage, pilot: Any) -> str:
        app.run_line("odd")
        await settle(pilot, app)
        return output_of(app)
    text, _, _ = drive(h, "/prod/shop", steps)
    assert "its ui returned 'window'" in text
