from __future__ import annotations

import builtins
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from bcome import cli
from bcome.mcp_server import build_server
from tests.test_mcp_tools import tools

mcp_client = pytest.importorskip("mcp.client")  # the mcp extra; skipped where it isn't installed
anyio = pytest.importorskip("anyio")


def in_memory(project_dir: Path, work: Any, **kwargs: Any) -> Any:
    server = build_server(tools(project_dir, **kwargs))

    async def main() -> Any:
        async with mcp_client.Client(server) as client:
            return await work(client)
    return anyio.run(main)


class TestServer:
    def test_five_read_only_tools(self, project_dir: Path) -> None:
        listed = in_memory(project_dir, lambda client: client.list_tools()).tools
        assert [t.name for t in listed] == ["find", "get", "query", "status", "explain"]
        assert all(t.annotations.read_only_hint and not t.annotations.destructive_hint for t in listed)
        assert listed[0].input_schema["required"] == ["term"]

    def test_a_call_returns_data_as_structured_content_and_as_text(self, project_dir: Path) -> None:
        result = in_memory(project_dir, lambda client: client.call_tool("status", {"path": "/dev/shop"}))
        assert not result.is_error
        assert [x["path"] for x in result.structured_content["findings"]] == ["/dev/shop/po/checkout-def"]
        assert json.loads(result.content[0].text) == result.structured_content

    def test_a_bcome_error_is_a_tool_error_with_its_hint(self, project_dir: Path) -> None:
        result = in_memory(project_dir, lambda client: client.call_tool("get", {"path": "/prod/shop"}))
        assert result.is_error
        assert "prod" in result.content[0].text

    def test_bad_arguments_are_a_tool_error(self, project_dir: Path) -> None:
        result = in_memory(project_dir, lambda client: client.call_tool("explain", {}))
        assert result.is_error and "'path' is required" in result.content[0].text


class TestCommand:
    def test_nothing_listed_stops_with_a_hint(self, project_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli.main(["--root", str(project_dir), "mcp"]) == 1
        err = capsys.readouterr().err
        assert "No environments are served" in err and "mcp:" in err

    def test_the_command_line_only_narrows(self, project_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (project_dir / "bcome" / "bcome-eks.yml").write_text("mcp:\n  environments: [dev]\n")
        assert cli.main(["--root", str(project_dir), "mcp", "--only", "prod"]) == 1
        assert "isn't listed under 'mcp: environments'" in capsys.readouterr().err

    def test_without_the_sdk(self, project_dir: Path, capsys: pytest.CaptureFixture[str],
                             monkeypatch: pytest.MonkeyPatch) -> None:
        (project_dir / "bcome" / "bcome-eks.yml").write_text("mcp:\n  environments: [dev]\n")
        real_import = builtins.__import__

        def no_mcp(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "mcp" or name.startswith("mcp."):
                raise ImportError("No module named 'mcp'")
            return real_import(name, *args, **kwargs)
        monkeypatch.setattr(builtins, "__import__", no_mcp)
        assert cli.main(["--root", str(project_dir), "mcp"]) == 1
        err = capsys.readouterr().err
        assert "bcome mcp needs the mcp extra" in err and "pipx inject bcome-eks" in err

    def test_bad_arguments(self, project_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli.main(["--root", str(project_dir), "mcp", "--nope"]) == 2
        assert "usage: bcome mcp" in capsys.readouterr().err


class TestOverStdio:
    """The real command, as a client starts it: nothing but the protocol on stdout."""

    def test_list_tools_and_refuse_an_environment_not_served(self, project_dir: Path) -> None:
        from mcp import StdioServerParameters
        (project_dir / "bcome" / "bcome-eks.yml").write_text("mcp:\n  environments: [dev]\n")
        command = Path(sys.executable).parent / "bcome"
        params = StdioServerParameters(command=str(command), args=["--root", str(project_dir), "mcp"])

        async def main() -> tuple[Any, Any]:
            async with mcp_client.Client(params) as client:
                return await client.list_tools(), await client.call_tool("get", {"path": "/prod/shop"})
        listed, refused = anyio.run(main)
        assert [t.name for t in listed.tools] == ["find", "get", "query", "status", "explain"]
        assert refused.is_error
