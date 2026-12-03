from __future__ import annotations

from pathlib import Path

import pytest

from bcome.config import ClusterConfig, CollectionConfig, load_project
from bcome.errors import NotFoundError
from bcome.tree import (
    AppNode,
    AppsNode,
    ClusterNode,
    ContainerNode,
    KindNode,
    NamespaceNode,
    ResourceNode,
    RootNode,
    build_tree,
    complete_path,
    resolve,
)
from tests.fakes import FakeBackend, cluster_backend


@pytest.fixture
def backend() -> FakeBackend:
    return cluster_backend()


@pytest.fixture
def root(project_dir: Path, backend: FakeBackend) -> RootNode:
    return build_tree(load_project(project_dir), backend_factory=lambda cluster: backend)


class TestBuildTree:
    def test_environments_are_root_children(self, root: RootNode) -> None:
        assert [c.segment for c in root.children()] == ["dev", "prod"]
        assert isinstance(root.child("prod"), ClusterNode)
        assert root.path == "/"

    def test_collections_nest(self, tmp_path: Path, backend: FakeBackend) -> None:
        from bcome.config import Project, Settings
        project = Project(root=tmp_path, settings=Settings(), views=None, environments=[
            CollectionConfig(key="emea"),
            ClusterConfig(key="emea:prod", cluster_name="c", region="r", account_id="111122223333"),
        ])
        tree = build_tree(project, backend_factory=lambda cluster: backend)
        node = resolve(tree, "emea/prod")
        assert isinstance(node, ClusterNode)
        assert node.path == "/emea/prod"

    def test_protected_flag_is_inherited_by_descendants(self, root: RootNode) -> None:
        assert resolve(root, "/prod/shop/deploy/checkout").protected is True
        assert resolve(root, "/dev/shop").protected is False
        assert root.protected is False


class TestClusterAndNamespace:
    def test_cluster_lists_namespaces(self, root: RootNode) -> None:
        assert [c.segment for c in resolve(root, "prod").children()] == ["default", "kong", "shop"]

    def test_namespace_allow_list(self, tmp_path: Path, backend: FakeBackend) -> None:
        from bcome.config import Project, Settings
        project = Project(root=tmp_path, settings=Settings(), views=None, environments=[
            ClusterConfig(key="dev", cluster_name="c", region="r", account_id="111122223333", namespaces=("shop",)),
        ])
        tree = build_tree(project, backend_factory=lambda cluster: backend)
        assert [c.segment for c in resolve(tree, "dev").children()] == ["shop"]
        with pytest.raises(NotFoundError):
            resolve(tree, "dev/kong")

    def test_namespace_lists_apps_then_kinds_with_items_in_a_fixed_order(self, root: RootNode) -> None:
        kinds = [c.segment for c in resolve(root, "prod/shop").children()]
        assert kinds == ["app", "po", "deploy", "svc", "ing", "cj", "job", "hpa"]

    def test_namespace_loads_bulk_kinds_in_one_call(self, root: RootNode, backend: FakeBackend) -> None:
        resolve(root, "prod/shop").children()
        resolve(root, "prod/shop/po").children()
        resolve(root, "prod/shop/deploy").children()
        bulk_calls = [c for c in backend.calls if c[1] == "shop"]
        assert len(bulk_calls) == 1
        assert "pods" in bulk_calls[0][0][1]

    def test_kind_aliases_resolve_to_the_same_node(self, root: RootNode) -> None:
        for alias in ("po", "pods", "pod", "Pod"):
            node = resolve(root, f"prod/shop/{alias}")
            assert isinstance(node, KindNode) and node.segment == "po"

    def test_on_demand_kinds(self, root: RootNode, backend: FakeBackend) -> None:
        secrets = resolve(root, "prod/shop/secret")
        assert [c.segment for c in secrets.children()] == ["db-creds"]
        consumers = resolve(root, "prod/shop/kongconsumer")
        assert [c.segment for c in consumers.children()] == ["mobile-app"]
        assert "kongconsumer" in [c.segment for c in resolve(root, "prod/shop").children()]

    def test_empty_known_kind_is_navigable(self, root: RootNode) -> None:
        assert resolve(root, "prod/shop/sts").children() == []

    def test_unknown_kind(self, root: RootNode) -> None:
        with pytest.raises(NotFoundError, match="No 'widgets' in /prod/shop"):
            resolve(root, "prod/shop/widgets")

    def test_reload_refetches(self, root: RootNode, backend: FakeBackend) -> None:
        ns = resolve(root, "prod/shop")
        ns.children()
        ns.reload()
        ns.children()
        assert len([c for c in backend.calls if c[1] == "shop"]) == 2


