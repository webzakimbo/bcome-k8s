from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from bcome.errors import ConfigError

if TYPE_CHECKING:
    from bcome.views.spec import ViewsConfig

PROJECT_DIR = "bcome"
NETWORKS_FILE = "networks.yml"
SETTINGS_FILE = "bcome.yml"
TOOL_SETTINGS_FILE = "bcome-eks.yml"  # read instead of bcome.yml when present; other tools sharing the project ignore it
VIEWS_FILE = "k8_hierarchy.yml"

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_ACCOUNT_RE = re.compile(r"^\d{12}$")

_COLLECTION_KEYS = {"type", "description"}
_CLUSTER_KEYS = {
    "type", "description", "cluster_name", "region", "account_id",
    "profile", "protected", "namespaces",
}
_SETTINGS_KEYS = {"kubeconfig", "kubectl_bin", "aws_bin", "helm_bin", "default_region", "request_timeout",
                  "app_labels", "protected", "tunnel_ports", "status", "mcp", "environment_timeout", "ui"}
_MCP_KEYS = {"environments", "sensitive"}
_UI_KEYS = {"refresh"}
_STATUS_KEYS = {"restarts", "pending", "ignore"}
_DURATION_RE = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")


@dataclass(frozen=True)
class CollectionConfig:
    key: str
    description: str = ""

    @property
    def name(self) -> str:
        return self.key.rsplit(":", 1)[-1]

    @property
    def parent_key(self) -> str:
        return self.key.rsplit(":", 1)[0] if ":" in self.key else ""


@dataclass(frozen=True)
class ClusterConfig(CollectionConfig):
    cluster_name: str = ""
    region: str = ""
    account_id: str = ""
    profile: str = ""
    protected: bool = False
    namespaces: tuple[str, ...] = ()

    @property
    def arn(self) -> str:
        return f"arn:aws:eks:{self.region}:{self.account_id}:cluster/{self.cluster_name}"


EnvConfig = CollectionConfig | ClusterConfig


@dataclass(frozen=True)
class StatusSettings:
    """What `status` counts as a problem, beyond each object's own health (D45)."""

    restarts: int = 5  # a running pod restarted this many times is a warning
    pending: timedelta = timedelta(minutes=5)  # a pod pending for less than this is starting, not a problem
    ignore: tuple[str, ...] = ()  # reason codes never reported


@dataclass(frozen=True)
class McpSettings:
    """What `bcome mcp` serves to agents (D36, D48): nothing unless environments are listed."""

    environments: tuple[str, ...] = ()  # cluster names (or parent:child keys); nothing is served when empty
    sensitive: bool = False  # log lines, event messages, env values, Secret values


@dataclass(frozen=True)
class UiSettings:
    """How `bcome ui` behaves (D55)."""

    refresh: timedelta = timedelta(seconds=15)  # how often the page re-reads what is below; 0 turns it off


@dataclass(frozen=True)
class Settings:
    kubeconfig: Path = field(default_factory=lambda: Path.home() / ".kube" / "bcome-eks")
    kubectl_bin: str = "kubectl"
    aws_bin: str = "aws"
    helm_bin: str = "helm"
    default_region: str = ""
    request_timeout: str = "15s"
    environment_timeout: timedelta = timedelta(seconds=10)  # how long commands that read many environments wait
    app_labels: tuple[str, ...] = ("app.kubernetes.io/name", "app", "k8s-app")
    protected: tuple[str, ...] = ()
    tunnel_ports: tuple[tuple[str, int], ...] = ()  # (absolute path pattern, local port), in file order
    status: StatusSettings = field(default_factory=StatusSettings)
    mcp: McpSettings = field(default_factory=McpSettings)
    ui: UiSettings = field(default_factory=UiSettings)


@dataclass(frozen=True)
class Project:
    root: Path
    settings: Settings
    environments: list[EnvConfig]
    views: "ViewsConfig | None"


def read_yaml(path: Path) -> Any:
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise ConfigError(f"{path}: file not found") from None
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read file: {exc}") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc


def find_project_root(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / PROJECT_DIR / NETWORKS_FILE).is_file():
            return candidate
    raise ConfigError(
        f"No {PROJECT_DIR}/{NETWORKS_FILE} found in {start} or any parent directory",
        hint="Run bcome from a project directory, or pass --root PATH",
    )


