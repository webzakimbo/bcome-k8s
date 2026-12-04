from __future__ import annotations

import base64
import binascii
import json
import re
import shlex
from dataclasses import dataclass
from typing import Any, Callable, Sequence

import yaml
from rich.console import Group, RenderableType
from rich.text import Text

from bcome.commands.table import Command, CommandTable, Param
from bcome.config import ClusterConfig
from bcome.errors import Aborted, BcomeError, KubectlError, NotFoundError, UsageError
from bcome.fields import BCOME_FIELDS, Subject, compile_fields, value
from bcome.findings import findings_for, rank
from bcome.parallel import too_slow, within
from bcome.k8s.model import (
    Container,
    Finding,
    Health,
    Resource,
    Status,
    containers_of,
    format_age,
    parse_time,
    resolve_kind,
    short_image,
)
from bcome.selection import absolute, covers, resolve_many
from bcome.session import ExitRequested, Session
from bcome.toolshell import HELM, KUBECTL, Tool, run_tool, run_tool_shell
from bcome.tree import (
    AppNode,
    AppsNode,
    ClusterNode,
    CollectionNode,
    ContainerNode,
    GroupNode,
    KindNode,
    NamespaceNode,
    Node,
    ResourceNode,
    ViewContainerNode,
    ViewItemNode,
    ViewNode,
    ViewResourceNode,
    ViewsNode,
    resolve,
)
from bcome.ui import render
from bcome.tunnels import Tunnel

GROUPS = ("Navigate", "Inspect", "Interact", "Change", "Session")
WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet")
_PORTS_RE = re.compile(r"^\d{1,5}(:\d{1,5})?$")

Predicate = Callable[[Node], bool]

PATH = Param("path", "Where to run it (default: here)", positional=True, optional=True, completes="path")
OUTPUT = Param("output", "Machine-readable output", short="-o", choices=("json", "yaml"))
CONTAINER = Param("container", "Container name", short="-c", completes="container")


def kinds(*names: str) -> Predicate:
    def check(node: Node) -> bool:
        return isinstance(node, ResourceNode) and node.resource.kind.name in names
    return check


def either(*predicates: Predicate) -> Predicate:
    return lambda node: any(p(node) for p in predicates)


def is_container(node: Node) -> bool:
    return isinstance(node, ContainerNode)


def is_resource(node: Node) -> bool:
    return isinstance(node, ResourceNode)


def in_cluster(node: Node) -> bool:
    return node.cluster_node is not None


def is_view_group(node: Node) -> bool:
    """A view, or an abstract piece of one (a port, a rule): pods may be anywhere below it."""
    return isinstance(node, (ViewNode, ViewItemNode))


def has_pods(node: Node) -> bool:
    """Places that stand for several pods at once: a namespace, an app, a list of pods."""
    return isinstance(node, (NamespaceNode, AppNode)) or (isinstance(node, KindNode) and node.kind.name == "Pod")


def non_negative(text: str) -> int:
    value = int(text)
    if value < 0:
        raise UsageError("REPLICAS must be 0 or more")
    return value


def _backend(node: Node):  # noqa: ANN202
    cluster = node.cluster_node
    assert cluster is not None
    return cluster.backend


def _namespace(node: Node) -> str:
    ns = node.namespace_node
    assert ns is not None
    return ns.segment


def _target(resource: Resource) -> str:
    return f"{resource.kind.name.lower()}/{resource.name}"


def _strip(raw: dict[str, Any]) -> dict[str, Any]:
    metadata = {k: v for k, v in (raw.get("metadata") or {}).items() if k != "managedFields"}
    return {**raw, "metadata": metadata} if "metadata" in raw else dict(raw)


HEALTH_KINDS = frozenset({"Pod", "Deployment", "StatefulSet", "DaemonSet", "Job", "PersistentVolumeClaim"})


def _health_summary(resources: list[Resource]) -> Text:
    resources = [r for r in resources if r.kind.name in HEALTH_KINDS]  # services etc. have no health
    counts = {h: 0 for h in Health}
    for r in resources:
        counts[r.status.health] += 1
    if counts[Health.NEUTRAL] == len(resources):
        return Text("")
    words = ((Health.OK, "ok"), (Health.WARN, "warn"), (Health.BAD, "bad"), (Health.NEUTRAL, "idle"))
    parts = [render.status_text(Status(f"{counts[h]} {word}", h)) for h, word in words if counts[h]]
    return Text(" · ", style="bc.muted").join(parts)


# --------------------------------------------------------------------------- navigate

def cmd_cd(session: Session, node: Node, args: dict[str, Any]) -> None:
    target = args["target"]
    if not target:
        session.navigate(session.root)
    elif target == "-":
        session.navigate(session.previous)
    else:
        session.navigate(session.resolve(target))


def cmd_go(session: Session, node: Node, args: dict[str, Any]) -> None:
    from bcome.search import best_is_clear, candidates, rank

    term = args["term"]
    ranked = rank(term, candidates(session))
    if not ranked:
        raise NotFoundError(f"Nothing matches '{term}'",
                            hint="go searches environments, this cluster's namespaces and namespaces you've opened.")
    if best_is_clear(term, ranked):
        session.navigate(ranked[0])
        return
    shown = ranked[:10]
    rows = [[str(i), Text(n.path, "bc.key"), n.type_label,
             render.status_text(n.resource.status) if isinstance(n, ResourceNode) else ""]
            for i, n in enumerate(shown, start=1)]
    session.out(render.table(["#", "PATH", "TYPE", "STATUS"], rows))
    try:
        answer = session.ask(f"Go to [1-{len(shown)}]: ").strip()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if not answer.isdigit() or not 1 <= int(answer) <= len(shown):
        raise Aborted("Nothing chosen.")
    session.navigate(shown[int(answer) - 1])


def cmd_ls(session: Session, node: Node, args: dict[str, Any]) -> None:
    if args["output"]:
        _emit(session, _raw_of(node), args["output"])
        return
    session.out(*_listing(session, node))


def _emit(session: Session, data: Any, fmt: str) -> None:
    if fmt == "json":
        session.out_raw(json.dumps(data, indent=2, default=str))
    else:
        session.out_raw(yaml.safe_dump(data, sort_keys=False, default_flow_style=False).rstrip())


def _raw_of(node: Node) -> Any:
    if isinstance(node, GroupNode):
        return [_env_record(c) for c in node.children()]
    if isinstance(node, ClusterNode):
        return [c.segment for c in node.children()]
    if isinstance(node, NamespaceNode):
        return {c.segment: [r.name for r in c.resources()] for c in node.children() if isinstance(c, KindNode)}
    if isinstance(node, AppsNode):
        return {a.name: [{"kind": r.kind.name, "name": r.name} for r in a.members] for a in node.namespace.apps()}
    if isinstance(node, AppNode):
        return [_with_view(_strip(r.raw), f"{kind.path}/{r.name}", r.status)
                for kind in node.children() if isinstance(kind, KindNode) for r in kind.resources()]
    if isinstance(node, KindNode):
        return [_with_view(_strip(r.raw), f"{node.path}/{r.name}", r.status) for r in node.resources()]
    if isinstance(node, ViewsNode):
        return {view.segment: view.view.description for view in node.children() if isinstance(view, ViewNode)}
    if isinstance(node, ViewNode):
        return [_raw_of(item) for item in node.children()]
    if isinstance(node, ViewItemNode):
        return node.raw
    if isinstance(node, ResourceNode):
        return _with_view(_strip(node.resource.raw), node.path, node.resource.status)
    assert isinstance(node, ContainerNode)
    return _with_view(node.container.spec, node.path, node.container.status)


def _with_view(raw: dict[str, Any], path: str, status: Status) -> dict[str, Any]:
    """Kubernetes' fields untouched, and bcome's view of the object beside them under `bcome` (D43)."""
    return {**raw, "bcome": {"path": path, "status": status.to_dict()}}


def _env_record(node: Node) -> dict[str, Any]:
    if isinstance(node, ClusterNode):
        c = node.config
        return {"name": c.name, "type": "cluster", "cluster_name": c.cluster_name, "account_id": c.account_id,
                "region": c.region, "profile": c.profile, "protected": c.protected}
    return {"name": node.segment, "type": "collection"}


_MARKS = {"selected": "● ", "above": "○ "}


def _marked(session: Session, path: str, text: Text) -> Text:
    """A name with a mark for the `workon` selection: ● selected, ○ something below it is selected."""
    if not session.selection:
        return text
    return Text(_MARKS.get(covers(session.selection, path) or "", "  "), "bc.highlight").append_text(text)


def _listing(session: Session, node: Node) -> list[RenderableType]:
    now = session.now()
    if isinstance(node, GroupNode):
        rows = []
        for child in node.children():
            if isinstance(child, ClusterNode):
                c: ClusterConfig = child.config
                note = Text("protected", "bc.protected") if c.protected else Text("")
                if c.description:
                    note.append(("  " if c.protected else "") + c.description, "bc.muted")
                rows.append([_marked(session, child.path, Text(c.name, "bc.env")), "cluster", c.cluster_name,
                             c.account_id, c.region, note])
            else:
                assert isinstance(child, CollectionNode)
                rows.append([_marked(session, child.path, Text(child.segment, "bc.env")), "collection", "", "", "",
                             Text(child.config.description, "bc.muted")])
        return [render.title("environments", node.path),
                render.table(["ENV", "TYPE", "CLUSTER", "ACCOUNT", "REGION", "NOTE"], rows)]
    if isinstance(node, ClusterNode):
        rows = []
        for ns in node.children():
            assert isinstance(ns, NamespaceNode)
            phase = str(ns.resource.state.get("phase", "")) if ns.resource else ""
            status = Status(phase, Health.OK if phase == "Active" else Health.NEUTRAL)
            rows.append([_marked(session, ns.path, Text(ns.segment, "bc.namespace")), render.status_text(status),
                         ns.resource.age(now) if ns.resource else ""])
        return [render.title("cluster", node.path), render.table(["NAME", "STATUS", "AGE"], rows)]
    if isinstance(node, NamespaceNode):
        rows = []
        for child in node.children():
            if isinstance(child, ViewsNode):
                rows.append([_marked(session, child.path, Text(child.segment, "bc.key")), str(len(child.children())),
                             "", Text("Views (k8_hierarchy.yml)", "bc.muted")])
                continue
            if isinstance(child, AppsNode):
                apps = node.apps()
                members = [r for app in apps for r in app.members]
                rows.append([_marked(session, child.path, Text(child.segment, "bc.key")), str(len(apps)),
                             _health_summary(members),
                             Text("Applications", "bc.muted")])
                continue
            assert isinstance(child, KindNode)
            resources = child.resources()
            rows.append([_marked(session, child.path, Text(child.segment, "bc.key")), str(len(resources)),
                         _health_summary(resources),
                         Text(child.kind.name, "bc.muted")])
        return [render.title("namespace", node.path), render.table(["KIND", "COUNT", "HEALTH", ""], rows)]
    if isinstance(node, AppsNode):
        rows = [[_marked(session, f"{node.path}/{a.name}", Text(a.name, "bc.key")),
                 Text(_member_counts(a.members), "bc.muted"), _health_summary(a.members)]
                for a in node.namespace.apps()]
        return [render.title("apps", node.path), render.table(["APP", "MEMBERS", "HEALTH"], rows)]
    if isinstance(node, AppNode):
        return [render.title("app", node.path), _resource_table(session, node.members())]
    if isinstance(node, KindNode):
        resources = node.resources()
        if not resources:
            return [render.title(node.kind.plural, node.path), render.info("    nothing here")]
        rows = [[_marked(session, f"{node.path}/{r.name}", Text(r.name, "bc.key")), render.status_text(r.status),
                 r.age(now), Text(r.info, "bc.muted")] for r in resources]
        return [render.title(node.kind.plural, node.path), render.table(["NAME", "STATUS", "AGE", "INFO"], rows)]
    if isinstance(node, ViewsNode):
        views = session.views
        assert views is not None
        rows = [[_marked(session, f"{node.path}/{v.name}", Text(v.name, "bc.key")), Text(v.description, "bc.muted"),
                 Text("default", "bc.highlight") if v.name == views.default_view else ""] for v in views.views]
        return [render.title("views", node.path), render.table(["VIEW", "DESCRIPTION", ""], rows)]
    if isinstance(node, (ViewNode, ViewItemNode)):
        out: list[RenderableType] = [render.title(node.type_label, node.path)]
        facts = _view_facts(node)
        if facts:
            out += [Text(""), render.key_values(facts)]
        children = node.children()
        if not children:
            return [*out, Text(""), render.info("    nothing below")]
        return [*out, _children_table(session, children)]
    if isinstance(node, ResourceNode):
        return _resource_listing(session, node)
    assert isinstance(node, ContainerNode)
    facts = _container_facts(node.container) + _view_facts(node)
    return [render.title("container", node.path), Text(""), render.key_values(facts)]


