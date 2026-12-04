"""The developer guide: installation, and checks that keep it true to the code."""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

from bcome import cli
from bcome.commands.builtin import build_table
from bcome.config import _CLUSTER_KEYS, _SETTINGS_KEYS, load_networks, load_settings
from bcome.guide import GUIDE_FILES, guide_text, install_guide
from bcome.plugins import Ctx, load_plugins
from bcome.views.spec import RETRIEVAL_KEYS, load_views

FENCE = re.compile(r"```(\w+)\n(.*?)```", re.S)


def blocks(language: str) -> list[tuple[str, str, str]]:
    """(guide file, first line, body) for every fenced block of a language."""
    found = []
    for name in GUIDE_FILES:
        for lang, body in FENCE.findall(guide_text(name)):
            if lang == language:
                found.append((name, body.splitlines()[0] if body.strip() else "", body))
    return found


def examples(marker: str, language: str = "yaml") -> list[tuple[str, str]]:
    return [(name, body) for name, first, body in blocks(language) if first.strip() == f"# {marker}"]


class TestInstall:
    def test_writes_every_file(self, tmp_path: Path) -> None:
        target = tmp_path / "docs" / "bcome"
        written, skipped = install_guide(target)
        assert sorted(p.name for p in written) == sorted(GUIDE_FILES)
        assert skipped == []
        assert (target / "README.md").read_text() == guide_text("README.md")

    def test_keeps_existing_files_unless_forced(self, tmp_path: Path) -> None:
        install_guide(tmp_path)
        (tmp_path / "README.md").write_text("mine")
        written, skipped = install_guide(tmp_path)
        assert written == [] and len(skipped) == len(GUIDE_FILES)
        assert (tmp_path / "README.md").read_text() == "mine"
        written, _ = install_guide(tmp_path, force=True)
        assert len(written) == len(GUIDE_FILES)
        assert (tmp_path / "README.md").read_text() != "mine"

    def test_unknown_file(self) -> None:
        with pytest.raises(KeyError):
            guide_text("nope.md")


