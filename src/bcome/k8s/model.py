from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class Health(Enum):
    OK = "ok"
    WARN = "warn"
    BAD = "bad"
    NEUTRAL = "neutral"


@dataclass(frozen=True)
class Status:
    """How something is, for people (`text`, `health`) and as data (`reason`, `since`).

    `reason` is a stable code for a problem: Kubernetes' own where it gives one (CrashLoopBackOff,
    ProgressDeadlineExceeded, BackoffLimitExceeded, Unschedulable), else bcome's (NotReady, Pending,
    Terminating, Failed). Empty when nothing is wrong. `since` is when the condition behind it began,
    where Kubernetes records that."""

    text: str
    health: Health = Health.NEUTRAL
    reason: str = ""
    since: datetime | None = None

    @property
    def problem(self) -> bool:
        return self.health in (Health.WARN, Health.BAD)

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "health": self.health.value, "reason": self.reason,
                "since": self.since.isoformat() if self.since else None}


@dataclass(frozen=True)
class Finding:
    """Something that isn't OK, at a path: the shape `status`, `explain` and agents work with."""

    path: str
    kind: str
    status: Status
    source: str = "bcome"  # or "check NAME" for a plugin's @check (D46)

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "kind": self.kind, "source": self.source, **self.status.to_dict()}


@dataclass(frozen=True)
class Kind:
    name: str
    plural: str
    short: str
    aliases: tuple[str, ...] = ()
    bulk: bool = True

    @property
    def tokens(self) -> set[str]:
        return {self.name.lower(), self.plural, self.short, *self.aliases}


KINDS: tuple[Kind, ...] = (
    Kind("Pod", "pods", "po", ("pod",)),
    Kind("Deployment", "deployments", "deploy", ("deployment",)),
    Kind("StatefulSet", "statefulsets", "sts"),
    Kind("DaemonSet", "daemonsets", "ds"),
    Kind("Service", "services", "svc", ("service",)),
    Kind("Ingress", "ingresses", "ing"),
    Kind("CronJob", "cronjobs", "cj"),
    Kind("Job", "jobs", "job"),
    Kind("HorizontalPodAutoscaler", "horizontalpodautoscalers", "hpa"),
    Kind("PersistentVolumeClaim", "persistentvolumeclaims", "pvc"),
    Kind("ConfigMap", "configmaps", "cm"),
    Kind("Secret", "secrets", "secret", bulk=False),
)
BULK_KINDS: tuple[Kind, ...] = tuple(k for k in KINDS if k.bulk)
_BY_TOKEN: dict[str, Kind] = {token: kind for kind in KINDS for token in kind.tokens}

_BAD_WAITING = frozenset({
    "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError",
    "CreateContainerError", "InvalidImageName", "RunContainerError", "ErrImageNeverPull",
})


def resolve_kind(token: str) -> Kind | None:
    return _BY_TOKEN.get(token.lower())


def dynamic_kind(name: str) -> Kind:
    return Kind(name=name, plural=name.lower(), short=name.lower(), bulk=False)


def kind_for_item(item: dict[str, Any]) -> Kind:
    name = str(item.get("kind") or "Unknown")
    return resolve_kind(name) or dynamic_kind(name)


def format_age(seconds: int) -> str:
    minutes, secs = divmod(max(seconds, 0), 60)
    hours, mins = divmod(minutes, 60)
    days, hrs = divmod(hours, 24)
    if days >= 10:
        return f"{days}d"
    if days:
        return f"{days}d{hrs}h" if hrs else f"{days}d"
    if hours:
        return f"{hours}h{mins}m" if mins else f"{hours}h"
    if minutes:
        return f"{minutes}m{secs}s" if secs else f"{minutes}m"
    return f"{secs}s"


