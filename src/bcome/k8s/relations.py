from __future__ import annotations

from typing import Any

from bcome.k8s.model import Container, Resource, containers_of, resolve_kind, selector_matches
from bcome.k8s.store import NamespaceStore

RELATED_KINDS = frozenset({
    "Pod", "Deployment", "StatefulSet", "DaemonSet", "Service", "CronJob", "Job", "Ingress",
    "HorizontalPodAutoscaler",
})


def related(resource: Resource, store: NamespaceStore) -> list[Resource | Container]:
    kind = resource.kind.name
    if kind == "Pod":
        return list(containers_of(resource))
    if kind in ("Deployment", "StatefulSet", "DaemonSet", "Service"):
        selector = resource.spec.get("selector") or {}
        return [p for p in _pods(store) if selector_matches(selector, p.labels)]
    if kind == "CronJob":
        return [j for j in store.resources(_kind("job")) if j.owned_by("CronJob", resource.name)]
    if kind == "Job":
        return [p for p in _pods(store) if p.owned_by("Job", resource.name)]
    if kind == "Ingress":
        names = ingress_backends(resource)
        services = {s.name: s for s in store.resources(_kind("svc"))}
        return [services[n] for n in names if n in services]
    if kind == "HorizontalPodAutoscaler":
        target = resource.spec.get("scaleTargetRef") or {}
        target_kind = resolve_kind(str(target.get("kind", "")))
        if target_kind is None:
            return []
        return [r for r in store.resources(target_kind) if r.name == target.get("name")]
    return []


def ingress_backends(ingress: Resource) -> list[str]:
    names: list[str] = []
    backends: list[dict[str, Any]] = []
    if ingress.spec.get("defaultBackend"):
        backends.append(ingress.spec["defaultBackend"])
    for rule in ingress.spec.get("rules") or []:
        for path in ((rule.get("http") or {}).get("paths")) or []:
            backends.append(path.get("backend") or {})
    for backend in backends:
        name = (backend.get("service") or {}).get("name") or backend.get("serviceName")
        if name and name not in names:
            names.append(str(name))
    return names


def _pods(store: NamespaceStore) -> list[Resource]:
    return store.resources(_kind("po"))


def _kind(token: str):  # noqa: ANN202 - built-in kinds always resolve
    kind = resolve_kind(token)
    assert kind is not None
    return kind
