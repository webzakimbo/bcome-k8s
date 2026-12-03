from __future__ import annotations

import socket
import subprocess
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from bcome.errors import KubectlError, NetworkError

READY_TIMEOUT_SECONDS = 10.0


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def can_connect(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


@contextmanager
def port_forward(
    backend: Any,
    namespace: str | None,
    target: str,
    remote_port: int,
    local_port: int | None = None,
    wait: float = READY_TIMEOUT_SECONDS,
    connect: Callable[[int], bool] = can_connect,
) -> Iterator[int]:
    """Run `kubectl port-forward` for the duration of the block and yield the local port."""
    local = local_port or free_port()
    proc = backend.spawn(["port-forward", target, f"{local}:{remote_port}"], namespace=namespace)
    try:
        deadline = time.monotonic() + wait
        while not connect(local):
            if proc.poll() is not None:
                lines = (proc.stderr.read() if proc.stderr else "").strip().splitlines()
                raise KubectlError(f"Tunnel to {target} failed", hint=lines[-1] if lines else "kubectl exited")
            if time.monotonic() > deadline:
                raise NetworkError(f"Tunnel to {target} was not ready after {wait:g}s",
                                   hint="Check the pod is running and the port is right.")
            time.sleep(0.1)
        yield local
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