def load_networks(path: Path, default_region: str = "") -> list[EnvConfig]:
    data = read_yaml(path)
    if data is None:
        raise ConfigError(f"{path}: no environments defined")
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping of environment names")
    envs: list[EnvConfig] = []
    keys: set[str] = set()
    for key, body in data.items():
        key = str(key)
        env = _parse_env(path, key, body, default_region)
        if env.parent_key and env.parent_key not in keys:
            raise ConfigError(f"{path}: '{key}': parent '{env.parent_key}' is not defined above it")
        keys.add(key)
        envs.append(env)
    return envs


def _parse_env(path: Path, key: str, body: Any, default_region: str) -> EnvConfig:
    if not all(_NAME_RE.match(part) for part in key.split(":")):
        raise ConfigError(f"{path}: '{key}' is an invalid name (letters, digits, '-', '_', '.')")
    if not isinstance(body, dict):
        raise ConfigError(f"{path}: '{key}' must be a mapping")
    node_type = body.get("type")
    if node_type == "kubernetes-subselect":
        raise ConfigError(
            f"{path}: '{key}': type 'kubernetes-subselect' is not supported; "
            "use 'namespaces:' on an eks-k8s-cluster instead"
        )
    if node_type == "collection":
        _reject_unknown(path, key, body, _COLLECTION_KEYS)
        return CollectionConfig(key=key, description=str(body.get("description", "")))
    if node_type != "eks-k8s-cluster":
        raise ConfigError(
            f"{path}: '{key}' has unsupported type '{node_type}' "
            "(expected 'collection' or 'eks-k8s-cluster')"
        )
    _reject_unknown(path, key, body, _CLUSTER_KEYS)
    region = str(body.get("region") or default_region)
    values = {
        "cluster_name": str(body.get("cluster_name") or ""),
        "region": region,
        "account_id": str(body.get("account_id") or ""),
    }
    missing = sorted(k for k, v in values.items() if not v)
    if missing:
        raise ConfigError(f"{path}: '{key}' is missing required field(s): {', '.join(missing)}")
    if not _ACCOUNT_RE.match(values["account_id"]):
        raise ConfigError(
            f"{path}: '{key}': account_id '{values['account_id']}' must be a 12-digit AWS account id"
        )
    protected = body.get("protected", False)
    if not isinstance(protected, bool):
        raise ConfigError(f"{path}: '{key}': 'protected' must be true or false")
    namespaces = body.get("namespaces") or []
    if not isinstance(namespaces, list) or not all(isinstance(n, str) for n in namespaces):
        raise ConfigError(f"{path}: '{key}': 'namespaces' must be a list of names")
    return ClusterConfig(
        key=key,
        description=str(body.get("description", "")),
        profile=str(body.get("profile") or ""),
        protected=protected,
        namespaces=tuple(namespaces),
        **values,
    )


def _reject_unknown(path: Path, key: str, body: dict[str, Any], allowed: set[str]) -> None:
    for name in body:
        if name not in allowed:
            raise ConfigError(
                f"{path}: '{key}' has unknown key '{name}' (allowed: {', '.join(sorted(allowed))})"
            )


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return Settings()
    data = read_yaml(path)
    if data is None:
        return Settings()
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    values: dict[str, Any] = {}
    for name, value in data.items():
        if name not in _SETTINGS_KEYS:
            raise ConfigError(
                f"{path}: unknown key '{name}' (allowed: {', '.join(sorted(_SETTINGS_KEYS))})"
            )
        if name == "tunnel_ports":
            values[name] = _tunnel_ports(path, value)
            continue
        if name == "status":
            values[name] = _status_settings(path, value)
            continue
        if name == "mcp":
            values[name] = _mcp_settings(path, value)
            continue
        if name == "environment_timeout":
            values[name] = _duration(path, value, "'environment_timeout'")
            continue
        if name == "ui":
            values[name] = _ui_settings(path, value)
            continue
        if name in ("app_labels", "protected"):
            if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value) or \
                    (name == "app_labels" and not value):
                kind = "label keys" if name == "app_labels" else "cluster names"
                raise ConfigError(f"{path}: '{name}' must be a list of {kind}")
            values[name] = tuple(value)
            continue
        if not isinstance(value, str):
            raise ConfigError(f"{path}: '{name}' must be a string")
        values[name] = Path(value).expanduser() if name == "kubeconfig" else value
    return Settings(**values)