def _decorations(node: Node) -> list[tuple[str, str]]:
    """The decorator values a view gives an item (image, port, hostname, …); none outside views."""
    item = getattr(node, "item", None)
    return list(item.decorators) if item is not None else []


def _view_facts(node: Node) -> list[tuple[str, str | Text]]:
    facts: list[tuple[str, str | Text]] = []
    if isinstance(node, ViewNode):
        facts.append(("view", node.view.description))
    if isinstance(node, ViewItemNode) and node.item.status is not None:
        facts.append(("status", render.status_text(node.item.status)))
    return facts + [(name, value) for name, value in _decorations(node)]


def _children_table(session: Session, children: list[Node]) -> RenderableType:
    """What is below a place whose children differ in kind (view items): name, type, status and details."""
    now = session.now()
    rows: list[list[str | Text]] = []
    for child in children:
        if isinstance(child, ResourceNode):
            status, age, info = render.status_text(child.resource.status), child.resource.age(now), child.resource.info
        elif isinstance(child, ContainerNode):
            status, age, info = render.status_text(child.container.status), "", short_image(child.container.image)
        elif isinstance(child, ViewItemNode) and child.item.status is not None:
            status, age, info = render.status_text(child.item.status), "", ""
        else:
            status, age, info = Text(""), "", ""
        details = "  ".join([info, *(f"{name}: {value}" for name, value in _decorations(child))]).strip()
        rows.append([_marked(session, child.path, Text(child.segment, "bc.key")), child.type_label, status, age,
                     Text(details, "bc.muted")])
    return render.table(["NAME", "TYPE", "STATUS", "AGE", "INFO"], rows)


def _resource_listing(session: Session, node: ResourceNode) -> list[RenderableType]:
    r = node.resource
    facts: list[tuple[str, str | Text]] = [("status", render.status_text(r.status)), ("age", r.age(session.now()))]
    if r.info:
        facts.append(("info", r.info))
    facts += [(name, value) for name, value in _decorations(node)]
    out: list[RenderableType] = [render.title(r.kind.name, node.path), Text(""), render.key_values(facts)]
    children = node.children()
    if node.is_leaf:
        return out
    if not children:
        return [*out, Text(""), render.info("    no related resources")]
    if all(isinstance(c, ContainerNode) for c in children):
        rows = [[Text(c.container.name, "bc.key"), render.status_text(c.container.status),
                 str(c.container.restarts), Text(short_image(c.container.image), "bc.muted")]
                for c in children if isinstance(c, ContainerNode)]
        return [*out, render.table(["CONTAINER", "STATUS", "RESTARTS", "IMAGE"], rows)]
    if not all(isinstance(c, ResourceNode) and not isinstance(c, ViewResourceNode) for c in children):
        return [*out, _children_table(session, children)]
    resources = [c.resource for c in children if isinstance(c, ResourceNode)]
    return [*out, _resource_table(session, resources)]


def _resource_table(session: Session, resources: list[Resource]) -> RenderableType:
    now = session.now()
    rows = [[Text(r.name, "bc.key"), r.kind.short, render.status_text(r.status), r.age(now), Text(r.info, "bc.muted")]
            for r in resources]
    return render.table(["NAME", "KIND", "STATUS", "AGE", "INFO"], rows)


def _member_counts(members: list[Resource]) -> str:
    counts: dict[str, int] = {}
    for r in members:
        counts[r.kind.short] = counts.get(r.kind.short, 0) + 1
    return " · ".join(f"{n} {short}" for short, n in counts.items())


def _container_facts(c: Container) -> list[tuple[str, str | Text]]:
    ports = ", ".join(f"{p.get('containerPort')}/{p.get('protocol', 'TCP')}" for p in c.spec.get("ports") or [])
    facts: list[tuple[str, str | Text]] = [
        ("pod", c.pod.name), ("image", c.image), ("status", render.status_text(c.status)),
        ("restarts", str(c.restarts)), ("init", "yes" if c.init else "no"),
    ]
    if ports:
        facts.append(("ports", ports))
    facts.append(("env", f"{len(c.env)} variables (env shows them)"))
    return facts


