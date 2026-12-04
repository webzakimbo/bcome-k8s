from __future__ import annotations

import inspect
import shlex
from pathlib import Path
from typing import Callable, Iterable

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, ThreadedCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.history import FileHistory
from prompt_toolkit.styles import Style
from rich.text import Text

from bcome.commands.table import Command, Param
from bcome.errors import BcomeError
from bcome.session import Session
from bcome.toolshell import Tool, split_pipe
from bcome.tree import AppsNode, ClusterNode, ContainerNode, KindNode, Node, ResourceNode, complete_nodes
from bcome.ui import render
from bcome.ui.theme import PROMPT_STYLES

Fragments = list[tuple[str, str]]

HISTORY_PATH = Path.home() / ".cache" / "bcome-eks" / "history"
_MAX_PATH = 32
_ARROW = ("class:arrow", " ❯ ")


def prompt_fragments(session: Session) -> Fragments:
    cwd = session.cwd
    cluster = cwd.cluster_node
    fragments: Fragments
    if cluster is None:
        fragments = [("class:muted", "bcome")] if cwd.parent is None else [("class:env", cwd.path.lstrip("/"))]
    else:
        env = cluster.path.lstrip("/")
        fragments = [("class:env-protected", f"{env} ⚠") if cluster.config.protected else ("class:env", env)]
        rest = cwd.path[len(cluster.path):].lstrip("/")
        if len(rest) > _MAX_PATH:
            rest = "…/" + "/".join(rest.split("/")[-2:])
        if rest:
            fragments.append(("class:path", f" {rest}"))
    if session.selection:
        fragments.append(("class:selection", f" [{session.selection_count or len(session.selection)} selected]"))
    if session.last_exit != 0:
        fragments.append(("class:env-protected", " ✗"))
    return [*fragments, _ARROW]


def toolbar_fragments(session: Session) -> Fragments:
    selection: Fragments = []
    if session.selection:
        shown = ", ".join(session.selection)
        selection = [("class:toolbar-key", "workon"),
                     ("class:toolbar", f" {shown if len(shown) <= 60 else shown[:59] + '…'}   ")]
    tunnels: Fragments = []
    if len(session.tunnels):
        session.tunnels.check()
        held = session.tunnels.all()
        trouble = ", ".join(f"{n} {state}" for state in ("down", "reconnecting")
                            if (n := sum(1 for t in held if t.status == state)))
        tunnels = [("class:toolbar-key", f"⇄ {len(held)} tunnel{'s' if len(held) != 1 else ''}"),
                   ("class:toolbar", f"{f' ({trouble})' if trouble else ''}   ")]
    return [
        ("class:toolbar", f" {session.cwd.type_label}   "),
        *selection,
        *tunnels,
        ("class:toolbar-key", "Tab"), ("class:toolbar", " complete   "),
        ("class:toolbar-key", "help"), ("class:toolbar", " commands   "),
        ("class:toolbar-key", "Ctrl-D"), ("class:toolbar", " exit "),
    ]


def tool_history_path(tool: Tool) -> Path:
    """Where a tool shell keeps its history: beside bcome's own, one file for each tool."""
    return HISTORY_PATH.with_name(f"{tool.name}-history")


def tool_prompt_fragments(session: Session, tool: Tool) -> Fragments:
    """A tool shell's prompt: what the tool is scoped to (environment, namespace), then the tool."""
    cluster = session.cwd.cluster_node
    assert cluster is not None
    env = cluster.path.lstrip("/")
    fragments: Fragments = [("class:env-protected", f"{env} ⚠") if cluster.config.protected else ("class:env", env)]
    namespace = session.cwd.namespace_node
    if namespace is not None:
        fragments.append(("class:path", f" {namespace.segment}"))
    fragments.append(("class:subshell", f" {tool.name}"))
    if session.last_exit != 0:
        fragments.append(("class:env-protected", " ✗"))
    return [*fragments, _ARROW]


