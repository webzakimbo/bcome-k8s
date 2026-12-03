from __future__ import annotations

from pathlib import Path

import pytest

from bcome.errors import ConfigError, NotFoundError
from bcome.views.spec import load_views

EXAMPLE_HIERARCHY = Path(__file__).parent / "fixtures" / "k8_hierarchy.yml"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "k8_hierarchy.yml"
    path.write_text(text)
    return path


KLASS_HIERARCHY = Path(__file__).parent / "fixtures" / "klass_k8_hierarchy.yml"


class TestAFileWithKlass:
    """A views file whose json_path retrievals carry a `klass` key, which is accepted and ignored."""

    def test_loads(self) -> None:
        views = load_views(KLASS_HIERARCHY)
        assert views.names == ["virtualservices", "simple", "services", "paths", "certs"]
        assert views.default_view == "simple"

    def test_klass_is_accepted_and_ignored_on_json_path(self) -> None:
        containers = load_views(KLASS_HIERARCHY).get("simple").elements[1]
        assert containers.abstract == "container"
        assert containers.retrieval is not None and containers.retrieval.paths == ("spec.containers",
                                                                                   "spec.initContainers")

    def test_klass_is_still_unknown_elsewhere(self, tmp_path: Path) -> None:
        text = ("views:\n  - name: v\n    tree:\n      - resource: service\n      - resource: pod\n"
                "        retrieval:\n          type: by_selector\n          klass: X\n")
        with pytest.raises(ConfigError, match="unknown key 'klass'"):
            load_views(write(tmp_path, text))


class TestLoadViews:
    def test_loads_the_example_file(self) -> None:
        views = load_views(EXAMPLE_HIERARCHY)
        assert views.names == [
            "workloads", "jobs", "simple", "api", "services", "paths", "certs", "kong", "kuma", "kumagw",
        ]
        assert views.default_view == "api"

    def test_elements_and_retrievals(self) -> None:
        view = load_views(EXAMPLE_HIERARCHY).get("services")
        service, port, pods, containers = view.elements
        assert service.resource == "service"
        assert service.retrieval is None
        assert port.abstract == "port"
        assert port.retrieval is not None
        assert port.retrieval.type == "json_path"
        assert port.retrieval.paths == ("spec.ports",)
        assert port.retrieval.cherry_pick == (("selector", "spec.selector"),)
        assert port.decorators == (("port", "port"), ("target", "targetPort"))
        assert pods.retrieval is not None and pods.retrieval.type == "by_selector"
        assert containers.retrieval is not None
        assert containers.retrieval.merge_paths == ("status.containerStatuses", "status.initContainerStatuses")

    def test_multi_kind_element(self) -> None:
        policy = load_views(EXAMPLE_HIERARCHY).get("kuma").elements[1]
        assert policy.resource == "policy"
        assert "MeshTimeout" in policy.resources
        assert policy.label == "policy"

    def test_get_unknown_view(self) -> None:
        with pytest.raises(NotFoundError, match="Unknown view 'nope'.*workloads"):
            load_views(EXAMPLE_HIERARCHY).get("nope")

    def test_description_lookup(self) -> None:
        assert load_views(EXAMPLE_HIERARCHY).get("kong").description.startswith("Kong Gateway")

    def test_default_view_falls_back_to_none(self, tmp_path: Path) -> None:
        views = load_views(write(tmp_path, "views:\n  - name: a\n    tree:\n      - resource: pod\n"))
        assert views.default_view is None

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ("[]\n", "top level must be a mapping"),
            ("views: {}\n", "'views' must be a list"),
            ("views:\n  - name: a\n", "'tree' must be a non-empty list"),
            ("views:\n  - tree: [{resource: pod}]\n", "view #1 needs a 'name'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}]\n  - name: a\n    tree: [{resource: pod}]\n", "duplicate view 'a'"),
            ("default_view: b\nviews:\n  - name: a\n    tree: [{resource: pod}]\n", "default_view 'b'"),
            ("views:\n  - name: a\n    colour: red\n    tree: [{resource: pod}]\n", "unknown key 'colour'"),
            ("views:\n  - name: a\n    tree: [{abstract: x}]\n", "first element must be a 'resource'"),
            ("views:\n  - name: a\n    tree: [{resource: pod, retrieval: {type: by_selector}}]\n", "first element"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, abstract: y}]\n", "exactly one of"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x}]\n", "needs a 'retrieval'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: magic}}]\n", "unknown retrieval type 'magic'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {abstract: x, retrieval: {type: json_path}}]\n", "requires 'paths'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_reference}}]\n", "requires 'reference'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_label, label: l}}]\n", "requires 'parent_path'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_annotation_names}}]\n", "requires 'annotation'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_reverse_reference, match_path: a}}]\n", "requires 'parent_path'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_selector, extra: 1}}]\n", "unknown key 'extra'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {abstract: x, retrieval: {type: by_selector}}]\n", "abstract elements only support json_path"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_reference, reference: 'a[['}}]\n", "invalid JSONPath"),
            ("views:\n  - name: a\n    tree: [{resource: pod, decorators: [{name: x}]}]\n", "decorator needs 'name' and 'json_path'"),
            ("views:\n  - name: a\n    tree: [{resource: pod}, {resource: x, retrieval: {type: by_selector, paths: [a]}}]\n", "unknown key 'paths'"),
        ],
    )
    def test_rejects_invalid(self, tmp_path: Path, body: str, message: str) -> None:
        path = write(tmp_path, body)
        with pytest.raises(ConfigError, match=message) as exc:
            load_views(path)
        assert str(path) in str(exc.value)


class TestTopLevelKeys:
    def test_anchor_templates_are_allowed(self, tmp_path: Path) -> None:
        body = "tpl: &tpl\n  resource: pod\nviews:\n  - name: a\n    tree:\n      - *tpl\n"
        assert load_views(write(tmp_path, body)).names == ["a"]

    def test_unknown_scalar_is_a_typo(self, tmp_path: Path) -> None:
        body = "default_veiw: a\nviews:\n  - name: a\n    tree: [{resource: pod}]\n"
        with pytest.raises(ConfigError, match="unknown key 'default_veiw'"):
            load_views(write(tmp_path, body))
