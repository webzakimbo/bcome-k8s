from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from bcome.errors import UsageError

Handler = Callable[..., None]
Prepare = Callable[[dict[str, Any]], dict[str, Any]]

# What a command does when a selection is set (`workon`) and no path is given:
#   each      run once for each selected target, in turn
#   together  run once, with every target in session.targets
#   one       refuse: it needs one place (a terminal for a shell, one port for a tunnel)
#   ignore    act where you are, as if nothing were selected (navigation, session commands)
MANY_MODES = ("each", "together", "one", "ignore")
# Which level a target is taken at before running: the selected node itself, or the namespace or
# cluster it is in (one `k get pods` per namespace, one `login` per environment).
PER_LEVELS = ("node", "namespace", "cluster")
_MANY_TEXT = {
    "each": "runs on each selected target in turn",
    "together": "runs on all selected targets at once",
    "one": "refused; give a path, or workon --clear",
    "ignore": "ignores it",
}


def _always(node: Any) -> bool:
    return True


_NO_NODE = object()


@dataclass(frozen=True)
class Param:
    name: str
    help: str = ""
    positional: bool = False
    optional: bool = False
    rest: bool = False
    flag: bool = False
    type: Callable[[str], Any] = str
    default: Any = None
    choices: tuple[str, ...] = ()
    short: str | None = None
    completes: str | Callable[..., list[str]] | None = None  # fn(session, node) or fn(session, node, words)

    @property
    def long(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def metavar(self) -> str:
        if self.choices:
            return "{" + ",".join(self.choices) + "}"
        return self.name.upper()


@dataclass(frozen=True)
class Command:
    """One command, used by the shell, the CLI, help and completion alike."""

    name: str
    summary: str
    group: str
    handler: Handler
    params: tuple[Param, ...] = ()
    aliases: tuple[str, ...] = ()
    applies: Callable[[Any], bool] = _always
    writes: bool = False
    prepare: Prepare | None = None
    scoped: bool = False  # plugin commands: one name, several registrations with disjoint `applies`
    verbatim: bool = False  # every word goes untouched to the rest parameter (a command line for another tool)
    where: str = "anywhere"  # where it can be used, in words: shown by `help COMMAND` and in the guide
    note: str = ""  # one more line for `help COMMAND`
    many: str | Callable[[dict[str, Any]], str] = "each"  # one of MANY_MODES, or a function of the parsed args
    per: str = "node"  # one of PER_LEVELS
    selection_note: str = ""  # how it uses a selection, when `many` alone doesn't say it
    changes: Callable[[dict[str, Any]], bool] | None = None  # whether these args change the cluster (beyond `writes`)
    mcp: bool = False  # a plugin command served to agents by `bcome mcp` (D49)
    sensitive: bool = False  # served only when the project's `mcp: sensitive` is true
    terminal: bool | Callable[[dict[str, Any]], bool] = False  # needs the terminal: `ui` steps aside for it (D54)
    panel: bool | Callable[[dict[str, Any]], bool] = False  # `ui` gives it a full-height panel (D58, D59)

    def __post_init__(self) -> None:
        if isinstance(self.many, str) and self.many not in MANY_MODES:
            raise ValueError(f"many must be one of {', '.join(MANY_MODES)}, not {self.many!r}")
        if self.per not in PER_LEVELS:
            raise ValueError(f"per must be one of {', '.join(PER_LEVELS)}, not {self.per!r}")

    def many_for(self, args: dict[str, Any]) -> str:
        return self.many(args) if callable(self.many) else self.many

    def needs_terminal(self, args: dict[str, Any]) -> bool:
        return bool(self.terminal(args) if callable(self.terminal) else self.terminal)

    def needs_panel(self, args: dict[str, Any]) -> bool:
        return bool(self.panel(args) if callable(self.panel) else self.panel)

    def changes_with(self, args: dict[str, Any]) -> bool:
        return self.writes or (self.changes is not None and self.changes(args))

    @property
    def selection_text(self) -> str:
        if self.selection_note:
            return self.selection_note
        return _MANY_TEXT[self.many] if isinstance(self.many, str) else ""

    @property
    def options(self) -> list[Param]:
        return [p for p in self.params if not p.positional]

    @property
    def positionals(self) -> list[Param]:
        return [p for p in self.params if p.positional]


@dataclass
class Check:
    """A plugin's @check: findings `status` adds at the places it applies to (D46)."""

    name: str
    summary: str
    run: Callable[[Any, Any], list[Any]]  # (session, node) -> findings
    applies: Callable[[Any], bool]
    visits: frozenset[str]  # what kind of place it looks at: "namespace", "app", or resource short names
    where: str = ""


class CommandTable:
    def __init__(self) -> None:
        self._commands: list[Command] = []
        self._lookup: dict[str, list[Command]] = {}
        self.checks: list[Check] = []

    def register_check(self, check: Check) -> Check:
        if any(c.name == check.name for c in self.checks):
            raise ValueError(f"check '{check.name}' is defined twice")
        self.checks.append(check)
        return check

    def register(self, command: Command) -> Command:
        for name in (command.name, *command.aliases):
            existing = self._lookup.get(name, [])
            if existing and not (command.scoped and all(c.scoped for c in existing)):
                raise ValueError(f"Command name '{name}' is already registered")
        self._commands.append(command)
        for name in (command.name, *command.aliases):
            self._lookup.setdefault(name, []).append(command)
        return command

    def get(self, name: str, node: Any = _NO_NODE) -> Command | None:
        """The command called `name`; for scoped commands, the one that applies to `node`."""
        candidates = self._lookup.get(name)
        if not candidates:
            return None
        if node is not _NO_NODE:
            for command in candidates:
                if command.applies(node):
                    return command
        return candidates[0]

    def names(self) -> list[str]:
        return sorted(self._lookup)

    def commands(self) -> list[Command]:
        return list(self._commands)

    def for_node(self, node: Any) -> list[Command]:
        seen: set[str] = set()
        result = []
        for command in self._commands:
            if command.name not in seen and command.applies(node):
                seen.add(command.name)
                result.append(command)
        return result

    def usage(self, command: Command) -> str:
        parts = [command.name]
        for p in command.params:
            if p.rest:
                parts.append(f"[{p.metavar}...]" if p.optional else f"{p.metavar}...")
            elif p.positional:
                parts.append(f"[{p.metavar}]" if p.optional else p.metavar)
            elif p.flag:
                parts.append(f"[{p.short or p.long}]")
            else:
                parts.append(f"[{p.short or p.long} {p.metavar}]")
        return " ".join(parts)

    def details(self, command: Command) -> list[tuple[str, str]]:
        rows = []
        for p in command.params:
            if p.positional:
                left = p.metavar + ("..." if p.rest else "")
            else:
                names = f"{p.short}, {p.long}" if p.short else p.long
                left = names if p.flag else f"{names} {p.metavar}"
            text = p.help
            if p.default is not None and not p.flag:
                text = f"{text} (default: {p.default})".strip()
            rows.append((left, text))
        return rows

    def parse(self, command: Command, argv: list[str]) -> dict[str, Any]:
        try:
            return self._parse(command, argv)
        except UsageError as exc:
            raise UsageError(exc.message, hint=f"usage: {self.usage(command)}") from None

    def _parse(self, command: Command, argv: list[str]) -> dict[str, Any]:
        if command.verbatim:
            words = argv[1:] if argv[:1] == ["--"] else list(argv)
            return {p.name: words for p in command.positionals if p.rest}
        values: dict[str, Any] = {p.name: (False if p.flag else p.default) for p in command.params}
        by_name = {key: p for p in command.options for key in (p.long, p.short) if key}
        rest = next((p for p in command.positionals if p.rest), None)
        # A required rest (exec COMMAND...) starts as soon as the required positionals are filled, so
        # optional ones need "--". An optional rest (api [ENDPOINT] [VALUES...]) fills every positional first.
        before_rest = [p for p in command.positionals if not p.rest and (not p.optional or (rest and rest.optional))]
        required_before_rest = len(before_rest)
        positional_tokens: list[str] = []
        rest_tokens: list[str] = []
        in_rest = False  # an optional rest (get FIELDS…, workon PATHS…) still takes the command's options
        tokens = list(argv)
        while tokens:
            token = tokens.pop(0)
            if token == "--" and rest is not None:
                rest_tokens += tokens
                break
            if not in_rest and rest is not None and "--" not in tokens \
                    and len(positional_tokens) >= required_before_rest and not token.startswith("-"):
                if not rest.optional:  # exec COMMAND…: everything after is the command's own
                    rest_tokens = [token, *tokens]
                    break
                in_rest = True
            if token.startswith("-") and token != "-" and not _is_number(token):
                name, eq, inline = token.partition("=")
                param = by_name.get(name)
                if param is None:
                    raise UsageError(f"unrecognized arguments: {token}")
                if param.flag:
                    values[param.name] = True
                    continue
                if eq:
                    raw = inline
                elif tokens:
                    raw = tokens.pop(0)
                else:
                    raise UsageError(f"argument {name}: expected a value")
                values[param.name] = _convert(param, name, raw)
                continue
            (rest_tokens if in_rest else positional_tokens).append(token)
        self._assign(command, positional_tokens, values)
        if rest is not None:
            if not rest_tokens and not rest.optional:
                raise UsageError(f"required: {rest.name}")
            values[rest.name] = rest_tokens
        return values

    def _assign(self, command: Command, tokens: list[str], values: dict[str, Any]) -> None:
        params = [p for p in command.positionals if not p.rest]
        required = [p for p in params if not p.optional]
        spare = len(tokens) - len(required)
        for param in params:
            if param.optional:
                if spare <= 0:
                    continue
                spare -= 1
            if not tokens:
                raise UsageError(f"required: {param.name}")
            values[param.name] = _convert(param, param.metavar, tokens.pop(0))
        if tokens:
            raise UsageError(f"unrecognized arguments: {' '.join(tokens)}")


def _is_number(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def _convert(param: Param, label: str, raw: str) -> Any:
    if param.choices and raw not in param.choices:
        raise UsageError(f"argument {label}: invalid choice: '{raw}' (choose from {', '.join(param.choices)})")
    try:
        return param.type(raw)
    except ValueError:
        raise UsageError(f"argument {label}: invalid {param.type.__name__} value: '{raw}'") from None