class TestCli:
    @pytest.fixture
    def out(self, monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
        buf = io.StringIO()
        monkeypatch.setattr(cli, "make_console", lambda: cli.theme_console(file=buf, force_terminal=False, width=160))
        return buf

    def test_installs_without_a_project(self, tmp_path: Path, out: io.StringIO, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli.main(["guide"]) == 0
        assert (tmp_path / "docs" / "bcome" / "README.md").is_file()
        assert "docs/bcome/README.md" in out.getvalue()

    def test_target_directory_and_force(self, tmp_path: Path, out: io.StringIO) -> None:
        assert cli.main(["guide", str(tmp_path / "g")]) == 0
        assert cli.main(["guide", str(tmp_path / "g")]) == 0
        assert "kept" in out.getvalue() and "--force" in out.getvalue()
        assert cli.main(["guide", str(tmp_path / "g"), "--force"]) == 0

    def test_bad_arguments(self, tmp_path: Path, out: io.StringIO) -> None:
        assert cli.main(["guide", "a", "b"]) == 2

    def test_guide_is_a_reserved_environment_name(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        err = io.StringIO()
        monkeypatch.setattr(cli, "make_error_console", lambda: cli.theme_console(file=err, force_terminal=False, width=160))
        (tmp_path / "bcome").mkdir()
        (tmp_path / "bcome" / "networks.yml").write_text(
            "guide:\n  type: eks-k8s-cluster\n  cluster_name: c\n  region: r\n  account_id: '111122223333'\n")
        assert cli.main(["--root", str(tmp_path), "ls"]) == 1
        assert "'guide' is also a command name" in err.getvalue()


class TestLinks:
    def test_readme_links_every_page_and_all_links_resolve(self, tmp_path: Path) -> None:
        readme = guide_text("README.md")
        for name in GUIDE_FILES:
            if name != "README.md":
                assert f"]({name})" in readme, name
        for name in GUIDE_FILES:
            for target in re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", guide_text(name)):
                assert target in GUIDE_FILES, f"{name} links to missing {target}"


class TestExamplesAreValid:
    def test_there_are_examples_of_each_file(self) -> None:
        assert examples("bcome/networks.yml")
        assert examples("bcome/bcome-eks.yml")
        assert examples("bcome/k8_hierarchy.yml")
        assert [b for _, first, b in blocks("python") if first.startswith("# bcome/plugins/")]

    def test_networks_examples_load(self, tmp_path: Path) -> None:
        for name, body in examples("bcome/networks.yml"):
            path = tmp_path / "networks.yml"
            path.write_text(body)
            assert load_networks(path), name

    def test_settings_examples_load(self, tmp_path: Path) -> None:
        for name, body in examples("bcome/bcome-eks.yml"):
            path = tmp_path / "bcome-eks.yml"
            path.write_text(body)
            load_settings(path)

    def test_view_examples_load(self, tmp_path: Path) -> None:
        for name, body in examples("bcome/k8_hierarchy.yml"):
            path = tmp_path / "k8_hierarchy.yml"
            path.write_text(body)
            assert load_views(path).names, name

    def test_plugin_examples_load(self, tmp_path: Path) -> None:
        plugin_blocks = [(first, body) for _, first, body in blocks("python") if first.startswith("# bcome/plugins/")]
        directory = tmp_path / "bcome" / "plugins"
        directory.mkdir(parents=True)
        for first, body in plugin_blocks:
            (directory / Path(first[2:].strip()).name).write_text(body)
        table = build_table()
        assert load_plugins(directory, table) == []
        assert len([c for c in table.commands() if c.scoped]) >= len([f for f, _ in plugin_blocks if "_" not in Path(f).name[:1]])


class TestCoverage:
    def test_every_built_in_command_is_documented(self) -> None:
        text = guide_text("06-commands.md")
        for command in build_table().commands():
            assert f"`{command.name}" in text, command.name

    def test_the_guide_and_help_agree_on_where_each_command_works(self) -> None:
        rows = {}
        for line in guide_text("06-commands.md").splitlines():
            cells = [cell.strip() for cell in line.split(" | ")]
            if line.startswith("| `") and len(cells) >= 3:
                rows[cells[0].lstrip("| `").split("`")[0].split()[0]] = cells[1]
        for command in build_table().commands():
            assert rows.get(command.name) == command.where, command.name

    def test_every_setting_is_documented(self) -> None:
        text = guide_text("04-settings.md")
        for key in _SETTINGS_KEYS:
            assert f"`{key}`" in text, key

    def test_every_cluster_field_is_documented(self) -> None:
        text = guide_text("03-networks.md")
        for key in _CLUSTER_KEYS:
            assert f"`{key}`" in text, key

    def test_every_retrieval_type_is_documented(self) -> None:
        text = guide_text("07-views.md")
        for rtype in RETRIEVAL_KEYS:
            assert f"`{rtype}`" in text, rtype

    def test_every_public_ctx_helper_is_documented(self) -> None:
        text = guide_text("08-plugins.md")
        public = [n for n in vars(Ctx) if not n.startswith("_")]
        for name in public:
            assert f"`ctx.{name}" in text, name


class TestInstallSource:
    REPO = "git@github.com:webzakimbo/bcome-k8s.git"

    def test_no_placeholders_remain(self) -> None:
        for name in GUIDE_FILES:
            text = guide_text(name)
            assert "<org>" not in text and "<bcome-repo>" not in text, name

    def test_install_commands_use_the_repository(self) -> None:
        pip_url = "git+ssh://git@github.com/webzakimbo/bcome-k8s.git"
        assert pip_url in guide_text("README.md")
        assert pip_url in guide_text("01-setup.md")
        assert f"git clone {self.REPO}" in guide_text("01-setup.md")

    def test_the_pinned_install_example_names_the_current_release(self) -> None:
        from bcome import __version__
        changelog = (Path(__file__).parents[1] / "CHANGELOG.md").read_text()
        if ".dev" in __version__:  # a dev tag for testing: the guide keeps naming the last release
            assert "## Unreleased" in changelog
            return
        pinned = f"git+https://github.com/webzakimbo/bcome-k8s.git@v{__version__}"
        assert pinned in guide_text("01-setup.md")
        assert f"## {__version__}" in changelog

    def test_package_metadata_points_at_the_repository(self) -> None:
        pyproject = (Path(__file__).parents[1] / "pyproject.toml").read_text()
        assert 'Repository = "https://github.com/webzakimbo/bcome-k8s"' in pyproject


class TestPluginTestingExample:
    def test_the_guides_plugin_test_passes(self, tmp_path: Path) -> None:
        """Runs the guide's example test file, with the guide's hello plugin, in a fresh project."""
        import subprocess
        import sys
        plugin = next(b for _, first, b in blocks("python") if first.strip() == "# bcome/plugins/hello.py")
        test = next(b for _, first, b in blocks("python") if first.strip() == "# tests/test_hello.py")
        networks = next(b for n, b in examples("bcome/networks.yml") if n == "01-setup.md")
        (tmp_path / "bcome" / "plugins").mkdir(parents=True)
        (tmp_path / "bcome" / "networks.yml").write_text(networks)
        (tmp_path / "bcome" / "plugins" / "hello.py").write_text(plugin)
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_hello.py").write_text(test)
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
                                cwd=tmp_path, capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "passed" in result.stdout

    def test_testing_helpers_are_documented(self) -> None:
        text = guide_text("08-plugins.md")
        for name in ("PluginSession", "run_at", "tunnels", "load_errors", "prompts", "service(", "deployment(",
                     "pod(", "item("):
            assert name in text, name
