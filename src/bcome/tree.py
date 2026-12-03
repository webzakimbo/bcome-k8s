from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from bcome.config import ClusterConfig, CollectionConfig, Project
from bcome.errors import BcomeError, NotFoundError
from bcome.k8s.apps import App, group_apps
from bcome.k8s.model import Container, Kind, Resource, resolve_kind
from bcome.k8s.relations import RELATED_KINDS, related
from bcome.k8s.store import Backend, NamespaceStore, to_resources

if TYPE_CHECKING:
    from bcome.views.engine import ViewItem
    from bcome.views.spec import View

BackendFactory = Callable[[ClusterConfig], Backend]

APPS_SEGMENT = "app"
VIEWS_SEGMENT = "view"

_HINT_LIMIT = 15


class Node:
    type_label = "node"
    is_leaf = False

    def __init__(self, segment: str, parent: Node | None) -> None:
        self.segment = segment
        self.parent = parent

    def children(self) -> list[Node]:
        return []

    def child(self, segment: str) -> Node | None:
        return next((c for c in self.children() if c.segment == segment), None)

    def reload(self) -> None:
        if self.parent is not None:
            self.parent.reload()

    @property
    def root(self) -> RootNode:
        node: Node = self
        while node.parent is not None:
            node = node.parent
        assert isinstance(node, RootNode)
        return node

    @property
    def path(self) -> str:
        parts: list[str] = []
        node: Node | None = self
        while node is not None and node.parent is not None:
            parts.append(node.segment)
            node = node.parent
        return "/" + "/".join(reversed(parts))

    @property
    def cluster_node(self) -> ClusterNode | None:
        node: Node | None = self
        while node is not None and not isinstance(node, ClusterNode):
            node = node.parent
        return node

    @property
    def namespace_node(self) -> NamespaceNode | None:
        node: Node | None = self
        while node is not None and not isinstance(node, NamespaceNode):
            node = node.parent
        return node

    @property
    def protected(self) -> bool:
        cluster = self.cluster_node
        return bool(cluster and cluster.config.protected)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.path}>"


class GroupNode(Node):
    """A node whose children are fixed by networks.yml (the root and collections)."""

    def __init__(self, segment: str, parent: Node | None) -> None:
        super().__init__(segment, parent)
        self._children: list[Node] = []

    def add(self, node: Node) -> None:
        self._children.append(node)

    def children(self) -> list[Node]:
        return list(self._children)

    def reload(self) -> None:
        for child in self._children:
            child.reload()


class RootNode(GroupNode):
    type_label = "root"

    def __init__(self, project: Project, backend_factory: BackendFactory) -> None:
        super().__init__("", None)
        self.project = project
        by_key: dict[str, GroupNode] = {}
        for env in project.environments:
            parent = by_key.get(env.parent_key, self)
            if isinstance(env, ClusterConfig):
                parent.add(ClusterNode(env, backend_factory(env), parent))
            else:
                collection = CollectionNode(env, parent)
                by_key[env.key] = collection
                parent.add(collection)


class CollectionNode(GroupNode):
    type_label = "collection"

    def __init__(self, config: CollectionConfig, parent: Node) -> None:
        super().__init__(config.name, parent)
        self.config = config


class ClusterNode(Node):
    type_label = "cluster"

    def __init__(self, config: ClusterConfig, backend: Backend, parent: Node) -> None:
        super().__init__(config.name, parent)
        self.config = config
        self.backend = backend
        self._namespaces: list[NamespaceNode] | None = None

    def children(self) -> list[Node]:
        if self._namespaces is None:
            if self.config.namespaces:
                pairs = [(n, None) for n in sorted(self.config.namespaces)]
            else:
                items = to_resources(self.backend.get_json(["get", "namespaces"]))
                pairs = sorted(((r.name, r) for r in items if r.name), key=lambda p: p[0])
            self._namespaces = [NamespaceNode(name, self, resource) for name, resource in pairs]
        return list(self._namespaces)

    def loaded_namespaces(self) -> list[Node]:
        return list(self._namespaces or [])

    def reload(self) -> None:
        self._namespaces = None


