from __future__ import annotations

from pathlib import Path

import pytest

from bcome.k8s.model import Health
from bcome.k8s.store import NamespaceStore
from bcome.views.engine import ViewItem, build_view
from bcome.views.spec import ViewsConfig, load_views
from tests import factories as f
from tests.fakes import FakeBackend, cluster_backend

FIXTURE = Path(__file__).parent / "fixtures" / "k8_hierarchy.yml"


@pytest.fixture
def views() -> ViewsConfig:
    return load_views(FIXTURE)


def store_with(items: list[dict], crds: tuple[str, ...] = ()) -> NamespaceStore:
    return NamespaceStore(FakeBackend({"shop": items}, crd_kinds=crds), "shop")


def names(items: list[ViewItem]) -> list[str]:
    return [i.name for i in items]


def custom(tmp_path: Path, tree: str) -> ViewsConfig:
    path = tmp_path / "v.yml"
    path.write_text(f"views:\n  - name: v\n    tree:\n{tree}")
    return load_views(path)


class TestBuiltInViews:
    def test_workloads(self, views: ViewsConfig) -> None:
        (deploy,) = build_view(views.get("workloads"), NamespaceStore(cluster_backend(), "shop"))
        assert deploy.name == "checkout"
        assert deploy.label == "deployment"
        assert deploy.status is not None and deploy.status.text == "2/2"
        assert names(deploy.children) == ["checkout-abc", "checkout-def"]
        container = deploy.children[0].children[0]
        assert container.name == "app"
        assert container.decorators == [("image", "repo/app:1.0")]
        assert container.status is not None and container.status.health == Health.OK

    def test_jobs_follow_owner_references(self, views: ViewsConfig) -> None:
        (cron,) = build_view(views.get("jobs"), NamespaceStore(cluster_backend(), "shop"))
        assert names(cron.children) == ["nightly-123"]
        assert names(cron.children[0].children) == ["nightly-123-x"]

    def test_services_cherry_picks_selector_onto_ports(self, views: ViewsConfig) -> None:
        (svc,) = build_view(views.get("services"), NamespaceStore(cluster_backend(), "shop"))
        (port,) = svc.children
        assert port.label == "port"
        assert port.name == "http"
        assert port.decorators == [("port", "8080"), ("target", "8080")]
        assert len(port.children) == 2

    def test_paths_view_walks_ingress_to_pods(self, views: ViewsConfig) -> None:
        (ing,) = build_view(views.get("paths"), NamespaceStore(cluster_backend(), "shop"))
        (rule,) = ing.children
        assert rule.name == ""
        assert rule.decorators == [("hostname", "store.example.com")]
        (path,) = rule.children
        assert path.decorators == [("identifier", "/store")]
        (svc,) = path.children
        assert svc.name == "checkout"
        assert len(svc.children) == 2

    def test_kong_annotation_names(self, views: ViewsConfig) -> None:
        consumer = f.item("KongConsumer", "app", metadata={"annotations": {"konghq.com/plugins": "a, b"}})
        items = [consumer, f.item("KongPlugin", "a"), f.item("KongPlugin", "b"), f.item("KongPlugin", "c")]
        (built,) = build_view(views.get("kong"), store_with(items, crds=("KongConsumer", "KongPlugin")))
        assert names(built.children) == ["a", "b"]

    def test_by_reference_follows_every_matched_name(self, tmp_path: Path) -> None:
        views = custom(tmp_path, (
            "      - resource: KongConsumer\n"
            "      - resource: Secret\n"
            "        retrieval: {type: by_reference, reference: '$.credentials[*]'}\n"
        ))
        items = [f.item("KongConsumer", "app", credentials=["k1", "k2"]),
                 f.item("Secret", "k1"), f.item("Secret", "k2"), f.item("Secret", "k3")]
        (built,) = build_view(views.get("v"), store_with(items, crds=("KongConsumer",)))
        assert names(built.children) == ["k1", "k2"]

    def test_kuma_reverse_reference_across_kinds(self, views: ViewsConfig) -> None:
        items = [
            f.item("MeshService", "store"),
            f.item("MeshTimeout", "t1", spec={"targetRef": {"name": "store"}}),
            f.item("MeshRetry", "r1", spec={"targetRef": {"name": "store"}}),
            f.item("MeshRetry", "r2", spec={"targetRef": {"name": "other"}}),
        ]
        crds = ("MeshService", "MeshTrafficPermission", "MeshTimeout", "MeshRetry", "MeshCircuitBreaker",
                "MeshHealthCheck", "MeshRateLimit")
        (svc,) = build_view(views.get("kuma"), store_with(items, crds))
        assert sorted(names(svc.children)) == ["r1", "t1"]
        assert {c.label for c in svc.children} == {"policy"}

    def test_kumagw_by_label(self, views: ViewsConfig) -> None:
        items = [
            f.item("MeshGateway", "edge"),
            f.item("MeshGatewayInstance", "edge-1", metadata={"labels": {"kuma.io/mesh-gateway": "edge"}}),
            f.item("MeshGatewayInstance", "other", metadata={"labels": {"kuma.io/mesh-gateway": "x"}}),
        ]
        (gw,) = build_view(views.get("kumagw"), store_with(items, ("MeshGateway", "MeshGatewayInstance", "MeshHTTPRoute")))
        assert names(gw.children) == ["edge-1"]

    def test_certs_by_reference_chain(self, views: ViewsConfig) -> None:
        items = [
            f.item("Order", "o1", metadata={"ownerReferences": [{"kind": "CertificateRequest", "name": "cr1"}]}),
            f.item("CertificateRequest", "cr1", metadata={"annotations": {"cert-manager.io/certificate-name": "c1"}}),
            f.item("Certificate", "c1", spec={"issuerRef": {"name": "letsencrypt"}}),
        ]
        (order,) = build_view(views.get("certs"), store_with(items, ("Order", "CertificateRequest", "Certificate", "ClusterIssuer")))
        (request,) = order.children
        (cert,) = request.children
        assert cert.name == "c1"
        assert cert.children == []


