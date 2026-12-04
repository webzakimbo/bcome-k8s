"""Tunnels bcome holds: `kubectl port-forward` processes that outlive the command that opened them (D40)."""
from __future__ import annotations

import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from bcome.errors import KubectlError, NetworkError, NotFoundError, UsageError
from bcome.portforward import READY_TIMEOUT_SECONDS, can_connect

HOLD_POLL_SECONDS = 0.5


def port_is_free(port: int) -> bool:
    """True when nothing on this machine listens on localhost:PORT."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # a port bcome just closed lingers in TIME_WAIT; that isn't "in use", a listener is
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


@dataclass(eq=False)
class Tunnel:
    id: int
    path: str  # the bcome path of what it reaches
    target: str  # what kubectl forwards to, e.g. service/checkout
    namespace: str | None
    remote: int
    local: int
    held_by: str  # "you", or the plugin that opened it
    backend: Any = field(repr=False)
    started: datetime
    status: str = "connecting"  # connecting, up, down
    detail: str = ""  # kubectl's last word when it stopped
    proc: Any = field(default=None, repr=False)

    @property
    def address(self) -> str:
        return f"localhost:{self.local}"

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "address": self.address, "path": self.path, "target": self.target,
                "remote": self.remote, "status": self.status, "detail": self.detail, "held_by": self.held_by,
                "started": self.started.isoformat()}


class Tunnels:
    """The tunnels one bcome process holds. Thread-safe: a shell's toolbar reads it while commands change it."""

    def __init__(
        self,
        connect: Callable[[int], bool] = can_connect,
        is_free: Callable[[int], bool] = port_is_free,
        now: Callable[[], datetime] | None = None,
        wait: float = READY_TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._connect, self._is_free, self._wait, self._sleep = connect, is_free, wait, sleep
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._tunnels: list[Tunnel] = []
        self._next = 1
        self._lock = threading.Lock()

    def all(self) -> list[Tunnel]:
        with self._lock:
            return list(self._tunnels)

    def __len__(self) -> int:
        return len(self._tunnels)

    def get(self, number: str) -> Tunnel:
        found = next((t for t in self.all() if str(t.id) == number), None)
        if found is None:
            known = ", ".join(str(t.id) for t in self.all()) or "none"
            raise NotFoundError(f"No tunnel {number}", hint=f"Tunnels held: {known}. `tunnels` lists them.")
        return found

    def next_free(self, start: int) -> int:
        """The first local port from START that no tunnel holds and nothing else listens on."""
        held = {t.local for t in self.all()}
        port = start
        while port in held or not self._is_free(port):
            port += 1
            if port > 65535:
                raise UsageError(f"No free local port from {start}", hint="Stop some tunnels: tunnels stop all")
        return port

    def open(self, backend: Any, namespace: str | None, target: str, path: str, remote: int, local: int,
             held_by: str = "you") -> Tunnel:
        """Start a tunnel and return it once localhost:LOCAL answers; raise and hold nothing if it doesn't."""
        holder = next((t for t in self.all() if t.local == local), None)
        if holder is not None:
            raise UsageError(f"localhost:{local} is already tunnel {holder.id}",
                             hint=f"Pick another local port (LOCAL:{remote}), or `tunnels stop {holder.id}`.")
        if not self._is_free(local):
            raise UsageError(f"localhost:{local} is in use by another program",
                             hint=f"Pick another local port: tunnel PATH OTHER:{remote}")
        with self._lock:
            number, self._next = self._next, self._next + 1
        tunnel = Tunnel(number, path, target, namespace, remote, local, held_by, backend, self._now())
        self._start(tunnel)
        with self._lock:
            self._tunnels.append(tunnel)
        return tunnel

    def _start(self, tunnel: Tunnel) -> None:
        tunnel.status, tunnel.detail = "connecting", ""
        proc = tunnel.backend.spawn(["port-forward", tunnel.target, f"{tunnel.local}:{tunnel.remote}"],
                                    namespace=tunnel.namespace)
        deadline = time.monotonic() + self._wait
        while not self._connect(tunnel.local):
            if proc.poll() is not None:
                raise KubectlError(f"Tunnel to {tunnel.target} failed", hint=_last_line(proc) or "kubectl exited")
            if time.monotonic() > deadline:
                _terminate(proc)
                raise NetworkError(f"Tunnel to {tunnel.target} was not ready after {self._wait:g}s",
                                   hint="Check the pod is running and the port is right.")
            time.sleep(0.1)
        tunnel.proc, tunnel.status = proc, "up"

    def restart(self, tunnel: Tunnel) -> None:
        if tunnel.proc is not None and tunnel.proc.poll() is None:
            _terminate(tunnel.proc)
        try:
            self._start(tunnel)
        except (KubectlError, NetworkError) as exc:
            tunnel.status, tunnel.detail = "down", exc.hint or exc.message
            raise

    def stop(self, tunnel: Tunnel) -> None:
        with self._lock:
            if tunnel in self._tunnels:
                self._tunnels.remove(tunnel)
        if tunnel.proc is not None:
            _terminate(tunnel.proc)

    def stop_all(self) -> int:
        held = self.all()
        for tunnel in held:
            self.stop(tunnel)
        return len(held)

    def check(self) -> list[Tunnel]:
        """Mark tunnels whose kubectl has exited as down, with its last line. Returns the ones newly down."""
        newly = []
        for tunnel in self.all():
            if tunnel.status == "up" and tunnel.proc is not None and tunnel.proc.poll() is not None:
                tunnel.status, tunnel.detail = "down", _last_line(tunnel.proc)
                newly.append(tunnel)
        return newly

    def hold(self, tunnels: list[Tunnel]) -> str | None:
        """Keep these tunnels in the foreground until Ctrl-C (returns None) or one goes down (returns why).
        Either way they are stopped: this is how a one-shot `bcome PATH tunnel` behaves."""
        try:
            while True:
                self._sleep(HOLD_POLL_SECONDS)
                down = [t for t in self.check() if t in tunnels]
                if down:
                    return f"Tunnel {down[0].id} to {down[0].target} went down"
        except KeyboardInterrupt:
            return None
        finally:
            for tunnel in tunnels:
                self.stop(tunnel)


def _last_line(proc: Any) -> str:
    text = proc.stderr.read() if getattr(proc, "stderr", None) else ""
    lines = (text or "").strip().splitlines()
    return lines[-1].strip() if lines else ""


def _terminate(proc: Any) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
