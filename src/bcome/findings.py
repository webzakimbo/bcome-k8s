"""What `status` reports: each object's own problems, adjusted by a project's thresholds (D43, D45)."""
from __future__ import annotations

from datetime import datetime

from bcome.config import StatusSettings
from bcome.k8s.model import Finding, Health, Resource, Status, finding, parse_time

# A pod in one of these is on its way up: not a problem until it has been at it longer than `pending`.
STARTING = frozenset({"Pending", "ContainerCreating", "PodInitializing", "Unschedulable"})


def findings_for(resources: list[tuple[str, Resource]], settings: StatusSettings, now: datetime) -> list[Finding]:
    """The findings among these (path, resource) pairs, ranked worst first."""
    found = []
    for path, resource in resources:
        item = _finding(path, resource, settings, now)
        if item is not None and item.status.reason not in settings.ignore:
            found.append(item)
    return rank(found)


def _finding(path: str, r: Resource, settings: StatusSettings, now: datetime) -> Finding | None:
    item = finding(path, r)
    if r.kind.name != "Pod":
        return item
    if item is not None and item.status.health == Health.WARN and item.status.reason in STARTING:
        started = item.status.since or parse_time(r.metadata.get("creationTimestamp"))
        if started is not None and now - started < settings.pending:
            return None
    if item is None and r.restarts >= settings.restarts:
        return Finding(path, r.kind.name, Status(f"Running, {r.restarts} restarts", Health.WARN, "Restarting",
                                                 _last_restart(r)))
    return item


def _last_restart(pod: Resource) -> datetime | None:
    times = [parse_time(((s.get("lastState") or {}).get("terminated") or {}).get("finishedAt"))
             for s in pod.state.get("containerStatuses") or []]
    known = [t for t in times if t is not None]
    return max(known) if known else None


def rank(found: list[Finding]) -> list[Finding]:
    """Bad before warn; within each, the longest-standing first, then those with no known start; then by path."""
    def key(x: Finding) -> tuple[bool, bool, float, str]:
        since = x.status.since
        return (x.status.health != Health.BAD, since is None, since.timestamp() if since else 0.0, x.path)
    return sorted(found, key=key)
