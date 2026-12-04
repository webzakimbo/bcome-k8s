from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from bcome.config import (
    ClusterConfig,
    CollectionConfig,
    find_project_root,
    load_networks,
    load_project,
    load_settings,
)
from bcome.errors import ConfigError


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class TestFindProjectRoot:
    def test_finds_root_in_start_directory(self, project_dir: Path) -> None:
        assert find_project_root(project_dir) == project_dir

    def test_walks_up_from_a_subdirectory(self, project_dir: Path) -> None:
        nested = project_dir / "a" / "b"
        nested.mkdir(parents=True)
        assert find_project_root(nested) == project_dir

    def test_raises_when_no_project_found(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="bcome/networks.yml"):
            find_project_root(tmp_path)


class TestLoadNetworks:
    def test_loads_clusters_with_string_account_ids(self, project_dir: Path) -> None:
        envs = load_networks(project_dir / "bcome" / "networks.yml")
        dev, prod = envs
        assert isinstance(dev, ClusterConfig)
        assert dev.name == "dev"
        assert dev.account_id == "123456789012"
        assert dev.profile == "dev-admin"
        assert dev.protected is False
        assert prod.protected is True

    def test_arn(self, project_dir: Path) -> None:
        prod = load_networks(project_dir / "bcome" / "networks.yml")[1]
        assert isinstance(prod, ClusterConfig)
        assert prod.arn == "arn:aws:eks:eu-west-1:210987654321:cluster/demo-prod-cluster"

    def test_colon_keys_nest_under_collections(self, tmp_path: Path) -> None:
        path = write(tmp_path / "n.yml", """\
emea:
  type: collection
  description: EMEA
emea:prod:
  type: eks-k8s-cluster
  cluster_name: c
  region: eu-west-1
  account_id: "111122223333"
""")
        emea, prod = load_networks(path)
        assert isinstance(emea, CollectionConfig)
        assert prod.key == "emea:prod"
        assert prod.name == "prod"
        assert prod.parent_key == "emea"

    def test_default_region_applies_when_missing(self, tmp_path: Path) -> None:
        path = write(tmp_path / "n.yml", """\
dev:
  type: eks-k8s-cluster
  cluster_name: c
  account_id: "111122223333"
""")
        (dev,) = load_networks(path, default_region="us-east-1")
        assert isinstance(dev, ClusterConfig)
        assert dev.region == "us-east-1"

    def test_namespaces_allow_list(self, tmp_path: Path) -> None:
        path = write(tmp_path / "n.yml", """\
dev:
  type: eks-k8s-cluster
  cluster_name: c
  region: eu-west-1
  account_id: "111122223333"
  namespaces: [shop, kong]
""")
        (dev,) = load_networks(path)
        assert isinstance(dev, ClusterConfig)
        assert dev.namespaces == ("shop", "kong")

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ("- a\n- b\n", "must be a mapping"),
            ("dev: [1]\n", "'dev' must be a mapping"),
            ("dev:\n  type: nope\n", "unsupported type 'nope'"),
            ("dev:\n  type: kubernetes-subselect\n", "use 'namespaces:'"),
            ("dev:\n  type: eks-k8s-cluster\n  region: r\n", "missing required field"),
            (
                "dev:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n"
                "  account_id: '1'\n  bogus: 1\n",
                "unknown key 'bogus'",
            ),
            (
                "dev:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n"
                "  account_id: 'abc'\n",
                "12-digit",
            ),
            (
                "dev:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n"
                "  account_id: '111122223333'\n  protected: maybe\n",
                "'protected' must be true or false",
            ),
            ("a:b:\n  type: collection\n", "parent 'a' is not defined"),
            ("dev:\n  type: collection\n  bad name: 1\n", "unknown key"),
            ("bad name:\n  type: collection\n", "invalid name"),
            ("dev: [\n", "invalid YAML"),
        ],
    )
    def test_rejects_invalid_config(self, tmp_path: Path, body: str, message: str) -> None:
        path = write(tmp_path / "n.yml", body)
        with pytest.raises(ConfigError, match=message) as exc:
            load_networks(path)
        assert str(path) in str(exc.value)

    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="not found"):
            load_networks(tmp_path / "missing.yml")

    def test_empty_file_is_an_error(self, tmp_path: Path) -> None:
        path = write(tmp_path / "n.yml", "")
        with pytest.raises(ConfigError, match="no environments"):
            load_networks(path)


