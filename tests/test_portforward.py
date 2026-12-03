from __future__ import annotations

import io
from typing import Any

import pytest

from bcome.errors import KubectlError, NetworkError
from bcome.portforward import free_port, port_forward


class FakeProc:
    def __init__(self, exit_code: int | None = None, stderr: str = "") -> None:
        self.exit_code = exit_code
        self.stderr = io.StringIO(stderr)
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.killed = True


class FakeBackend:
    def __init__(self, proc: FakeProc) -> None:
        self.proc = proc
        self.spawned: list[tuple[list[str], str | None]] = []

    def spawn(self, args: list[str], namespace: str | None = None) -> FakeProc:
        self.spawned.append((args, namespace))
        return self.proc


class TestPortForward:
    def test_yields_the_local_port_and_stops_the_tunnel(self) -> None:
        backend = FakeBackend(FakeProc())
        with port_forward(backend, "shop", "service/store", 8080, local_port=4321, connect=lambda port: True) as port:
            assert port == 4321
        assert backend.spawned == [(["port-forward", "service/store", "4321:8080"], "shop")]
        assert backend.proc.terminated

    def test_kubectl_exit_reports_its_error(self) -> None:
        backend = FakeBackend(FakeProc(exit_code=1, stderr="error: services \"store\" not found\n"))
        with pytest.raises(KubectlError, match="Tunnel to service/store failed") as exc:
            with port_forward(backend, "shop", "service/store", 8080, connect=lambda port: False):
                pass
        assert "not found" in exc.value.hint

    def test_timeout(self) -> None:
        backend = FakeBackend(FakeProc())
        with pytest.raises(NetworkError, match="not ready"):
            with port_forward(backend, "shop", "service/store", 8080, connect=lambda port: False, wait=0.05):
                pass
        assert backend.proc.terminated

    def test_kills_a_tunnel_that_will_not_stop(self) -> None:
        import subprocess

        class Stubborn(FakeProc):
            def wait(self, timeout: float | None = None) -> int:
                raise subprocess.TimeoutExpired("kubectl", timeout or 0)
        backend = FakeBackend(Stubborn())
        with port_forward(backend, "shop", "service/store", 8080, connect=lambda port: True):
            pass
        assert backend.proc.killed

    def test_free_port(self) -> None:
        port = free_port()
        assert 1024 < port < 65536

    def test_default_connect_probe(self) -> None:
        from bcome.portforward import can_connect
        assert can_connect(free_port()) is False
