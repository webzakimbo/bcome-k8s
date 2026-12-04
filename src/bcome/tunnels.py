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
RECONNECT_DELAYS = (1.0, 2.0, 5.0, 10.0, 30.0)  # seconds between attempts; the last repeats
WATCH_SECONDS = 1.0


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
    owner: str = ""  # the workload or app a pod tunnel belongs to: where `tunnels restart` finds a sibling
    status: str = "connecting"  # connecting, up, reconnecting (a service, by itself), down
    detail: str = ""  # kubectl's last word when it stopped
    reconnects: int = 0
    proc: Any = field(default=None, repr=False)
    attempts: int = field(default=0, repr=False)
    next_try: float = field(default=0.0, repr=False)

    @property
    def heals(self) -> bool:
        """A service tunnel reconnects by itself: its pod may go, the service stays. A pod tunnel can't."""
        return self.target.startswith("service/")

    @property
    def address(self) -> str:
        return f"localhost:{self.local}"

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "address": self.address, "path": self.path, "target": self.target,
                "remote": self.remote, "status": self.status, "detail": self.detail, "held_by": self.held_by,
                "started": self.started.isoformat(), "reconnects": self.reconnects}


class Tunnels:
    """The tunnels one bcome process holds. Thread-safe: a shell's toolbar reads it while commands change it."""

    def __init__(
        self,
        connect: Callable[[int], bool] = can_connect,
        is_free: Callable[[int], bool] = port_is_free,
        now: Callable[[], datetime] | None = None,
        wait: float = READY_TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._connect, self._is_free, self._wait, self._sleep, self._clock = connect, is_free, wait, sleep, clock
        self._stop_watching: threading.Event | None = None
        self._watcher: threading.Thread | None = None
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

    def ensure_unheld(self, local: int) -> None:
        holder = next((t for t in self.all() if t.local == local), None)
        if holder is not None:
            raise UsageError(f"localhost:{local} is already tunnel {holder.id}",
                             hint=f"Pick another local port, or `tunnels stop {holder.id}`.")

    def record(self, target: str, path: str, namespace: str | None, remote: int, local: int, held_by: str) -> Tunnel:
        """List a tunnel something else runs (a plugin's `ctx.port_forward`), so it is seen and its port is held."""
        with self._lock:
            number, self._next = self._next, self._next + 1
            tunnel = Tunnel(number, path, target, namespace, remote, local, held_by, None, self._now(), status="up")
            self._tunnels.append(tunnel)
        return tunnel

    def forget(self, tunnel: Tunnel) -> None:
        with self._lock:
            if tunnel in self._tunnels:
                self._tunnels.remove(tunnel)

    def open(self, backend: Any, namespace: str | None, target: str, path: str, remote: int, local: int,
             held_by: str = "you", owner: str = "") -> Tunnel:
        """Start a tunnel and return it once localhost:LOCAL answers; raise and hold nothing if it doesn't."""
        self.ensure_unheld(local)
        if not self._is_free(local):
            raise UsageError(f"localhost:{local} is in use by another program",
                             hint=f"Pick another local port: tunnel PATH OTHER:{remote}")
        with self._lock:
            number, self._next = self._next, self._next + 1
        tunnel = Tunnel(number, path, target, namespace, remote, local, held_by, backend, self._now(), owner)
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
        """Notice tunnels whose kubectl has exited: a service's starts reconnecting, a pod's is down, each with
        kubectl's last line. Returns the ones newly down. Starts nothing, so it is cheap enough for a toolbar."""
        newly = []
        for tunnel in self.all():
            if tunnel.status == "up" and tunnel.proc is not None and tunnel.proc.poll() is not None:
                tunnel.detail = _last_line(tunnel.proc)
                if tunnel.heals:
                    tunnel.status, tunnel.attempts, tunnel.next_try = "reconnecting", 0, self._clock()
                else:
                    tunnel.status = "down"
                    newly.append(tunnel)
        return newly

    def keep_alive(self) -> list[Tunnel]:
        """`check`, then try once more each reconnecting tunnel that is due, backing off between tries."""
        newly = self.check()
        for tunnel in self.all():
            if tunnel.status != "reconnecting" or self._clock() < tunnel.next_try:
                continue
            try:
                self._start(tunnel)
            except (KubectlError, NetworkError) as exc:
                tunnel.status, tunnel.detail = "reconnecting", exc.hint or exc.message
                tunnel.next_try = self._clock() + RECONNECT_DELAYS[min(tunnel.attempts, len(RECONNECT_DELAYS) - 1)]
                tunnel.attempts += 1
                continue
            tunnel.reconnects, tunnel.attempts, tunnel.detail = tunnel.reconnects + 1, 0, ""
            if tunnel not in self.all():  # stopped while it reconnected
                _terminate(tunnel.proc)
        return newly

    @property
    def watching(self) -> bool:
        return self._watcher is not None and self._watcher.is_alive()

    def watch(self, interval: float = WATCH_SECONDS) -> None:
        """Keep tunnels alive from a background thread, as the shell does while it waits for a line."""
        if self.watching:
            return
        stop = self._stop_watching = threading.Event()

        def loop() -> None:
            while not stop.wait(interval):
                self.keep_alive()
        self._watcher = threading.Thread(target=loop, name="bcome-tunnels", daemon=True)
        self._watcher.start()

    def stop_watching(self) -> None:
        if self._stop_watching is not None:
            self._stop_watching.set()
        if self._watcher is not None:
            self._watcher.join(timeout=2)
        self._watcher = self._stop_watching = None

    def hold(self, tunnels: list[Tunnel]) -> str | None:
        """Keep these tunnels in the foreground until Ctrl-C (returns None) or one goes down (returns why).
        Either way they are stopped: this is how a one-shot `bcome PATH tunnel` behaves."""
        try:
            while True:
                self._sleep(HOLD_POLL_SECONDS)
                down = [t for t in self.keep_alive() if t in tunnels]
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
