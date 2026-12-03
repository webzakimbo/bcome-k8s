"""Views as paths (`/env/ns/view/NAME/...`) and `tree` drawing one hierarchy at every level."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bcome.errors import AuthError
from tests.fakes import FakeBackend, cluster_backend
from tests.test_session import Harness

FIXTURE = Path(__file__).parent / "fixtures" / "k8_hierarchy.yml"


@pytest.fixture
def h(project_dir: Path) -> Harness:
    return Harness(project_dir, cluster_backend())


@pytest.fixture
def hv(project_dir: Path) -> Harness:
    """A project with the example k8_hierarchy.yml (default view: api)."""
    (project_dir / "bcome" / "k8_hierarchy.yml").write_text(FIXTURE.read_text())
    return Harness(project_dir, cluster_backend())


class TestViewPaths:
    def test_a_namespace_has_a_view_segment_listing_the_views(self, hv: Harness) -> None:
        assert "view" in hv.run("ls /dev/shop")
        out = hv.run("ls /dev/shop/view")
        assert "services" in out and "Service, pods & their containers" in out and "default" in out

    def test_no_views_file_means_no_view_segment(self, h: Harness) -> None:
        assert "No 'view' in /dev/shop" in h.run("ls /dev/shop/view")
        assert "view" not in [line.split()[0] for line in h.run("ls /dev/shop").splitlines()[3:] if line.strip()]

    def test_items_are_places_you_can_go(self, hv: Harness) -> None:
        hv.run("cd /dev/shop/view/services/checkout/http/checkout-abc/app")
        assert hv.cwd == "/dev/shop/view/services/checkout/http/checkout-abc/app"
        hv.run("logs")
        assert hv.backend.interactive_calls[-1][0][:2] == ["logs", "pod/checkout-abc"]
        assert hv.backend.interactive_calls[-1][0][-2:] == ["-c", "app"]

    def test_resource_items_take_resource_commands(self, hv: Harness) -> None:
        hv.backend.text_result = "Name: checkout"
        assert "Name: checkout" in hv.run("describe /dev/shop/view/services/checkout")
        assert hv.backend.text_calls[-1] == (["describe", "services", "checkout"], "shop")

    def test_abstract_items_list_what_is_below_and_refuse_resource_commands(self, hv: Harness) -> None:
        out = hv.run("ls /dev/shop/view/services/checkout/http")
        assert "checkout-abc" in out and "checkout-def" in out and "port" in out
        assert "doesn't apply" in hv.run("describe /dev/shop/view/services/checkout/http")

    def test_logs_on_an_abstract_item_streams_the_pods_below_it(self, hv: Harness) -> None:
        hv.run("logs /dev/shop/view/services/checkout/http")
        ((arg_lists, namespace),) = hv.backend.stream_calls
        assert sorted(args[1] for args in arg_lists) == ["pod/checkout-abc", "pod/checkout-def"]

    def test_items_without_a_name_are_numbered(self, hv: Harness) -> None:
        out = hv.run("ls /dev/shop/view/paths/public")
        assert "rule-1" in out
        assert "path-1" in hv.run("ls /dev/shop/view/paths/public/rule-1")
        assert "identifier: /store" in hv.run("ls /dev/shop/view/paths/public/rule-1")

    def test_decorators_are_shown(self, hv: Harness) -> None:
        out = hv.run("ls /dev/shop/view/services/checkout")
        assert "port: 8080" in out and "target: 8080" in out

    def test_completion_and_workon_reach_view_items(self, hv: Harness) -> None:
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        from bcome.shell import BcomeCompleter
        hv.run("cd /dev/shop")
        found = [c.text for c in BcomeCompleter(hv.session).get_completions(Document("cd view/se"), CompleteEvent())]
        assert found == ["view/services/"]
        hv.run("workon view/services/*/http/*")
        hv.run("describe")
        assert [c[0] for c in hv.backend.text_calls] == [["describe", "pods", "checkout-abc"],
                                                         ["describe", "pods", "checkout-def"]]

    def test_an_unknown_view(self, hv: Harness) -> None:
        assert "No 'nope' in /dev/shop/view" in hv.run("ls /dev/shop/view/nope")

    def test_machine_readable(self, hv: Harness) -> None:
        import json
        assert "services" in json.loads(hv.run("ls /dev/shop/view -o json"))
        items = json.loads(hv.run("ls /dev/shop/view/services/checkout/http -o json"))
        assert items["name"] == "http" and items["port"] == 8080

    def test_the_view_command_is_gone(self, hv: Harness) -> None:
        assert "Unknown command 'view'" in hv.run("view")


class TestTreeAtANamespace:
    def test_without_views_it_draws_workloads_once_each(self, h: Harness) -> None:
        out = h.run("tree /dev/shop --depth 6")
        assert "workloads" in out.splitlines()[0]
        assert out.count("checkout-abc") == 1  # under its deployment, not under every way in
        assert "deploy checkout" in out and "cj nightly" in out
        assert "nightly-123-x" in out and out.count("nightly-123-x") == 1  # under its job, under the cronjob

    def test_pods_that_nothing_owns_are_drawn_on_their_own(self, project_dir: Path) -> None:
        from tests import factories as f
        h2 = Harness(project_dir, FakeBackend({"shop": [f.pod("debug", labels={"run": "debug"})]}))
        assert "po debug" in h2.run("tree /dev/shop")

    def test_with_views_it_draws_the_default_view(self, hv: Harness) -> None:
        out = hv.run("tree /dev/shop")
        assert "view api" in out.splitlines()[0]
        assert "service checkout" in out

    def test_a_view_by_path(self, hv: Harness) -> None:
        out = hv.run("tree /dev/shop/view/services --depth 5")
        assert "port http" in out and "container app" in out and "image: repo/app:1.0" in out

    def test_depth_counts_levels_below(self, h: Harness) -> None:
        out = h.run("tree /dev/shop --depth 1")
        assert "deploy checkout" in out and "checkout-abc" not in out


class TestTreeRecurses:
    def test_from_the_top_it_goes_through_environments_and_namespaces(self, h: Harness) -> None:
        out = h.run("tree")
        for text in ("dev", "prod", "shop", "kong", "deploy checkout"):
            assert text in out
        assert "checkout-abc" not in out  # the default depth of 3 stops at the namespaces' top level
        assert "checkout-abc" in h.run("tree --depth 4")

    def test_from_a_cluster(self, h: Harness) -> None:
        out = h.run("tree /dev")
        assert "shop" in out and "deploy checkout" in out and "checkout-abc" in out

    def test_every_namespace_is_loaded(self, h: Harness) -> None:
        h.run("tree /dev")
        loaded = {namespace for args, namespace in h.backend.calls if args[0] == "get" and namespace}
        assert loaded == {"default", "kong", "shop"}

    def test_a_namespace_allow_list_limits_what_is_loaded(self, project_dir: Path) -> None:
        networks = project_dir / "bcome" / "networks.yml"
        networks.write_text(networks.read_text().replace("  protected: true\n", "  protected: true\n  namespaces: [shop]\n"))
        h2 = Harness(project_dir, cluster_backend())
        h2.run("tree /prod")
        assert {ns for args, ns in h2.backend.calls if ns} == {"shop"}

    def test_an_environment_that_cannot_be_read_is_marked_and_the_rest_drawn(self, project_dir: Path) -> None:
        backends = {"dev": cluster_backend(), "prod": cluster_backend()}

        def expired(*args: Any, **kwargs: Any) -> dict[str, Any]:
            raise AuthError("token expired")
        backends["prod"].get_json = expired  # type: ignore[method-assign]
        import io

        from bcome.commands.builtin import build_table
        from bcome.config import load_project
        from bcome.session import Session
        from bcome.tree import build_tree
        from bcome.ui.theme import make_console
        buf = io.StringIO()
        root = build_tree(load_project(project_dir), backend_factory=lambda c: backends[c.name])
        session = Session(root, make_console(file=buf, force_terminal=False, width=160), build_table())
        session.run_line("tree")
        out = buf.getvalue()
        assert "deploy checkout" in out and "✗ token expired" in out
        assert session.last_exit == 0


class TestTreeWithAView:
    def test_a_namespace_drawn_with_another_view(self, hv: Harness) -> None:
        out = hv.run("tree /dev/shop --view workloads")
        assert "view workloads" in out.splitlines()[0]
        assert "deployment checkout" in out and "service checkout" not in out

    def test_from_a_cluster_every_namespace_uses_it(self, hv: Harness) -> None:
        out = hv.run("tree /dev --view workloads --depth 2")
        assert "deployment checkout" in out and "service checkout" not in out

    def test_an_unknown_view(self, hv: Harness) -> None:
        out = hv.run("tree /dev/shop --view nope")
        assert "No view 'nope'" in out and "services" in out

    def test_without_a_views_file(self, h: Harness) -> None:
        assert "No views: there is no bcome/k8_hierarchy.yml" in h.run("tree /dev/shop --view workloads")

    def test_below_a_namespace_it_has_nothing_to_change(self, hv: Harness) -> None:
        out = hv.run("tree /dev/shop/deploy/checkout --view workloads")
        assert "--view applies at a namespace, a cluster or above" in out

    def test_view_names_complete(self, hv: Harness) -> None:
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document

        from bcome.shell import BcomeCompleter
        found = [c.text for c in BcomeCompleter(hv.session).get_completions(Document("tree --view se"), CompleteEvent())]
        assert found == ["services"]