def parse_time(value: Any) -> datetime | None:
    """A Kubernetes timestamp, or None if there isn't a valid one."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _condition(r: Resource, type_: str) -> dict[str, Any]:
    """The status condition of this type, or an empty dict."""
    return next((c for c in r.state.get("conditions") or [] if c.get("type") == type_), {})


def _since(condition: dict[str, Any]) -> datetime | None:
    return parse_time(condition.get("lastTransitionTime"))


def age_since(timestamp: Any, now: datetime | None = None) -> str:
    started = parse_time(timestamp)
    if started is None:
        return ""
    now = now or datetime.now(timezone.utc)
    return format_age(int((now - started).total_seconds()))


def short_image(image: str) -> str:
    return image.rsplit("/", 1)[-1]


def selector_matches(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    if "matchLabels" in selector or "matchExpressions" in selector:
        flat: dict[str, Any] = selector.get("matchLabels") or {}
        expressions: list[dict[str, Any]] = selector.get("matchExpressions") or []
    else:
        flat, expressions = selector, []
    if not flat and not expressions:
        return False
    if any(labels.get(k) != v for k, v in flat.items()):
        return False
    return all(_expression_matches(e, labels) for e in expressions)


def _expression_matches(expression: dict[str, Any], labels: dict[str, str]) -> bool:
    key, op = expression.get("key", ""), expression.get("operator")
    values = expression.get("values") or []
    if op == "In":
        return labels.get(key) in values
    if op == "NotIn":
        return labels.get(key) not in values
    if op == "Exists":
        return key in labels
    if op == "DoesNotExist":
        return key not in labels
    return False


@dataclass
class Resource:
    raw: dict[str, Any]
    kind: Kind = field(init=False)

    def __post_init__(self) -> None:
        self.kind = kind_for_item(self.raw)

    @property
    def metadata(self) -> dict[str, Any]:
        return self.raw.get("metadata") or {}

    @property
    def spec(self) -> dict[str, Any]:
        return self.raw.get("spec") or {}

    @property
    def state(self) -> dict[str, Any]:
        return self.raw.get("status") or {}

    @property
    def name(self) -> str:
        return str(self.metadata.get("name", ""))

    @property
    def namespace(self) -> str:
        return str(self.metadata.get("namespace", ""))

    @property
    def labels(self) -> dict[str, str]:
        return self.metadata.get("labels") or {}

    @property
    def annotations(self) -> dict[str, str]:
        return self.metadata.get("annotations") or {}

    def owned_by(self, kind: str, name: str) -> bool:
        return any(
            ref.get("kind") == kind and ref.get("name") == name
            for ref in self.metadata.get("ownerReferences") or []
        )

    def age(self, now: datetime | None = None) -> str:
        return age_since(self.metadata.get("creationTimestamp"), now)

    @property
    def restarts(self) -> int:
        return sum(int(s.get("restartCount", 0)) for s in self.state.get("containerStatuses") or [])

    @property
    def status(self) -> Status:
        handler = _STATUS.get(self.kind.name)
        return handler(self) if handler else Status("")

    @property
    def info(self) -> str:
        handler = _INFO.get(self.kind.name)
        return handler(self) if handler else ""


def _pod_status(r: Resource) -> Status:
    deleted = r.metadata.get("deletionTimestamp")
    if deleted:
        return Status("Terminating", Health.WARN, "Terminating", parse_time(deleted))
    phase = str(r.state.get("phase") or "Unknown")
    if phase == "Succeeded":
        return Status("Completed")
    if phase == "Failed":
        reason = str(r.state.get("reason") or "Failed")
        return Status(reason, Health.BAD, reason)
    not_ready_since = _since(_condition(r, "Ready"))
    statuses = r.state.get("containerStatuses") or []
    for s in [*(r.state.get("initContainerStatuses") or []), *statuses]:
        reason = ((s.get("state") or {}).get("waiting") or {}).get("reason")
        if reason in _BAD_WAITING:
            return Status(reason, Health.BAD, reason, not_ready_since)
    for s in statuses:
        reason = ((s.get("state") or {}).get("waiting") or {}).get("reason")
        if reason:
            return Status(reason, Health.WARN, reason, not_ready_since)
    if phase != "Running":
        scheduled = _condition(r, "PodScheduled")
        if scheduled.get("status") == "False" and scheduled.get("reason"):
            return Status(phase, Health.WARN, str(scheduled["reason"]), _since(scheduled))
        return Status(phase, Health.WARN, phase, parse_time(r.metadata.get("creationTimestamp")))
    ready = sum(1 for s in statuses if s.get("ready"))
    if statuses and ready == len(statuses):
        return Status(f"Running {ready}/{len(statuses)}", Health.OK)
    return Status(f"Running {ready}/{len(statuses)}", Health.WARN, "NotReady", not_ready_since)


def _replica_status(ready: int, desired: int, since: datetime | None = None) -> Status:
    text = f"{ready}/{desired}"
    if desired == 0:
        return Status(text)
    if ready >= desired:
        return Status(text, Health.OK)
    return Status(text, Health.BAD if ready == 0 else Health.WARN, "NotReady", since)


def _deployment_status(r: Resource) -> Status:
    """Ready against desired, and the rollout conditions: a rollout past its progress deadline is a
    problem even while the old replicas still serve, and a ReplicaSet that can't create pods is bad."""
    desired = int(r.spec.get("replicas", 1))
    ready = int(r.state.get("readyReplicas") or 0)
    failure = _condition(r, "ReplicaFailure")
    if failure.get("status") == "True":
        reason = str(failure.get("reason") or "ReplicaFailure")
        return Status(f"{ready}/{desired} {reason}", Health.BAD, reason, _since(failure))
    progressing = _condition(r, "Progressing")
    if progressing.get("status") == "False" and progressing.get("reason") == "ProgressDeadlineExceeded":
        return Status(f"{ready}/{desired} stalled", Health.BAD if ready == 0 else Health.WARN,
                      "ProgressDeadlineExceeded", _since(progressing))
    return _replica_status(ready, desired, _since(_condition(r, "Available")))


