from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from bcome.errors import NotFoundError, UsageError
from bcome.ui.runner import follow_logs, surface_for
from tests.fakes import cluster_backend
from tests.test_session import Harness


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


class TestSurface:
    """Where `ui` runs a command line: the logs pane, the terminal, or the output pane (D56)."""

    @pytest.mark.parametrize("line, place, wanted", [
        ("logs", "/prod/shop/po/checkout-abc", "logs"),
        ("logs -f --tail 5", "/prod/shop/deploy/checkout", "logs"),
        ("logs --no-follow", "/prod/shop/po/checkout-abc", "output"),
        ("shell", "/prod/shop/po/checkout-abc", "terminal"),
        ("status", "/prod", "output"),
        ("logs --nonsense", "/prod/shop", "output"),  # the output pane says what's wrong
    ])
    def test_which(self, h: Harness, line: str, place: str, wanted: str) -> None:
        assert surface_for(h.session, h.session.resolve(place), line) == wanted


class TestFollow:
    def follow(self, h: Harness, place: str, line: str = "logs") -> tuple[Any, list[tuple[int, str]]]:
        got: list[tuple[int, str]] = []
        stop = threading.Event()
        result = follow_logs(h.session, h.session.resolve(place), line, lambda index, text: got.append((index, text)),
                             stop, width=100)
        return result, got

    def test_a_pod_followed_with_its_name_on_each_line(self, h: Harness) -> None:
        h.backend.stream_lines["pod/checkout-abc"] = ["started", "ready"]
        result, got = self.follow(h, "/prod/shop/po/checkout-abc")
        assert result.pods == 1 and result.codes == [0]
        assert [text for _, text in got][-1].endswith("ready") and "checkout-abc" in got[0][1]
        (arg_lists, namespace), = h.backend.stream_calls
        assert namespace == "shop" and arg_lists[0][:2] == ["logs", "pod/checkout-abc"] and "-f" in arg_lists[0]
        assert arg_lists[0][arg_lists[0].index("--tail") + 1] == "100"  # one pod: the longer history

    def test_every_pod_of_a_workload(self, h: Harness) -> None:
        result, _ = self.follow(h, "/prod/shop/deploy/checkout")
        (arg_lists, _), = h.backend.stream_calls
        assert result.pods == len(arg_lists) >= 2 and all("-f" in a for a in arg_lists)
        assert all(a[a.index("--tail") + 1] == "10" for a in arg_lists)

    def test_the_stop_event_reaches_kubectl(self, h: Harness) -> None:
        seen: list[Any] = []
        original = h.backend.stream

        def stream(arg_lists: Any, on_line: Any, namespace: Any = None, stop: Any = None) -> list[int]:
            seen.append(stop)
            return original(arg_lists, on_line, namespace=namespace)
        h.backend.stream = stream  # type: ignore[method-assign]
        self.follow(h, "/prod/shop/po/checkout-abc")
        assert isinstance(seen[0], threading.Event)

    def test_where_there_are_no_logs_it_says_so(self, h: Harness) -> None:
        with pytest.raises(UsageError):
            self.follow(h, "/prod", "logs")
        with pytest.raises(NotFoundError):
            self.follow(h, "/prod/kong")