class NamespaceNode(Node):
    type_label = "namespace"

    def __init__(self, name: str, parent: ClusterNode, resource: Resource | None = None) -> None:
        super().__init__(name, parent)
        self.resource = resource
        self.store = NamespaceStore(parent.backend, name)
        self._kind_nodes: dict[str, KindNode] = {}
        self._apps: list[App] | None = None

    @property
    def backend(self) -> Backend:
        return self.store.backend

    def _kind_node(self, kind: Kind) -> KindNode:
        if kind.name not in self._kind_nodes:
            self._kind_nodes[kind.name] = KindNode(kind, self)
        return self._kind_nodes[kind.name]

    def apps(self) -> list[App]:
        if self._apps is None:
            self._apps = group_apps(self.store, self.root.project.settings.app_labels)
        return self._apps

    def children(self) -> list[Node]:
        kinds: list[Node] = [self._kind_node(kind) for kind, _ in self.store.present()]
        views: list[Node] = [ViewsNode(self)] if self.root.project.views is not None else []
        return ([AppsNode(self)] if self.apps() else []) + views + kinds

    def child(self, segment: str) -> Node | None:
        if segment in (APPS_SEGMENT, "apps"):
            return AppsNode(self)
        if segment == VIEWS_SEGMENT:
            return ViewsNode(self) if self.root.project.views is not None else None
        kind = resolve_kind(segment)
        if kind is None:
            try:
                kind, _ = self.store.fetch(segment)
            except NotFoundError:
                return None
        return self._kind_node(kind)

    def reload(self) -> None:
        self.store.invalidate()
        self._kind_nodes.clear()
        self._apps = None


class AppsNode(Node):
    type_label = "apps"

    def __init__(self, parent: NamespaceNode) -> None:
        super().__init__(APPS_SEGMENT, parent)
        self.namespace = parent

    def children(self) -> list[Node]:
        return [AppNode(app, self) for app in self.namespace.apps()]


class AppNode(Node):
    """Everything that belongs to one application: workloads, pods, services, ingresses, autoscalers."""

    type_label = "app"

    def __init__(self, app: App, parent: AppsNode) -> None:
        super().__init__(app.name, parent)
        self.app = app

    def members(self) -> list[Resource]:
        return list(self.app.members)

    def children(self) -> list[Node]:
        kinds: dict[str, Kind] = {}
        for r in self.app.members:
            kinds.setdefault(r.kind.name, r.kind)
        return [KindNode(kind, self, source=self._members_of(kind)) for kind in kinds.values()]

    def _members_of(self, kind: Kind) -> Callable[[], list[Resource]]:
        return lambda: [r for r in self.app.members if r.kind.name == kind.name]


class KindNode(Node):
    type_label = "kind"

    def __init__(self, kind: Kind, parent: Node, source: Callable[[], list[Resource]] | None = None) -> None:
        super().__init__(kind.short, parent)
        self.kind = kind
        self._source = source

    def resources(self) -> list[Resource]:
        if self._source is not None:
            items = self._source()
        else:
            namespace = self.namespace_node
            assert namespace is not None
            items = namespace.store.resources(self.kind)
        return sorted(items, key=lambda r: r.name)

    def children(self) -> list[Node]:
        return [ResourceNode(r, self) for r in self.resources()]


class ResourceNode(Node):
    def __init__(self, resource: Resource, parent: Node) -> None:
        super().__init__(resource.name, parent)
        self.resource = resource
        self._children: list[Node] | None = None

    @property
    def type_label(self) -> str:  # type: ignore[override]
        return self.resource.kind.short

    @property
    def is_leaf(self) -> bool:  # type: ignore[override]
        return self.resource.kind.name not in RELATED_KINDS

    def children(self) -> list[Node]:
        if self._children is None:
            namespace = self.namespace_node
            assert namespace is not None
            self._children = [
                ContainerNode(item, self) if isinstance(item, Container) else ResourceNode(item, self)
                for item in related(self.resource, namespace.store)
            ]
        return list(self._children)


class ContainerNode(Node):
    type_label = "container"
    is_leaf = True

    def __init__(self, container: Container, parent: Node) -> None:
        super().__init__(container.name, parent)
        self.container = container

    @property
    def pod(self) -> Resource:
        return self.container.pod


class ViewsNode(Node):
    """`/env/ns/view`: the views of k8_hierarchy.yml, each a hierarchy of this namespace you can walk."""

    type_label = "views"

    def __init__(self, parent: NamespaceNode) -> None:
        super().__init__(VIEWS_SEGMENT, parent)
        self.namespace = parent

    def children(self) -> list[Node]:
        views = self.root.project.views
        return [ViewNode(view, self) for view in views.views] if views is not None else []


