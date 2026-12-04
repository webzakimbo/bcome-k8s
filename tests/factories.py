from __future__ import annotations

from typing import Any

CREATED = "2026-12-01T10:00:00Z"


def item(kind: str, name: str, namespace: str = "shop", **extra: Any) -> dict[str, Any]:
    metadata: dict[str, Any] = {"name": name, "namespace": namespace, "creationTimestamp": CREATED, "uid": f"uid-{name}"}
    metadata.update(extra.pop("metadata", {}))
    return {"kind": kind, "metadata": metadata, **extra}


def pod(
    name: str,
    labels: dict[str, str] | None = None,
    phase: str = "Running",
    ready: bool = True,
    restarts: int = 0,
    waiting: str | None = None,
    owner: tuple[str, str] | None = None,
    containers: tuple[str, ...] = ("app",),
    conditions: list[dict[str, Any]] | None = None,
    **metadata: Any,
) -> dict[str, Any]:
    statuses = []
    for cname in containers:
        state: dict[str, Any] = {"waiting": {"reason": waiting}} if waiting else {"running": {"startedAt": CREATED}}
        statuses.append({"name": cname, "ready": ready and not waiting, "restartCount": restarts, "state": state, "image": f"repo/{cname}:1.0"})
    meta: dict[str, Any] = {"labels": labels or {}, **metadata}
    if owner:
        meta["ownerReferences"] = [{"kind": owner[0], "name": owner[1]}]
    return item(
        "Pod", name,
        metadata=meta,
        spec={"containers": [{"name": c, "image": f"repo/{c}:1.0", "env": [{"name": "A", "value": "1"}]} for c in containers],
              "initContainers": []},
        status={"phase": phase, "containerStatuses": statuses, **({"conditions": conditions} if conditions else {})},
    )


def condition(type_: str, status: str, reason: str = "", since: str = CREATED) -> dict[str, Any]:
    """A status condition as Kubernetes reports it."""
    return {"type": type_, "status": status, "reason": reason, "lastTransitionTime": since}


def deployment(name: str, replicas: int = 2, ready: int = 2, labels: dict[str, str] | None = None,
               conditions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return item(
        "Deployment", name,
        spec={"replicas": replicas, "selector": {"matchLabels": labels or {"app": name}},
              "template": {"spec": {"containers": [{"name": "app", "image": f"registry.example/team/{name}:1.4.2"}]}}},
        status={"readyReplicas": ready, "updatedReplicas": ready, "replicas": replicas,
                **({"conditions": conditions} if conditions else {})},
    )


def service(name: str, selector: dict[str, str] | None = None, port: int = 8080) -> dict[str, Any]:
    return item(
        "Service", name,
        spec={"type": "ClusterIP", "selector": selector if selector is not None else {"app": name},
              "ports": [{"name": "http", "port": port, "targetPort": port, "protocol": "TCP"}]},
    )


def ingress(name: str, host: str, service_name: str, path: str = "/") -> dict[str, Any]:
    return item(
        "Ingress", name,
        spec={"rules": [{"host": host, "http": {"paths": [
            {"path": path, "backend": {"service": {"name": service_name, "port": {"number": 8080}}}}]}}]},
    )


def cronjob(name: str, suspend: bool = False) -> dict[str, Any]:
    return item("CronJob", name, spec={"schedule": "*/5 * * * *", "suspend": suspend},
                status={"lastScheduleTime": CREATED})


def job(name: str, owner: str | None = None, succeeded: int = 0, failed: bool = False, active: int = 0) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if owner:
        meta["ownerReferences"] = [{"kind": "CronJob", "name": owner}]
    conditions = [{"type": "Failed", "status": "True"}] if failed else (
        [{"type": "Complete", "status": "True"}] if succeeded else [])
    return item("Job", name, metadata=meta, spec={"completions": 1},
                status={"succeeded": succeeded, "active": active, "conditions": conditions})
