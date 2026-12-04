"""Tool shells: what `k` and `helm` open when they are given no arguments.

Every line typed there is a command for that tool (kubectl or helm), run against the cluster you
are in and, inside a namespace, against that namespace. A line starting with a backslash is a
bcome command instead.
"""
from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from rich.console import RenderableType
from rich.text import Text

from bcome.errors import AuthError, BcomeError, UsageError
from bcome.k8s.model import KINDS, Kind, resolve_kind
from bcome.tree import NamespaceNode, Node
from bcome.ui import render

if TYPE_CHECKING:
    from bcome.session import Session

VERBS: tuple[str, ...] = (
    "annotate", "api-resources", "api-versions", "apply", "attach", "auth", "autoscale", "certificate",
    "cluster-info", "config", "cordon", "cp", "create", "debug", "delete", "describe", "diff", "drain", "edit",
    "events", "exec", "explain", "expose", "get", "help", "kustomize", "label", "logs", "patch", "plugin",
    "port-forward", "proxy", "replace", "rollout", "run", "scale", "set", "taint", "top", "uncordon", "version",
    "wait",
)

# Verbs that never change a cluster. Anything not listed here or below, kubectl plugins included,
# counts as a change and is confirmed in a protected environment.
_READS = frozenset({
    "api-resources", "api-versions", "cluster-info", "completion", "config", "describe", "diff", "events",
    "explain", "get", "help", "kustomize", "options", "plugin", "top", "version", "wait",
})
# Verbs that work inside a pod. bcome's own logs, shell, exec and tunnel are not confirmed either.
_INTERACTS = frozenset({"attach", "cp", "exec", "logs", "port-forward", "proxy"})
_READ_SUBCOMMANDS = {"rollout": frozenset({"history", "status"}), "auth": frozenset({"can-i", "whoami"})}

# Flags whose next word is their value, so that word is neither the verb nor a resource.
_VALUE_FLAGS = frozenset({
    "-n", "--namespace", "--context", "--cluster", "--user", "--kubeconfig", "-s", "--server", "--as",
    "--as-group", "--request-timeout", "--token", "-v", "--v", "-o", "--output", "-l", "--selector", "-c",
    "--container", "--field-selector", "--tail", "--since", "--sort-by",
})

_TAKES_KIND = frozenset({
    "annotate", "autoscale", "delete", "describe", "edit", "explain", "expose", "get", "label", "patch", "scale",
    "wait",
})
_TAKES_POD = frozenset({"attach", "cp", "debug", "exec", "logs", "port-forward"})
_ROLLOUT = ("history", "pause", "restart", "resume", "status", "undo")
_CLUSTER_KINDS = ("ns", "no")

HELM_VERBS: tuple[str, ...] = (
    "completion", "create", "dependency", "env", "get", "help", "history", "install", "lint", "list", "package",
    "plugin", "pull", "push", "registry", "repo", "rollback", "search", "show", "status", "template", "test",
    "uninstall", "upgrade", "verify", "version",
)
# helm commands that read, or that work on charts, repositories and registries rather than on the
# cluster. Releases change with install, upgrade, uninstall, rollback and test; plugins bcome
# doesn't know (other than the read-only `diff`) count as changes too.
_HELM_READS = frozenset({
    "completion", "create", "dep", "dependency", "diff", "env", "fetch", "get", "help", "hist", "history", "inspect",
    "lint", "list", "ls", "package", "plugin", "pull", "push", "registry", "repo", "search", "show", "status",
    "template", "verify", "version",
})
_HELM_VALUE_FLAGS = frozenset({
    "-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-apiserver", "--kube-as-user", "--kube-as-group",
    "--kube-token", "--kube-ca-file", "--kube-tls-server-name", "--registry-config", "--repository-config",
    "--repository-cache", "--burst-limit", "--qps", "-o", "--output", "-f", "--values", "--set", "--version",
})
_HELM_SUBCOMMANDS: dict[str, tuple[str, ...]] = {
    "dependency": ("build", "list", "update"),
    "get": ("all", "hooks", "manifest", "metadata", "notes", "values"),
    "plugin": ("install", "list", "uninstall", "update"),
    "registry": ("login", "logout"),
    "repo": ("add", "index", "list", "remove", "update"),
    "search": ("hub", "repo"),
    "show": ("all", "chart", "crds", "readme", "values"),
}

