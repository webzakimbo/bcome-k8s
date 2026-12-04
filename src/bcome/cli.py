from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from rich.console import Console

from bcome import __version__
from bcome.commands.builtin import build_table
from bcome.commands.table import CommandTable
from bcome.config import NETWORKS_FILE, PROJECT_DIR, ClusterConfig, Project, Settings, find_project_root, load_project
from bcome.errors import BcomeError, ConfigError, UsageError
from bcome.guide import DEFAULT_DIR as DEFAULT_GUIDE_DIR
from bcome.guide import install_guide
from bcome.k8s.kubectl import BusyFn, Kubectl
from bcome.k8s.store import Backend
from bcome.plugins import load_plugins
from bcome.session import Session
from bcome.shell import run_shell
from bcome.tree import RootNode, build_tree, resolve
from bcome.ui import render
from bcome.ui.theme import make_console as theme_console

USAGE = "bcome [--root PATH] [--debug] [PATH] [COMMAND [ARGS...]]"
PLUGINS_DIR = "plugins"
CLI_ONLY_COMMANDS = frozenset({"guide", "mcp"})  # not shell commands: environments can't take these names
MCP_USAGE = "bcome mcp [--only ENV[,ENV...]] [tools | instructions | call TOOL [JSON_ARGS]]"
MCP_INSTALL = 'pipx inject bcome-eks "mcp==2.3.0"'  # or install bcome-eks[mcp]

HELP = f"""\
usage: {USAGE}
       bcome guide [DIR] [--force]

  bcome                          interactive shell at the top
  bcome prod/shop                  interactive shell in a namespace
  bcome prod/shop/deploy ls        run one command and exit
  bcome ls prod/shop/po -o json    commands take paths too
  bcome prod/shop k                kubectl shell in a namespace (helm: a Helm shell)
  bcome prod/shop ui               the full-screen view of a place, for iTerm2 (needs the ui extra)
  bcome help                     list the commands; COMMAND --help explains one
  bcome guide                    install the developer guide into ./docs/bcome
  bcome mcp                      serve AI agents over MCP (read-only; see the guide's Agents page)
  bcome mcp call status '{{}}'     the same tools without an MCP client (also: mcp tools, mcp instructions)

options:
  --root PATH   project directory containing bcome/networks.yml
                (default: $BCOME_ROOT, else the nearest parent of the current directory)
  --debug       log every kubectl/aws call and show tracebacks
  --version     print the version
"""


def make_console() -> Console:
    return theme_console()


def make_error_console() -> Console:
    return theme_console(file=sys.stderr)


def make_backend(settings: Settings, cluster: ClusterConfig) -> Backend:
    return Kubectl(settings, cluster)


def _backend(settings: Settings, cluster: ClusterConfig, busy: BusyFn | None) -> Backend:
    """The backend for one environment, with the waiting spinner attached when there is one to show."""
    backend = make_backend(settings, cluster)
    if busy is not None and isinstance(backend, Kubectl):
        backend.busy = busy  # a spinner on stderr while a kubectl or aws call is awaited
    return backend


def stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(list(sys.argv[1:] if argv is None else argv))
    except KeyboardInterrupt:
        return 130


def _main(argv: list[str]) -> int:
    out, err = make_console(), make_error_console()
    root_option: str | None = None
    while argv and argv[0].startswith("-"):
        option = argv.pop(0)
        if option in ("-h", "--help"):
            out.print(HELP, markup=False, highlight=False)
            return 0
        if option == "--version":
            out.print(f"bcome {__version__}", markup=False, highlight=False)
            return 0
        if option == "--debug":
            _enable_debug()
        elif option == "--root" and argv:
            root_option = argv.pop(0)
        elif option.startswith("--root="):
            root_option = option.split("=", 1)[1]
        else:
            message = "--root needs a PATH" if option == "--root" else f"Unknown option '{option}'"
            err.print(render.error(UsageError(message, hint=f"usage: {USAGE}")))
            return 2
    if argv and argv[0] == "guide":
        return _guide(argv[1:], out, err)
    try:
        project, table = _load(root_option)
    except ConfigError as exc:
        err.print(render.error(exc))
        return 1
    for problem in load_plugins(project.root / PROJECT_DIR / PLUGINS_DIR, table):
        err.print(render.warning(problem.message))
    if argv and argv[0] == "mcp":
        return _mcp(project, table, argv[1:], err)
    busy = render.busy(err) if err.is_terminal else None
    tree = build_tree(project, backend_factory=lambda cluster: _backend(project.settings, cluster, busy))
    session = Session(tree, out, table, ask=input, interactive=stdin_is_tty() and out.is_terminal, err=err)
    try:
        return _run(session, tree, table, argv)
    finally:
        session.close()  # nothing bcome holds outlives the process (D40)


def _run(session: Session, tree: RootNode, table: CommandTable, argv: list[str]) -> int:
    if not argv:
        return _interactive(session)
    if table.get(argv[0]) is not None:
        session.run_argv(argv)
        return session.last_exit
    try:
        node = resolve(tree, argv[0])
        if len(argv) == 1:
            session.navigate(node)
            return _interactive(session)
    except BcomeError as exc:
        session.report(render.error(exc))
        return 1
    session.cwd = node
    session.run_argv(argv[1:])
    return session.last_exit