def tool_toolbar_fragments(session: Session, tool: Tool) -> Fragments:
    """A tool shell's bottom bar: which shell this is, and how to get help and out of it."""
    return [
        ("class:toolbar", f" {tool.name} shell   "),
        ("class:toolbar-key", "Tab"), ("class:toolbar", " complete   "),
        ("class:toolbar-key", "\\?"), ("class:toolbar", " help   "),
        ("class:toolbar-key", "\\q"), ("class:toolbar", " back to bcome "),
    ]


Candidate = tuple[str, str]  # the text to insert, and a description shown beside it


def _node_meta(node: Node) -> str:
    """What a path leads to, in a few words, for the completion menu."""
    if isinstance(node, ClusterNode):
        return node.config.cluster_name + ("  protected" if node.config.protected else "")
    if isinstance(node, ResourceNode):
        return node.resource.status.text
    if isinstance(node, ContainerNode):
        return node.container.status.text
    if isinstance(node, KindNode):
        return node.kind.name
    if isinstance(node, AppsNode):
        return "Applications"
    return node.type_label


def _paths(start: Node, partial: str) -> list[Candidate]:
    """Path completions, each described by what it leads to."""
    return [(text, _node_meta(node)) for text, node in complete_nodes(start, partial)]


def _container_names(node: Node) -> list[str]:
    """Containers a -c option can name at a node: its own, a pod's, or a workload's template."""
    if isinstance(node, ContainerNode):
        return [node.container.name]
    if not isinstance(node, ResourceNode):
        return []
    resource = node.resource
    spec = resource.spec if resource.kind.name == "Pod" else (resource.spec.get("template") or {}).get("spec") or {}
    return [str(c.get("name")) for key in ("containers", "initContainers") for c in spec.get(key) or []]


class BcomeCompleter(Completer):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        text = document.text_before_cursor
        try:
            tokens = shlex.split(text)
        except ValueError:
            return
        if not text or text[-1].isspace():
            current = ""
        else:
            current = tokens.pop()
        for candidate, meta in self._candidates(tokens, current):
            yield Completion(candidate, start_position=-len(current), display_meta=meta or None)

    def _candidates(self, tokens: list[str], current: str) -> list[Candidate]:
        table, cwd = self.session.table, self.session.cwd
        if not tokens:
            commands = sorted(
                (name, c.summary) for c in table.for_node(cwd) for name in (c.name, *c.aliases)
                if name.startswith(current)
            )
            return commands + _paths(cwd, current)
        command = table.get(tokens[0], cwd)
        if command is None or command.verbatim:
            return []
        words = _positional_words(command, tokens[1:])
        if words is None:
            return []
        by_name = {key: p for p in command.options for key in (p.long, p.short) if key}
        option = by_name.get(tokens[-1]) if len(tokens) > 1 else None
        if option is not None and not option.flag:
            return self._values(option, words, current)
        if current.startswith("-"):
            options = [(name, p.help) for p in command.options for name in (p.long, p.short) if name]
            return [(name, text) for name, text in (*options, ("--help", "Explain this command"))
                    if name.startswith(current)]
        positionals = command.positionals
        if len(words) < len(positionals) and not positionals[len(words)].rest:
            return self._values(positionals[len(words)], words, current)
        if positionals and positionals[-1].rest and positionals[-1].completes is not None:
            return self._values(positionals[-1], words, current)  # every further word, e.g. workon's PATHS
        return []

    def _values(self, param: Param, words: list[str], current: str) -> list[Candidate]:
        """Values for one parameter; `words` are the positional words typed before it."""
        table, cwd = self.session.table, self.session.cwd
        found: list[Candidate] = []
        try:
            if param.choices:
                found = [(choice, "") for choice in param.choices]
            elif callable(param.completes):
                if len(inspect.signature(param.completes).parameters) >= 3:
                    found = [(o, "") for o in param.completes(self.session, cwd, words)]
                else:
                    found = [(o, "") for o in param.completes(self.session, cwd)]
            elif param.completes == "path":
                return _paths(cwd, current)
            elif param.completes == "container":
                target = self.session.resolve(words[0]) if words else cwd
                found = [(name, "") for name in _container_names(target)]
            elif param.completes == "command":
                found = [(name, c.summary) for name in table.names() if (c := table.get(name)) is not None]
        except BcomeError:
            return []
        return [(text, meta) for text, meta in found if text.startswith(current)]