class TestRelations:
    def test_deployment_children_are_its_pods(self, root: RootNode) -> None:
        node = resolve(root, "prod/shop/deploy/checkout")
        assert isinstance(node, ResourceNode)
        assert [c.segment for c in node.children()] == ["checkout-abc", "checkout-def"]

    def test_service_children_are_selected_pods(self, root: RootNode) -> None:
        assert len(resolve(root, "prod/shop/svc/checkout").children()) == 2

    def test_pod_children_are_containers(self, root: RootNode) -> None:
        node = resolve(root, "prod/shop/po/checkout-abc/app")
        assert isinstance(node, ContainerNode)
        assert node.is_leaf

    def test_deep_path_through_relations(self, root: RootNode) -> None:
        node = resolve(root, "prod/shop/deploy/checkout/checkout-abc/app")
        assert isinstance(node, ContainerNode)
        assert node.pod.name == "checkout-abc"

    def test_cronjob_to_job_to_pod(self, root: RootNode) -> None:
        assert [c.segment for c in resolve(root, "prod/shop/cj/nightly").children()] == ["nightly-123"]
        assert [c.segment for c in resolve(root, "prod/shop/cj/nightly/nightly-123").children()] == ["nightly-123-x"]

    def test_ingress_children_are_backend_services(self, root: RootNode) -> None:
        assert [c.segment for c in resolve(root, "prod/shop/ing/public").children()] == ["checkout"]

    def test_hpa_child_is_its_target(self, root: RootNode) -> None:
        (target,) = resolve(root, "prod/shop/hpa/checkout").children()
        assert isinstance(target, ResourceNode) and target.resource.kind.short == "deploy"

    def test_leaf_resources(self, root: RootNode) -> None:
        assert resolve(root, "prod/shop/secret/db-creds").is_leaf
        assert not resolve(root, "prod/shop/deploy/checkout").is_leaf

    def test_node_accessors(self, root: RootNode) -> None:
        node = resolve(root, "prod/shop/deploy/checkout/checkout-abc")
        assert isinstance(node, ResourceNode)
        assert node.cluster_node is resolve(root, "prod")
        ns = node.namespace_node
        assert isinstance(ns, NamespaceNode) and ns.segment == "shop"
        assert node.path == "/prod/shop/deploy/checkout/checkout-abc"
        assert root.cluster_node is None
        assert root.namespace_node is None


class TestResolve:
    def test_relative_absolute_and_dots(self, root: RootNode) -> None:
        shop = resolve(root, "prod/shop")
        assert resolve(shop, "deploy").path == "/prod/shop/deploy"
        assert resolve(shop, "..").path == "/prod"
        assert resolve(shop, "../..").path == "/"
        assert resolve(shop, "/dev").path == "/dev"
        assert resolve(shop, ".").path == "/prod/shop"
        assert resolve(shop, "").path == "/prod/shop"
        assert resolve(shop, "deploy/").path == "/prod/shop/deploy"
        assert resolve(root, "..").path == "/"

    def test_not_found_suggests_children(self, root: RootNode) -> None:
        with pytest.raises(NotFoundError) as exc:
            resolve(root, "staging")
        assert "No 'staging' in /" in exc.value.message
        assert "dev, prod" in exc.value.hint

    def test_not_found_below_a_leaf(self, root: RootNode) -> None:
        with pytest.raises(NotFoundError):
            resolve(root, "prod/shop/po/checkout-abc/app/deeper")