def _load(root_option: str | None) -> tuple[Project, CommandTable]:
    explicit = root_option or os.environ.get("BCOME_ROOT")
    if explicit:
        root = Path(explicit).expanduser().resolve()
        if not (root / PROJECT_DIR / NETWORKS_FILE).is_file():
            raise ConfigError(f"No {PROJECT_DIR}/{NETWORKS_FILE} in {root}")
    else:
        root = find_project_root(Path.cwd())
    project = load_project(root)
    table = build_table()
    for env in project.environments:
        if table.get(env.name) is not None or env.name in CLI_ONLY_COMMANDS:
            raise ConfigError(
                f"Environment '{env.key}' in {PROJECT_DIR}/{NETWORKS_FILE}: '{env.name}' is also a command name",
                hint="Rename the environment so paths and commands can't be confused.",
            )
    return project, table


def _interactive(session: Session) -> int:
    if stdin_is_tty():
        run_shell(session)
        return 0
    code = 0
    for line in sys.stdin:
        if not session.run_line(line):
            break
        code = session.last_exit or code
    return code


def _mcp(project: Project, table: CommandTable, args: list[str], err: Console) -> int:
    """Serve agents over stdio (D36, D48). stdout carries only the protocol; messages go to stderr."""
    only: tuple[str, ...] = ()
    words: list[str] = []
    while args:
        word = args.pop(0)
        if word == "--only" and args:
            only = tuple(name for name in args.pop(0).split(",") if name)
        elif word.startswith("--only="):
            only = tuple(name for name in word.split("=", 1)[1].split(",") if name)
        elif word.startswith("-") or (not words and word not in ("tools", "instructions", "call")):
            err.print(render.error(UsageError(f"Unexpected argument '{word}'", hint=f"usage: {MCP_USAGE}")))
            return 2
        else:
            words.append(word)
    from bcome.mcp_tools import AgentTools
    try:
        tools = AgentTools(project, table, backend_factory=lambda cluster: _backend(project.settings, cluster, None),
                           only=only)
        if words:
            return _mcp_once(tools, words, err)
        from bcome.mcp_server import serve
        serve(tools)
    except ImportError:
        err.print(render.error(UsageError("bcome mcp needs the mcp extra", hint=f"Install it: {MCP_INSTALL}")))
        return 1
    except BcomeError as exc:
        err.print(render.error(exc))
        return 1
    return 0


def _mcp_once(tools: Any, words: list[str], err: Console) -> int:
    """`bcome mcp tools | instructions | call TOOL [JSON_ARGS]`: the agents' tools from a shell, with the same
    limits and no MCP client or SDK (D52). JSON on stdout; 1 for a tool error, 2 for a usage problem."""
    import json
    command, rest = words[0], words[1:]
    if command == "instructions":
        print(tools.instructions)
        return 0
    if command == "tools":
        print(json.dumps([{"name": s.name, "title": s.title, "description": s.description,
                           "inputSchema": s.input_schema} for s in tools.specs()], indent=2))
        return 0
    if not rest:
        err.print(render.error(UsageError("Which tool?", hint=f"usage: {MCP_USAGE}")))
        return 2
    raw = rest[1] if len(rest) > 1 else ("{}" if sys.stdin.isatty() else sys.stdin.read())
    try:
        arguments = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        err.print(render.error(UsageError(f"The arguments aren't JSON: {exc}", hint="Pass an object: '{\"path\": \"/dev\"}'")))
        return 2
    if not isinstance(arguments, dict):
        err.print(render.error(UsageError("The arguments must be a JSON object", hint="'{\"path\": \"/dev\"}'")))
        return 2
    try:
        print(json.dumps(tools.call(rest[0], arguments), indent=2, default=str))
    except BcomeError as exc:
        err.print(render.error(exc))
        return 1
    return 0


def _guide(args: list[str], out: Console, err: Console) -> int:
    force = "--force" in args
    rest = [a for a in args if a != "--force"]
    if len(rest) > 1 or any(a.startswith("-") for a in rest):
        err.print(render.error(UsageError("Unexpected arguments", hint="usage: bcome guide [DIR] [--force]")))
        return 2
    target = Path(rest[0]).expanduser() if rest else DEFAULT_GUIDE_DIR
    written, kept = install_guide(target, force=force)
    for path in written:
        out.print(render.success(os.path.relpath(path)))
    if kept:
        out.print(render.warning(f"kept {len(kept)} existing file(s) in {os.path.relpath(target)}; "
                                 "use --force to overwrite"))
    out.print(render.info(f"Start at {os.path.relpath(target / 'README.md')}"))
    return 0


def _enable_debug() -> None:
    logger = logging.getLogger("bcome")
    logger.setLevel(logging.DEBUG)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("[bcome] %(message)s"))
        logger.addHandler(handler)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
