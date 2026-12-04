from __future__ import annotations

import io
from datetime import datetime, timezone

import pytest

from bcome.errors import KubectlError, NetworkError, NotFoundError, UsageError
from bcome.tunnels import Tunnels
from tests.fakes import FakeProc

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


class Backend:
    """Spawns the processes it is given, in order, and records what it was asked."""

    def __init__(self, *procs: FakeProc) -> None:
        self.procs = list(procs)
        self.spawned: list[tuple[list[str], str | None]] = []

    def spawn(self, args: list[str], namespace: str | None = None) -> FakeProc:
        self.spawned.append((args, namespace))
        return self.procs.pop(0) if self.procs else FakeProc()


def registry(**kwargs: object) -> Tunnels:
    return Tunnels(connect=lambda port: True, is_free=lambda port: True, now=lambda: NOW, **kwargs)  # type: ignore[arg-type]


def open_one(tunnels: Tunnels, backend: Backend, local: int = 9000) -> object:
    return tunnels.open(backend, "shop", "service/checkout", "/prod/shop/svc/checkout", remote=8080, local=local)


class TestOpening:
    def test_opens_a_tunnel_in_the_background(self) -> None:
        tunnels, backend = registry(), Backend()
        t = open_one(tunnels, backend)
        assert backend.spawned == [(["port-forward", "service/checkout", "9000:8080"], "shop")]
        assert (t.id, t.local, t.remote, t.status, t.held_by) == (1, 9000, 8080, "up", "you")  # type: ignore[attr-defined]
        assert tunnels.all() == [t]

    def test_numbers_count_up(self) -> None:
        tunnels, backend = registry(), Backend()
        open_one(tunnels, backend, 9000)
        assert open_one(tunnels, backend, 9001).id == 2  # type: ignore[attr-defined]

    def test_a_local_port_bcome_already_holds_is_refused(self) -> None:
        tunnels, backend = registry(), Backend()
        open_one(tunnels, backend, 9000)
        with pytest.raises(UsageError, match="localhost:9000 is already tunnel 1"):
            open_one(tunnels, backend, 9000)

    def test_a_local_port_in_use_elsewhere_is_refused(self) -> None:
        tunnels = Tunnels(connect=lambda port: True, is_free=lambda port: False, now=lambda: NOW)
        with pytest.raises(UsageError, match="localhost:9000 is in use"):
            open_one(tunnels, Backend())

    def test_kubectl_failing_reports_its_error_and_holds_nothing(self) -> None:
        tunnels = Tunnels(connect=lambda port: False, is_free=lambda port: True, now=lambda: NOW)
        backend = Backend(FakeProc(exit_code=1, stderr='error: services "checkout" not found\n'))
        with pytest.raises(KubectlError, match="Tunnel to service/checkout failed") as exc:
            open_one(tunnels, backend)
        assert "not found" in exc.value.hint
        assert tunnels.all() == []

    def test_not_ready_in_time_stops_kubectl(self) -> None:
        proc = FakeProc()
        tunnels = Tunnels(connect=lambda port: False, is_free=lambda port: True, now=lambda: NOW, wait=0.05)
        with pytest.raises(NetworkError, match="not ready"):
            open_one(tunnels, Backend(proc))
        assert proc.terminated and tunnels.all() == []


class TestHolding:
    def test_stop_one(self) -> None:
        tunnels, backend = registry(), Backend(FakeProc(), FakeProc())
        first = open_one(tunnels, backend, 9000)
        open_one(tunnels, backend, 9001)
        tunnels.stop(tunnels.get("1"))
        assert backend.procs == [] and [t.id for t in tunnels.all()] == [2]
        assert first.proc.terminated  # type: ignore[attr-defined]

    def test_stop_all_says_how_many(self) -> None:
        tunnels, backend = registry(), Backend()
        open_one(tunnels, backend, 9000)
        open_one(tunnels, backend, 9001)
        assert tunnels.stop_all() == 2 and tunnels.all() == []

    def test_unknown_number(self) -> None:
        with pytest.raises(NotFoundError, match="No tunnel 7"):
            registry().get("7")

    def test_a_tunnel_whose_kubectl_exited_is_down_with_kubectls_reason(self) -> None:
        proc = FakeProc()
        tunnels = registry()
        t = open_one(tunnels, Backend(proc))
        proc.exit_code, proc.stderr = 1, io.StringIO("E1204 lost connection to pod\n")
        tunnels.check()
        assert (t.status, t.detail) == ("down", "E1204 lost connection to pod")  # type: ignore[attr-defined]

    def test_restart_spawns_kubectl_again(self) -> None:
        old, new = FakeProc(), FakeProc()
        tunnels, backend = registry(), Backend(old, new)
        t = open_one(tunnels, backend)
        old.exit_code = 1
        tunnels.check()
        tunnels.restart(t)  # type: ignore[arg-type]
        assert (t.status, t.proc) == ("up", new)  # type: ignore[attr-defined]
        assert len(backend.spawned) == 2

    def test_as_data(self) -> None:
        t = open_one(registry(), Backend())
        assert t.to_dict() == {  # type: ignore[attr-defined]
            "id": 1, "address": "localhost:9000", "path": "/prod/shop/svc/checkout", "target": "service/checkout",
            "remote": 8080, "status": "up", "detail": "", "held_by": "you", "started": "2026-12-04T12:00:00+00:00"}


class TestForeground:
    def test_hold_returns_when_interrupted_and_stops_the_tunnels(self) -> None:
        def interrupted(seconds: float) -> None:
            raise KeyboardInterrupt
        tunnels = registry(sleep=interrupted)
        t = open_one(tunnels, Backend())
        assert tunnels.hold([t]) is None  # type: ignore[list-item]
        assert tunnels.all() == []

    def test_hold_returns_the_reason_when_a_tunnel_goes_down(self) -> None:
        proc = FakeProc()
        tunnels = registry(sleep=lambda seconds: setattr(proc, "exit_code", 1))
        t = open_one(tunnels, Backend(proc))
        assert tunnels.hold([t]) == "Tunnel 1 to service/checkout went down"  # type: ignore[list-item]
        assert tunnels.all() == []


class TestPortIsFree:
    def test_a_listener_makes_a_port_busy_and_closing_it_frees_it(self) -> None:
        import socket

        from bcome.tunnels import port_is_free
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        conn, _ = server.accept()
        assert not port_is_free(port)
        for s in (client, conn, server):  # leaves the port in TIME_WAIT, which doesn't count as in use
            s.close()
        assert port_is_free(port)