class TestEdgeCases:
    def test_unknown_crd_kind_yields_nothing(self, tmp_path: Path) -> None:
        views = custom(tmp_path, "      - resource: NoSuchThing\n")
        assert build_view(views.get("v"), store_with([])) == []

    def test_scalar_json_path_values_become_value_items(self, tmp_path: Path) -> None:
        views = custom(tmp_path, (
            "      - resource: svc\n"
            "      - abstract: type\n"
            "        decorators: [{name: v, json_path: value}]\n"
            "        retrieval: {type: json_path, paths: [spec.type]}\n"
        ))
        (svc,) = build_view(views.get("v"), store_with([f.service("s")]))
        (item,) = svc.children
        assert item.decorators == [("v", "ClusterIP")]
        assert item.status is None

    def test_missing_parent_values_produce_no_children(self, tmp_path: Path) -> None:
        views = custom(tmp_path, (
            "      - resource: svc\n"
            "      - resource: po\n"
            "        retrieval: {type: by_label, label: app, parent_path: metadata.nothing}\n"
        ))
        (svc,) = build_view(views.get("v"), store_with([f.service("s"), f.pod("p", labels={"app": "s"})]))
        assert svc.children == []

    def test_selector_absent(self, tmp_path: Path) -> None:
        views = custom(tmp_path, (
            "      - resource: svc\n"
            "      - resource: po\n"
            "        retrieval: {type: by_selector}\n"
        ))
        (svc,) = build_view(views.get("v"), store_with([f.service("s", selector={}), f.pod("p")]))
        assert svc.children == []


class TestAFileWithKlass:
    def test_its_simple_view_draws_pods_and_containers(self) -> None:
        views = load_views(Path(__file__).parent / "fixtures" / "klass_k8_hierarchy.yml")
        pods = build_view(views.get("simple"), NamespaceStore(cluster_backend(), "shop"))
        assert "checkout-abc" in names(pods)
        container = next(p for p in pods if p.name == "checkout-abc").children[0]
        assert container.name == "app" and container.decorators == [("image", "repo/app:1.0")]
