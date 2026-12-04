from __future__ import annotations

from typing import Any

import pytest

from bcome.commands.table import Command, CommandTable, Param
from bcome.errors import UsageError


def noop(session: Any, args: dict[str, Any]) -> None:
    pass


@pytest.fixture
def table() -> CommandTable:
    t = CommandTable()
    t.register(Command("scale", "Scale a workload", "Change", noop, params=(
        Param("path", "Target", positional=True, optional=True, completes="path"),
        Param("replicas", "Replica count", positional=True, type=int),
    ), writes=True))
    t.register(Command("logs", "Show logs", "Inspect", noop, params=(
        Param("path", positional=True, optional=True, completes="path"),
        Param("follow", "Stream", flag=True, short="-f"),
        Param("tail", "Lines", type=int, default=100),
        Param("container", short="-c"),
        Param("output", short="-o", choices=("json", "yaml")),
    )))
    t.register(Command("exit", "Leave", "Session", noop, aliases=("quit",)))
    t.register(Command("k", "kubectl", "Inspect", noop, params=(Param("args", positional=True, rest=True),)))
    return t


class TestRegistry:
    def test_lookup_by_name_and_alias(self, table: CommandTable) -> None:
        exit_cmd = table.get("exit")
        assert exit_cmd is not None
        assert table.get("quit") is exit_cmd
        assert table.get("nope") is None

    def test_names_include_aliases(self, table: CommandTable) -> None:
        assert table.names() == ["exit", "k", "logs", "quit", "scale"]

    def test_duplicate_registration_rejected(self, table: CommandTable) -> None:
        with pytest.raises(ValueError, match="already registered"):
            table.register(Command("quit", "x", "Session", noop))

    def test_for_node_filters_by_predicate(self) -> None:
        t = CommandTable()
        t.register(Command("a", "", "G", noop, applies=lambda node: node == "yes"))
        t.register(Command("b", "", "G", noop))
        assert [c.name for c in t.for_node("yes")] == ["a", "b"]
        assert [c.name for c in t.for_node("no")] == ["b"]


class TestParse:
    def test_optional_positional_before_required(self, table: CommandTable) -> None:
        cmd = table.get("scale")
        assert cmd is not None
        assert table.parse(cmd, ["3"]) == {"path": None, "replicas": 3}
        assert table.parse(cmd, ["deploy/x", "3"]) == {"path": "deploy/x", "replicas": 3}

    def test_flags_options_and_defaults(self, table: CommandTable) -> None:
        cmd = table.get("logs")
        assert cmd is not None
        assert table.parse(cmd, []) == {"path": None, "follow": False, "tail": 100, "container": None, "output": None}
        parsed = table.parse(cmd, ["po/x", "-f", "--tail", "5", "-c", "app"])
        assert parsed == {"path": "po/x", "follow": True, "tail": 5, "container": "app", "output": None}

    def test_rest_collects_everything_including_dashes(self, table: CommandTable) -> None:
        cmd = table.get("k")
        assert cmd is not None
        assert table.parse(cmd, ["get", "pods", "-o", "wide"]) == {"args": ["get", "pods", "-o", "wide"]}

    @pytest.mark.parametrize(("argv", "message"), [
        (["--bogus"], "unrecognized arguments: --bogus"),
        (["--tail", "x"], "invalid int value"),
        (["-o", "xml"], "invalid choice"),
    ])
    def test_errors_raise_usage_error_with_usage_hint(self, table: CommandTable, argv: list[str], message: str) -> None:
        cmd = table.get("logs")
        assert cmd is not None
        with pytest.raises(UsageError, match=message) as exc:
            table.parse(cmd, argv)
        assert exc.value.hint.startswith("usage: logs")

    def test_missing_required(self, table: CommandTable) -> None:
        cmd = table.get("scale")
        assert cmd is not None
        with pytest.raises(UsageError, match="required: replicas"):
            table.parse(cmd, [])


class TestUsage:
    def test_usage_line(self, table: CommandTable) -> None:
        cmd = table.get("logs")
        assert cmd is not None
        assert table.usage(cmd) == "logs [PATH] [-f] [--tail TAIL] [-c CONTAINER] [-o {json,yaml}]"

    def test_usage_with_rest(self, table: CommandTable) -> None:
        cmd = table.get("k")
        assert cmd is not None
        assert table.usage(cmd) == "k ARGS..."

    def test_option_details(self, table: CommandTable) -> None:
        cmd = table.get("logs")
        assert cmd is not None
        details = dict(table.details(cmd))
        assert details["-f, --follow"] == "Stream"
        assert details["--tail TAIL"] == "Lines (default: 100)"


class TestNegativeNumbers:
    def test_negative_number_is_a_positional_not_an_option(self, table: CommandTable) -> None:
        cmd = table.get("scale")
        assert cmd is not None
        assert table.parse(cmd, ["-1"]) == {"path": None, "replicas": -1}


