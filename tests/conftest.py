from __future__ import annotations

from pathlib import Path

import pytest

NETWORKS_YML = """\
dev:
  type: eks-k8s-cluster
  description: DEV cluster
  cluster_name: demo-dev-cluster
  region: eu-west-1
  account_id: 123456789012
  profile: dev-admin

prod:
  type: eks-k8s-cluster
  description: PROD cluster
  cluster_name: demo-prod-cluster
  region: eu-west-1
  account_id: "210987654321"
  profile: prod-admin
  protected: true
"""


@pytest.fixture(autouse=True)
def no_real_aws_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never read the developer's ~/.aws/config."""
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-aws-config"))


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    bcome = tmp_path / "bcome"
    bcome.mkdir()
    (bcome / "networks.yml").write_text(NETWORKS_YML)
    return tmp_path