class TestCompletePath:
    def test_completes_children_with_trailing_slash(self, root: RootNode) -> None:
        assert complete_path(root, "pr") == ["prod/"]
        assert complete_path(root, "") == ["dev/", "prod/"]

    def test_completes_nested_and_absolute(self, root: RootNode) -> None:
        shop = resolve(root, "prod/shop")
        assert complete_path(shop, "de") == ["deploy/"]
        assert complete_path(shop, "deploy/check") == ["deploy/checkout/"]
        assert complete_path(shop, "/prod/k") == ["/prod/kong/"]
        assert complete_path(shop, "../s") == ["../shop/"]

    def test_leaves_have_no_trailing_slash(self, root: RootNode) -> None:
        pod = resolve(root, "prod/shop/po/checkout-abc")
        assert complete_path(pod, "a") == ["app"]

    def test_matching_is_case_insensitive(self, root: RootNode) -> None:
        assert complete_path(root, "PR") == ["prod/"]

    def test_errors_produce_no_candidates(self, root: RootNode) -> None:
        assert complete_path(root, "nowhere/x") == []


class TestNamespaceResources:
    def test_namespace_nodes_carry_their_resource(self, root: RootNode) -> None:
        ns = resolve(root, "prod/shop")
        assert isinstance(ns, NamespaceNode)
        assert ns.resource is not None and ns.resource.name == "shop"


class TestApps:
    def test_apps_are_grouped_by_label(self, root: RootNode) -> None:
        apps = resolve(root, "prod/shop/app")
        assert isinstance(apps, AppsNode)
        assert [c.segment for c in apps.children()] == ["checkout"]

    def test_app_members_cover_workload_service_pods_ingress_and_hpa(self, root: RootNode) -> None:
        app = resolve(root, "prod/shop/app/checkout")
        assert isinstance(app, AppNode)
        assert [c.segment for c in app.children()] == ["po", "deploy", "svc", "ing", "hpa"]
        assert sorted((r.kind.short, r.name) for r in app.members()) == [
            ("deploy", "checkout"), ("hpa", "checkout"), ("ing", "public"),
            ("po", "checkout-abc"), ("po", "checkout-def"), ("svc", "checkout"),
        ]

    def test_app_kind_groups_list_only_members(self, root: RootNode) -> None:
        pods = resolve(root, "prod/shop/app/checkout/po")
        assert isinstance(pods, KindNode)
        assert [c.segment for c in pods.children()] == ["checkout-abc", "checkout-def"]

    def test_resources_inside_an_app_keep_their_relations(self, root: RootNode) -> None:
        node = resolve(root, "prod/shop/app/checkout/deploy/checkout/checkout-abc/app")
        assert isinstance(node, ContainerNode)

    def test_no_app_group_when_nothing_is_labelled(self, root: RootNode) -> None:
        assert resolve(root, "prod/kong").children() == []
        with pytest.raises(NotFoundError):
            resolve(root, "prod/kong/app/x")


class TestGroupApps:
    def test_label_precedence_and_template_labels(self) -> None:
        from bcome.k8s.apps import group_apps
        from bcome.k8s.store import NamespaceStore
        from tests import factories as f
        deploy = f.deployment("api")
        deploy["spec"]["template"]["metadata"] = {"labels": {"app.kubernetes.io/name": "api"}}
        pod = f.pod("api-1", labels={"app.kubernetes.io/name": "api", "app": "ignored"})
        unlabelled_svc = f.service("api-svc", selector={"app.kubernetes.io/name": "api"})
        stray = f.service("stray", selector={"app": "nothing"})
        store = NamespaceStore(FakeBackend({"ns": [deploy, pod, unlabelled_svc, stray]}), "ns")
        (app,) = group_apps(store)
        assert app.name == "api"
        assert sorted(r.name for r in app.members) == ["api", "api-1", "api-svc"]

    def test_custom_label_keys(self) -> None:
        from bcome.k8s.apps import group_apps
        from bcome.k8s.store import NamespaceStore
        from tests import factories as f
        store = NamespaceStore(FakeBackend({"ns": [f.pod("p", labels={"team/service": "store", "app": "x"})]}), "ns")
        assert [a.name for a in group_apps(store, ("team/service",))] == ["store"]

    def test_app_labels_setting(self, project_dir: Path, backend: FakeBackend) -> None:
        (project_dir / "bcome" / "bcome.yml").write_text("app_labels: [nothing-matches]\n")
        tree = build_tree(load_project(project_dir), backend_factory=lambda cluster: backend)
        assert "app" not in [c.segment for c in resolve(tree, "prod/shop").children()]