class TestLoadSettings:
    def test_defaults_when_file_absent(self, tmp_path: Path) -> None:
        settings = load_settings(tmp_path / "bcome.yml")
        assert settings.kubectl_bin == "kubectl"
        assert settings.aws_bin == "aws"
        assert settings.helm_bin == "helm"
        assert settings.kubeconfig == Path.home() / ".kube" / "bcome-eks"
        assert settings.request_timeout == "15s"

    def test_commented_out_file_uses_defaults(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "# kubeconfig: ~/x\n")
        assert load_settings(path).kubectl_bin == "kubectl"

    def test_overrides_and_expands_home(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "kubeconfig: ~/k\nkubectl_bin: /bin/kc\ndefault_region: us-east-1\n")
        settings = load_settings(path)
        assert settings.kubeconfig == Path.home() / "k"
        assert settings.kubectl_bin == "/bin/kc"
        assert settings.default_region == "us-east-1"

    def test_unknown_key_rejected(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "kubeconfg: x\n")
        with pytest.raises(ConfigError, match="unknown key 'kubeconfg'"):
            load_settings(path)

    def test_non_string_value_rejected(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "kubectl_bin: [a]\n")
        with pytest.raises(ConfigError, match="'kubectl_bin' must be a string"):
            load_settings(path)


class TestLoadProject:
    def test_loads_everything(self, project_dir: Path) -> None:
        project = load_project(project_dir)
        assert project.root == project_dir
        assert [e.name for e in project.environments] == ["dev", "prod"]
        assert project.views is None

    def test_loads_views_when_present(self, project_dir: Path) -> None:
        write(project_dir / "bcome" / "k8_hierarchy.yml", """\
views:
  - name: workloads
    tree:
      - resource: deployment
""")
        project = load_project(project_dir)
        assert project.views is not None
        assert project.views.names == ["workloads"]