def _statefulset_status(r: Resource) -> Status:
    return _replica_status(int(r.state.get("readyReplicas") or 0), int(r.spec.get("replicas", 1)))


def _daemonset_status(r: Resource) -> Status:
    return _replica_status(int(r.state.get("numberReady") or 0), int(r.state.get("desiredNumberScheduled") or 0))


def _job_status(r: Resource) -> Status:
    conditions = {c.get("type"): c.get("status") for c in r.state.get("conditions") or []}
    if conditions.get("Failed") == "True":
        failed = _condition(r, "Failed")
        return Status("Failed", Health.BAD, str(failed.get("reason") or "Failed"), _since(failed))
    if conditions.get("Complete") == "True":
        return Status(f"Complete {r.state.get('succeeded', 0)}/{r.spec.get('completions', 1)}", Health.OK)
    if r.state.get("active"):
        return Status("Running")
    return Status("Pending")


def _cronjob_status(r: Resource) -> Status:
    if r.spec.get("suspend"):
        return Status("Suspended")
    return Status(str(r.spec.get("schedule", "")))


def _hpa_status(r: Resource) -> Status:
    return Status(
        f"{r.state.get('currentReplicas', 0)}/{r.state.get('desiredReplicas', 0)} "
        f"({r.spec.get('minReplicas', 1)}-{r.spec.get('maxReplicas', '?')})"
    )


def _pvc_status(r: Resource) -> Status:
    phase = str(r.state.get("phase") or "Unknown")
    health = {"Bound": Health.OK, "Pending": Health.WARN, "Lost": Health.BAD}.get(phase, Health.NEUTRAL)
    return Status(phase, health, phase if health in (Health.WARN, Health.BAD) else "")


