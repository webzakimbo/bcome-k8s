from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from bcome import cli
from tests.fakes import cluster_backend


@pytest.fixture
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> Any:
    backend = cluster_backend()
    monkeypatch.setattr(cli, "make_backend", lambda settings, cluster: backend)
    return backend


@pytest.fixture
def stdout(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    buf = io.StringIO()
    monkeypatch.setattr(cli, "make_console", lambda: cli.theme_console(file=buf, force_terminal=False, width=160))
    return buf


@pytest.fixture
def stderr(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    buf = io.StringIO()
    monkeypatch.setattr(cli, "make_error_console", lambda: cli.theme_console(file=buf, force_terminal=False, width=160))
    return buf


class TestCli:
    def test_command_at_root(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "ls"]) == 0
        assert "demo-prod-cluster" in stdout.getvalue()

    def test_path_then_command(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "prod/shop/deploy", "ls", "-o", "json"]) == 0
        assert json.loads(stdout.getvalue())[0]["metadata"]["name"] == "checkout"

    def test_command_on_a_leaf_path(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "prod/shop/secret/db-creds", "yaml"]) == 0
        assert "kind: Secret" in stdout.getvalue()

    def test_failure_exit_code(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                               stderr: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "nowhere", "ls"]) == 1
        assert "No 'nowhere' in /" in stderr.getvalue()
        assert stdout.getvalue() == ""

    def test_command_errors_and_warnings_go_to_stderr(self, project_dir: Path, fake_backend: Any,
                                                      stdout: io.StringIO, stderr: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "ls", "prod/shop/nowhere", "-o", "json"]) == 1
        assert "No 'nowhere' in /prod/shop" in stderr.getvalue()
        assert stdout.getvalue() == ""
        fake_backend.exit_code = 2
        assert cli.main(["--root", str(project_dir), "dev/shop", "k", "get", "nope"]) == 2
        assert "kubectl exited with status 2" in stderr.getvalue()
        assert stdout.getvalue() == ""

    def test_help_flag_on_a_command(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO) -> None:
        assert cli.main(["--root", str(project_dir), "ls", "--help"]) == 0
        assert "usage: ls [PATH] [-o {json,yaml}]" in stdout.getvalue()
        assert cli.main(["--root", str(project_dir), "prod/shop", "logs", "-h"]) == 0
        assert "usage: logs" in stdout.getvalue()

    def test_finds_project_from_cwd(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                                    monkeypatch: pytest.MonkeyPatch) -> None:
        sub = project_dir / "sub"
        sub.mkdir()
        monkeypatch.chdir(sub)
        assert cli.main(["ls"]) == 0

    def test_root_from_environment(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                                   monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("BCOME_ROOT", str(project_dir))
        monkeypatch.chdir(tmp_path)
        assert cli.main(["ls"]) == 0

    def test_config_error_goes_to_stderr(self, tmp_path: Path, stderr: io.StringIO, stdout: io.StringIO) -> None:
        assert cli.main(["--root", str(tmp_path), "ls"]) == 1
        assert "No bcome/networks.yml" in stderr.getvalue()

    def test_env_name_clashing_with_a_command(self, tmp_path: Path, stderr: io.StringIO, stdout: io.StringIO) -> None:
        (tmp_path / "bcome").mkdir()
        (tmp_path / "bcome" / "networks.yml").write_text(
            "ls:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n  account_id: '111122223333'\n")
        assert cli.main(["--root", str(tmp_path)]) == 1
        assert "'ls' is also a command name" in stderr.getvalue()

    def test_version(self, stdout: io.StringIO) -> None:
        from bcome import __version__
        assert cli.main(["--version"]) == 0
        assert f"bcome {__version__}" in stdout.getvalue()

    def test_help(self, stdout: io.StringIO) -> None:
        assert cli.main(["--help"]) == 0
        assert "bcome [--root PATH] [--debug] [PATH] [COMMAND [ARGS...]]" in stdout.getvalue()
        for text in ("bcome help", "COMMAND --help", "bcome prod/shop k", "helm"):
            assert text in stdout.getvalue(), text

    def test_unknown_global_option(self, stderr: io.StringIO, stdout: io.StringIO) -> None:
        assert cli.main(["--bogus"]) == 2
        assert "Unknown option '--bogus'" in stderr.getvalue()

    def test_root_needs_a_value(self, stderr: io.StringIO, stdout: io.StringIO) -> None:
        assert cli.main(["--root"]) == 2

    def test_debug_enables_logging(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO) -> None:
        import logging
        assert cli.main(["--debug", "--root", str(project_dir), "ls"]) == 0
        assert logging.getLogger("bcome").level == logging.DEBUG
        logging.getLogger("bcome").setLevel(logging.WARNING)

    def test_shell_at_path(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                           monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, str] = {}

        def fake_shell(session: Any, **kwargs: Any) -> None:
            seen["cwd"] = session.cwd.path
        monkeypatch.setattr(cli, "run_shell", fake_shell)
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: True)
        assert cli.main(["--root", str(project_dir), "prod/shop"]) == 0
        assert seen["cwd"] == "/prod/shop"

    def test_shell_at_a_leaf(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                             monkeypatch: pytest.MonkeyPatch) -> None:
        seen: dict[str, str] = {}
        monkeypatch.setattr(cli, "run_shell", lambda session, **kwargs: seen.update(cwd=session.cwd.path))
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: True)
        assert cli.main(["--root", str(project_dir), "prod/shop/po/checkout-abc/app"]) == 0
        assert seen["cwd"] == "/prod/shop/po/checkout-abc/app"

    def test_reads_commands_from_piped_stdin(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
        monkeypatch.setattr("sys.stdin", io.StringIO("cd prod/shop\nls deploy\nnope\n"))
        assert cli.main(["--root", str(project_dir)]) == 1
        assert "checkout" in stdout.getvalue()

    def test_kubectl_shell_straight_from_the_command_line(self, project_dir: Path, fake_backend: Any,
                                                          stdout: io.StringIO,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
        typed = iter(["get pods", "\\q"])
        monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
        assert cli.main(["--root", str(project_dir), "dev/shop", "k"]) == 0
        assert fake_backend.interactive_calls == [(["get", "pods"], "shop")]

    def test_session_is_interactive_only_with_a_terminal_on_both_ends(self, project_dir: Path, fake_backend: Any,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
        seen: list[bool] = []
        monkeypatch.setattr(cli, "run_shell", lambda session, **kwargs: seen.append(session.interactive))
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: True)
        monkeypatch.setattr(cli, "make_console", lambda: cli.theme_console(file=io.StringIO(), force_terminal=True))
        assert cli.main(["--root", str(project_dir)]) == 0
        monkeypatch.setattr(cli, "make_console", lambda: cli.theme_console(file=io.StringIO(), force_terminal=False))
        assert cli.main(["--root", str(project_dir)]) == 0
        assert seen == [True, False]

    def test_real_backends_get_a_spinner_on_a_terminal_stderr(self, project_dir: Path, stdout: io.StringIO,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
        from bcome.k8s.kubectl import Kubectl, quiet
        made: list[Kubectl] = []
        real = cli.make_backend

        def make(settings: Any, cluster: Any) -> Any:
            backend = real(settings, cluster)
            made.append(backend)
            return backend
        monkeypatch.setattr(cli, "make_backend", make)
        monkeypatch.setattr(cli, "make_error_console", lambda: cli.theme_console(file=io.StringIO(), force_terminal=True))
        assert cli.main(["--root", str(project_dir), "tree"]) == 0
        assert made and all(b.busy is not quiet for b in made)
        made.clear()
        monkeypatch.setattr(cli, "make_error_console", lambda: cli.theme_console(file=io.StringIO(), force_terminal=False))
        assert cli.main(["--root", str(project_dir), "tree"]) == 0
        assert made and all(b.busy is quiet for b in made)

    def test_a_protected_change_can_be_confirmed_from_piped_input(self, project_dir: Path, fake_backend: Any,
                                                                  stdout: io.StringIO, stderr: io.StringIO,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
        """Running without a terminal is a valid way to operate: the name on stdin confirms (D29)."""
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
        monkeypatch.setattr("builtins.input", lambda prompt="": "prod")
        assert cli.main(["--root", str(project_dir), "prod/shop/deploy/checkout", "restart"]) == 0
        assert fake_backend.interactive_calls == [(["rollout", "restart", "deployment/checkout"], "shop")]

    def test_a_protected_change_with_nothing_on_stdin_is_refused(self, project_dir: Path, fake_backend: Any,
                                                                 stdout: io.StringIO, stderr: io.StringIO,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
        def nothing(prompt: str = "") -> str:
            raise EOFError
        monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
        monkeypatch.setattr("builtins.input", nothing)
        assert cli.main(["--root", str(project_dir), "prod/shop/deploy/checkout", "restart"]) == 1
        assert fake_backend.interactive_calls == []
        assert "Not confirmed" in stderr.getvalue()

    def test_make_backend_builds_kubectl(self) -> None:
        from bcome.config import ClusterConfig, Settings
        from bcome.k8s.kubectl import Kubectl
        backend = cli.make_backend(Settings(), ClusterConfig(key="d", cluster_name="c", region="r",
                                                             account_id="111122223333"))
        assert isinstance(backend, Kubectl)


class TestPluginLoading:
    def test_plugins_are_loaded_and_errors_warned(self, project_dir: Path, fake_backend: Any, stdout: io.StringIO,
                                                  stderr: io.StringIO) -> None:
        plugins = project_dir / "bcome" / "plugins"
        plugins.mkdir()
        (plugins / "hello.py").write_text(
            "from bcome.plugins import command\n@command('hello')\ndef h(ctx): ctx.info('hi there')\n")
        (plugins / "broken.py").write_text("import nothing_here\n")
        assert cli.main(["--root", str(project_dir), "prod", "hello"]) == 0
        assert "hi there" in stdout.getvalue()
        assert "broken.py: plugin failed to load" in stderr.getvalue()