class ViewNode(Node):
    """One view drawn for this namespace. Its items are nodes: resources, containers or abstract pieces."""

    type_label = "view"

    def __init__(self, view: View, parent: ViewsNode) -> None:
        super().__init__(view.name, parent)
        self.view = view
        self._items: list[Node] | None = None

    def children(self) -> list[Node]:
        if self._items is None:
            from bcome.views.engine import build_view
            namespace = self.namespace_node
            assert namespace is not None
            self._items = view_item_nodes(build_view(self.view, namespace.store), self)
        return list(self._items)


class ViewResourceNode(ResourceNode):
    """A Kubernetes object reached through a view: a resource for every command, with the view's children."""

    def __init__(self, item: ViewItem, parent: Node) -> None:
        super().__init__(Resource(item.raw), parent)
        self.item = item

    @property
    def is_leaf(self) -> bool:  # type: ignore[override]
        return not self.item.children

    def children(self) -> list[Node]:
        if self._children is None:
            self._children = view_item_nodes(self.item.children, self)
        return list(self._children)


class ViewContainerNode(ContainerNode):
    """A container reached through a view (an abstract `container` item under a pod)."""

    def __init__(self, item: ViewItem, pod: Resource, parent: Node) -> None:
        super().__init__(Container(pod=pod, spec=item.raw, state_data=item.raw), parent)
        self.item = item
        self.is_leaf = not item.children  # type: ignore[misc]

    def children(self) -> list[Node]:
        return view_item_nodes(self.item.children, self)


class ViewItemNode(Node):
    """An abstract piece of a view (a port, a rule, a path): something to walk through, not a resource."""

    def __init__(self, item: ViewItem, segment: str, parent: Node) -> None:
        super().__init__(segment, parent)
        self.item = item

    @property
    def type_label(self) -> str:  # type: ignore[override]
        return self.item.label or "item"

    @property
    def is_leaf(self) -> bool:  # type: ignore[override]
        return not self.item.children

    @property
    def raw(self) -> dict[str, Any]:
        return self.item.raw

    def children(self) -> list[Node]:
        return view_item_nodes(self.item.children, self)


def view_item_nodes(items: list[ViewItem], parent: Node) -> list[Node]:
    """Nodes for view items, with a unique segment each: the item's name, else its label and a number."""
    nodes: list[Node] = []
    used: set[str] = set()
    numbers: dict[str, int] = {}
    for item in items:
        name = item.name.replace("/", "_")
        if not name:
            numbers[item.label] = numbers.get(item.label, 0) + 1
            name = f"{item.label or 'item'}-{numbers[item.label]}"
        segment, count = name, 1
        while segment in used:
            count += 1
            segment = f"{name}-{count}"
        used.add(segment)
        parent_resource = parent.resource if isinstance(parent, ResourceNode) else None
        node: Node
        if "kind" in item.raw:
            node = ViewResourceNode(item, parent)
        elif item.label == "container" and parent_resource is not None and parent_resource.kind.name == "Pod":
            node = ViewContainerNode(item, parent_resource, parent)
        else:
            node = ViewItemNode(item, segment, parent)
        node.segment = segment
        nodes.append(node)
    return nodes


def build_tree(project: Project, backend_factory: BackendFactory) -> RootNode:
    return RootNode(project, backend_factory)


def resolve(start: Node, text: str) -> Node:
    node = start.root if text.startswith("/") else start
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            node = node.parent or node
            continue
        found = node.child(part)
        if found is None:
            raise NotFoundError(f"No '{part}' in {node.path}", hint=_available(node))
        node = found
    return node


def _available(node: Node) -> str:
    names = [c.segment for c in node.children()]
    if not names:
        return f"{node.path} has nothing below it."
    more = "…" if len(names) > _HINT_LIMIT else ""
    return f"Available: {', '.join(names[:_HINT_LIMIT])}{more}"


def complete_nodes(start: Node, partial: str) -> list[tuple[str, Node]]:
    """Ways to finish a partly typed path, each with the node it leads to."""
    head, slash, tail = partial.rpartition("/")
    prefix = head + slash
    try:
        base = resolve(start, prefix or ".")
        children = base.children()
    except BcomeError:
        return []
    return [
        (prefix + c.segment + ("" if c.is_leaf else "/"), c)
        for c in children
        if c.segment.lower().startswith(tail.lower())
    ]


def complete_path(start: Node, partial: str) -> list[str]:
    return [text for text, _ in complete_nodes(start, partial)]