def cmd_tree(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Draw what is below a place, level by level. A namespace is drawn as one hierarchy, not every way in."""
    depth, view = args["depth"], args["view"]
    if view is not None:
        views = session.views
        if views is None:
            raise NotFoundError("No views: there is no bcome/k8_hierarchy.yml in this project",
                                hint="See the Views page of the guide (bcome guide).")
        if view not in views.names:
            raise NotFoundError(f"No view '{view}'", hint=f"Views: {', '.join(views.names)}")
        if not isinstance(node, (GroupNode, ClusterNode, NamespaceNode)):
            raise UsageError("--view applies at a namespace, a cluster or above",
                             hint=f"To draw a view here, go to its namespace: tree --view {view}, or tree view/{view}")
    failures = _prefetch(session, node, depth)
    title = f"namespace · {_shape_name(node, view)}" if isinstance(node, NamespaceNode) else node.type_label
    session.out(render.tree(title, node.path, _branches(session, node, depth, failures, view)))


TREE_WORKERS = 8  # namespaces and clusters loaded at the same time by `tree`


def _shape_name(namespace: NamespaceNode, view: str | None = None) -> str:
    views = namespace.root.project.views
    chosen = view or (views.default_view if views is not None else None)
    return f"view {chosen}" if chosen else "workloads"


def _namespace_shape(namespace: NamespaceNode, view: str | None = None) -> list[Node]:
    """The one hierarchy `tree` draws for a namespace: the project's default view, or the built-in workloads.

    Workloads: deployments, statefulsets and daemonsets (with their pods), cronjobs (with their jobs), jobs no
    cronjob owns, and pods that none of these covers. Each object is drawn once, at its real path.
    """
    views = namespace.root.project.views
    chosen = view or (views.default_view if views is not None else None)
    if views is not None and chosen:
        return ViewNode(views.get(chosen), ViewsNode(namespace)).children()

    def of(token: str) -> list[Node]:
        kind = namespace.child(token)
        return kind.children() if kind is not None else []
    workloads = of("deploy") + of("sts") + of("ds")
    cronjobs = of("cj")
    jobs = [j for j in of("job") if not any(ref.get("kind") == "CronJob" for ref in
                                             (j.resource.metadata.get("ownerReferences") or []))
            if isinstance(j, ResourceNode)]
    covered = {pod.segment for owner in (*workloads, *of("job")) for pod in owner.children()
               if isinstance(pod, ResourceNode)}
    pods = [p for p in of("po") if p.segment not in covered]
    return workloads + cronjobs + jobs + pods


def _tree_children(node: Node, view: str | None = None) -> list[Node]:
    return _namespace_shape(node, view) if isinstance(node, NamespaceNode) else node.children()


def _prefetch(session: Session, node: Node, depth: int) -> dict[str, BcomeError]:
    """Load, in parallel, every cluster's namespaces and every namespace the tree will draw. Returns failures."""
    failures: dict[str, BcomeError] = {}

    def clusters_within(start: Node, left: int) -> list[tuple[ClusterNode, int]]:
        if left <= 0:
            return []
        if isinstance(start, ClusterNode):
            return [(start, left)]
        if isinstance(start, GroupNode):  # environments use a level; collections don't
            return [found for child in start.children()
                    for found in clusters_within(child, left if isinstance(child, CollectionNode) else left - 1)]
        return []

    seconds = session.root.project.settings.environment_timeout.total_seconds()

    def load(places: Sequence[Node], work: Callable[[Any], object]) -> None:
        """In parallel; one that fails is noted, one that doesn't answer in time is skipped (D50)."""
        _, errors, late = within(places, work, TREE_WORKERS, seconds)
        failures.update({place.path: exc for place, exc in errors.items()})
        failures.update({place.path: too_slow(place, seconds) for place in late})

    clusters = clusters_within(node, depth)
    namespaces: list[NamespaceNode] = []
    with _busy(session, f"loading {len(clusters)} environment{'s' if len(clusters) != 1 else ''}"):
        load([cluster for cluster, _ in clusters], lambda cluster: cluster.children())
    for cluster, left in clusters:
        if cluster.path not in failures and left > 1:
            namespaces += [ns for ns in cluster.children() if isinstance(ns, NamespaceNode)]
    if isinstance(node, NamespaceNode):
        namespaces = [node]
    if len(namespaces) > 1:
        with _busy(session, f"loading {len(namespaces)} namespaces"):
            load(namespaces, lambda ns: ns.store.present())
    return failures


def _busy(session: Session, label: str):  # noqa: ANN202
    from contextlib import nullcontext
    return render.busy(session.err)(label) if session.err.is_terminal else nullcontext()


def _branches(session: Session, node: Node, depth: int, failures: dict[str, BcomeError],
              view: str | None = None) -> list[render.Branch]:
    if depth <= 0:
        return []
    failed = failures.get(node.path)
    if failed is None:
        try:
            children = _tree_children(node, view)
        except BcomeError as exc:
            failed = exc
    if failed is not None:
        return [render.Branch(Text(f"✗ {failed.message}", "bc.bad"))]
    branches = []
    for child in children:
        label = _marked(session, child.path, _label(child, with_kind=isinstance(node, NamespaceNode)))
        below = depth if isinstance(child, CollectionNode) else depth - 1
        branches.append(render.Branch(label, _branches(session, child, below, failures, view)))
    return branches


def _label(node: Node, with_kind: bool = False) -> Text:
    """One row of `tree`. View items start with the view's label for them; `with_kind` names the kind."""
    item = getattr(node, "item", None)
    text = Text()
    if item is not None and item.label:
        text.append(f"{item.label} ", "bc.muted")
    elif with_kind and isinstance(node, ResourceNode):
        text.append(f"{node.resource.kind.short} ", "bc.muted")
    if isinstance(node, ResourceNode):
        r = node.resource
        text.append_text(Text.assemble((node.segment, "bc.key"), "  ", render.status_text(r.status)))
        if r.info:
            text.append(f"  {r.info}", "bc.muted")
    elif isinstance(node, ContainerNode):
        text.append_text(Text.assemble((node.segment, "bc.key"), "  ", render.status_text(node.container.status)))
        if item is None:
            text.append(f"  {node.container.image}", "bc.muted")
    elif isinstance(node, ViewItemNode):
        text.append(node.segment, "bc.key")
        if item.status is not None:
            text.append_text(Text("  ").append_text(render.status_text(item.status)))
    elif isinstance(node, ViewNode):
        text.append_text(Text.assemble((node.segment, "bc.key"), (f"  {node.view.description}", "bc.muted")))
    elif isinstance(node, ViewsNode):
        text.append_text(Text.assemble((node.segment, "bc.value"), ("  Views", "bc.muted")))
    else:
        return _plain_label(node)
    for name, value in _decorations(node):
        text.append(f"  {name}: {value}", "bc.muted")
    return text


def _plain_label(node: Node) -> Text:
    if isinstance(node, KindNode):
        return Text.assemble((node.segment, "bc.value"), (f"  {node.kind.name}", "bc.muted"))
    if isinstance(node, AppNode):
        return Text.assemble((node.segment, "bc.key"), "  ", _health_summary(node.members()))
    if isinstance(node, AppsNode):
        return Text.assemble((node.segment, "bc.value"), ("  Applications", "bc.muted"))
    style = "bc.namespace" if isinstance(node, NamespaceNode) else "bc.env"
    return Text.assemble((node.segment, style), (f"  {node.type_label}", "bc.muted"))


# --------------------------------------------------------------------------- inspect

def _resource_for(node: Node) -> Resource:
    if isinstance(node, ContainerNode):
        return node.pod
    assert isinstance(node, ResourceNode)
    return node.resource


def cmd_describe(session: Session, node: Node, args: dict[str, Any]) -> None:
    r = _resource_for(node)
    session.out_raw(_backend(node).text(["describe", r.kind.plural, r.name], namespace=_namespace(node)))


def cmd_yaml(session: Session, node: Node, args: dict[str, Any]) -> None:
    raw = node.container.spec if isinstance(node, ContainerNode) else _strip(_resource_for(node).raw)
    session.out(_highlight_yaml(yaml.safe_dump(raw, sort_keys=False, default_flow_style=False)))


_YAML_KEY = re.compile(r"^(\s*(?:- )?)([^:#\s][^:]*?):(\s|$)(.*)$")


def _highlight_yaml(text: str) -> Text:
    out = Text()
    for line in text.rstrip().splitlines():
        match = _YAML_KEY.match(line)
        if match:
            indent, key, sep, value = match.groups()
            out.append(indent)
            out.append(key, "bc.key")
            out.append(":" + sep)
            out.append(value, "bc.value")
        else:
            out.append(line, "bc.value")
        out.append("\n")
    return out


def _env_data(node: Node) -> dict[str, Any]:
    """The environment `env` shows, as data: references are shown as references, never resolved."""
    container = _pick_container(node, None)
    path = node.path if isinstance(node, ContainerNode) else f"{node.path}/{container.name}"
    return {"container": container.name, "path": path,
            "env": [{"name": name, "value": value} for name, value in container.env]}


def cmd_env(session: Session, node: Node, args: dict[str, Any]) -> None:
    data = _env_data(node)
    if args["output"]:
        _emit(session, data, args["output"])
    elif not data["env"]:
        session.out(render.info("No environment variables declared."))
    else:
        session.out(render.title(f"env {data['container']}", node.path), Text(""),
                    render.key_values([(e["name"], e["value"]) for e in data["env"]]))


def _decoded(resource: Resource) -> dict[str, str | bytes]:
    """A Secret's values: text where they are text, bytes where they are not."""
    values: dict[str, str | bytes] = {}
    for key, encoded in (resource.raw.get("data") or {}).items():
        try:
            data = base64.b64decode(str(encoded), validate=True)
        except (binascii.Error, ValueError):
            data = str(encoded).encode()
        try:
            values[str(key)] = data.decode("utf-8")
        except UnicodeDecodeError:
            values[str(key)] = data
    return values


def _shown(value: str | bytes) -> str:
    """A decoded value as it is displayed: text as it is, anything else as its size."""
    return value if isinstance(value, str) else f"<binary, {len(value)} bytes>"


def _secret_keys(session: Session, node: Node, words: list[str]) -> list[str]:
    """Completion for `decode -k`: the keys of the Secret the command is aimed at."""
    target = session.resolve(words[0]) if words else node
    return sorted(_decoded(target.resource)) if kinds("Secret")(target) else []  # type: ignore[attr-defined]


def cmd_decode(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Show a Secret's values decoded: all of them, or with -k one value alone (for piping)."""
    assert isinstance(node, ResourceNode)
    values = _decoded(node.resource)
    key = args["key"]
    if key is not None:
        if key not in values:
            raise NotFoundError(f"No key '{key}' in secret {node.resource.name}",
                                hint=f"Keys: {', '.join(sorted(values)) or 'none'}")
        value = values[key]
        if isinstance(value, bytes):
            raise UsageError(f"'{key}' is binary ({len(value)} bytes), so it isn't printed",
                             hint=f"k get secret {node.resource.name} -o jsonpath='{{.data.{key}}}' | base64 -d")
        session.out_raw(value)
    elif args["output"]:
        _emit(session, {k: _shown(v) for k, v in values.items()}, args["output"])
    elif not values:
        session.out(render.info("This secret has no data."))
    else:
        session.out(render.title("secret", node.path), Text(""),
                    render.key_values([(k, Text(_shown(v))) for k, v in values.items()]))


FIND_LIMIT = 20


def _looks_like_field(word: str) -> bool:
    return word in BCOME_FIELDS or word[:1] in (".", "{", "$")


def _get_prepare(args: dict[str, Any]) -> dict[str, Any]:
    """`get .spec.replicas` means here: a first word that is a field isn't a path."""
    if args["path"] and _looks_like_field(args["path"]):
        return {**args, "path": None, "fields": [args["path"], *(args["fields"] or [])]}
    return args


Redact = Callable[[dict[str, Any]], dict[str, Any]]


def _subject(node: Node, redact: Redact | None = None) -> Subject:
    """What fields are read from; `redact` hides what a caller mustn't see (an agent, D48)."""
    env = node.cluster_node.path.lstrip("/") if node.cluster_node else ""
    if isinstance(node, ContainerNode):
        c = node.container
        if redact:
            c = Container(pod=c.pod, spec=redact(c.spec), state_data=c.state_data, init=c.init)
        return Subject.of_container(node.path, c, env)
    assert isinstance(node, ResourceNode)
    return Subject.of_resource(node.path, Resource(redact(node.resource.raw)) if redact else node.resource, env)


def cmd_get(session: Session, node: Node, args: dict[str, Any]) -> None:
    """One object as data, or only the fields asked for: one field prints just its value, for scripts."""
    fields = compile_fields(args["fields"] or [])
    if not fields:
        _emit(session, _raw_of(node), args["output"] or "yaml")
        return
    subject = _subject(node)
    values = {f.text: value(f, subject, session.now()) for f in fields}
    if args["output"] or len(fields) > 1:
        _emit(session, values, args["output"] or "yaml")
        return
    only = values[fields[0].text]
    if isinstance(only, (dict, list)) and not all(isinstance(v, (str, int, float, bool)) for v in
                                                    (only if isinstance(only, list) else [None])):
        _emit(session, only, "yaml")
    elif isinstance(only, list):
        session.out_raw("\n".join(str(v) for v in only))
    else:
        session.out_raw("" if only is None else str(only))


def _find_data(session: Session, term: str, node: Node, limit: int) -> dict[str, Any]:
    """What `find` returns: matches for TERM at and below a place, best first, as `go` ranks them (D47)."""
    from bcome.search import _namespace_contents, rank
    unreadable: dict[str, BcomeError] = {}
    if isinstance(node, (GroupNode, ClusterNode)):
        unreadable.update(_prefetch(session, node, depth=99))
    found: dict[str, Node] = {}
    waiting = [node]
    while waiting:
        current = waiting.pop(0)
        if current is not node and not current.is_leaf:
            found.setdefault(current.path, current)
        if current.path in unreadable or not (current is node or isinstance(current, (GroupNode, ClusterNode,
                                                                                     NamespaceNode))):
            continue  # a namespace's contents include its apps and resources once; below them is repetition
        try:
            waiting += _namespace_contents(current) if isinstance(current, NamespaceNode) else current.children()
        except BcomeError as exc:
            unreadable[current.path] = exc
    ranked = rank(term, list(found.values()))
    return {
        "term": term, "path": node.path, "total": len(ranked),
        "matches": [{"path": n.path, "type": n.type_label,
                     "kind": n.resource.kind.name if isinstance(n, ResourceNode) else None,
                     "status": n.resource.status.to_dict() if isinstance(n, ResourceNode) else None}
                    for n in ranked[:limit]],
        "unreadable": [{"path": p, "error": e.message, "hint": e.hint} for p, e in sorted(unreadable.items())],
    }


def cmd_ui(session: Session, node: Node, args: dict[str, Any]) -> None:
    """The full-screen view here (D38, D53); the shell moves to wherever it is left."""
    if not session.interactive:
        raise UsageError("bcome ui needs a terminal", hint="Run it from iTerm2: bcome ui, or ui in the bcome shell.")
    try:
        import importlib
        fullscreen = importlib.import_module("bcome.ui.fullscreen")  # Textual comes with the ui extra
    except ImportError:
        raise UsageError("bcome ui needs the ui extra",
                         hint='Install it: pipx inject bcome-eks "textual==8.2.8"') from None
    place = fullscreen.run_page(session, node)
    if place is not None and place is not session.cwd:
        session.navigate(place)


def cmd_find(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Find things by part of their name, everywhere unless given a place: `go` without the jump."""
    data = _find_data(session, args["term"], node if args["path"] else session.root, args["limit"])
    if args["output"]:
        _emit(session, data, args["output"])
        return
    for item in data["unreadable"]:
        session.report(render.warning(f"Couldn't read {item['path']}: {item['error']}"))
    if not data["matches"]:
        session.out(render.info(f"Nothing matches '{data['term']}' in {data['path']}."))
        return
    rows = [[Text(m["path"], "bc.key"), m["type"],
             render.status_text(Status(m["status"]["text"], Health(m["status"]["health"])))
             if m["status"] else ""] for m in data["matches"]]
    out: list[RenderableType] = [render.table(["PATH", "TYPE", "STATUS"], rows)]
    if data["total"] > len(data["matches"]):
        out.append(render.info(f"    {len(data['matches'])} of {data['total']} matches · --limit N shows more"))
    session.out(*out)


def _query_data(session: Session, pattern: str, field_texts: list[str], redact: Redact | None = None) -> dict[str, Any]:
    """One row per object (or container) a pattern matches, with the fields asked for (status by default)."""
    fields = compile_fields(field_texts or ["status"])
    wanted = absolute(session.cwd.path, pattern)
    nodes, problems = resolve_many(session.root, [wanted], workers=TREE_WORKERS,
                                   seconds=session.root.project.settings.environment_timeout.total_seconds())
    unreadable = dict(problems)
    now = session.now()
    rows = []
    for node in nodes:
        try:
            targets = node.children() if isinstance(node, KindNode) else [node]
        except BcomeError as exc:
            unreadable[node.path] = exc
            continue
        for target in targets:
            if isinstance(target, (ResourceNode, ContainerNode)):
                subject = _subject(target, redact)
                rows.append({"path": target.path, **{f.text: value(f, subject, now) for f in fields}})
    return {"pattern": wanted, "fields": [f.text for f in fields], "rows": rows,
            "unreadable": [{"path": p, "error": e.message, "hint": e.hint} for p, e in sorted(unreadable.items())]}


def _cell_text(item: Any) -> str:
    if item is None:
        return ""
    if isinstance(item, list):
        return ", ".join(_cell_text(i) for i in item)
    if isinstance(item, dict):
        return json.dumps(item, separators=(",", ":"))
    return str(item)


def cmd_query(session: Session, node: Node, args: dict[str, Any]) -> None:
    """One row per match of a `workon` pattern, across environments, with the fields asked for (D47)."""
    data = _query_data(session, args["pattern"], args["fields"] or [])
    if args["output"]:
        _emit(session, data, args["output"])
        return
    for item in data["unreadable"]:
        session.report(render.warning(f"Couldn't read {item['path']}: {item['error']}"))
    if not data["rows"]:
        session.out(render.info(f"Nothing matches {data['pattern']}."))
        return
    rows = [[Text(r["path"], "bc.key"), *[_cell_text(r[f]) for f in data["fields"]]] for r in data["rows"]]
    count = len(data["rows"])
    session.out(render.table(["PATH", *data["fields"]], rows),
                render.info(f"    {count} row{'s' if count != 1 else ''}"))


def _status_resources(session: Session, nodes: list[Node]) -> tuple[list[tuple[str, Resource]],
                                                                  dict[str, NamespaceNode], dict[str, BcomeError]]:
    """Every object `status` looks at from these places, by its canonical path; the namespaces read; and the
    places that couldn't be read (an environment that can't be reached doesn't stop the rest)."""
    pairs: dict[str, Resource] = {}
    namespaces: dict[str, NamespaceNode] = {}
    unreadable: dict[str, BcomeError] = {}

    def add(r: Resource, ns: NamespaceNode | None) -> None:
        if ns is not None:
            namespaces.setdefault(ns.path, ns)
            pairs.setdefault(f"{ns.path}/{r.kind.short}/{r.name}", r)

    def add_namespace(ns: NamespaceNode) -> None:
        try:
            present = ns.store.present()
        except BcomeError as exc:
            unreadable[ns.path] = exc
            return
        namespaces.setdefault(ns.path, ns)
        for _, items in present:
            for r in items:
                add(r, ns)

    def namespaces_under(node: Node) -> list[NamespaceNode]:
        if node.path in unreadable:
            return []
        if isinstance(node, ClusterNode):
            return [c for c in node.children() if isinstance(c, NamespaceNode)]
        return [ns for child in node.children() for ns in namespaces_under(child)]

    for node in nodes:
        if isinstance(node, (GroupNode, ClusterNode)):
            unreadable.update(_prefetch(session, node, depth=99))
            for ns in namespaces_under(node):
                add_namespace(ns)
        elif isinstance(node, NamespaceNode):
            add_namespace(node)
        elif isinstance(node, (AppsNode, ViewsNode)):
            add_namespace(node.namespace)
        elif isinstance(node, AppNode):
            for r in node.members():
                add(r, node.namespace_node)
        elif isinstance(node, KindNode):
            for r in node.resources():
                add(r, node.namespace_node)
        elif isinstance(node, ContainerNode):
            add(node.pod, node.namespace_node)
        else:  # a resource and what it selects or owns, or a view and everything below it
            waiting = [node]
            while waiting:
                current = waiting.pop(0)
                if isinstance(current, ResourceNode):
                    add(current.resource, current.namespace_node)
                    if current is node:
                        waiting += [c for c in current.children() if isinstance(c, ResourceNode)]
                elif not isinstance(current, ContainerNode):
                    waiting += current.children()
    return list(pairs.items()), namespaces, unreadable


def _run_checks(session: Session, scope: list[Node], namespaces: dict[str, NamespaceNode],
                in_scope: set[str]) -> tuple[list[Finding], list[dict[str, str]]]:
    """Run plugins' @checks (D46) at the places they apply to within what `status` looked at: a namespace or
    an app at or below a place asked about, a resource whose canonical path was read. Failures are kept."""
    found: list[Finding] = []
    errors: list[dict[str, str]] = []

    def within(path: str) -> bool:
        return any(s.path == "/" or path == s.path or path.startswith(s.path + "/") for s in scope)

    for ns in namespaces.values():
        for check in session.table.checks:
            places: list[Node] = []
            if "namespace" in check.visits and within(ns.path):
                places.append(ns)
            if "app" in check.visits:
                apps = ns.child("app")
                places += [a for a in (apps.children() if apps else []) if within(a.path)]
            for short in sorted(check.visits - {"namespace", "app"}):
                kind = ns.child(short)
                places += [r for r in (kind.children() if kind else [])
                           if isinstance(r, ResourceNode) and f"{ns.path}/{short}/{r.resource.name}" in in_scope]
            for place in places:
                if not check.applies(place):
                    continue
                try:
                    results = check.run(session, place)
                    if not all(isinstance(x, Finding) for x in results):
                        raise UsageError("a check returns a list of ctx.finding(...)")
                    found += results
                except Exception as exc:  # a broken check must not stop status
                    error = exc.message if isinstance(exc, BcomeError) else f"{type(exc).__name__}: {exc}"
                    errors.append({"check": check.name, "path": place.path, "error": error})
    return found, errors


def _status_data(session: Session, nodes: list[Node]) -> dict[str, Any]:
    pairs, namespaces, unreadable = _status_resources(session, nodes)
    settings = session.root.project.settings.status
    found = findings_for(pairs, settings, session.now())
    extra, check_errors = _run_checks(session, nodes, namespaces, {path for path, _ in pairs})
    found = rank(found + [x for x in extra if x.status.reason not in settings.ignore])
    return {"path": nodes[0].path if len(nodes) == 1 else [n.path for n in nodes],
            "findings": [x.to_dict() for x in found], "namespaces": len(namespaces),
            "unreadable": [{"path": p, "error": e.message, "hint": e.hint} for p, e in sorted(unreadable.items())],
            "check_errors": check_errors, "_found": found}


def cmd_status(session: Session, node: Node, args: dict[str, Any]) -> None:
    """What isn't OK at and below a place (or a selection), worst first, each with the path to look at next."""
    nodes = session.targets or [node]
    data = _status_data(session, nodes)
    found = data.pop("_found")
    if args["output"]:
        _emit(session, data, args["output"])
        return
    where = nodes[0].path if len(nodes) == 1 else "the selection"
    for item in data["unreadable"]:
        session.report(render.warning(f"Couldn't read {item['path']}: {item['error']}"
                                      + (f" ({item['hint']})" if item["hint"] else "")))
    for item in data["check_errors"]:
        session.report(render.warning(f"Check {item['check']} failed at {item['path']}: {item['error']}"))
    count = data["namespaces"]
    namespaces = f"{count} namespace{'s' if count != 1 else ''}"
    if session.table.checks:
        namespaces += f" · checks: {', '.join(c.name for c in session.table.checks)}"
    if not found:
        session.out(render.success(f"Nothing wrong in {where} ({namespaces})."))
        return
    now = session.now()
    rows = [[render.status_text(x.status), Text(x.path, "bc.key"),
             format_age(int((now - x.status.since).total_seconds())) if x.status.since else "",
             Text(x.status.reason if x.status.reason != x.status.text else "", "bc.muted")] for x in found]
    session.out(render.title("status", where), render.table(["PROBLEM", "PATH", "FOR", "REASON"], rows),
                render.info(f"    {len(found)} problem{'s' if len(found) != 1 else ''} in {namespaces}"))


EXPLAIN_LOG_LINES = 20
EXPLAIN_EVENTS = 10
_REVISION = "deployment.kubernetes.io/revision"


def _explain_data(session: Session, node: Node, logs: bool = True) -> dict[str, Any]:
    """Everything about one thing that would take four or five commands to gather (D45). `logs=False`
    leaves out log lines, for callers that mustn't see them (an agent, with sensitive data off)."""
    only = node.container.name if isinstance(node, ContainerNode) else None
    target = node.parent if isinstance(node, ContainerNode) and node.parent else node
    r = _resource_for(node)
    pods = sorted({p.name: p for p, _ in _log_sources(target)}.values(), key=lambda p: p.name) \
        if r.kind.name != "Pod" else [r]
    unavailable: list[str] = []
    containers = []
    for pod in pods:
        for c in containers_of(pod):
            if only and c.name != only:
                continue
            last = (c.state_data.get("lastState") or {}).get("terminated") or {}
            containers.append({
                "pod": pod.name, "container": c.name, "init": c.init, "image": short_image(c.image),
                "state": c.status.text, "health": c.status.health.value, "reason": c.status.reason,
                "restarts": c.restarts,
                "last_exit": {"reason": last.get("reason", ""), "code": last.get("exitCode"),
                              "finished": last.get("finishedAt")} if last else None,
            })
    names = {r.name} | {p.name for p in pods}
    events: list[dict[str, Any]] = []
    namespace = target.namespace_node
    if namespace is not None:
        try:
            events = [e for e in _event_records(namespace, False) if e["object"].split("/", 1)[-1] in names]
        except BcomeError:
            unavailable.append("events")
    lines = []
    if logs:
        for c in containers:
            if c["health"] != "bad" and not (c["restarts"] and c["health"] != "ok"):
                continue
            argv = ["logs", f"pod/{c['pod']}", "-c", c["container"], "--tail", str(EXPLAIN_LOG_LINES)]
            previous = c["restarts"] > 0
            try:
                text = _backend(target).text(argv + (["--previous"] if previous else []), namespace=_namespace(target))
            except BcomeError:
                unavailable.append(f"logs of {c['pod']}/{c['container']}")
                continue
            lines.append({"pod": c["pod"], "container": c["container"], "previous": previous,
                          "lines": text.rstrip("\n").splitlines()})
    return {
        "path": target.path, "kind": r.kind.name, "name": r.name, "status": r.status.to_dict(),
        "conditions": [{"type": str(c.get("type", "")), "status": str(c.get("status", "")),
                        "reason": str(c.get("reason", "")), "message": str(c.get("message", "")),
                        "since": (t.isoformat() if (t := parse_time(c.get("lastTransitionTime"))) else None)}
                       for c in r.state.get("conditions") or []],
        "rollout": _rollout(r), "containers": containers, "events": events[-EXPLAIN_EVENTS:], "logs": lines,
        "related": [{"path": c.path, "kind": c.resource.kind.name, "status": c.resource.status.to_dict()}
                    for c in target.children() if isinstance(c, ResourceNode)],
        "unavailable": unavailable,
    }


def _rollout(r: Resource) -> dict[str, Any] | None:
    """Where a workload's rollout stands, or None for anything else."""
    kind, spec, state = r.kind.name, r.spec, r.state
    if kind == "DaemonSet":
        desired, ready = state.get("desiredNumberScheduled", 0), state.get("numberReady", 0)
        updated, available = state.get("updatedNumberScheduled", 0), state.get("numberAvailable", 0)
    elif kind in ("Deployment", "StatefulSet"):
        desired, ready = spec.get("replicas", 1), state.get("readyReplicas", 0)
        updated, available = state.get("updatedReplicas", 0), state.get("availableReplicas", ready)
    else:
        return None
    progressing = next((c for c in state.get("conditions") or [] if c.get("type") == "Progressing"), {})
    containers = ((spec.get("template") or {}).get("spec") or {}).get("containers") or []
    return {"desired": desired, "ready": ready, "updated": updated, "available": available,
            "revision": r.annotations.get(_REVISION, ""), "progress": str(progressing.get("reason", "")),
            "images": [short_image(str(c.get("image", ""))) for c in containers]}


EXPLAIN_LIMIT = 5  # problems explained at a place


def _explain_place_data(session: Session, nodes: list[Node], limit: int, logs: bool = True) -> dict[str, Any]:
    """`explain` at a place (D51): what `status` finds there, and the worst problems explained, each object once.
    A workload explained covers its pods; findings that aren't objects (a plugin's, on an app) are listed only."""
    data = _status_data(session, nodes)
    found = data.pop("_found")
    explained: list[dict[str, Any]] = []
    covered: set[tuple[str, str]] = set()  # (namespace path, pod name) already explained
    owners: set[str] = set()  # workloads whose failing pod was explained: the pod is their problem's cause
    left = 0
    for finding in found:
        namespace, name = finding.path.rsplit("/", 2)[0], finding.path.rsplit("/", 1)[-1]
        if (finding.kind == "Pod" and (namespace, name) in covered) or finding.path in owners:
            continue
        try:
            target = session.resolve(finding.path)
        except BcomeError:
            continue
        if not isinstance(target, (ResourceNode, ContainerNode)):
            continue
        if len(explained) >= limit:
            left += 1
            continue
        item = _explain_data(session, target, logs)
        explained.append(item)
        ns_path = target.namespace_node.path if target.namespace_node else ""
        covered |= {(ns_path, c["pod"]) for c in item["containers"]}
        if isinstance(target, ResourceNode) and target.resource.kind.name == "Pod":
            owner = _tunnel_owner(target, target.resource)
            if owner:
                owners.add(owner)
    return {**data, "explained": explained, "more": left}


def cmd_explain(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Everything about one object; at a place, the worst problems there, explained (D51)."""
    if not isinstance(node, (ResourceNode, ContainerNode)):
        nodes = session.targets or [node]
        data = _explain_place_data(session, nodes, args["limit"])
        if args["output"]:
            _emit(session, data, args["output"])
            return
        where = nodes[0].path if len(nodes) == 1 else "the selection"
        for item in data["unreadable"]:
            session.report(render.warning(f"Couldn't read {item['path']}: {item['error']}"))
        for item in data["check_errors"]:
            session.report(render.warning(f"Check {item['check']} failed at {item['path']}: {item['error']}"))
        if not data["findings"]:
            session.out(render.success(f"Nothing wrong in {where}."))
            return
        now = session.now()
        count = len(data["findings"])
        out: list[RenderableType] = [render.title("explain", where), render.info(
            f"    {count} problem{'s' if count != 1 else ''} here (status lists them); "
            f"the worst {len(data['explained'])} explained below")]
        for item in data["explained"]:
            out += [Text(""), render.target_heading(item["path"]), *_explain_lines(item, now)[1:]]
        if data["more"]:
            out += [Text(""), render.info(f"    {data['more']} more not explained: explain PATH, or --limit "
                                          f"{args['limit'] + data['more']}")]
        session.out(*out)
        return
    data = _explain_data(session, node)
    if args["output"]:
        _emit(session, data, args["output"])
        return
    session.out(*_explain_lines(data, session.now()))


def _explain_lines(data: dict[str, Any], now: Any) -> list[RenderableType]:
    """One explained object, for people: a title, a headline, then the sections that apply."""
    status = Status(data["status"]["text"], Health(data["status"]["health"]), data["status"]["reason"],
                    parse_time(data["status"]["since"]))
    head = Text.assemble(("    ", ""), (data["kind"].lower(), "bc.muted"), " ", (data["name"], "bc.key"), "   ")
    head.append_text(render.status_text(status))
    if status.reason and status.reason != status.text:
        head.append(f"  {status.reason}", "bc.muted")
    if status.since:
        head.append(f"  for {format_age(int((now - status.since).total_seconds()))}", "bc.muted")
    out: list[RenderableType] = [render.title("explain", data["path"]), head]

    def section(name: str, *body: RenderableType) -> None:
        out.extend([Text(""), Text(f"    {name}", "bc.header"), *body])

    if data["rollout"]:
        r = data["rollout"]
        section("ROLLOUT", render.key_values([
            ("ready", f"{r['ready']}/{r['desired']}"), ("updated", str(r["updated"])), ("available", str(r["available"])),
            ("revision", r["revision"] or "?"), ("progress", r["progress"] or "-"), ("images", ", ".join(r["images"]))]))
    if data["conditions"]:
        section("CONDITIONS", render.table(["TYPE", "STATUS", "REASON", "FOR", "MESSAGE"], [
            [Text(c["type"], "bc.key"), c["status"], c["reason"],
             format_age(int((now - t).total_seconds())) if (t := parse_time(c["since"])) else "",
             Text(c["message"], "bc.muted")] for c in data["conditions"]]))
    if data["containers"]:
        section("CONTAINERS", render.table(["POD", "CONTAINER", "STATE", "RESTARTS", "LAST EXIT", "IMAGE"], [
            [c["pod"], Text(c["container"], "bc.key"),
             render.status_text(Status(c["state"], Health(c["health"]))), str(c["restarts"]),
             f"{c['last_exit']['reason']} ({c['last_exit']['code']})" if c["last_exit"] else "",
             Text(c["image"], "bc.muted")] for c in data["containers"]]))
    if data["events"]:
        section("EVENTS", render.table(["AGE", "TYPE", "REASON", "OBJECT", "MESSAGE"], [
            [Resource({"metadata": {"creationTimestamp": e["time"]}}).age(now),
             Text(e["type"], "bc.warn" if e["type"] == "Warning" else "bc.muted"), Text(e["reason"], "bc.key"),
             e["object"], Text(e["message"], "bc.muted")] for e in data["events"]]))
    for item in data["logs"]:
        run = "previous run" if item["previous"] else "current run"
        section(f"LOGS {item['pod']}/{item['container']} ({run}, last {EXPLAIN_LOG_LINES} lines)",
                *[Text(f"      {line}") for line in item["lines"]] or [render.info("      (empty)")])
    if data["related"]:
        section("RELATED", render.table(["PATH", "KIND", "STATUS"], [
            [Text(x["path"], "bc.key"), x["kind"],
             render.status_text(Status(x["status"]["text"], Health(x["status"]["health"])))] for x in data["related"]]))
    if data["unavailable"]:
        out.extend([Text(""), render.info(f"    Couldn't read: {', '.join(data['unavailable'])}")])
    return out


def _event_records(node: Node, warnings_only: bool) -> list[dict[str, Any]]:
    """The events `events` shows, oldest first, as data. `path` is the bcome path of the object an
    event is about, or None for a kind bcome doesn't list."""
    backend = _backend(node)
    if isinstance(node, ClusterNode):
        data = backend.get_json(["get", "events", "-A"])
    elif isinstance(node, (ResourceNode, ContainerNode)):
        r = _resource_for(node)
        selector = f"involvedObject.name={r.name},involvedObject.kind={r.kind.name}"
        data = backend.get_json(["get", "events", "--field-selector", selector], namespace=_namespace(node))
    else:
        data = backend.get_json(["get", "events"], namespace=_namespace(node))
    items = [e for e in data.get("items") or [] if not warnings_only or e.get("type") == "Warning"]
    items.sort(key=_event_time)
    cluster = _cluster_path(node)
    records = []
    for e in items:
        obj = e.get("involvedObject") or {}
        namespace = str(obj.get("namespace") or (e.get("metadata") or {}).get("namespace") or "")
        kind = resolve_kind(str(obj.get("kind", "")))
        name = str(obj.get("name", ""))
        records.append({
            "time": _event_time(e), "namespace": namespace, "type": str(e.get("type", "")),
            "reason": str(e.get("reason", "")), "object": f"{str(obj.get('kind', '')).lower()}/{name}",
            "path": f"{cluster}/{namespace}/{kind.short}/{name}" if kind and namespace else None,
            "message": str(e.get("message", "")).strip(), "count": e.get("count"),
        })
    return records


def cmd_events(session: Session, node: Node, args: dict[str, Any]) -> None:
    records = _event_records(node, args["warnings"])
    if args["output"]:
        _emit(session, records, args["output"])
        return
    if not records:
        session.out(render.info("No events."))
        return
    every_namespace = isinstance(node, ClusterNode)
    now = session.now()
    rows = []
    for e in records:
        row: list[str | Text] = [
            Resource({"metadata": {"creationTimestamp": e["time"]}}).age(now),
            Text(e["type"], "bc.warn" if e["type"] == "Warning" else "bc.muted"),
            Text(e["reason"], "bc.key"),
            e["object"],
            Text(e["message"], "bc.muted"),
        ]
        if every_namespace:
            row.insert(0, Text(e["namespace"], "bc.namespace"))
        rows.append(row)
    headers = ["AGE", "TYPE", "REASON", "OBJECT", "MESSAGE"]
    session.out(render.title("events", node.path),
                render.table(["NAMESPACE", *headers] if every_namespace else headers, rows))


def _event_time(event: dict[str, Any]) -> str:
    return str(event.get("lastTimestamp") or event.get("eventTime") or
               (event.get("metadata") or {}).get("creationTimestamp") or "")


# --------------------------------------------------------------------------- interact

DEFAULT_CONTAINER_ANNOTATION = "kubectl.kubernetes.io/default-container"


def _default_container(r: Resource) -> str | None:
    """The container `logs` means: the annotated default, else the only app (non-init) container."""
    if r.kind.name == "Pod":
        annotations, spec = r.annotations, r.spec
    else:
        template = r.spec.get("template") or {}
        annotations = (template.get("metadata") or {}).get("annotations") or {}
        spec = template.get("spec") or {}
    if annotations.get(DEFAULT_CONTAINER_ANNOTATION):
        return str(annotations[DEFAULT_CONTAINER_ANNOTATION])
    names = [str(c.get("name")) for c in spec.get("containers") or []]
    return names[0] if len(names) == 1 else None


SINGLE_TAIL, SHARED_TAIL = 100, 10
_KUBECTL_PREFIX = re.compile(r"^\[pod/[^/\]]+/([^\]]+)\] (.*)$")  # what `kubectl logs --prefix` puts before a line


def _pods_of(node: Node) -> list[Resource]:
    """The pods `logs` shows together at a namespace, an app or a pod list. Finished pods are left out."""
    if isinstance(node, KindNode):
        pods = node.resources()
    elif isinstance(node, AppNode):
        pods = [r for r in node.members() if r.kind.name == "Pod"]
    else:
        assert isinstance(node, NamespaceNode)
        pods = [r for kind, items in node.store.present() if kind.name == "Pod" for r in items]
    return sorted((p for p in pods if p.state.get("phase") != "Succeeded"), key=lambda p: p.name)


def _log_sources(node: Node) -> list[tuple[Resource, str | None]]:
    """The pods (and a fixed container, if any) that `logs` reads for one target."""
    if isinstance(node, ContainerNode):
        return [(node.pod, node.container.name)]
    if is_view_group(node):  # every pod (or container) anywhere below a view or an abstract item
        found: list[tuple[Resource, str | None]] = []
        waiting = list(node.children())
        while waiting:
            child = waiting.pop(0)
            if isinstance(child, ContainerNode):
                found.append((child.pod, child.container.name))
            elif isinstance(child, ResourceNode) and child.resource.kind.name == "Pod":
                found.append((child.resource, None))
            else:
                waiting += child.children()
        return found
    if has_pods(node):
        return [(pod, None) for pod in _pods_of(node)]
    assert isinstance(node, ResourceNode)
    if node.resource.kind.name == "Pod":
        return [(node.resource, None)]
    pods: list[Resource] = []
    for child in node.children():  # workloads and services select pods; a cronjob's jobs own them
        if not isinstance(child, ResourceNode):
            continue
        if child.resource.kind.name == "Pod":
            pods.append(child.resource)
        else:
            pods += [g.resource for g in child.children()
                     if isinstance(g, ResourceNode) and g.resource.kind.name == "Pod"]
    return [(pod, None) for pod in sorted(pods, key=lambda p: p.name)]


@dataclass(frozen=True)
class LogPlan:
    """What `logs` streams: one kubectl for each pod, batched by cluster, and the label each pod's lines get."""

    groups: list[tuple[Node, list[list[str]], str | None]]  # as Session.run_streams takes them
    labels: list[str]

    @property
    def pods(self) -> int:
        return len(self.labels)

    def line(self, index: int, raw: str) -> Text:
        """One line as it is shown: the pod in its own colour, the container if kubectl named it, the text."""
        prefixed = _KUBECTL_PREFIX.match(raw)
        container, text = (prefixed.group(1), prefixed.group(2)) if prefixed else ("", raw)
        width = max(len(label) for label in self.labels)
        return render.stream_line(index, self.labels[index].ljust(width), container, text)


def _logs_of_pods(session: Session, targets: list[Node], args: dict[str, Any], follow: bool) -> None:
    """`logs` of several pods at once: a namespace, an app, a pod list, or a selection across environments.

    One kubectl for each pod, batched by cluster; every line is shown with the pod it came from.
    """
    plan = log_plan(targets, args, follow)
    failed = [code for code in session.run_streams(plan.groups, lambda i, raw: session.out_line(plan.line(i, raw)))
              if code != 0]
    if failed:
        session.last_exit = failed[0]
        session.report(render.warning(f"logs failed for {len(failed)} of {plan.pods} pods"))


def log_plan(targets: list[Node], args: dict[str, Any], follow: bool, single_tail: bool = False) -> LogPlan:
    """The streams `logs` runs for these targets. With `single_tail`, one pod gets a single pod's history."""
    entries: list[tuple[Node, Resource, str | None]] = []
    seen: set[tuple[str, str, str | None]] = set()
    for target in targets:
        for pod, fixed in _log_sources(target):
            key = (target.namespace_node.path if target.namespace_node else target.path, pod.name, fixed)
            if key not in seen:
                seen.add(key)
                entries.append((target, pod, fixed))
    where = targets[0].path if len(targets) == 1 else "The selection"
    if not entries:
        raise NotFoundError(f"No running pods in {', '.join(t.path for t in targets)}")
    if len(entries) > args["max_pods"]:
        narrow = "Go to an app or a workload" if len(targets) == 1 else "Narrow the selection"
        raise UsageError(f"{where} has {len(entries)} pods to show; logs streams {args['max_pods']} at most",
                         hint=f"{narrow}, or raise the limit: logs --max-pods {len(entries)}")
    clusters = list(dict.fromkeys(_cluster_path(t) for t, _, _ in entries))
    entries.sort(key=lambda entry: clusters.index(_cluster_path(entry[0])))  # batched by cluster, order kept
    namespaces = {_namespace_path(t) for t, _, _ in entries}
    default_tail = SINGLE_TAIL if single_tail and len(entries) == 1 else SHARED_TAIL
    tail = str(args["tail"] if args["tail"] is not None else default_tail)
    labels: list[str] = []
    groups: list[tuple[Node, list[list[str]], str | None]] = []
    for cluster in clusters:
        members = [e for e in entries if _cluster_path(e[0]) == cluster]
        own = {_namespace_path(t) for t, _, _ in members}
        shared = members[0][0].namespace_node.segment if len(own) == 1 and members[0][0].namespace_node else None
        arg_lists = []
        for target, pod, fixed in members:
            container = fixed or args["container"] or (None if args["all_containers"] else _default_container(pod))
            argv = ["logs", f"pod/{pod.name}", "--tail", tail]
            argv += ["-c", container] if container else ["--all-containers", "--prefix"]
            if follow and not container:
                argv += ["--max-log-requests", "20"]
            if args["previous"]:
                argv.append("--previous")
            if follow:
                argv.append("-f")
            if shared is None and target.namespace_node is not None:
                argv += ["-n", target.namespace_node.segment]
            arg_lists.append(argv)
            label = pod.name
            if len(namespaces) > 1 and target.namespace_node is not None:
                label = f"{target.namespace_node.segment}/{label}"
            if len(clusters) > 1:
                label = f"{cluster.lstrip('/')}/{label}"
            labels.append(label)
        groups.append((members[0][0], arg_lists, shared))
    return LogPlan(groups, labels)


def _cluster_path(node: Node) -> str:
    cluster = node.cluster_node
    return cluster.path if cluster else node.path


def _namespace_path(node: Node) -> str:
    namespace = node.namespace_node
    return namespace.path if namespace else _cluster_path(node)


def cmd_logs(session: Session, node: Node, args: dict[str, Any]) -> None:
    follow = args["follow"] or (session.console.is_terminal and not args["no_follow"])
    targets = session.targets or [node]
    if len(targets) > 1 or has_pods(targets[0]) or is_view_group(targets[0]):
        _logs_of_pods(session, targets, args, follow)
        return
    node = targets[0]
    r = _resource_for(node)
    if isinstance(node, ContainerNode):
        container: str | None = node.container.name
    elif args["container"]:
        container = args["container"]
    elif args["all_containers"]:
        container = None
    else:
        container = _default_container(r)
    argv = ["logs", _target(r), "--tail", str(args["tail"] if args["tail"] is not None else SINGLE_TAIL)]
    if container:
        argv += ["-c", container]
    else:
        argv += ["--all-containers", "--prefix"]
        if follow:
            argv += ["--max-log-requests", "20"]  # kubectl refuses to follow more than 5 streams by default
    if args["previous"]:
        argv.append("--previous")
    if follow:
        argv.append("-f")
    session.run_interactive(node, argv)


def _pick_container(node: Node, name: str | None) -> Container:
    if isinstance(node, ContainerNode):
        return node.container
    assert isinstance(node, ResourceNode)
    pods = [node] if node.resource.kind.name == "Pod" else [c for c in node.children() if isinstance(c, ResourceNode)]
    pods.sort(key=lambda p: p.resource.status.health != Health.OK)
    ready = [p for p in pods if p.resource.status.health in (Health.OK, Health.WARN)]
    if not ready:
        raise NotFoundError(f"No running pod for {_target(node.resource)}")
    containers = [c.container for c in ready[0].children() if isinstance(c, ContainerNode) and not c.container.init]
    if name:
        match = next((c for c in containers if c.name == name), None)
        if match is None:
            raise NotFoundError(f"No container '{name}' in pod {ready[0].segment}",
                                hint=f"Containers: {', '.join(c.name for c in containers)}")
        return match
    if not containers:
        raise NotFoundError(f"Pod {ready[0].segment} has no containers")
    return next((c for c in containers if c.status.health == Health.OK), containers[0])


def cmd_shell(session: Session, node: Node, args: dict[str, Any]) -> None:
    c = _pick_container(node, args["container"])
    session.run_interactive(node, ["exec", "-it", c.pod.name, "-c", c.name, "--", *shlex.split(args["command"])])


def cmd_exec(session: Session, node: Node, args: dict[str, Any]) -> None:
    c = _pick_container(node, args["container"])
    session.run_interactive(node, ["exec", "-i", c.pod.name, "-c", c.name, "--", *args["command"]])


def _tunnel_prepare(args: dict[str, Any]) -> dict[str, Any]:
    if args["ports"] is None and args["path"] and _PORTS_RE.match(args["path"]):
        return {**args, "path": None, "ports": args["path"]}
    return args


MAX_TUNNELS = 20  # opened by one `tunnel` command
_TUNNEL_HEALTH = {"up": Health.OK, "reconnecting": Health.WARN, "down": Health.BAD}


def _tunnel_targets(node: Node) -> list[tuple[str, Resource]]:
    """What `tunnel` reaches from one place: a pod or a service itself, else every pod of a workload or an
    app, each with the path it is reached by below that place."""
    if isinstance(node, ContainerNode):
        assert node.parent is not None
        return [(node.parent.path, node.pod)]
    if isinstance(node, AppNode):
        return [(f"{kind.path}/{r.name}", r) for kind in node.children()
                if isinstance(kind, KindNode) and kind.kind.name == "Pod" for r in kind.resources()]
    assert isinstance(node, ResourceNode)
    if node.resource.kind.name in ("Pod", "Service"):
        return [(node.path, node.resource)]
    return [(c.path, c.resource) for c in node.children()
            if isinstance(c, ResourceNode) and c.resource.kind.name == "Pod"]


def _cannot_serve(r: Resource) -> str:
    """Why kubectl couldn't forward to this pod, or "" if it can."""
    if r.kind.name != "Pod":
        return ""
    status = r.status
    if r.state.get("phase") != "Running" or status.health == Health.BAD:
        return status.reason or status.text
    return ""


def cmd_tunnel(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Tunnels bcome holds (D40, D44): in the shell in the background, from the CLI until Ctrl-C. A workload,
    an app or a selection gets one per pod, each on its own local port."""
    ports = args["ports"]
    if ports is not None and not _PORTS_RE.match(ports):
        raise UsageError("PORTS must look like 8080 or 9000:8080 (local:remote)")
    found: list[tuple[Node, str, Resource]] = []
    skipped: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for target in session.targets or [node]:
        for path, r in _tunnel_targets(target):
            key = (_cluster_path(target), r.namespace, _target(r))
            if key in seen:
                continue
            seen.add(key)
            why = _cannot_serve(r)
            if why:
                skipped.append(f"{r.name}: {why}")
            else:
                found.append((target, path, r))
    where = node.path if len(session.targets) <= 1 else "the selection"
    if not found:
        raise NotFoundError(f"No pods to tunnel to in {where}", hint="; ".join(skipped) or "Nothing is running there.")
    if len(found) > MAX_TUNNELS:
        raise UsageError(f"{where} has {len(found)} pods; tunnel opens {MAX_TUNNELS} at most",
                         hint="Go to a workload or a pod, or select fewer with workon.")
    for line in skipped:
        session.report(render.info(f"Skipped {line}"))
    given_local, given_remote = (ports.split(":") if ":" in ports else (ports, ports)) if ports else (None, None)
    opened, last_local, places = [], None, set()
    for target, path, r in found:
        remote = int(given_remote or _default_port(r))
        fixed = None
        if not ports:  # a port in tunnel_ports for this pod, or for the place its tunnels start from
            fixed = _fixed_port(session, path) or (None if target.path in places else _fixed_port(session, target.path))
        places.add(target.path)
        if fixed is not None:
            local = fixed
        elif last_local is None:
            local = int(given_local or remote)
        else:
            local = session.tunnels.next_free(last_local + 1)
        last_local = local
        owner = _tunnel_owner(target, r)
        try:
            opened.append(session.tunnels.open(_backend(target), _namespace(target), _target(r), path, remote, local,
                                               owner=owner))
        except BcomeError as exc:
            if len(found) == 1:
                raise
            session.report(render.warning(f"No tunnel to {path}: {exc.message}" + (f" ({exc.hint})" if exc.hint else "")))
    if not opened:
        raise KubectlError("No tunnel opened", hint="See the warnings above.")
    if session.holds_tunnels:
        session.out(*[render.success(f"Tunnel {t.id}: {t.address} → {t.target}:{t.remote}") for t in opened],
                    render.info(f"    tunnels lists them · tunnels stop {opened[0].id} stops it" if len(opened) == 1
                                else f"    tunnels lists them · tunnels stop {opened[0].id} stops one · tunnels stop all"))
        return
    session.out(*[render.info(f"Forwarding {t.address} → {t.target}:{t.remote}") for t in opened],
                render.info("    Ctrl-C to stop"))
    down = session.tunnels.hold(opened)
    if down:
        raise KubectlError(down, hint=next((t.detail for t in opened if t.detail), "kubectl port-forward exited"))


def _fixed_port(session: Session, path: str) -> int | None:
    """The local port `tunnel_ports` in bcome-eks.yml gives this path, if any: the first pattern that matches."""
    return next((port for pattern, port in session.root.project.settings.tunnel_ports
                 if covers([pattern], path) == "selected"), None)


def _tunnel_owner(target: Node, r: Resource) -> str:
    """Where a pod tunnel finds a sibling when its pod goes: the workload or app it was opened at, else the
    workload whose pods include it. Empty for a service, or a pod nothing owns."""
    if r.kind.name != "Pod":
        return ""
    if isinstance(target, AppNode) or (isinstance(target, ResourceNode) and target.resource.kind.name != "Pod"):
        return target.path
    namespace = target.namespace_node
    for short in ("deploy", "sts", "ds"):
        kind = namespace.child(short) if namespace else None
        for workload in kind.children() if kind else []:
            if any(isinstance(c, ResourceNode) and c.resource.name == r.name for c in workload.children()):
                return workload.path
    return ""


def _restart_tunnel(session: Session, tunnel: Tunnel) -> None:
    """Start a tunnel again. A pod tunnel whose pod has gone moves to a pod of the same workload first."""
    pod = tunnel.target.split("/", 1)[1]
    if tunnel.target.startswith("pod/") and tunnel.owner:
        session.changed(session.resolve(tunnel.owner))
        servable = {r.name: (path, r) for path, r in _tunnel_targets(session.resolve(tunnel.owner))
                    if not _cannot_serve(r)}
        if pod not in servable:
            taken = {t.target for t in session.tunnels.all() if t is not tunnel}
            sibling = next((servable[n] for n in sorted(servable) if f"pod/{n}" not in taken), None)
            if sibling is None:
                raise NotFoundError(f"{pod} is gone, and {tunnel.owner} has no other pod for tunnel {tunnel.id}",
                                    hint=f"tunnels stop {tunnel.id}, or wait for a pod to be ready and restart it.")
            tunnel.target, tunnel.path = _target(sibling[1]), sibling[0]
            session.out(render.info(f"{pod} is gone: tunnel {tunnel.id} now reaches {sibling[1].name}"))
    session.tunnels.restart(tunnel)


def _tunnel_numbers(session: Session, node: Node, words: list[str]) -> list[str]:
    """Completion for `tunnels stop|restart`: the tunnels you hold, and `all` for stop."""
    held = [str(t.id) for t in session.tunnels.all() if t.held_by == "you"]
    return held + (["all"] if words[:1] == ["stop"] else [])


def cmd_tunnels(session: Session, node: Node, args: dict[str, Any]) -> None:
    """List the tunnels bcome holds, or stop or restart them."""
    tunnels = session.tunnels
    tunnels.check()
    action, which = args["action"], args["which"]
    if action:
        if not which:
            raise UsageError(f"Which tunnel? tunnels {action} NUMBER" + (" or all" if action == "stop" else ""),
                             hint="`tunnels` lists them with their numbers.")
        if action == "stop" and which == "all":
            stopped = 0
            for held_tunnel in tunnels.all():
                if held_tunnel.held_by == "you":
                    tunnels.stop(held_tunnel)
                    stopped += 1
            session.out(render.success(f"Stopped {stopped} tunnel{'s' if stopped != 1 else ''}."))
            return
        tunnel = tunnels.get(which)
        if tunnel.held_by != "you":
            raise UsageError(f"Tunnel {tunnel.id} is held by {tunnel.held_by}",
                             hint="It closes when that command ends.")
        if action == "stop":
            tunnels.stop(tunnel)
            session.out(render.success(f"Stopped tunnel {tunnel.id}: {tunnel.address}."))
        else:
            _restart_tunnel(session, tunnel)
            session.out(render.success(f"Restarted tunnel {tunnel.id}: {tunnel.address} → {tunnel.target}"))
        return
    held = tunnels.all()
    if args["output"]:
        _emit(session, [t.to_dict() for t in held], args["output"])
        return
    if not held:
        session.out(render.info("No tunnels. `tunnel` at a pod, service or workload opens one."))
        return
    now = session.now()
    rows = [[str(t.id), Text(t.address, "bc.key"), Text(t.path, "bc.value"), f"{t.target}:{t.remote}",
             render.status_text(Status(t.status, _TUNNEL_HEALTH.get(t.status, Health.NEUTRAL))),
             Resource({"metadata": {"creationTimestamp": t.started.isoformat()}}).age(now),
             Text(t.detail or t.held_by, "bc.muted")] for t in held]
    session.out(render.title("tunnels", "held by bcome"),
                render.table(["#", "LOCAL", "PATH", "TARGET", "STATUS", "AGE", "NOTE"], rows))


def _default_port(r: Resource) -> str:
    if r.kind.name == "Service":
        ports = r.spec.get("ports") or []
        if ports:
            return str(ports[0].get("port"))
    spec = r.spec if r.kind.name == "Pod" else (r.spec.get("template") or {}).get("spec") or {}
    for container in spec.get("containers") or []:
        for port in container.get("ports") or []:
            return str(port.get("containerPort"))
    raise UsageError(f"No port known for {_target(r)}", hint="Pass PORTS, e.g. tunnel 9000:8080")


def _tool_command(tool: Tool) -> Callable[[Session, Node, dict[str, Any]], None]:
    """The handler for `k` or `helm`: with arguments one command line for the tool, without them its shell."""
    def handler(session: Session, node: Node, args: dict[str, Any]) -> None:
        if args["args"]:
            run_tool(session, node, tool, args["args"])
        else:
            run_tool_shell(session, tool)
    return handler


def _view_names(session: Session, node: Node) -> list[str]:
    """Completion for `tree --view`: the views in k8_hierarchy.yml."""
    return session.views.names if session.views is not None else []


def _tool_many(args: dict[str, Any]) -> str:
    """`k` and `helm`: one command per selected namespace; their shells need one place."""
    return "each" if args["args"] else "one"


cmd_k = _tool_command(KUBECTL)
cmd_helm = _tool_command(HELM)


def cmd_login(session: Session, node: Node, args: dict[str, Any]) -> None:
    if _backend(node).login() == 0:
        session.out(render.success("Logged in."))


# --------------------------------------------------------------------------- change

def cmd_restart(session: Session, node: Node, args: dict[str, Any]) -> None:
    assert isinstance(node, ResourceNode)
    session.run_interactive(node, ["rollout", "restart", _target(node.resource)])


def cmd_scale(session: Session, node: Node, args: dict[str, Any]) -> None:
    assert isinstance(node, ResourceNode)
    session.run_interactive(node, ["scale", _target(node.resource), "--replicas", str(args["replicas"])])


def cmd_trigger(session: Session, node: Node, args: dict[str, Any]) -> None:
    assert isinstance(node, ResourceNode)
    suffix = f"-manual-{session.now():%Y%m%d%H%M%S}"
    job = node.resource.name[: 63 - len(suffix)] + suffix
    session.run_interactive(node, ["create", "job", "--from", f"cronjob/{node.resource.name}", job])


# --------------------------------------------------------------------------- session

def cmd_reload(session: Session, node: Node, args: dict[str, Any]) -> None:
    node.reload()
    session.revalidate(strict=True)
    session.out(render.success("Reloaded."))


def cmd_help(session: Session, node: Node, args: dict[str, Any]) -> None:
    name = args["command"]
    if name:
        command = session.table.get(name, session.cwd)
        if command is None:
            raise UsageError(f"Unknown command '{name}'", hint="Type help to list commands.")
        session.out(*_command_help(session, command))
        return
    lines: list[RenderableType] = []
    available = session.table.for_node(session.cwd)
    extra = sorted({c.group for c in available} - set(GROUPS))
    for group in (*GROUPS, *extra):
        commands = [c for c in available if c.group == group]
        if not commands:
            continue
        lines.append(Text(f"\n    {group.upper()}", "bc.group"))
        lines.append(render.key_values([(c.name, Text(c.summary, "bc.muted")) for c in commands]))
    if session.selection:
        lines.append(Text(f"\n    A selection is set (workon: {', '.join(session.selection)}). Inspect, interact "
                          "and change commands given no path act on it; help COMMAND says how.", "bc.highlight"))
    lines.append(Text("\n    help COMMAND or COMMAND --help for details · Tab completes commands and paths"
                      " · Ctrl-D exits\n", "bc.muted"))
    session.out(Group(*lines))


def _command_help(session: Session, command: Command) -> list[RenderableType]:
    out: list[RenderableType] = [
        Text.assemble("\n    ", ("usage: ", "bc.instruct"), (session.table.usage(command), "bc.command")),
        Text(f"    {command.summary}", "bc.info"),
        Text.assemble("    ", ("where: ", "bc.instruct"), (command.where, "bc.muted")),
    ]
    if command.selection_text:
        out.append(Text.assemble("    ", ("with a selection: ", "bc.instruct"), (command.selection_text, "bc.muted")))
    details = session.table.details(command)
    own = {key for p in command.options for key in (p.long, p.short) if key}
    if not command.verbatim and not own & {"-h", "--help"}:
        details.append(("-h, --help", "Explain this command"))
    if details:
        out += [Text(""), render.key_values([(left, Text(text, "bc.muted")) for left, text in details])]
    if command.aliases:
        out.append(Text(f"\n    aliases: {', '.join(command.aliases)}", "bc.muted"))
    if command.writes:
        out.append(Text("\n    Asks for confirmation in protected environments.", "bc.warning"))
    if command.note:
        out.append(Text(f"\n    {command.note}", "bc.warning"))
    out.append(Text(""))
    return out


def cmd_workon(session: Session, node: Node, args: dict[str, Any]) -> None:
    """Set, extend, shrink, clear or show the selection that commands with no path act on."""
    paths: list[str] = args["paths"]
    chosen = [flag for flag in ("add", "drop", "clear") if args[flag]]
    if len(chosen) > 1:
        raise UsageError("Use one of --add, --drop and --clear, not several")
    stray = [p for p in paths if p.startswith("-")]
    if stray:
        raise UsageError(f"unrecognized arguments: {' '.join(stray)}", hint="Options go before the paths.")
    if args["clear"]:
        if paths:
            raise UsageError("--clear takes no PATHS")
        session.selection, session.selection_count = [], 0
        session.out(render.success("Nothing selected."))
        return
    if chosen and not paths:
        raise UsageError(f"--{chosen[0]} needs PATHS")
    patterns = [absolute(session.cwd.path, p) for p in paths]
    if args["drop"]:
        missing = [p for p in patterns if p not in session.selection]
        if missing:
            raise NotFoundError(f"{missing[0]} is not in the selection",
                                hint=f"Selected: {', '.join(session.selection) or 'nothing'}")
        session.selection = [p for p in session.selection if p not in patterns]
    elif patterns:
        for pattern in patterns:
            found, problems = resolve_many(session.root, [pattern], workers=TREE_WORKERS,
                                           seconds=session.root.project.settings.environment_timeout.total_seconds())
            if not found:
                if problems:
                    raise problems[0][1]
                raise NotFoundError(f"Nothing matches {pattern}",
                                    hint="Check the path with ls or Tab; * matches within one segment.")
        kept = session.selection if args["add"] else []
        session.selection = kept + [p for p in dict.fromkeys(patterns) if p not in kept]
    _show_selection(session)


def _show_selection(session: Session) -> None:
    if not session.selection:
        session.selection_count = 0
        session.out(render.info("Nothing selected. workon PATH... selects paths; commands given no path then "
                                "act on them."))
        return
    rows: list[list[str | Text]] = []
    total: dict[str, Node] = {}
    for pattern in session.selection:
        nodes, problems = resolve_many(session.root, [pattern], workers=TREE_WORKERS,
                                       seconds=session.root.project.settings.environment_timeout.total_seconds())
        for where, exc in problems:
            session.report(render.error(type(exc)(f"{where}: {exc.message}", hint=exc.hint)))
        if not nodes:
            rows.append([Text(pattern, "bc.highlight"), Text("matches nothing now", "bc.warn"), "", ""])
        for index, found in enumerate(nodes):
            total.setdefault(found.path, found)
            status = render.status_text(found.resource.status) if isinstance(found, ResourceNode) else Text("")
            rows.append([Text(pattern if index == 0 else "", "bc.highlight"), Text(found.path, "bc.key"),
                         found.type_label, status])
    session.selection_count = len(total)
    session.out(render.title(f"workon · {len(total)} selected", session.cwd.path),
                render.table(["SELECTED", "MATCHES", "TYPE", "STATUS"], rows))


def cmd_exit(session: Session, node: Node, args: dict[str, Any]) -> None:
    raise ExitRequested


def build_table() -> CommandTable:
    t = CommandTable()
    loggable = either(is_container, kinds("Pod", *WORKLOADS, "Job"), has_pods, is_view_group)
    shellable = either(is_container, kinds("Pod", *WORKLOADS))
    specs = [
        Command("ls", "List what is here, with health", "Navigate", cmd_ls, (PATH, OUTPUT), many="ignore"),
        Command("cd", "Move to a path (.. up, - back, / root)", "Navigate", cmd_cd,
                (Param("target", "Path to move to", positional=True, optional=True, completes="path"),), many="ignore"),
        Command("ui", "Open the full-screen view here (for iTerm2)", "Navigate", cmd_ui, (PATH,), many="ignore",
                note="In it: enter goes in, esc up, - back, : runs a command here (or click one in the bar), "
                     "o shows the output, t light/dark, q back to the shell."),
        Command("find", "Find things by part of their name, everywhere or below a place", "Navigate", cmd_find, (
            Param("term", "Part of a name, or of a path", positional=True),
            PATH,
            Param("limit", "Most matches to show", type=int, default=FIND_LIMIT),
            OUTPUT,
        ), many="ignore"),
        Command("go", "Jump to anything by part of its name", "Navigate", cmd_go,
                (Param("term", "Part of a name, or of a path", positional=True),), many="ignore"),
        Command("tree", "Draw what is below a path; a namespace as one hierarchy (its default view, or workloads)",
                "Navigate", cmd_tree, (
                    PATH, Param("depth", "Levels to draw", type=int, default=3),
                    Param("view", "Draw each namespace with this view instead of the default", completes=_view_names),
                ), many="ignore"),
        Command("describe", "kubectl describe", "Inspect", cmd_describe, (PATH,),
                applies=either(is_resource, is_container), where="a resource or container"),
        Command("yaml", "Show the resource as YAML", "Inspect", cmd_yaml, (PATH,),
                applies=either(is_resource, is_container), where="a resource or container"),
        Command("env", "Show a container's environment", "Inspect", cmd_env, (PATH, OUTPUT),
                applies=either(is_container, kinds("Pod")), where="a pod or container"),
        Command("decode", "Show a Secret's values decoded from base64", "Inspect", cmd_decode,
                (PATH, Param("key", "Print only this key's value", short="-k", completes=_secret_keys), OUTPUT),
                aliases=("read",), applies=kinds("Secret"), where="a secret"),
        Command("status", "What isn't OK here and below, worst first", "Inspect", cmd_status, (PATH, OUTPUT),
                many="together"),
        Command("query", "One row per match of a pattern, across environments, with the fields asked for",
                "Inspect", cmd_query, (
                    Param("pattern", "Paths or a pattern, as workon takes them: * matches within one segment",
                          positional=True, completes="path"),
                    Param("fields", "bcome's fields (status, reason, age, …) or JSONPath (.spec.replicas)",
                          positional=True, rest=True, optional=True),
                    OUTPUT,
                ), many="ignore"),
        Command("get", "One object as data, or only the fields asked for", "Inspect", cmd_get, (
            PATH,
            Param("fields", "bcome's fields (status, reason, age, …) or JSONPath (.spec.replicas)",
                  positional=True, rest=True, optional=True),
            OUTPUT,
        ), applies=either(is_container, is_resource), prepare=_get_prepare, where="a resource or container"),
        Command("explain", "Explain what's wrong: one thing in depth, or the worst problems here",
                "Inspect", cmd_explain, (
                    PATH,
                    Param("limit", "At a place: most problems to explain", type=int, default=EXPLAIN_LIMIT),
                    OUTPUT,
                ), many="together"),
        Command("events", "Recent events, oldest first", "Inspect", cmd_events,
                (PATH, Param("warnings", "Warnings only", flag=True, short="-w"), OUTPUT),
                applies=lambda n: in_cluster(n) and not isinstance(n, KindNode),
                where="a cluster, namespace, app, resource or container"),
        Command("logs", "Logs of a pod, or of every pod in a namespace or app: recent lines, then new ones",
                "Interact", cmd_logs, (
            PATH, Param("follow", "Keep streaming new lines (the default at a terminal)", flag=True, short="-f"),
            Param("no_follow", "Print the last lines and stop", flag=True),
            Param("tail", f"Lines of history (default: {SINGLE_TAIL}, or {SHARED_TAIL} for each pod when several "
                          "are shown)", type=int), CONTAINER,
            Param("all_containers", "Every container, including sidecars and init containers", flag=True,
                  short="-a"),
            Param("previous", "Logs of the previous (crashed) container", flag=True, short="-p"),
            Param("max_pods", "Most pods to show at once on a namespace, an app or a pod list", type=int, default=20),
        ), applies=loggable, where="a pod, container, workload or job; or a namespace, app, pod list or view",
            many="together"),
        Command("shell", "Open a shell in a container", "Interact", cmd_shell, (
            PATH, CONTAINER, Param("command", "Shell to run", default="/bin/sh"),
        ), applies=shellable, where="a pod, container or workload", many="one", terminal=True),
        Command("exec", "Run a command in a container", "Interact", cmd_exec, (
            PATH, CONTAINER, Param("command", "Command and arguments (after --)", positional=True, rest=True),
        ), applies=shellable, where="a pod, container or workload", terminal=True),
        Command("tunnel", "Port-forward to localhost", "Interact", cmd_tunnel, (
            PATH, Param("ports", "LOCAL:REMOTE or PORT", positional=True, optional=True),
        ), applies=either(is_container, kinds("Pod", "Service", "Deployment", "StatefulSet", "DaemonSet"),
                          lambda n: isinstance(n, AppNode)),
            prepare=_tunnel_prepare, where="a pod, container, service, workload or app", many="together"),
        Command("tunnels", "List the tunnels bcome holds, or stop or restart them", "Interact", cmd_tunnels, (
            Param("action", "stop or restart", positional=True, optional=True, choices=("stop", "restart")),
            Param("which", "A tunnel's number, or all (with stop)", positional=True, optional=True,
                  completes=_tunnel_numbers),
            OUTPUT,
        ), many="ignore", note="Tunnels belong to the bcome process that opened them: use this in the bcome shell."),
        Command("k", "Open a kubectl shell for this cluster and namespace, or run one kubectl command",
                "Interact", cmd_k,
                (Param("args", "A kubectl command, passed on as typed; leave out to open the kubectl shell",
                       positional=True, rest=True, optional=True),),
                aliases=("kubectl",), applies=in_cluster, verbatim=True, where="inside a cluster",
                terminal=lambda args: KUBECTL.wants_terminal(args["args"] or []),
                many=_tool_many, per="namespace", changes=lambda args: KUBECTL.changes(args["args"]),
                selection_note="with a kubectl command, runs it once for each selected namespace; "
                               "the kubectl shell is refused",
                note="A command that changes the cluster asks for confirmation in protected environments."),
        Command("helm", "Open a Helm shell for this cluster and namespace, or run one helm command",
                "Interact", cmd_helm,
                (Param("args", "A helm command, passed on as typed; leave out to open the Helm shell",
                       positional=True, rest=True, optional=True),),
                applies=in_cluster, verbatim=True, where="inside a cluster",
                many=_tool_many, per="namespace", changes=lambda args: HELM.changes(args["args"]),
                selection_note="with a helm command, runs it once for each selected namespace; "
                               "the Helm shell is refused",
                note="A command that changes the cluster asks for confirmation in protected environments."),
        Command("restart", "Rolling restart", "Change", cmd_restart, (PATH,), applies=kinds(*WORKLOADS), writes=True,
                where="a deployment, statefulset or daemonset"),
        Command("scale", "Set the replica count", "Change", cmd_scale, (
            PATH, Param("replicas", "Replica count", positional=True, type=non_negative),
        ), applies=kinds("Deployment", "StatefulSet"), writes=True, where="a deployment or statefulset"),
        Command("trigger", "Run a CronJob now", "Change", cmd_trigger, (PATH,), applies=kinds("CronJob"),
                writes=True, where="a cronjob"),
        Command("reload", "Fetch fresh data from the cluster", "Session", cmd_reload, (PATH,), many="ignore"),
        Command("login", "aws sso login for this environment", "Session", cmd_login, applies=in_cluster,
                where="inside a cluster", per="cluster", terminal=True,
                selection_note="logs in once for each selected environment"),
        Command("help", "List commands, or explain one", "Session", cmd_help,
                (Param("command", "Command name", positional=True, optional=True, completes="command"),), many="ignore"),
        Command("workon", "Select paths for commands given no path to act on", "Navigate", cmd_workon, (
            Param("paths", "Paths or patterns: relative or absolute, * matches within one segment",
                  positional=True, rest=True, optional=True, completes="path"),
            Param("add", "Add to the selection instead of replacing it", flag=True),
            Param("drop", "Remove these patterns from the selection", flag=True),
            Param("clear", "Select nothing", flag=True),
        ), many="ignore"),
        Command("exit", "Leave bcome", "Session", cmd_exit, aliases=("quit",), many="ignore"),
    ]
    for spec in specs:
        t.register(spec)
    return t