class TestScopedCommands:
    def make(self) -> CommandTable:
        t = CommandTable()
        t.register(Command("ls", "", "Navigate", noop))
        t.register(Command("api", "store", "Plugins", noop, applies=lambda n: n == "store", scoped=True))
        t.register(Command("api", "payments", "Plugins", noop, applies=lambda n: n == "payments", scoped=True))
        return t

    def test_same_name_resolves_by_node(self) -> None:
        t = self.make()
        store, payments = t.get("api", "store"), t.get("api", "payments")
        assert store is not None and store.summary == "store"
        assert payments is not None and payments.summary == "payments"

    def test_falls_back_to_first_when_nothing_applies(self) -> None:
        t = self.make()
        fallback = t.get("api", "elsewhere")
        assert fallback is not None and fallback.summary == "store"
        assert t.get("api") is fallback

    def test_for_node_and_names_are_deduplicated(self) -> None:
        t = self.make()
        assert [c.summary for c in t.for_node("payments")] == ["", "payments"]
        assert t.names() == ["api", "ls"]

    def test_scoped_command_cannot_shadow_a_built_in(self) -> None:
        t = self.make()
        with pytest.raises(ValueError, match="already registered"):
            t.register(Command("ls", "", "Plugins", noop, scoped=True))

    def test_built_in_cannot_reuse_a_scoped_name(self) -> None:
        t = self.make()
        with pytest.raises(ValueError, match="already registered"):
            t.register(Command("api", "", "Navigate", noop))

    def test_commands_lists_every_registration(self) -> None:
        assert len(self.make().commands()) == 3


class TestCallableCompletion:
    def test_param_can_carry_a_completion_function(self) -> None:
        param = Param("endpoint", positional=True, optional=True, completes=lambda session, node: ["a", "b"])
        assert callable(param.completes)


class TestOptionalPositionalBeforeRest:
    def make(self) -> tuple[CommandTable, Command]:
        t = CommandTable()
        cmd = t.register(Command("api", "", "Plugins", noop, params=(
            Param("endpoint", positional=True, optional=True),
            Param("values", positional=True, rest=True, optional=True),
        )))
        return t, cmd

    def test_fills_the_optional_positional_first(self) -> None:
        t, cmd = self.make()
        assert t.parse(cmd, ["get_item", "itemId=1", "x=2"]) == {"endpoint": "get_item", "values": ["itemId=1", "x=2"]}
        assert t.parse(cmd, []) == {"endpoint": None, "values": []}

    def test_double_dash_still_starts_the_rest(self) -> None:
        t, cmd = self.make()
        assert t.parse(cmd, ["--", "a"]) == {"endpoint": None, "values": ["a"]}

    def test_usage_marks_optional_rest(self) -> None:
        t, cmd = self.make()
        assert t.usage(cmd) == "api [ENDPOINT] [VALUES...]"


class TestVerbatim:
    """A verbatim command hands every word to its rest parameter: for passing a whole command line on."""

    @pytest.fixture
    def kubectl(self) -> tuple[CommandTable, Command]:
        t = CommandTable()
        command = t.register(Command("kc", "kubectl", "Interact", noop, verbatim=True, params=(
            Param("args", positional=True, rest=True, optional=True),)))
        return t, command

    def test_flags_and_double_dashes_are_not_interpreted(self, kubectl: tuple[CommandTable, Command]) -> None:
        t, command = kubectl
        assert t.parse(command, ["-n", "kube-system", "get", "pods"]) == {"args": ["-n", "kube-system", "get", "pods"]}
        assert t.parse(command, ["exec", "p", "--", "ls", "-la"]) == {"args": ["exec", "p", "--", "ls", "-la"]}
        assert t.parse(command, []) == {"args": []}

    def test_one_leading_double_dash_is_dropped(self, kubectl: tuple[CommandTable, Command]) -> None:
        t, command = kubectl
        assert t.parse(command, ["--", "-A", "get", "pods"]) == {"args": ["-A", "get", "pods"]}

    def test_usage(self, kubectl: tuple[CommandTable, Command]) -> None:
        t, command = kubectl
        assert t.usage(command) == "kc [ARGS...]"


class TestOptionsAmongAnOptionalRest:
    """`get PATH FIELDS… -o json`: an optional rest still takes the command's own options; a required one
    (`exec COMMAND…`) keeps everything after it for the command it runs."""

    def command(self, optional: bool) -> Command:
        return Command("c", "", "Inspect", noop, params=(
            Param("path", positional=True, optional=True),
            Param("words", positional=True, rest=True, optional=optional),
            Param("output", short="-o", choices=("json", "yaml")),
            Param("flag", flag=True, short="-f"),
        ))

    def test_options_after_an_optional_rest_are_options(self) -> None:
        args = CommandTable().parse(self.command(optional=True), ["here", "a", "-o", "json", "b", "-f"])
        assert (args["path"], args["words"], args["output"], args["flag"]) == ("here", ["a", "b"], "json", True)

    def test_after_a_double_dash_everything_is_the_rest(self) -> None:
        args = CommandTable().parse(self.command(optional=True), ["here", "--", "a", "-o", "json"])
        assert (args["words"], args["output"]) == (["a", "-o", "json"], None)

    def test_a_required_rest_keeps_what_follows(self) -> None:
        args = CommandTable().parse(self.command(optional=False), ["a", "-o", "json"])
        assert (args["words"], args["output"]) == (["a", "-o", "json"], None)