_LEAVE = frozenset({"exit", "quit", "\\q", "\\exit", "\\quit"})


def command_words(argv: list[str], value_flags: frozenset[str] = _VALUE_FLAGS) -> list[str]:
    """The verb and the words after it, without flags and (as far as they can be told) their values."""
    words: list[str] = []
    skip = False
    for token in argv:
        if skip:
            skip = False
        elif token == "--":
            break
        elif token.startswith("-") and token != "-":
            skip = token in value_flags
        else:
            words.append(token)
    return words


def _changes(
    argv: list[str],
    value_flags: frozenset[str],
    harmless: frozenset[str],
    read_subcommands: dict[str, frozenset[str]],
) -> bool:
    """Whether a command line changes the cluster: its verb is not known to be harmless, and it is
    not a dry run or a request for help."""
    own = argv[:argv.index("--")] if "--" in argv else argv  # after "--" the words belong to another program
    words = command_words(own, value_flags)
    if not words or any(_changes_nothing(token) for token in own):
        return False
    verb = words[0]
    if verb in harmless:
        return False
    reads = read_subcommands.get(verb)
    return reads is None or len(words) < 2 or words[1] not in reads


def changes_cluster(argv: list[str]) -> bool:
    """Whether a kubectl command line may change the cluster. A verb bcome doesn't know counts as one."""
    return _changes(argv, _VALUE_FLAGS, _READS | _INTERACTS, _READ_SUBCOMMANDS)


def helm_changes(argv: list[str]) -> bool:
    """Whether a helm command line may change releases in the cluster. Unknown plugins count as doing so."""
    return _changes(argv, _HELM_VALUE_FLAGS, _HELM_READS, {})


def _changes_nothing(token: str) -> bool:
    """Flags that make any command harmless: asking for help, or a dry run."""
    if token in ("-h", "--help", "--dry-run"):
        return True
    return token.startswith("--dry-run=") and token != "--dry-run=none"


_TTY_FLAGS = frozenset({"-i", "-t", "-it", "-ti", "--stdin", "--tty", "--stdin=true", "--tty=true"})


def kubectl_wants_terminal(argv: list[str]) -> bool:
    """Whether a kubectl line needs a keyboard and screen of its own: an editor, or a TTY for a pod."""
    own = argv[:argv.index("--")] if "--" in argv else argv
    words = command_words(own)
    return bool(words) and (words[0] in ("edit", "attach") or any(token in _TTY_FLAGS for token in own))