def _ui_settings(path: Path, value: Any) -> UiSettings:
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: 'ui' must be a mapping (keys: {', '.join(sorted(_UI_KEYS))})")
    for key in value:
        if key not in _UI_KEYS:
            raise ConfigError(f"{path}: 'ui': unknown key '{key}' (allowed: {', '.join(sorted(_UI_KEYS))})")
    if "refresh" in value:
        if value["refresh"] in ("0", 0):
            return UiSettings(refresh=timedelta(0))
        return UiSettings(refresh=_duration(path, value["refresh"], "'ui: refresh'"))
    return UiSettings()


def _mcp_settings(path: Path, value: Any) -> McpSettings:
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: 'mcp' must be a mapping (keys: {', '.join(sorted(_MCP_KEYS))})")
    found: dict[str, Any] = {}
    for key, item in value.items():
        if key not in _MCP_KEYS:
            raise ConfigError(f"{path}: 'mcp': unknown key '{key}' (allowed: {', '.join(sorted(_MCP_KEYS))})")
        if key == "environments":
            if not isinstance(item, list) or not all(isinstance(v, str) and v for v in item):
                raise ConfigError(f"{path}: 'mcp': 'environments' must be a list of environment names, e.g. [dev]")
            found[key] = tuple(item)
        else:
            if not isinstance(item, bool):
                raise ConfigError(f"{path}: 'mcp': 'sensitive' must be true or false")
            found[key] = item
    return McpSettings(**found)


def _status_settings(path: Path, value: Any) -> StatusSettings:
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: 'status' must be a mapping (keys: {', '.join(sorted(_STATUS_KEYS))})")
    found: dict[str, Any] = {}
    for key, item in value.items():
        if key not in _STATUS_KEYS:
            raise ConfigError(f"{path}: 'status': unknown key '{key}' (allowed: {', '.join(sorted(_STATUS_KEYS))})")
        if key == "restarts":
            if not isinstance(item, int) or isinstance(item, bool) or item < 1:
                raise ConfigError(f"{path}: 'status': 'restarts' must be a whole number from 1")
            found[key] = item
        elif key == "pending":
            found[key] = _duration(path, item, "'status': 'pending'")
        else:
            if not isinstance(item, list) or not all(isinstance(v, str) and v for v in item):
                raise ConfigError(f"{path}: 'status': 'ignore' must be a list of reason codes, e.g. [NotReady]")
            found[key] = tuple(item)
    return StatusSettings(**found)


def _duration(path: Path, value: Any, name: str) -> timedelta:
    match = _DURATION_RE.match(str(value)) if isinstance(value, str) and value else None
    if match is None or not any(match.groups()):
        raise ConfigError(f"{path}: {name} must be a duration such as 90s, 5m or 1h30m")
    hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def _tunnel_ports(path: Path, value: Any) -> tuple[tuple[str, int], ...]:
    """`tunnel_ports`: path patterns (as `workon` takes them, from the top) to the local port a tunnel there uses."""
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: 'tunnel_ports' must map paths to local ports, e.g. '*/shop/svc/checkout': 18080")
    ports = []
    for pattern, port in value.items():
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ConfigError(f"{path}: 'tunnel_ports': '{pattern}' must be a port number from 1 to 65535")
        ports.append(("/" + str(pattern).strip("/"), port))
    return tuple(ports)


def load_project(root: Path) -> Project:
    from bcome.views.spec import load_views

    base = root / PROJECT_DIR
    settings_path = base / TOOL_SETTINGS_FILE
    if not settings_path.exists():
        settings_path = base / SETTINGS_FILE
    settings = load_settings(settings_path)
    environments = load_networks(base / NETWORKS_FILE, settings.default_region)
    clusters = {e.key for e in environments if isinstance(e, ClusterConfig)} | \
        {e.name for e in environments if isinstance(e, ClusterConfig)}
    for name in settings.protected:
        if name not in clusters:
            raise ConfigError(f"{settings_path}: '{name}' in 'protected' is not a cluster in {NETWORKS_FILE}")
    for name in settings.mcp.environments:
        if name not in clusters:
            raise ConfigError(f"{settings_path}: '{name}' in 'mcp: environments' is not a cluster in {NETWORKS_FILE}")
    environments = [
        replace(e, protected=True) if isinstance(e, ClusterConfig) and {e.key, e.name} & set(settings.protected) else e
        for e in environments
    ]
    views_path = base / VIEWS_FILE
    views = load_views(views_path) if views_path.exists() else None
    return Project(root=root, settings=settings, environments=environments, views=views)
