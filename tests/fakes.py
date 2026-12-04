from __future__ import annotations

import io
from typing import Any

from bcome.testing import FakeBackend
from tests import factories as f

__all__ = ["FakeBackend", "FakeProc", "xp_namespace", "cluster_backend"]


def xp_namespace() -> list[dict[str, Any]]:
    return [
        f.deployment("checkout"),
        f.pod("checkout-abc", labels={"app": "checkout"}),
        f.pod("checkout-def", labels={"app": "checkout"}, waiting="CrashLoopBackOff"),
        f.service("checkout"),
        f.ingress("public", "store.example.com", "checkout", path="/store"),
        f.cronjob("nightly"),
        f.job("nightly-123", owner="nightly", succeeded=1),
        f.pod("nightly-123-x", owner=("Job", "nightly-123"), phase="Succeeded"),
        f.item("HorizontalPodAutoscaler", "checkout",
               spec={"scaleTargetRef": {"kind": "Deployment", "name": "checkout"}, "maxReplicas": 4},
               status={"currentReplicas": 2, "desiredReplicas": 2}),
        f.item("Secret", "db-creds", type="Opaque", data={"password": "c2VjcmV0"}),
        f.item("KongConsumer", "mobile-app", metadata={"annotations": {"konghq.com/plugins": "rate-limit"}},
               credentials=["mobile-key"]),
        f.item("KongPlugin", "rate-limit"),
    ]


def cluster_backend() -> FakeBackend:
    return FakeBackend({"shop": xp_namespace(), "kong": [], "default": []}, crd_kinds=("KongConsumer", "KongPlugin"))


class FakeProc:
    """A kubectl process started in the background: running until `exit_code` is set or it is terminated."""

    def __init__(self, exit_code: int | None = None, stderr: str = "") -> None:
        self.exit_code = exit_code
        self.stderr = io.StringIO(stderr)
        self.terminated = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True
        self.exit_code = -15

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True