def split_pipe(line: str) -> tuple[str, str | None]:
    """Split at the first `|` that is not quoted or escaped: (kubectl's part, the local pipeline or None)."""
    quote = ""
    index = 0
    while index < len(line):
        char = line[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 1
            elif char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "\\":
            index += 1
        elif char == "|":
            return line[:index], line[index + 1:]
        index += 1
    return line, None


@dataclass(frozen=True)
class Tool:
    """A command-line tool bcome hands whole command lines to, scoped to where you are."""

    name: str  # the tool, as shown in the prompt and in messages: "kubectl"
    command: str  # the bcome command that runs it: "k"
    own_names: tuple[str, ...]  # typed out of habit at the start of a line, and dropped
    known: frozenset[str]  # words that are the tool's own, even when a bcome command shares the name
    changes: Callable[[list[str]], bool]
    candidates: Callable[[Session, list[str], str], list[str]]
    example: str
    piped_example: str
    wants_terminal: Callable[[list[str]], bool] = lambda argv: False  # a line that needs a TTY (`ui` steps aside)


def run_tool(session: Session, node: Node, tool: Tool, argv: list[str], pipeline: str | None = None) -> None:
    """One command line for a tool at a node: its cluster, and its namespace when it is inside one."""
    changes = tool.changes(argv)
    if changes:
        session.confirm_write(node, f"'{tool.name} {shlex.join(argv)}'")
    session.run_interactive(node, argv, pipeline=pipeline, tool=tool.name)
    if changes and session.last_exit == 0:
        session.changed(node)


def run_tool_shell(session: Session, tool: Tool, read_line: Callable[[], str] | None = None) -> None:
    """Read command lines for a tool until the user leaves. The scope follows session.cwd, so \\cd moves it."""
    reader = read_line or _reader(session, tool)
    if session.console.is_terminal:
        session.out(*_banner(session, tool))
    while True:
        try:
            line = reader()
        except KeyboardInterrupt:
            continue
        except EOFError:
            break
        if not run_tool_line(session, tool, line.strip()):
            break


def _reader(session: Session, tool: Tool) -> Callable[[], str]:
    """How lines are read: a full prompt for a person at a terminal, otherwise the session's `ask`."""
    if session.interactive:
        from bcome import shell  # prompt_toolkit only when a person is typing
        return shell.tool_reader(session, tool)
    return lambda: session.ask("")


def run_tool_line(session: Session, tool: Tool, line: str) -> bool:
    """Run one line typed in a tool shell (or `ui`'s pane for it); False to leave."""
    if line in _LEAVE:
        return False
    if line.startswith("\\"):
        return _bcome_line(session, tool, line[1:].strip())
    if line and not line.startswith("#"):
        session.guarded(lambda: _tool_line(session, tool, line))
    return True


def _bcome_line(session: Session, tool: Tool, text: str) -> bool:
    """A line that began with a backslash: help, or a bcome command. False to leave the shell."""
    if text in ("", "?"):
        session.out(*_help(session, tool))
        return True
    words = text.split(None, 1)
    command = session.table.get(words[0])
    other = TOOLS.get(command.name) if command is not None else None
    if other is tool:
        session.report(render.error(UsageError(f"You are already in the {tool.name} shell",
                                               hint=f"Type the {tool.name} command on its own: {tool.example}")))
        return True
    if other is not None and len(words) == 1:
        session.report(render.error(UsageError(
            "Leave this shell first", hint=f"\\q, then {other.command}. One command works from here: "
                                           f"\\{other.command} {other.example}")))
        return True
    stay = session.run_line("login" if text == "r" else text)
    if stay and session.cwd.cluster_node is None:
        session.report(render.info(f"No cluster here, so the {tool.name} shell has closed."))
        return False
    return stay


def _tool_line(session: Session, tool: Tool, line: str) -> None:
    """A line for the tool itself: split off any pipe, drop a habitual `kubectl`/`helm`, and run it."""
    head, pipeline = split_pipe(line)
    try:
        argv = shlex.split(head)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    if argv and argv[0] in tool.own_names:
        argv = argv[1:]
    if pipeline is not None:
        pipeline = pipeline.strip()
        if not argv or not pipeline:
            raise UsageError(f"A pipe needs a {tool.name} command before '|' and a local command after it",
                             hint=f"For example: {tool.piped_example}")
    if not argv:
        return
    node = session.cwd
    try:
        run_tool(session, node, tool, argv, pipeline)
    except AuthError as exc:
        raise AuthError(exc.message, hint=f"{exc.hint} In this shell that is \\r.".strip()) from None
    if session.last_exit and argv[0] not in tool.known and session.table.get(argv[0], node) is not None:
        session.report(render.hint(f"{argv[0]} is a bcome command. From this shell, type \\{argv[0]}"))


def tool_scope(node: Node, tool: Tool) -> tuple[str, str]:
    """(path, description) of what a tool is scoped to at a node."""
    cluster = node.cluster_node
    assert cluster is not None
    namespace = node.namespace_node
    name = cluster.config.cluster_name
    if namespace is None:
        return cluster.path, f"on {name} with no namespace: pass -n or -A, or {tool.name} uses 'default'"
    return namespace.path, f"in namespace {namespace.segment} of {name}"


def _banner(session: Session, tool: Tool) -> list[RenderableType]:
    """What is shown on entering the shell: its scope, and how to get help and out."""
    path, where = tool_scope(session.cwd, tool)
    lines = [f"    Each line runs as {tool.name} {where}."]
    if session.cwd.protected:
        lines.append("    Changes in this protected environment ask for confirmation.")
    lines.append("    \\? help · \\q back to bcome\n")
    return [Text(""), render.title(tool.name, path), Text("\n".join(lines), "bc.muted")]


def _help(session: Session, tool: Tool) -> list[RenderableType]:
    """What `\\?` shows: the scope, and everything that can be typed in the shell."""
    path, where = tool_scope(session.cwd, tool)
    rows = [
        (tool.example, f"any {tool.name} command, without typing {tool.name}"),
        (tool.piped_example, "pipe the output through local commands"),
        ("\\ls  \\tree  \\cd PATH", "a bcome command; \\cd moves what this shell is scoped to"),
        ("\\r", "log in again (aws sso login)"),
        ("\\?", "this help"),
        ("\\q  exit  Ctrl-D", "back to bcome"),
    ]
    return [Text(""), render.title(tool.name, path), Text(f"    Each line runs as {tool.name} {where}.\n", "bc.muted"),
            render.key_values([(left, Text(right, "bc.muted")) for left, right in rows]), Text("")]


def kubectl_candidates(session: Session, tokens: list[str], current: str) -> list[str]:
    """Completions for the word being typed in the kubectl shell, given the words before it."""
    if current.startswith("-") or (tokens and tokens[-1] in _VALUE_FLAGS):
        return []
    words = command_words(tokens)
    if words and words[0] in ("kubectl", "k"):
        words = words[1:]
    if not words:
        return [verb for verb in VERBS if verb.startswith(current)]
    verb, rest = words[0], words[1:]
    if verb == "rollout":
        if not rest:
            return [sub for sub in _ROLLOUT if sub.startswith(current)]
        verb, rest = "get", rest[1:]
    if verb not in _TAKES_KIND and verb not in _TAKES_POD:
        return []
    namespace = session.cwd.namespace_node
    if "/" in current:
        token, _, partial = current.partition("/")
        return [f"{token}/{name}" for name in _names(namespace, token) if name.startswith(partial)]
    if verb in _TAKES_POD:
        return [] if rest else [name for name in _names(namespace, "po") if name.startswith(current)]
    if not rest:
        return _kinds(namespace, current)
    if "/" in rest[0] or "," in rest[0]:
        return []
    return [name for name in _names(namespace, rest[0]) if name.startswith(current) and name not in rest]


def _kinds(namespace: NamespaceNode | None, current: str) -> list[str]:
    """Kind spellings: what the namespace holds first, short names only until something is typed."""
    present: list[Kind] = []
    if namespace is not None:
        try:
            present = [kind for kind, _ in namespace.store.present()]
        except BcomeError:
            pass
    ordered = [*present, *(kind for kind in KINDS if kind not in present)]
    spellings = [s for kind in ordered for s in ((kind.short, kind.plural) if current else (kind.short,))]
    return list(dict.fromkeys(s for s in (*spellings, *_CLUSTER_KINDS) if s.startswith(current)))


def _names(namespace: NamespaceNode | None, token: str) -> list[str]:
    """Names of a kind in the namespace, for kinds bcome knows or has already opened.

    Completion never sends a guessed kind to the cluster.
    """
    if namespace is None:
        return []
    try:
        kind = resolve_kind(token) or next(
            (k for k, _ in namespace.store.present() if token.lower() in k.tokens), None)
        return sorted(r.name for r in namespace.store.resources(kind)) if kind is not None else []
    except BcomeError:
        return []


def helm_candidates(session: Session, tokens: list[str], current: str) -> list[str]:
    """Completions in the helm shell: its commands and their subcommands. Nothing that needs the cluster."""
    if current.startswith("-") or (tokens and tokens[-1] in _HELM_VALUE_FLAGS):
        return []
    words = command_words(tokens, _HELM_VALUE_FLAGS)
    if words and words[0] == "helm":
        words = words[1:]
    if not words:
        return [verb for verb in HELM_VERBS if verb.startswith(current)]
    if len(words) == 1:
        return [sub for sub in _HELM_SUBCOMMANDS.get(words[0], ()) if sub.startswith(current)]
    return []


KUBECTL = Tool(
    name="kubectl", command="k", own_names=("kubectl", "k"), known=frozenset(VERBS),
    changes=changes_cluster, candidates=kubectl_candidates,
    example="get pods -o wide", piped_example="get pods | grep api", wants_terminal=kubectl_wants_terminal,
)
HELM = Tool(
    name="helm", command="helm", own_names=("helm",), known=frozenset(HELM_VERBS) | _HELM_READS,
    changes=helm_changes, candidates=helm_candidates,
    example="list", piped_example="get values api | grep image",
)
TOOLS: dict[str, Tool] = {tool.command: tool for tool in (KUBECTL, HELM)}