class ToolCompleter(Completer):
    """Completion in a tool shell: the tool's own words; bcome's commands and paths after a backslash."""

    def __init__(self, session: Session, tool: Tool) -> None:
        self.session = session
        self.tool = tool
        self._bcome = BcomeCompleter(session)

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        text = document.text_before_cursor.lstrip()
        if text.startswith("\\"):
            yield from self._bcome.get_completions(Document(text[1:]), complete_event)
            return
        head, pipeline = split_pipe(text)
        if pipeline is not None:
            return
        try:
            tokens = shlex.split(head)
        except ValueError:
            return
        current = "" if not head or head[-1].isspace() else tokens.pop()
        for candidate in self.tool.candidates(self.session, tokens, current):
            yield Completion(candidate, start_position=-len(current))


def _positional_words(command: Command, tokens: list[str]) -> list[str] | None:
    """The positional words typed after the command name; None once `--` hands the line to something else."""
    by_name = {key: p for p in command.options for key in (p.long, p.short) if key}
    words: list[str] = []
    skip = False
    for token in tokens:
        if skip:
            skip = False
            continue
        if token == "--":
            return None
        if token.startswith("-") and token in by_name:
            skip = not by_name[token].flag
            continue
        words.append(token)
    return words


def private_history(path: Path) -> FileHistory:
    """A history file only its owner can read: a typed command line can hold a secret."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    return FileHistory(str(path))


def _reader(
    history_path: Path,
    completer: Completer,
    prompt_fn: Callable[[], Fragments],
    toolbar_fn: Callable[[], Fragments],
) -> Callable[[], str]:
    """A function that reads one line at a prompt with this history, completion, prompt and toolbar."""
    prompt: PromptSession[str] = PromptSession(
        history=private_history(history_path),
        completer=ThreadedCompleter(completer),
        style=Style.from_dict({**PROMPT_STYLES, "bottom-toolbar": "noreverse"}),
        bottom_toolbar=toolbar_fn,
        complete_in_thread=True,
    )
    return lambda: prompt.prompt(prompt_fn)


def _prompt_reader(session: Session, history_path: Path) -> Callable[[], str]:
    return _reader(history_path, BcomeCompleter(session),
                   lambda: prompt_fragments(session), lambda: toolbar_fragments(session))


def tool_reader(session: Session, tool: Tool, history_path: Path | None = None) -> Callable[[], str]:
    """A tool shell's line reader: its own prompt, completion, toolbar and history."""
    return _reader(history_path or tool_history_path(tool), ToolCompleter(session, tool),
                   lambda: tool_prompt_fragments(session, tool), lambda: tool_toolbar_fragments(session, tool))


def display_path(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def run_shell(
    session: Session,
    read_line: Callable[[], str] | None = None,
    banner: bool = True,
    history_path: Path = HISTORY_PATH,
) -> None:
    reader = read_line or _prompt_reader(session, history_path)
    session.holds_tunnels = True  # here `tunnel` runs in the background; leaving the shell closes them (D40)
    session.tunnels.watch()  # service tunnels reconnect while the prompt waits
    try:
        _loop(session, reader, banner)
    finally:
        session.close()


def _loop(session: Session, reader: Callable[[], str], banner: bool) -> None:
    if banner:
        session.out(
            Text(""),
            render.title("bcome", display_path(session.root.project.root)),
            Text("    help lists commands · Tab completes · Ctrl-D exits\n", "bc.muted"),
        )
    while True:
        try:
            line = reader()
        except KeyboardInterrupt:
            continue
        except EOFError:
            break
        if not session.run_line(line):
            break