class TestAppLabelsSetting:
    def test_default(self, tmp_path: Path) -> None:
        assert load_settings(tmp_path / "missing.yml").app_labels == ("app.kubernetes.io/name", "app", "k8s-app")

    def test_override(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "app_labels: [team/service, app]\n")
        assert load_settings(path).app_labels == ("team/service", "app")

    def test_must_be_a_list_of_strings(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome.yml", "app_labels: app\n")
        with pytest.raises(ConfigError, match="'app_labels' must be a list of label keys"):
            load_settings(path)


class TestNewToolSettingsFile:
    def test_bcome_eks_yml_wins_over_bcome_yml(self, project_dir: Path) -> None:
        write(project_dir / "bcome" / "bcome.yml", "kubectl_bin: old\n")
        write(project_dir / "bcome" / "bcome-eks.yml", "kubectl_bin: new\n")
        assert load_project(project_dir).settings.kubectl_bin == "new"

    def test_protected_list_marks_environments(self, project_dir: Path) -> None:
        write(project_dir / "bcome" / "bcome-eks.yml", "protected: [dev]\n")
        envs = {e.name: e for e in load_project(project_dir).environments}
        dev, prod = envs["dev"], envs["prod"]
        assert isinstance(dev, ClusterConfig) and dev.protected is True
        assert isinstance(prod, ClusterConfig) and prod.protected is True  # still set in networks.yml

    def test_protected_must_name_a_cluster(self, project_dir: Path) -> None:
        write(project_dir / "bcome" / "bcome-eks.yml", "protected: [staging]\n")
        with pytest.raises(ConfigError, match="'staging' in 'protected' is not a cluster"):
            load_project(project_dir)

    def test_protected_must_be_a_list(self, tmp_path: Path) -> None:
        path = write(tmp_path / "bcome-eks.yml", "protected: prod\n")
        with pytest.raises(ConfigError, match="'protected' must be a list"):
            load_settings(path)


class TestTunnelPorts:
    def write(self, tmp_path: Path, text: str) -> Path:
        path = tmp_path / "bcome-eks.yml"
        path.write_text(text)
        return path

    def test_patterns_to_local_ports(self, tmp_path: Path) -> None:
        settings = load_settings(self.write(tmp_path, "tunnel_ports:\n  '*/shop/svc/checkout': 18080\n"))
        assert settings.tunnel_ports == (("/*/shop/svc/checkout", 18080),)

    def test_default_is_none(self, tmp_path: Path) -> None:
        assert load_settings(self.write(tmp_path, "{}\n")).tunnel_ports == ()

    @pytest.mark.parametrize("body", ["tunnel_ports: [1, 2]\n", "tunnel_ports:\n  x: 'a'\n",
                                      "tunnel_ports:\n  x: 70000\n", "tunnel_ports:\n  x: true\n"])
    def test_must_map_paths_to_ports(self, tmp_path: Path, body: str) -> None:
        with pytest.raises(ConfigError, match="tunnel_ports"):
            load_settings(self.write(tmp_path, body))


class TestStatusSettings:
    def write(self, tmp_path: Path, text: str) -> Path:
        path = tmp_path / "bcome-eks.yml"
        path.write_text(text)
        return path

    def test_defaults(self, tmp_path: Path) -> None:
        status = load_settings(self.write(tmp_path, "{}\n")).status
        assert (status.restarts, status.pending, status.ignore) == (5, timedelta(minutes=5), ())

    def test_set(self, tmp_path: Path) -> None:
        text = "status:\n  restarts: 3\n  pending: 90s\n  ignore: [NotReady, Terminating]\n"
        status = load_settings(self.write(tmp_path, text)).status
        assert (status.restarts, status.pending, status.ignore) == (3, timedelta(seconds=90), ("NotReady", "Terminating"))

    @pytest.mark.parametrize("duration, expected", [("45s", 45), ("10m", 600), ("2h", 7200), ("1h30m", 5400)])
    def test_durations(self, tmp_path: Path, duration: str, expected: int) -> None:
        status = load_settings(self.write(tmp_path, f"status:\n  pending: {duration}\n")).status
        assert status.pending == timedelta(seconds=expected)

    @pytest.mark.parametrize("body, message", [
        ("status: 3\n", "'status' must be a mapping"),
        ("status:\n  nope: 1\n", "unknown key 'nope'"),
        ("status:\n  restarts: 0\n", "'restarts' must be a whole number from 1"),
        ("status:\n  restarts: true\n", "'restarts' must be a whole number from 1"),
        ("status:\n  pending: soon\n", "'pending' must be a duration"),
        ("status:\n  ignore: NotReady\n", "'ignore' must be a list of reason codes"),
    ])
    def test_invalid(self, tmp_path: Path, body: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            load_settings(self.write(tmp_path, body))


class TestMcpSettings:
    def project(self, tmp_path: Path, settings: str) -> Path:
        from tests.conftest import NETWORKS_YML
        (tmp_path / "bcome").mkdir(exist_ok=True)
        (tmp_path / "bcome" / "networks.yml").write_text(NETWORKS_YML)
        (tmp_path / "bcome" / "bcome-eks.yml").write_text(settings)
        return tmp_path

    def test_nothing_served_by_default(self, tmp_path: Path) -> None:
        mcp = load_project(self.project(tmp_path, "{}\n")).settings.mcp
        assert (mcp.environments, mcp.sensitive) == ((), False)

    def test_environments_and_sensitive(self, tmp_path: Path) -> None:
        mcp = load_project(self.project(tmp_path, "mcp:\n  environments: [dev]\n  sensitive: true\n")).settings.mcp
        assert (mcp.environments, mcp.sensitive) == (("dev",), True)

    def test_an_environment_must_exist(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="'staging' in 'mcp: environments' is not a cluster"):
            load_project(self.project(tmp_path, "mcp:\n  environments: [staging]\n"))

    @pytest.mark.parametrize("body, message", [
        ("mcp: [dev]\n", "'mcp' must be a mapping"),
        ("mcp:\n  nope: 1\n", "unknown key 'nope'"),
        ("mcp:\n  environments: dev\n", "'environments' must be a list of environment names"),
        ("mcp:\n  sensitive: yes please\n", "'sensitive' must be true or false"),
    ])
    def test_invalid(self, tmp_path: Path, body: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            load_settings(self.project(tmp_path, body) / "bcome" / "bcome-eks.yml")


class TestEnvironmentTimeout:
    def write(self, tmp_path: Path, text: str) -> Path:
        path = tmp_path / "bcome-eks.yml"
        path.write_text(text)
        return path

    def test_default(self, tmp_path: Path) -> None:
        assert load_settings(self.write(tmp_path, "{}\n")).environment_timeout == timedelta(seconds=10)

    def test_set(self, tmp_path: Path) -> None:
        settings = load_settings(self.write(tmp_path, "environment_timeout: 30s\n"))
        assert settings.environment_timeout == timedelta(seconds=30)

    def test_invalid(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="'environment_timeout' must be a duration"):
            load_settings(self.write(tmp_path, "environment_timeout: soon\n"))



class TestUiSettings:
    """`ui:` in bcome-eks.yml: how the full-screen view behaves (D55)."""

    def write(self, tmp_path: Path, text: str) -> Path:
        path = tmp_path / "bcome-eks.yml"
        path.write_text(text)
        return path

    def test_default_refresh(self, tmp_path: Path) -> None:
        assert load_settings(self.write(tmp_path, "{}\n")).ui.refresh == timedelta(seconds=15)

    def test_set_and_off(self, tmp_path: Path) -> None:
        assert load_settings(self.write(tmp_path, "ui:\n  refresh: 1m\n")).ui.refresh == timedelta(minutes=1)
        assert load_settings(self.write(tmp_path, "ui:\n  refresh: 0s\n")).ui.refresh == timedelta(0)

    @pytest.mark.parametrize("text, message", [
        ("ui: fast\n", "'ui' must be a mapping"),
        ("ui:\n  colour: red\n", "'ui': unknown key 'colour'"),
        ("ui:\n  refresh: often\n", "'ui: refresh' must be a duration"),
    ])
    def test_invalid(self, tmp_path: Path, text: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            load_settings(self.write(tmp_path, text))
