from __future__ import annotations

from dataclasses import dataclass, field

from bcome.k8s.model import BULK_KINDS, Resource, resolve_kind, selector_matches
from bcome.k8s.relations import ingress_backends
from bcome.k8s.store import NamespaceStore

DEFAULT_APP_LABELS: tuple[str, ...] = ("app.kubernetes.io/name", "app", "k8s-app")
_WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet")
_KIND_ORDER = {k.name: i for i, k in enumerate(BULK_KINDS)}


@dataclass
class App:
    name: str
    members: list[Resource] = field(default_factory=list)


def _label_app(labels: dict[str, str], keys: tuple[str, ...]) -> str | None:
    return next((labels[k] for k in keys if labels.get(k)), None)


def _template_labels(r: Resource) -> dict[str, str]:
    template = r.spec.get("template") or ((r.spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}
    return (template.get("metadata") or {}).get("labels") or {}


def group_apps(store: NamespaceStore, keys: tuple[str, ...] = DEFAULT_APP_LABELS) -> list[App]:
    """Group a namespace's resources into apps: by label, then by what selects or routes to them."""
    resources = [r for kind in BULK_KINDS for r in store.resources(kind)]
    owner: dict[int, str] = {}
    pods = [r for r in resources if r.kind.name == "Pod"]
    for r in resources:
        name = _label_app(r.labels, keys) or _label_app(_template_labels(r), keys)
        if name:
            owner[id(r)] = name
    for r in resources:
        if id(r) in owner or (r.kind.name not in _WORKLOADS and r.kind.name != "Service"):
            continue
        selector = r.spec.get("selector") or {}
        selected = next((owner[id(p)] for p in pods if id(p) in owner and selector_matches(selector, p.labels)), None)
        if selected:
            owner[id(r)] = selected
    by_name = {(r.kind.name, r.name): r for r in resources}
    for r in resources:
        if id(r) in owner:
            continue
        if r.kind.name == "Ingress":
            targets = [by_name.get(("Service", n)) for n in ingress_backends(r)]
        elif r.kind.name == "HorizontalPodAutoscaler":
            ref = r.spec.get("scaleTargetRef") or {}
            kind = resolve_kind(str(ref.get("kind", "")))
            targets = [by_name.get((kind.name, str(ref.get("name")))) if kind else None]
        else:
            continue
        found = next((owner[id(t)] for t in targets if t is not None and id(t) in owner), None)
        if found:
            owner[id(r)] = found
    apps: dict[str, App] = {}
    for r in resources:
        if id(r) in owner:
            apps.setdefault(owner[id(r)], App(owner[id(r)])).members.append(r)
    for app in apps.values():
        app.members.sort(key=lambda r: (_KIND_ORDER.get(r.kind.name, 99), r.name))
    return [apps[n] for n in sorted(apps)]
