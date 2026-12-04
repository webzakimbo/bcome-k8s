from __future__ import annotations

import difflib
import logging
import shlex
import signal
import threading
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from rich.console import Console, RenderableType

from bcome.errors import Aborted, BcomeError, NotFoundError, UsageError
from bcome.selection import WORKERS, covers, resolve_many
from bcome.tree import Node, resolve
from bcome.ui import render
from bcome.tunnels import Tunnels

if TYPE_CHECKING:
    from bcome.commands.table import Command, CommandTable
    from bcome.tree import RootNode
    from bcome.views.spec import ViewsConfig

log = logging.getLogger("bcome")

AskFn = Callable[[str], str]


class ExitRequested(Exception):
    pass


class Session:
    """Where you are, what you can run, and the boundary that turns errors into messages."""

    def __init__(
        self,
        root: RootNode,
        console: Console,
        table: CommandTable,
        ask: AskFn = input,
        now: Callable[[], datetime] | None = None,
        interactive: bool = False,
        err: Console | None = None,
    ) -> None:
        self.root = root
        self.cwd: Node = root
        self.previous: Node = root
        self.console = console
        self.err = err or console  # errors and warnings; the CLI points it at stderr
        self.table = table
        self.ask = ask
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.interactive = interactive  # a person at a terminal: sub-shells get a full prompt
        self.last_exit = 0
        self._stale = False  # something was reloaded: cwd and previous may point at nodes that were replaced
        self.selection: list[str] = []  # absolute path patterns set with `workon`
        self.selection_count = 0  # how many nodes the selection matched when last resolved
        self.targets: list[Node] = []  # what the running command acts on (several with a selection)
        self._confirmed: set[str] = set()  # protected clusters already confirmed for the running command
        self.tunnels = Tunnels(now=self._now)  # port-forwards this process holds (D40)
        self.holds_tunnels = False  # True in the shell: `tunnel` runs in the background instead of the foreground
        self.agent = False  # True when an agent drives it through `bcome mcp`: no terminal, no prompts (D48)
        self.captured = False  # True while `ui` runs a command into a pane: kubectl's output comes back as lines (D54)
        self.stop: threading.Event | None = None  # set by `ui` to stop what the running command streams (D56)
        self.read_line: Callable[[str], str] | None = None  # `ui`'s panel prompt, for `Ctx.lines` (D58)

    def close(self) -> None:
        """Stop what this session holds, saying so. Called when the shell or the CLI ends."""
        self.tunnels.stop_watching()
        closed = self.tunnels.stop_all()
        if closed:
            self.report(render.info(f"Closed {closed} tunnel{'s' if closed != 1 else ''}."))

    @property
    def views(self) -> ViewsConfig | None:
        return self.root.project.views

    def now(self) -> datetime:
        return self._now()

    def out(self, *renderables: RenderableType) -> None:
        for renderable in renderables:
            self.console.print(renderable)

    def report(self, *renderables: RenderableType) -> None:
        """Print a diagnostic (an error, a warning, a hint): never part of a command's output."""
        for renderable in renderables:
            self.err.print(renderable)

    def out_line(self, text: RenderableType) -> None:
        """Print one line whole: never wrapped or cut, however long (log lines)."""
        self.console.print(text, soft_wrap=True)

    def out_raw(self, text: str) -> None:
        self.console.print(text, markup=False, highlight=False, soft_wrap=True)

    def resolve(self, path: str | None) -> Node:
        return resolve(self.cwd, path or ".")

    def navigate(self, node: Node) -> None:
        if self.selection and covers(self.selection, node.path) is None:
            raise UsageError(f"{node.path} is outside the selection",
                             hint="workon --add PATH to include it, or workon --clear to select nothing.")
        self.previous, self.cwd = self.cwd, node

    def changed(self, node: Node) -> None:
        """Something was changed at this node: forget what is cached about its namespace, or its cluster.

        Nothing is fetched here. The next command re-reads what it needs.
        """
        target = node.namespace_node or node.cluster_node
        if target is not None:
            target.reload()
            self._stale = True

    def revalidate(self, strict: bool = False) -> None:
        """After a reload, point cwd and previous at the current nodes, moving up if where we were has gone.

        Unless `strict`, a cluster that can't be asked right now is not an error here: the stale nodes
        stay, so commands that don't need the cluster (help, login) still run.
        """
        self._stale = False
        old = self.cwd.path
        try:
            self.cwd = self.nearest(old)
        except BcomeError:
            if strict:
                raise
            return
        try:
            self.previous = self.nearest(self.previous.path)
        except BcomeError:
            self.previous = self.cwd
        if self.cwd.path != old:
            self.report(render.warning(f"{old} no longer exists; moved to {self.cwd.path}"))

    def nearest(self, path: str) -> Node:
        """The node at a path, or at the closest level above it that still exists."""
        while True:
            try:
                return resolve(self.root, path)
            except NotFoundError:
                path = path.rsplit("/", 1)[0] or "/"

    def confirm_write(self, node: Node, action: str) -> None:
        if not node.protected:
            return
        cluster = node.cluster_node
        assert cluster is not None
        if cluster.path in self._confirmed:
            return  # confirmed once already for every target of this command in this environment
        env = cluster.segment
        prompt = f"{action} in PROTECTED environment '{env}'. Type '{env}' to continue: "
        try:
            answer = self.ask(prompt)
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip() != env:
            raise Aborted("Not confirmed; nothing was changed.")

    def run_line(self, line: str) -> bool:
        try:
            argv = shlex.split(line)
        except ValueError as exc:
            self.report(render.error(UsageError(str(exc))))
            self.last_exit = 1
            return True
        return self.run_argv(argv)

    def run_argv(self, argv: list[str]) -> bool:
        if not argv:
            return True
        return self.guarded(lambda: self._dispatch(argv))

    def guarded(self, action: Callable[[], None]) -> bool:
        """Run one user action inside the error boundary; False when it asked to leave."""
        self.last_exit = 0
        try:
            action()
        except ExitRequested:
            return False
        except BcomeError as exc:
            self.last_exit = 1
            self.report(render.error(exc))
        except KeyboardInterrupt:
            self.last_exit = 130
            self.report(render.warning("Interrupted"))
        except Exception as exc:  # the outermost boundary: users never see tracebacks
            log.debug("internal error", exc_info=True)
            self.last_exit = 1
            self.report(render.error(BcomeError(
                f"Internal error: {type(exc).__name__}: {exc}", hint="Run bcome --debug to see the traceback.")))
        return True

    def _dispatch(self, argv: list[str]) -> None:
        if self._stale:
            self.revalidate()
        name, rest = argv[0], argv[1:]
        command = self.table.get(name)
        if command is None:
            if not rest and self._looks_like_path(name):
                self.navigate(self.previous if name == "-" else self.resolve(name))
                return
            close = difflib.get_close_matches(name, self.table.names(), n=3)
            hint = f"Did you mean: {', '.join(close)}?" if close else "Type help to list commands."
            raise UsageError(f"Unknown command '{name}'", hint=hint)
        if self._asks_for_help(command, rest):
            self._dispatch(["help", name])
            return
        keep_going = False
        if self.selection and not command.verbatim and command.many != "ignore" and "--keep-going" in rest:
            rest = [word for word in rest if word != "--keep-going"]
            keep_going = True
        args = self._parse(command, rest)
        if self.selection and not args.get("path") and command.many_for(args) != "ignore":
            self._run_on_selection(name, command, rest, args, keep_going)
            return
        node = self.resolve(args.get("path")) if "path" in args else self.cwd
        scoped = self.table.get(name, node)
        if scoped is not None and scoped is not command:
            command = scoped  # plugin commands share a name; pick the one for this node
            args = self._parse(command, rest)
        self.check_applies(command, node)
        if command.writes:
            self.confirm_write(node, f"'{command.name}' on {node.path}")
        self.targets = [node]
        try:
            command.handler(self, node, args)
        finally:
            self.targets = []
        if command.writes and self.last_exit == 0:
            self.changed(node)

    def _parse(self, command: Command, rest: list[str]) -> dict[str, Any]:
        args = self.table.parse(command, rest)
        return command.prepare(args) if command.prepare is not None else args

    def resolve_selection(self) -> list[Node]:
        """The nodes the selection matches now. Places that can't be read are reported, and the rest returned."""
        nodes, problems = resolve_many(self.root, self.selection, workers=WORKERS,
                                       seconds=self.root.project.settings.environment_timeout.total_seconds())
        self.selection_count = len(nodes)
        for where, exc in problems:
            self.report(render.error(type(exc)(f"{where}: {exc.message}", hint=exc.hint)))
        if problems:
            self.last_exit = 1
        return nodes

    def _run_on_selection(self, name: str, command: Command, rest: list[str], args: dict[str, Any],
                          keep_going: bool) -> None:
        """Run a command with no path on what `workon` selected: each target in turn, or all together."""
        mode = command.many_for(args)
        if mode == "one":
            raise UsageError(f"'{name}' works on one place, and a selection is set",
                             hint=f"Give it a path ({name} PATH), or workon --clear.")
        nodes = self.resolve_selection()
        unreadable = self.last_exit != 0
        targets = _at_level(nodes, command.per)
        chosen = [(t, self.table.get(name, t) or command) for t in targets]
        runnable = [(t, c) for t, c in chosen if c.applies(t)]
        skipped = [t.path for t, c in chosen if not c.applies(t)]
        if not runnable:
            plural = "s" if len(targets) != 1 else ""
            raise UsageError(f"'{name}' applies to none of the {len(targets)} selected target{plural}",
                             hint=f"workon shows what is selected; help {name} says where '{name}' applies.")
        if skipped:
            plural = "s" if len(skipped) != 1 else ""
            self.report(render.info(f"skipped {len(skipped)} target{plural} where '{name}' doesn't apply: "
                                    f"{', '.join(skipped)}"))
        if args.get("output") and len(runnable) > 1 and mode != "together":  # together prints one result
            raise UsageError("-o needs a single target", hint="Give a path, or narrow the selection with workon.")
        runnable.sort(key=lambda pair: pair[0].protected)  # protected environments last
        changing = command.changes_with(args)
        if changing:
            self._confirm_all(name, [t for t, _ in runnable])
        try:
            if mode == "together":
                self._run_together(runnable, args, changing)
            else:
                self._run_each(name, command, rest, args, runnable, changing, keep_going)
        finally:
            self._confirmed = set()
            self.targets = []
        if unreadable and self.last_exit == 0:
            self.last_exit = 1

    def _confirm_all(self, name: str, targets: list[Node]) -> None:
        """Before anything runs, confirm every protected environment among the targets, once each."""
        by_cluster: dict[str, list[Node]] = {}
        for target in targets:
            cluster = target.cluster_node
            if target.protected and cluster is not None:
                by_cluster.setdefault(cluster.path, []).append(target)
        for path, members in by_cluster.items():
            plural = "s" if len(members) != 1 else ""
            self.confirm_write(members[0], f"'{name}' on {len(members)} target{plural}")
            self._confirmed.add(path)

    def _run_together(self, runnable: list[tuple[Node, Command]], args: dict[str, Any], changing: bool) -> None:
        self.targets = [t for t, _ in runnable]
        self.last_exit = 0
        runnable[0][1].handler(self, self.targets[0], args)
        if changing and self.last_exit == 0:
            for target in self.targets:
                self.changed(target)

    def _run_each(self, name: str, parsed_for: Command, rest: list[str], args: dict[str, Any],
                  runnable: list[tuple[Node, Command]], changing: bool, keep_going: bool) -> None:
        several = len(runnable) > 1
        failed: list[tuple[str, int]] = []
        for index, (target, command) in enumerate(runnable):
            if several:
                self.out(render.target_heading(target.path))
            self.targets = [target]
            self.last_exit = 0
            try:
                # plugin commands share a name: each target may have its own registration and parameters
                command.handler(self, target, args if command is parsed_for else self._parse(command, rest))
                code = self.last_exit
            except BcomeError as exc:
                self.report(render.error(exc))
                code = 1
            if code == 0 and changing:
                self.changed(target)
            if code != 0:
                failed.append((target.path, code))
                left = [t.path for t, _ in runnable[index + 1:]]
                if changing and not keep_going and left:
                    plural = "s" if len(left) != 1 else ""
                    self.report(render.warning(f"stopped after the first failure; {len(left)} target{plural} "
                                               f"not run: {', '.join(left)}"),
                                render.hint(f"{name} --keep-going runs the rest anyway."))
                    break
        if failed and several:
            self.report(render.warning(f"'{name}' failed on {len(failed)} of {len(runnable)} targets: "
                                       f"{', '.join(path for path, _ in failed)}"))
        self.last_exit = failed[0][1] if failed else 0

    def _asks_for_help(self, command: Command, words: list[str]) -> bool:
        """Whether --help or -h was given to this command, rather than to a command line it passes on."""
        if command.verbatim or self.table.get("help") is None:
            return False
        asks = {"--help", "-h"} - {key for p in command.options for key in (p.long, p.short) if key}
        if any(p.rest for p in command.positionals):
            return bool(words) and words[0] in asks  # later words may belong to the command being passed on
        own = words[:words.index("--")] if "--" in words else words
        return any(word in asks for word in own)

    def check_applies(self, command: Command, node: Node) -> None:
        if not command.applies(node):
            raise UsageError(
                f"'{command.name}' doesn't apply to {node.path} ({node.type_label})",
                hint=f"help {command.name} shows where it can be used.",
            )

    def _looks_like_path(self, name: str) -> bool:
        if "/" in name or name in ("..", "-"):
            return True
        try:
            return any(c.segment == name for c in self.cwd.children())
        except BcomeError:
            return False

    def run_streams(self, groups: list[tuple[Node, list[list[str]], str | None]],
                    on_line: Callable[[int, str], None], stop: threading.Event | None = None) -> list[int]:
        """Run several kubectl commands at once, in one or more clusters, and return their exit codes.

        Each group is (a node in the cluster, its argument lists, the namespace they share or None when each
        list carries its own -n). Lines go to on_line(index, line), the index counting across all groups.
        Clusters run side by side; Ctrl-C stops every command and returns to bcome.
        """
        offsets = [sum(len(g[1]) for g in groups[:i]) for i in range(len(groups))]
        codes = [0] * sum(len(g[1]) for g in groups)
        errors: list[BcomeError] = []
        lock = threading.Lock()

        def run(index: int) -> None:
            node, arg_lists, namespace = groups[index]
            cluster = node.cluster_node
            assert cluster is not None
            base = offsets[index]

            def line(i: int, text: str) -> None:
                with lock:
                    on_line(base + i, text)
            try:
                result = cluster.backend.stream(arg_lists, line, namespace=namespace, stop=stop or self.stop)
            except BcomeError as exc:
                errors.append(exc)
                result = [1] * len(arg_lists)
            codes[base:base + len(arg_lists)] = result

        if len(groups) == 1:
            run(0)
        else:
            main = threading.current_thread() is threading.main_thread()
            previous = signal.signal(signal.SIGINT, signal.SIG_IGN) if main else None
            try:
                threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(len(groups))]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
            finally:
                if main:
                    signal.signal(signal.SIGINT, previous)
        for exc in errors:
            self.report(render.error(exc))
        return codes

    def run_interactive(self, node: Node, argv: list[str], pipeline: str | None = None,
                        tool: str = "kubectl") -> None:
        """Hand the terminal to kubectl (or helm), scoped to the node's cluster and namespace.

        `pipeline` is a local shell command line that the tool's output is piped through.
        """
        if self.agent:
            raise UsageError("This command needs a terminal, which an agent doesn't have")
        cluster = node.cluster_node
        assert cluster is not None
        namespace = node.namespace_node
        scope = namespace.segment if namespace else None
        if self.captured:  # `ui`: the output comes back as lines for a pane (D54, D57)
            code = cluster.backend.captured(tool, argv, self.out_raw, namespace=scope, pipeline=pipeline,
                                            stop=self.stop)
            self.last_exit = code
            if code != 0:
                self.report(render.warning(f"{tool} exited with status {code}"))
            return
        if tool == "helm":
            code, piped = cluster.backend.helm(argv, namespace=scope, pipeline=pipeline)
        elif pipeline is None:
            code, piped = cluster.backend.interactive(argv, namespace=scope), 0
        else:
            code, piped = cluster.backend.piped(argv, pipeline, namespace=scope)
        self.last_exit = code or piped
        if code != 0:
            self.report(render.warning(f"{tool} exited with status {code}"))


def _at_level(nodes: list[Node], per: str) -> list[Node]:
    """The targets a command runs on: the nodes themselves, or the namespaces or clusters they are in, once each."""
    if per == "node":
        return nodes
    found: dict[str, Node] = {}
    for node in nodes:
        level = node.cluster_node if per == "cluster" else (node.namespace_node or node.cluster_node)
        target = level or node
        found.setdefault(target.path, target)
    return list(found.values())