_STATUS = {
    "Pod": _pod_status,
    "Deployment": _deployment_status,
    "StatefulSet": _statefulset_status,
    "DaemonSet": _daemonset_status,
    "Job": _job_status,
    "CronJob": _cronjob_status,
    "HorizontalPodAutoscaler": _hpa_status,
    "PersistentVolumeClaim": _pvc_status,
    "Service": lambda r: Status(str(r.spec.get("type", ""))),
}


def _workload_info(r: Resource) -> str:
    containers = ((r.spec.get("template") or {}).get("spec") or {}).get("containers") or []
    return ", ".join(short_image(str(c.get("image", ""))) for c in containers)


def _service_info(r: Resource) -> str:
    return ", ".join(f"{p.get('port')}/{p.get('protocol', 'TCP')}" for p in r.spec.get("ports") or [])


def _ingress_info(r: Resource) -> str:
    return ", ".join(str(rule.get("host") or "*") for rule in r.spec.get("rules") or [])


def _cronjob_info(r: Resource) -> str:
    last = age_since(r.state.get("lastScheduleTime"))
    return f"last run {last} ago" if last else "never run"


_INFO = {
    "Pod": lambda r: f"↺ {r.restarts}" if r.restarts else "",
    "Deployment": _workload_info,
    "StatefulSet": _workload_info,
    "DaemonSet": _workload_info,
    "Service": _service_info,
    "Ingress": _ingress_info,
    "CronJob": _cronjob_info,
}


@dataclass(frozen=True)
class Container:
    pod: Resource
    spec: dict[str, Any]
    state_data: dict[str, Any]
    init: bool = False

    @property
    def name(self) -> str:
        return str(self.spec.get("name", ""))

    @property
    def image(self) -> str:
        return str(self.spec.get("image", ""))

    @property
    def restarts(self) -> int:
        return int(self.state_data.get("restartCount", 0))

    @property
    def env(self) -> list[tuple[str, str]]:
        return [(str(e.get("name", "")), _env_value(e)) for e in self.spec.get("env") or []]

    @property
    def status(self) -> Status:
        state = self.state_data.get("state") or {}
        if "running" in state:
            if self.state_data.get("ready", True):
                return Status("Running", Health.OK)
            return Status("Running (not ready)", Health.WARN, "NotReady")
        if "waiting" in state:
            reason = str((state["waiting"] or {}).get("reason") or "Waiting")
            return Status(reason, Health.BAD if reason in _BAD_WAITING else Health.WARN, reason)
        if "terminated" in state:
            term = state["terminated"] or {}
            reason = str(term.get("reason") or "Terminated")
            if term.get("exitCode", 1) == 0:
                return Status(reason)
            return Status(reason, Health.BAD, reason, parse_time(term.get("finishedAt")))
        return Status("Unknown")


def _env_value(entry: dict[str, Any]) -> str:
    if "value" in entry:
        return str(entry["value"])
    source = entry.get("valueFrom") or {}
    for ref_type, ref in source.items():
        ref = ref or {}
        if "key" in ref:
            return f"<{ref_type} {ref.get('name', '')}/{ref['key']}>"
        detail = ref.get("fieldPath") or ref.get("resource") or ""
        return f"<{ref_type} {detail}>".replace(" >", ">")
    return ""


def containers_of(pod: Resource) -> list[Container]:
    statuses = {
        s.get("name"): s
        for s in [*(pod.state.get("initContainerStatuses") or []), *(pod.state.get("containerStatuses") or [])]
    }
    result = []
    for init, specs in ((True, pod.spec.get("initContainers") or []), (False, pod.spec.get("containers") or [])):
        for spec in specs:
            result.append(Container(pod=pod, spec=spec, state_data=statuses.get(spec.get("name"), {}), init=init))
    return result


def finding(path: str, resource: Resource) -> Finding | None:
    """A finding for this resource at this path, or None when nothing is wrong."""
    status = resource.status
    return Finding(path, resource.kind.name, status) if status.problem else None
