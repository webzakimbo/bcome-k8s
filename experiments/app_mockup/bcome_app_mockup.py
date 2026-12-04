"""A mock-up of the bcome app (D61): one app that replaces the shell.

Invented data only (the estate of ../ui_mockup): it never runs kubectl or aws and contacts no cluster.
Colours come only from bcome's PALETTE (D37). Each "to decide" row of plan.md's parity checklist has a
proposal here; README.md says where to look for each.

Run from this folder:  ../ui_mockup/.venv/bin/python bcome_app_mockup.py [PATH]
"""
from __future__ import annotations

import json
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "experiments" / "ui_mockup"))
from bcome.ui.theme import PALETTE as P  # noqa: E402
from bcome_ui_mockup import (  # noqa: E402
    ACCENT, BAD, GLYPH, NEUTRAL, OK, ROLES, WARN, WORKLOADS, Node, build_estate, make_theme, pods_of, problems,
    recompute,
)
from rich.style import Style  # noqa: E402
from rich.text import Text  # noqa: E402
from textual import on  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.containers import Horizontal, Vertical, VerticalScroll  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.widgets import (  # noqa: E402
    DataTable, Input, Markdown, OptionList, RichLog, Select, Static, Switch, TabbedContent, TabPane, Tree,
)
from textual.widgets.option_list import Option  # noqa: E402

GUIDE = REPO / "src" / "bcome" / "guide"
WORD = {"root": "estate", "env": "environment", "ns": "namespace", "app": "app", "deploy": "deployment",
        "sts": "statefulset", "ds": "daemonset", "svc": "service", "ing": "ingress", "hpa": "autoscaler",
        "cj": "cronjob", "po": "pod", "ctr": "container"}
RESOURCES = {"deploy", "sts", "ds", "svc", "ing", "hpa", "cj", "po", "ctr"}


def health_text(n: Node) -> Text:
    if not n.word:
        return Text("")
    colour = ACCENT.get(n.health, P["base01"])
    return Text.assemble((GLYPH[n.health] + " ", colour), (n.word, colour if n.health in (WARN, BAD) else ""))


def env_of(n: Node) -> Node | None:
    return n.env if n.kind != "root" else None


def ns_of(n: Node) -> Node | None:
    while n is not None and n.kind != "ns":
        n = n.parent
    return n


# ─── Commands: one table drives the menu, forms, keys and `:` ───────────────────────────

@dataclass
class Field:
    name: str
    label: str
    kind: str = "text"  # text, choice, flag
    choices: tuple[str, ...] = ()
    default: str = ""
    suggest: Callable[[Node], list[str]] | None = None


@dataclass
class Cmd:
    name: str
    group: str
    summary: str
    where: str
    applies: Callable[[Node], bool]
    handler: str
    fields: tuple[Field, ...] = ()
    key: str = ""
    changes: bool = False
    note: str = ""


def kinds(*ks: str) -> Callable[[Node], bool]:
    return lambda n: n.kind in ks


def inside_env(n: Node) -> bool:
    return n.kind != "root"


def anywhere(n: Node) -> bool:
    return True


GROUPS = ["Navigate", "Inspect", "Interact", "Change", "Session", "Orders"]  # Orders: a team's plugins
COMMANDS: list[Cmd] = [
    Cmd("go to", "Navigate", "Go anywhere by name or path", "anywhere", anywhere, "goto", key="/",
        note="Type part of a name or a path; several matches are listed to choose from."),
    Cmd("select", "Navigate", "Add the highlighted row to the selection", "anywhere", anywhere, "mark", key="m",
        note="Commands then act on everything selected. The chip at the top shows it; click × to clear."),
    Cmd("clear selection", "Navigate", "Act on where you are again", "anywhere", anywhere, "clear_selection"),
    Cmd("status", "Inspect", "What's wrong here, worst first", "anywhere", anywhere, "status", key="s"),
    Cmd("explain", "Inspect", "Why it's broken, with events and logs", "a workload, pod or cronjob",
        kinds("deploy", "sts", "ds", "po", "cj", "app", "ns", "env"), "explain", key="e"),
    Cmd("describe", "Inspect", "kubectl describe, as a tab of the place", "a resource", lambda n: n.kind in RESOURCES,
        "describe", key="d"),
    Cmd("yaml", "Inspect", "The object as YAML, as a tab of the place", "a resource",
        lambda n: n.kind in RESOURCES, "yaml", key="y"),
    Cmd("query", "Inspect", "Ask one question of many places", "anywhere", anywhere, "query",
        fields=(Field("pattern", "Paths", default="/*/shop/deploy/*"),
                Field("fields", "Fields", default="status, image"))),
    Cmd("logs", "Interact", "Follow logs in a tab of the work area", "a pod, workload or app",
        lambda n: bool(pods_of(n)) and n.kind not in ("root", "env"), "logs", key="l",
        fields=(Field("tail", "Lines of history", default="100"),)),
    Cmd("shell", "Interact", "A shell in a container, in a terminal tab", "a pod, container or workload",
        kinds("po", "ctr", "deploy", "sts"), "shell"),
    Cmd("tunnel", "Interact", "Reach a port from this machine", "a pod, service or workload",
        kinds("po", "svc", "deploy"), "tunnel",
        fields=(Field("ports", "Local:remote", default="9000:8080"),)),
    Cmd("kubectl", "Interact", "A kubectl console, scoped to where you are", "inside an environment", inside_env,
        "kubectl_console", key="k"),
    Cmd("helm", "Interact", "A Helm console, scoped to where you are", "inside an environment", inside_env,
        "helm_console"),
    Cmd("restart", "Change", "Rolling restart", "a workload", kinds("deploy", "sts", "ds"), "restart", changes=True),
    Cmd("scale", "Change", "Set the replica count", "a deployment", kinds("deploy"), "scale", changes=True,
        fields=(Field("replicas", "Replicas", kind="choice", choices=tuple(str(i) for i in range(0, 7)),
                      default="3"),)),
    Cmd("trigger", "Change", "Run a cronjob now", "a cronjob", kinds("cj"), "trigger", changes=True),
    Cmd("refresh", "Session", "Read what you see again", "anywhere", anywhere, "refresh", key="r"),
    Cmd("log in", "Session", "aws sso login for this environment", "inside an environment", inside_env, "login"),
    Cmd("guide", "Session", "The user guide, in a tab", "anywhere", anywhere, "guide"),
    Cmd("keys", "Session", "Every key", "anywhere", anywhere, "keys", key="?"),
    Cmd("leave", "Session", "Close bcome (says what will stop)", "anywhere", anywhere, "leave", key="q"),
    Cmd("order", "Orders", "Fetch an order (plugin)", "the checkout app or service",
        lambda n: n.kind in ("app", "svc") and n.name == "checkout", "order",
        fields=(Field("item_id", "Item id", default="SKU123"),
                Field("include", "Include", kind="choice", choices=("summary", "full"), default="summary"),
                Field("verbose", "Verbose", kind="flag"))),
    Cmd("psql", "Orders", "The orders database: a console (plugin, ctx.lines)", "namespace shop",
        lambda n: (ns_of(n) or Node("", "", "")).name == "shop", "psql_console"),
    Cmd("psql (real)", "Orders", "The real psql in a terminal tab (plugin, ui=\"terminal\")", "namespace shop",
        lambda n: (ns_of(n) or Node("", "", "")).name == "shop", "psql_terminal"),
]
BY_NAME = {c.name: c for c in COMMANDS}


# ─── Dialogs ─────────────────────────────────────────────────────────────────────────────

class MenuScreen(ModalScreen[str | None]):
    """The grouped menu: what works here, by group, filtered by typing, help beside it (D61)."""

    BINDINGS = [Binding("escape", "dismiss_none", "close")]

    def __init__(self, page: BcomeApp) -> None:
        super().__init__()
        self.page = page

    def compose(self) -> ComposeResult:
        with Vertical(id="menu"):
            yield Static(id="menu-title")
            yield Input(placeholder="type to filter · ↑↓ choose · enter runs · esc closes", id="menu-filter")
            with Horizontal(id="menu-body"):
                yield OptionList(id="menu-list")
                yield Static(id="menu-help")

    def on_mount(self) -> None:
        here = self.page.place
        sel = len(self.page.selection)
        title = Text.assemble(("COMMANDS  ", f"bold {self.page.role('muted')}"), (here.path, self.page.role("emph")))
        if sel:
            title.append(f"   acting on {sel} selected", style=f"bold {P['magenta']}")
        self.query_one("#menu-title", Static).update(title)
        self.fill("")
        self.query_one("#menu-filter", Input).focus()

    def fill(self, text: str) -> None:
        here, words = self.page.place, text.lower().split()
        listing = self.query_one(OptionList)
        listing.clear_options()
        recent = [line for line in self.page.recent if all(w in line.lower() for w in words)][:4]
        if recent:
            listing.add_option(Option(Text("RECENT", style=f"bold {self.page.role('muted')}"), disabled=True))
            for line in recent:
                listing.add_option(Option(Text.assemble("  ", (line, self.page.role("body"))), id=f"again:{line}"))
        for group in GROUPS:
            found = [c for c in COMMANDS if c.group == group and c.applies(here)
                     and all(w in f"{c.name} {c.summary}".lower() for w in words)]
            if not found:
                continue
            label = group.upper() + ("  · plugins" if group == "Orders" else "")
            listing.add_option(Option(Text(label, style=f"bold {self.page.role('muted')}"), disabled=True))
            for c in found:
                row = Text.assemble("  ", (f"{c.name:<16}", f"bold {self.page.role('emph')}"),
                                    (f"{c.key:<3}", f"bold {P['blue']}"), (c.summary, self.page.role("body")))
                if c.changes:
                    row.append("  changes", style=P["orange"])
                listing.add_option(Option(row, id=f"cmd:{c.name}"))
        first = next((i for i in range(listing.option_count) if not listing.get_option_at_index(i).disabled), None)
        if first is not None:
            listing.highlighted = first

    @on(Input.Changed, "#menu-filter")
    def filtered(self, event: Input.Changed) -> None:
        self.fill(event.value)

    @on(Input.Submitted, "#menu-filter")
    def chosen_from_filter(self) -> None:
        listing = self.query_one(OptionList)
        if listing.highlighted is not None:
            self.dismiss(listing.get_option_at_index(listing.highlighted).id)

    def on_key(self, event: Any) -> None:
        if event.key in ("up", "down") and self.focused is self.query_one("#menu-filter"):
            listing = self.query_one(OptionList)
            listing.action_cursor_down() if event.key == "down" else listing.action_cursor_up()
            event.stop()

    @on(OptionList.OptionHighlighted)
    def show_help(self, event: OptionList.OptionHighlighted) -> None:
        oid = event.option.id or ""
        text = Text()
        if oid.startswith("cmd:"):
            c = BY_NAME[oid[4:]]
            text.append(c.name + "\n\n", style=f"bold {self.page.role('emph')}")
            text.append(c.summary + "\n\n", style=self.page.role("body"))
            text.append("where  ", style=self.page.role("muted"))
            text.append(c.where + "\n", style=self.page.role("body"))
            if c.key:
                text.append("key    ", style=self.page.role("muted"))
                text.append(c.key + "\n", style=f"bold {P['blue']}")
            if c.fields:
                text.append("asks   ", style=self.page.role("muted"))
                text.append(", ".join(f.label for f in c.fields) + "\n", style=self.page.role("body"))
            if c.changes:
                protected = (env_of(self.page.place) or Node("", "", "")).protected
                text.append("\nChanges the cluster." + (" This environment is protected: you'll type its name."
                                                         if protected else ""), style=P["orange"])
            if c.note:
                text.append("\n\n" + c.note, style=self.page.role("muted"))
        elif oid.startswith("again:"):
            text.append("Run again\n\n", style=f"bold {self.page.role('emph')}")
            text.append(oid[6:], style=self.page.role("body"))
        self.query_one("#menu-help", Static).update(text)

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def action_dismiss_none(self) -> None:
        self.dismiss(None)


class FormScreen(ModalScreen[dict[str, Any] | None]):
    """A command's input, built from its parameters: no syntax to remember."""

    BINDINGS = [Binding("escape", "cancel", "cancel"), Binding("ctrl+s", "submit", "run")]

    def __init__(self, page: BcomeApp, cmd: Cmd) -> None:
        super().__init__()
        self.page, self.cmd = page, cmd

    def compose(self) -> ComposeResult:
        env = env_of(self.page.place)
        with Vertical(id="form", classes="protected" if self.cmd.changes and env and env.protected else ""):
            yield Static(Text.assemble((self.cmd.name, f"bold {self.page.role('emph')}"), "   ",
                                       (self.page.place.path, self.page.role("muted"))))
            yield Static(Text(self.cmd.summary, style=self.page.role("body")), classes="form-summary")
            for f in self.cmd.fields:
                yield Static(Text(f.label, style=self.page.role("muted")), classes="form-label")
                if f.kind == "choice":
                    yield Select([(c, c) for c in f.choices], value=f.default or f.choices[0], allow_blank=False,
                                 id=f"f-{f.name}")
                elif f.kind == "flag":
                    yield Switch(value=False, id=f"f-{f.name}")
                else:
                    yield Input(value=f.default, id=f"f-{f.name}")
            yield Static(Text("enter or ctrl+s runs · esc cancels", style=self.page.role("muted")), id="form-keys")

    def on_mount(self) -> None:
        first = self.query("Input, Select, Switch").first()
        first.focus()

    def on_input_submitted(self) -> None:
        self.action_submit()

    def action_submit(self) -> None:
        values: dict[str, Any] = {}
        for f in self.cmd.fields:
            widget = self.query_one(f"#f-{f.name}")
            values[f.name] = widget.value  # type: ignore[attr-defined]
        self.dismiss(values)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    """A change in a protected environment: type its name. Native, red, and nothing happens on esc."""

    BINDINGS = [Binding("escape", "no", "cancel")]

    def __init__(self, page: BcomeApp, env: str, action: str) -> None:
        super().__init__()
        self.page, self.env, self.action_text = page, env, action

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Static(Text(f"PROTECTED · {self.env}", style=f"bold {P['red']}"))
            yield Static(Text(self.action_text, style=f"bold {self.page.role('emph')}"))
            yield Static(Text(f"Type {self.env} to go ahead. esc changes nothing.", style=self.page.role("muted")))
            yield Input(placeholder=self.env, id="confirm-name")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() == self.env)

    def action_no(self) -> None:
        self.dismiss(False)


class AskScreen(ModalScreen[bool]):
    """A plain yes/no, for leaving with things running."""

    BINDINGS = [Binding("escape", "no", "no"), Binding("y", "yes", "yes"), Binding("enter", "yes", "yes")]

    def __init__(self, page: BcomeApp, title: str, body: str) -> None:
        super().__init__()
        self.page, self.title_text, self.body = page, title, body

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Static(Text(self.title_text, style=f"bold {self.page.role('emph')}"))
            yield Static(Text(self.body, style=self.page.role("body")))
            yield Static(Text("enter leaves · esc stays", style=self.page.role("muted")))

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class GotoScreen(ModalScreen[tuple[str, list[str]] | None]):
    """Go anywhere: part of a name, or a path. Replaces cd, go and find (D61)."""

    BINDINGS = [Binding("escape", "cancel", "close"), Binding("ctrl+a", "select_all", "select all shown")]

    def __init__(self, page: BcomeApp) -> None:
        super().__init__()
        self.page = page
        self.shown: list[Node] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="goto"):
            yield Static(Text("GO TO", style=f"bold {self.page.role('muted')}"))
            yield Input(placeholder="checkout · prod pay · /demo-staging/shop · ↑↓ · enter goes · ctrl+a selects all",
                        id="goto-input")
            yield OptionList(id="goto-list")

    def on_mount(self) -> None:
        self.fill("")
        self.query_one(Input).focus()

    def fill(self, text: str) -> None:
        words = text.lower().split()
        nodes = [n for n in self.page.root.walk() if n.kind not in ("root",)]
        if words:
            nodes = [n for n in nodes if all(w in n.path.lower() for w in words)]
            nodes.sort(key=lambda n: (not n.name.lower().startswith(words[-1]), n.path.count("/"), n.path))
        else:
            nodes = [self.page.root.chain()[0], *[n for n in self.page.history[::-1] if n is not self.page.place]][:12]
            nodes = [n for n in nodes if n.kind != "root"]
        self.shown = nodes[:40]
        listing = self.query_one(OptionList)
        listing.clear_options()
        if not words and self.shown:
            listing.add_option(Option(Text("RECENT PLACES", style=f"bold {self.page.role('muted')}"), disabled=True))
        for i, n in enumerate(self.shown):
            row = Text.assemble((f"{GLYPH[n.health]} ", ACCENT.get(n.health, self.page.role("muted"))),
                                (n.path, self.page.role("emph")), (f"   {WORD.get(n.kind, n.kind)}", self.page.role("muted")))
            listing.add_option(Option(row, id=str(i)))
        if words and len(nodes) > 40:
            listing.add_option(Option(Text(f"… {len(nodes) - 40} more: type more", style=self.page.role("muted")),
                                      disabled=True))
        first = next((i for i in range(listing.option_count) if not listing.get_option_at_index(i).disabled), None)
        if first is not None:
            listing.highlighted = first

    @on(Input.Changed)
    def changed(self, event: Input.Changed) -> None:
        self.fill(event.value)

    def on_key(self, event: Any) -> None:
        if event.key in ("up", "down"):
            listing = self.query_one(OptionList)
            listing.action_cursor_down() if event.key == "down" else listing.action_cursor_up()
            event.stop()

    @on(Input.Submitted)
    def submitted(self) -> None:
        listing = self.query_one(OptionList)
        if listing.highlighted is not None and listing.get_option_at_index(listing.highlighted).id is not None:
            self.dismiss(("go", [self.shown[int(listing.get_option_at_index(listing.highlighted).id)].path]))

    @on(OptionList.OptionSelected)
    def picked(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(("go", [self.shown[int(event.option.id)].path]))

    def action_select_all(self) -> None:
        self.dismiss(("select", [n.path for n in self.shown]))

    def action_cancel(self) -> None:
        self.dismiss(None)


class KeysScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,question_mark,q", "close", "close")]

    def __init__(self, page: BcomeApp) -> None:
        super().__init__()
        self.page = page

    def compose(self) -> ComposeResult:
        t = Text("KEYS\n\n", style=f"bold {self.page.role('muted')}")
        rows = [("space", "the menu: every command that works here"), ("/", "go to anywhere"),
                ("enter", "go in"), ("esc", "go up"), ("-", "back"), ("m", "select the highlighted row"),
                (":", "type a command"), ("tab", "between the place and the work area"),
                ("ctrl+w", "close the work area's tab"), ("p", "pause logs"), ("c / j", "copy a block as text / JSON"),
                ("a", "run a block again"), ("t", "light or dark"), ("q", "leave")]
        rows += [(c.key, c.name) for c in COMMANDS if c.key and c.key not in ("/", "?", "q")]
        for key, words in rows:
            t.append(f"{key:<8}", style=f"bold {P['blue']}")
            t.append(words + "\n", style=self.page.role("body"))
        with Vertical(id="keys-box"):
            yield Static(t)

    def action_close(self) -> None:
        self.dismiss(None)


# ─── The work area's pieces ─────────────────────────────────────────────────────────────

@dataclass
class Block:
    """One command run: what, where, when, how it went, and what it gave (text to copy, data for JSON)."""

    line: str
    where: str
    when: str
    ok: bool
    body: Text
    data: Any = None
    rows: list[tuple[Node, Text, Text]] = field(default_factory=list)  # findings that go somewhere


class BlockView(Vertical):
    can_focus = True

    def __init__(self, page: BcomeApp, block: Block) -> None:
        super().__init__(classes="block")
        self.page, self.block = page, block

    def compose(self) -> ComposeResult:
        b = self.block
        head = Text.assemble(("❯ ", P["green"] if b.ok else P["red"]), (b.line, f"bold {self.page.role('emph')}"),
                             (f"   {b.where} · {b.when}   ", self.page.role("muted")))
        for label, action in (("again", "again"), ("copy", "copy"), ("json", "json")):
            head.append(f"[{label}]", style=Style(color=P["blue"], meta={"@click": f"screen.block_{action}({id(self)})"}))
            head.append(" ")
        yield Static(head, classes="block-head")
        if b.rows:
            table = DataTable(cursor_type="row", classes="block-table")
            table.add_columns("", "PATH", "WHAT")
            for node, glyph, what in b.rows:
                table.add_row(glyph, Text(node.path, style=self.page.role("emph")), what, key=node.path)
            yield table
        else:
            yield Static(b.body, classes="block-body")


class Console(Vertical):
    """A console tab: a prompt scoped to where you are, its own history (D61). kubectl, Helm or a plugin's CLI."""

    def __init__(self, page: BcomeApp, kind: str, fixed: Node | None, pane_id: str) -> None:
        super().__init__(classes="console")
        self.page, self.kind, self.fixed, self.pane_id = page, kind, fixed, pane_id
        self.history: list[str] = []
        self.at = 0

    def compose(self) -> ComposeResult:
        yield Static(classes="console-scope")
        yield RichLog(wrap=False, markup=False, highlight=False, classes="console-out")
        yield Input(placeholder=self.placeholder(), classes="console-line")

    def placeholder(self) -> str:
        return {"kubectl": "get pods · get deploy · describe deploy/checkout · ↑↓ history",
                "helm": "list · history checkout · ↑↓ history",
                "psql": "select * from orders limit 3 · \\dt · ↑↓ history"}[self.kind]

    def scope(self) -> Node:
        return self.fixed or self.page.place

    def on_mount(self) -> None:
        self.redraw_scope()

    def redraw_scope(self) -> None:
        here = self.scope()
        env, ns = env_of(here), ns_of(here)
        t = Text(self.kind.upper() + "  ", style=f"bold {self.page.role('muted')}")
        if env is None:
            t.append("no environment here: go into one", style=P["yellow"])
        else:
            t.append(f"{env.name}" + (f" · namespace {ns.name}" if ns else " · no namespace"), style=self.page.role("emph"))
            if self.fixed is not None:
                t.append("   stays where it was opened", style=self.page.role("muted"))
            else:
                t.append("   follows you", style=self.page.role("muted"))
            if env.protected:
                t.append("   PROTECTED: changes ask for the name", style=f"bold {P['red']}")
        self.query_one(".console-scope", Static).update(t)

    @on(Input.Submitted)
    def submitted(self, event: Input.Submitted) -> None:
        line = event.value.strip()
        event.input.value = ""
        if not line:
            return
        self.history.append(line)
        self.at = len(self.history)
        out = self.query_one(RichLog)
        out.write(Text.assemble(("❯ ", P["green"]), (line, f"bold {self.page.role('emph')}")))
        for row in self.answer(line):
            out.write(row)
        out.write(Text(""))

    def on_key(self, event: Any) -> None:
        line = self.query_one(".console-line", Input)
        if self.page.focused is not line or event.key not in ("up", "down"):
            return
        if event.key == "up" and self.at > 0:
            self.at -= 1
        elif event.key == "down" and self.at < len(self.history):
            self.at += 1
        line.value = self.history[self.at] if self.at < len(self.history) else ""
        line.cursor_position = len(line.value)
        event.stop()

    def answer(self, line: str) -> list[Text]:
        here, words = self.scope(), line.split()
        muted = self.page.role("muted")
        if self.kind == "psql":
            if line.startswith("\\dt"):
                return [Text(" orders | order_items | customers", style=self.page.role("body"))]
            return [Text(" id     | item    | status   | total", style=f"bold {muted}"),
                    Text(" 10442  | SKU123  | paid     | 42.00"), Text(" 10443  | SKU981  | shipped  | 18.50"),
                    Text(" 10444  | SKU123  | pending  | 42.00"), Text("(3 rows)", style=muted)]
        ns = ns_of(here)
        if self.kind == "helm":
            apps = [a for a in (ns.children if ns else [])]
            return [Text("NAME          REVISION  STATUS    CHART", style=f"bold {muted}")] + [
                Text(f"{a.name:<14}{random.randint(3, 40):<10}deployed  {a.name}-1.4.2") for a in apps]
        if words[:2] == ["get", "pods"] and ns:
            rows = [Text("NAME                                READY   STATUS              RESTARTS", style=f"bold {muted}")]
            for p in pods_of(ns):
                rows.append(Text(f"{p.name:<36}{'1/1' if p.health != BAD else '0/1'}     "
                                 f"{p.word:<20}{p.restarts}", style=ACCENT[BAD] if p.health == BAD else ""))
            return rows
        if words[:2] == ["get", "deploy"] and ns:
            return [Text("NAME            READY   IMAGE", style=f"bold {muted}")] + [
                Text(f"{d.name:<16}{d.word.split()[0] if d.word else '':<8}{dict(d.facts).get('image', '')}")
                for d in ns.walk() if d.kind == "deploy"]
        return [Text(f"(mock) kubectl {line}" + (f" -n {ns.name}" if ns else ""), style=muted)]


# ─── The app ─────────────────────────────────────────────────────────────────────────────

CSS = """
Screen { color: $body; }
#top { height: 1; padding: 0 1; background: $raised; }
#top.protected { background: $error; color: $page; }
#main { height: 1fr; }
#place-col { width: 1fr; }
#work-col { width: 58%; display: none; border-left: tall $raised; }
#work-col.shown { display: block; }
#place-card { height: auto; padding: 1 2; background: $raised; margin: 1 1 0 1; }
#place-card.protected { border-left: thick $error; }
#place-tabs { height: 1fr; margin: 0 1; }
#below-title { height: 1; color: $muted; padding: 0 1; }
DataTable { background: $page; }
#cmdline { display: none; margin: 0 1; border: tall $border; }
#cmdline.shown { display: block; }
#foot { height: 1; padding: 0 1; color: $muted; }
.block { height: auto; margin: 0 0 1 0; }
.block:focus .block-head { background: $raised; }
.block-head { height: 1; }
.block-body { height: auto; padding: 0 2; }
.block-table { height: auto; max-height: 14; margin: 0 2; }
#blocks { height: 1fr; padding: 0 1; }
.console { height: 1fr; }
.console-scope { height: 1; background: $raised; padding: 0 1; }
.console-out { height: 1fr; padding: 0 1; }
.console-line { border: tall $border-blurred; }
.console-line:focus { border: tall $border; }
.logs-title { height: 1; background: $raised; padding: 0 1; }
MenuScreen, FormScreen, ConfirmScreen, AskScreen, GotoScreen, KeysScreen { align: center middle; }
#menu { width: 120; height: 36; background: $raised; border: tall $border; padding: 0 1; }
#menu-body { height: 1fr; }
#menu-list { width: 66%; background: $raised; border: none; }
#menu-help { width: 34%; padding: 1 2; }
#form, #confirm, #keys-box { width: 70; height: auto; background: $raised; border: tall $border; padding: 1 2; }
#form.protected, #confirm { border: tall $error; }
.form-label { margin-top: 1; }
#form-keys { margin-top: 1; }
#goto { width: 100; height: 30; background: $raised; border: tall $border; padding: 0 1; }
#goto-list { height: 1fr; background: $raised; border: none; }
"""


class BcomeApp(App[None]):
    CSS = CSS
    TITLE = "bcome (mock-up)"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = "#below"
    BINDINGS = [
        Binding("space", "menu", "menu"), Binding("slash", "goto", "go to"), Binding("escape", "up", "up"),
        Binding("minus", "back", "back"), Binding("colon", "cmdline", "command"), Binding("t", "theme", "light/dark"),
        Binding("ctrl+w", "close_tab", "close tab"), Binding("p", "pause", "pause logs"),
        Binding("tab", "switch_side", "place / work area", priority=False),
        *[Binding(c.key, f"key_cmd('{c.name}')", c.name) for c in COMMANDS
          if c.key and c.key not in ("/", "?")],
        Binding("question_mark", "key_cmd('keys')", "keys"),
    ]

    def __init__(self, start: str = "/") -> None:
        super().__init__()
        self.mode = "dark"
        for m in ("dark", "light"):
            self.register_theme(make_theme(m))
        self.theme = "bcome-dark"
        self.root = build_estate(random.Random(7))
        recompute(self.root)
        self.place = self.find(start) or self.root
        self.history: list[Node] = []
        self.selection: list[Node] = []
        self.recent: list[str] = []
        self.running: list[tuple[str, str, str]] = []  # (kind, what, pane id)
        self.expired = {"demo-staging"}  # an AWS session that has run out, to show logging in again
        self.tab_count = 0
        self.logs: dict[str, dict[str, Any]] = {}

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return dict(ROLES["dark"])

    def role(self, name: str) -> str:
        return ROLES[self.mode][name]

    def find(self, path: str) -> Node | None:
        return next((n for n in self.root.walk() if n.path == path.rstrip("/") or (path == "/" and n.kind == "root")),
                    None)

    # ── layout ──
    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="main"):
            with Vertical(id="place-col"):
                yield Static(id="place-card")
                with TabbedContent(id="place-tabs"):
                    with TabPane("Below", id="t-below"):
                        yield Static(id="below-title")
                        yield DataTable(id="below", cursor_type="row")
                    with TabPane("Tree", id="t-tree"):
                        yield Tree("here", id="tree")
                    with TabPane("Health", id="t-health"):
                        yield DataTable(id="health", cursor_type="row")
                    with TabPane("YAML", id="t-yaml"):
                        with VerticalScroll():
                            yield Static(id="yaml")
                    with TabPane("Describe", id="t-describe"):
                        with VerticalScroll():
                            yield Static(id="describe")
                    with TabPane("Events", id="t-events"):
                        yield Static(id="events")
            with Vertical(id="work-col"):
                with TabbedContent(id="work"):
                    with TabPane("Output", id="w-output"):
                        yield VerticalScroll(id="blocks")
        yield Input(placeholder="a command, as in the CLI: restart · scale 3 · logs · query /*/shop/deploy/*",
                    id="cmdline")
        yield Static(id="foot")

    def on_mount(self) -> None:
        below = self.query_one("#below", DataTable)
        below.add_columns("", "NAME", "STATUS", "INFO")
        self.query_one("#health", DataTable).add_columns("", "PATH", "WHAT")
        self.set_interval(0.7, self.tick_logs)
        self.go(self.place, record=False)

    # ── where you are ──
    def go(self, node: Node, record: bool = True) -> None:
        came = self.place
        if record and node is not came:
            self.history.append(came)
        self.place = node
        self.draw_top()
        self.draw_card()
        self.draw_below(select=came if came.parent is node else None)
        self.draw_tabs()
        self.draw_foot()
        for console in self.query(Console):
            console.redraw_scope()

    def draw_top(self) -> None:
        env = env_of(self.place)
        top = self.query_one("#top", Static)
        protected = bool(env and env.protected)
        top.set_class(protected, "protected")
        base = Style(bold=True) if protected else Style(color=self.role("emph"))
        t = Text()
        for n in self.place.chain():
            if n.kind == "root":
                t.append("bcome ", style=base + Style(meta={"@click": "app.goto_path('/')"}))
                continue
            t.append("› ", style=base if protected else Style(color=self.role("muted")))
            t.append(n.label, style=base + Style(meta={"@click": f"app.goto_path({n.path!r})"}))
            t.append(" ")
        if protected:
            t.append("  PROTECTED", style="bold")
        right = Text()
        if self.selection:
            right.append(f"  ◉ {len(self.selection)} selected ", style=Style(bold=True, color=P["magenta"]))
            right.append("× ", style=Style(color=P["magenta"], meta={"@click": "app.clear_selection"}))
        if self.running:
            right.append(f"  ⇄ {len(self.running)} running ", style=Style(color=P["cyan"],
                                                                          meta={"@click": "app.show_running"}))
        right.append("  ☰ menu", style=Style(color=P["blue"], meta={"@click": "app.menu"}))
        pad = max(1, self.size.width - t.cell_len - right.cell_len - 2)
        t.append(" " * pad)
        t.append_text(right)
        top.update(t)

    def draw_card(self) -> None:
        n, card = self.place, self.query_one("#place-card", Static)
        env = env_of(n)
        card.set_class(bool(env and env.protected), "protected")
        t = Text.assemble((n.name if n.kind != "root" else "your estate", f"bold {self.role('emph')}"), "   ",
                          (WORD.get(n.kind, n.kind), self.role("muted")), "   ")
        t.append_text(health_text(n))
        facts = n.facts or ([("environments", str(len(n.children)))] if n.kind == "root" else [])
        if facts:
            width = max(len(k) for k, _ in facts) + 2
            t.append("\n")
            for k, v in facts[:5]:
                t.append(f"\n{k:<{width}}", style=self.role("muted"))
                t.append(v, style=self.role("body"))
        card.update(t)

    def draw_below(self, select: Node | None = None) -> None:
        table, title = self.query_one("#below", DataTable), self.query_one("#below-title", Static)
        table.clear()
        env = env_of(self.place)
        if env is not None and env.name in self.expired and self.place.kind != "env":
            title.update(Text.assemble(("✗ Your AWS session for demo-staging has expired.  ", P["red"]),
                                       ("[Log in]", Style(bold=True, color=P["blue"], meta={"@click": "app.login"}))))
            return
        kids = self.place.children
        if not kids:
            title.update(Text("NOTHING BELOW · the menu (space) has what you can do here", style=self.role("muted")))
            return
        bad = sum(1 for k in kids if k.health == BAD)
        warn = sum(1 for k in kids if k.health == WARN)
        t = Text(f"BELOW · {len(kids)}", style=f"bold {self.role('muted')}")
        if bad:
            t.append(f"   ✗ {bad} broken", style=P["red"])
        if warn:
            t.append(f"   ! {warn} degraded", style=P["yellow"])
        t.append("   updated 2s ago", style=self.role("muted"))
        title.update(t)
        for k in kids:
            mark = Text("◉", style=P["magenta"]) if k in self.selection else Text(" ")
            name = Text(k.label, style=self.role("emph"))
            if k.children:
                name.append(" ›", style=self.role("muted"))
            table.add_row(mark, name, health_text(k), Text(k.info, style=self.role("muted")), key=k.path)
        if select is not None and select in kids:
            table.move_cursor(row=kids.index(select))

    def draw_tabs(self) -> None:
        """The place's own tabs: a list, a tree and its health for places; the object's views for resources."""
        n, tabs = self.place, self.query_one("#place-tabs", TabbedContent)
        resource = n.kind in RESOURCES
        for tid, show in (("t-tree", not resource), ("t-health", not resource and n.kind != "root"),
                          ("t-yaml", resource), ("t-describe", resource), ("t-events", resource)):
            (tabs.show_tab if show else tabs.hide_tab)(tid)
        if tabs.active not in ("t-below",) and not ((tabs.active in ("t-yaml", "t-describe", "t-events")) == resource):
            tabs.active = "t-below"
        tree = self.query_one("#tree", Tree)
        tree.clear()
        tree.root.set_label(Text(n.path, style=self.role("emph")))

        def add(parent: Any, node: Node, depth: int) -> None:
            for c in node.children:
                label = Text.assemble((GLYPH[c.health] + " ", ACCENT.get(c.health, self.role("muted"))), c.label)
                branch = parent.add(label, data=c.path, expand=depth < 1)
                if depth < 3:
                    add(branch, c, depth + 1)
        add(tree.root, n, 0)
        tree.root.expand()
        health = self.query_one("#health", DataTable)
        health.clear()
        for p in problems(n):
            health.add_row(Text(GLYPH[p.health], style=ACCENT[p.health]), Text(p.path, style=self.role("emph")),
                           Text(f"{p.word} · {p.info}", style=self.role("body")), key=p.path)
        if resource:
            self.query_one("#yaml", Static).update(Text(fake_yaml(n), style=self.role("body")))
            self.query_one("#describe", Static).update(Text(fake_describe(n), style=self.role("body")))
            self.query_one("#events", Static).update(Text(fake_events(n), style=self.role("body")))

    def draw_foot(self) -> None:
        here = [c for c in COMMANDS if c.key and c.applies(self.place) and c.key not in ("/", "?", "q", "m", "r")][:6]
        t = Text()
        for key, words in (("space", "menu"), ("/", "go to"), ("enter", "in"), ("esc", "up"), ("-", "back")):
            t.append(key, style=f"bold {P['blue']}")
            t.append(f" {words}  ", style=self.role("muted"))
        t.append(" │  ", style=self.role("muted"))
        for c in here:
            t.append(c.key, style=f"bold {P['blue']}")
            t.append(f" {c.name}  ", style=self.role("muted"))
        t.append(" │  ", style=self.role("muted"))
        t.append("?", style=f"bold {P['blue']}")
        t.append(" keys  ", style=self.role("muted"))
        self.query_one("#foot", Static).update(t)

    # ── moving ──
    @on(DataTable.RowSelected, "#below")
    def row_entered(self, event: DataTable.RowSelected) -> None:
        node = self.find(str(event.row_key.value))
        if node is not None:
            self.go(node)

    @on(DataTable.RowSelected, "#health")
    def health_entered(self, event: DataTable.RowSelected) -> None:
        node = self.find(str(event.row_key.value))
        if node is not None:
            self.go(node)

    @on(DataTable.RowSelected, ".block-table")
    def finding_entered(self, event: DataTable.RowSelected) -> None:
        node = self.find(str(event.row_key.value))
        if node is not None:
            self.go(node)

    @on(Tree.NodeSelected)
    def tree_entered(self, event: Tree.NodeSelected) -> None:
        if event.node.data:
            node = self.find(event.node.data)
            if node is not None:
                self.go(node)

    def action_up(self) -> None:
        if self.place.parent is not None:
            self.go(self.place.parent)

    def action_back(self) -> None:
        if self.history:
            self.go(self.history.pop(), record=False)

    def action_goto_path(self, path: str) -> None:
        node = self.find(path)
        if node is not None:
            self.go(node)

    def action_goto(self) -> None:
        def done(result: tuple[str, list[str]] | None) -> None:
            if not result:
                return
            what, paths = result
            nodes = [n for n in (self.find(p) for p in paths) if n is not None]
            if what == "go" and nodes:
                self.go(nodes[0])
            elif what == "select":
                self.selection = nodes
                self.draw_top()
                self.draw_below()
                self.notify(f"{len(nodes)} selected: commands now act on them. × at the top clears.")
        self.push_screen(GotoScreen(self), done)

    def highlighted(self) -> Node | None:
        table = self.query_one("#below", DataTable)
        if not self.place.children or table.row_count == 0:
            return None
        return self.place.children[min(table.cursor_row, len(self.place.children) - 1)]

    def action_mark(self) -> None:
        node = self.highlighted()
        if node is None:
            return
        if node in self.selection:
            self.selection.remove(node)
        else:
            self.selection.append(node)
        row = self.query_one("#below", DataTable).cursor_row
        self.draw_top()
        self.draw_below()
        self.query_one("#below", DataTable).move_cursor(row=min(row + 1, len(self.place.children) - 1))

    def action_clear_selection(self) -> None:
        self.selection = []
        self.draw_top()
        self.draw_below()

    # ── the menu and commands ──
    def action_menu(self) -> None:
        def done(choice: str | None) -> None:
            if not choice:
                return
            if choice.startswith("again:"):
                self.run_cmdline(choice[6:])
            else:
                self.invoke(BY_NAME[choice[4:]])
        self.push_screen(MenuScreen(self), done)

    def action_key_cmd(self, name: str) -> None:
        cmd = BY_NAME[name]
        if cmd.applies(self.place):
            self.invoke(cmd)
        else:
            self.notify(f"{cmd.name} works at {cmd.where}; not here.", severity="warning")

    def invoke(self, cmd: Cmd, values: dict[str, Any] | None = None) -> None:
        """Ask for what the command needs, confirm a protected change, then run it."""
        if cmd.fields and values is None:
            self.push_screen(FormScreen(self, cmd), lambda v: v is not None and self.invoke(cmd, v))
            return
        values = values or {}
        targets = self.selection or [self.place]
        env = env_of(self.place)
        if cmd.changes and any((env_of(t) or Node("", "", "")).protected for t in targets):
            envs = sorted({env_of(t).name for t in targets if env_of(t) and env_of(t).protected})  # type: ignore[union-attr]
            what = f"{cmd.name} on {len(targets)} selected" if self.selection else f"{cmd.name} {self.place.label}"

            def confirmed(yes: bool) -> None:
                if yes:
                    self.run_cmd(cmd, values, targets)
                else:
                    self.add_block(Block(cmd.name, self.place.path, time.strftime("%H:%M"), False,
                                         Text("Not confirmed: nothing was changed.", style=self.role("muted"))))
            self.push_screen(ConfirmScreen(self, envs[0], what), confirmed)
            return
        del env
        self.run_cmd(cmd, values, targets)

    def run_cmd(self, cmd: Cmd, values: dict[str, Any], targets: list[Node]) -> None:
        line = " ".join([cmd.name, *[f"{k}={v}" for k, v in values.items() if v not in ("", False)]])
        if cmd.handler not in ("keys", "leave", "goto", "mark", "clear_selection", "menu"):
            self.recent = [line, *[r for r in self.recent if r != line]][:8]
        getattr(self, f"cmd_{cmd.handler}")(values, targets, line)

    def action_cmdline(self) -> None:
        box = self.query_one("#cmdline", Input)
        box.add_class("shown")
        box.focus()

    @on(Input.Submitted, "#cmdline")
    def cmdline_submitted(self, event: Input.Submitted) -> None:
        event.input.remove_class("shown")
        event.input.value = ""
        self.query_one("#below", DataTable).focus()
        if event.value.strip():
            self.run_cmdline(event.value.strip())

    def run_cmdline(self, line: str) -> None:
        words = line.split()
        name = next((c.name for c in sorted(COMMANDS, key=lambda c: -len(c.name))
                     if line == c.name or line.startswith(c.name + " ")), words[0])
        cmd = BY_NAME.get(name)
        if cmd is None:
            self.notify(f"No command '{words[0]}'. space opens the menu.", severity="error")
            return
        if not cmd.applies(self.place):
            self.notify(f"{cmd.name} works at {cmd.where}; not here.", severity="warning")
            return
        rest = line[len(name):].split()
        values = {f.name: f.default for f in cmd.fields}
        for i, word in enumerate(rest):
            if "=" in word:
                k, v = word.split("=", 1)
                values[k] = v
            elif i < len(cmd.fields):
                values[cmd.fields[i].name] = word
        self.invoke(cmd, values if cmd.fields else None)

    # ── the work area ──
    def show_work(self, pane: str | None = None) -> None:
        self.query_one("#work-col").add_class("shown")
        if pane:
            self.query_one("#work", TabbedContent).active = pane

    def add_block(self, block: Block) -> None:
        self.show_work("w-output")
        view = BlockView(self, block)
        blocks = self.query_one("#blocks", VerticalScroll)
        blocks.mount(view)
        blocks.scroll_end(animate=False)
        view.focus()

    def add_tab(self, title: str, widget: Any, kind: str, what: str) -> str:
        self.tab_count += 1
        pid = f"w-{kind}-{self.tab_count}"
        self.query_one("#work", TabbedContent).add_pane(TabPane(title, widget, id=pid))
        self.running.append((kind, what, pid))
        self.show_work()
        self.call_after_refresh(lambda: setattr(self.query_one("#work", TabbedContent), "active", pid))
        self.draw_top()
        return pid

    def action_close_tab(self) -> None:
        work = self.query_one("#work", TabbedContent)
        if not self.query_one("#work-col").has_class("shown"):
            return
        active = work.active
        if active == "w-output":
            self.query_one("#work-col").remove_class("shown")
            self.query_one("#below", DataTable).focus()
            return
        work.remove_pane(active)
        self.running = [r for r in self.running if r[2] != active]
        self.logs.pop(active, None)
        self.draw_top()

    def action_show_running(self) -> None:
        lines = Text()
        for kind, what, _ in self.running:
            lines.append(f"{kind:<10}", style=f"bold {P['cyan']}")
            lines.append(what + "\n", style=self.role("body"))
        lines.append("\nEach is a tab of the work area: ctrl+w on its tab stops and closes it.", style=self.role("muted"))
        self.add_block(Block("running", "/", time.strftime("%H:%M"), True, lines,
                             data=[{"kind": k, "what": w} for k, w, _ in self.running]))

    def action_switch_side(self) -> None:
        if self.query_one("#work-col").has_class("shown") and self.focused and \
                self.query_one("#place-col") in self.focused.ancestors_with_self:
            target = self.query("#work .block, #work .console-line").last(None)
            if target is not None:
                target.focus()
                return
        self.query_one("#below", DataTable).focus()

    def action_pause(self) -> None:
        pid = self.query_one("#work", TabbedContent).active
        if pid in self.logs:
            self.logs[pid]["paused"] = not self.logs[pid]["paused"]
            if not self.logs[pid]["paused"]:
                log = self.query_one(f"#{pid} RichLog", RichLog)
                for line in self.logs[pid]["held"]:
                    log.write(line)
                self.logs[pid]["held"] = []
            self.draw_logs_title(pid)

    def tick_logs(self) -> None:
        for pid, state in self.logs.items():
            pods = state["pods"]
            pod = random.choice(pods)
            colour = [P["cyan"], P["green"], P["blue"], P["magenta"], P["yellow"]][pods.index(pod) % 5]
            line = Text.assemble((pod.name[-16:].ljust(17), colour), ("│ ", self.role("muted")),
                                 random.choice(["GET /health 200 2ms", "order 10442 paid", "cache hit sku=SKU123",
                                                "GET /cart 200 14ms", "slow query 812ms", "POST /checkout 201 88ms"]))
            if state["paused"]:
                state["held"].append(line)
                self.draw_logs_title(pid)
            else:
                try:
                    self.query_one(f"#{pid} RichLog", RichLog).write(line)
                except Exception:
                    pass

    def draw_logs_title(self, pid: str) -> None:
        state = self.logs[pid]
        t = Text.assemble(("LOGS  ", f"bold {self.role('muted')}"), (state["where"], self.role("emph")),
                          (f" · {len(state['pods'])} pods", self.role("muted")))
        if state["paused"]:
            t.append("   paused", style=P["yellow"])
            if state["held"]:
                t.append(f" · ↓ {len(state['held'])} new", style=f"bold {P['yellow']}")
            t.append("   p resumes · ctrl+w stops", style=self.role("muted"))
        else:
            t.append("   following", style=P["green"])
            t.append("   p pauses · ctrl+w stops", style=self.role("muted"))
        self.query_one(f"#{pid} .logs-title", Static).update(t)

    # ── handlers ──
    def stamp(self) -> str:
        return time.strftime("%H:%M:%S")

    def where(self, targets: list[Node]) -> str:
        return self.place.path if targets == [self.place] else f"{len(targets)} selected"

    def cmd_goto(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.action_goto()

    def cmd_mark(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.action_mark()

    def cmd_clear_selection(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.action_clear_selection()

    def cmd_status(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        rows = [(p, Text(GLYPH[p.health], style=ACCENT[p.health]), Text(f"{p.word} · {p.info}")) for t in targets
                for p in problems(t)]
        body = Text("Nothing wrong here." if not rows else "", style=P["green"])
        self.add_block(Block(line, self.where(targets), self.stamp(), True, body,
                             data=[{"path": p.path, "health": p.health, "what": p.word} for p, _, _ in rows],
                             rows=rows))

    def cmd_explain(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        found = problems(self.place)
        if not found:
            self.add_block(Block(line, self.place.path, self.stamp(), True, Text("Nothing to explain: healthy.",
                                                                               style=P["green"])))
            return
        p = found[0]
        t = Text.assemble((f"{GLYPH[p.health]} {p.path}\n", ACCENT[p.health]), (f"{p.word}: {p.info}\n\n", "bold"))
        t.append("Events\n", style=self.role("muted"))
        t.append("  14m  Warning  Failed     Failed to pull image: tag not found\n  13m  Normal   BackOff    "
                 "Back-off pulling image\n\n", style=self.role("body"))
        t.append("Likely cause: the image tag was never pushed.\n", style=self.role("body"))
        t.append("[go there] ", style=Style(color=P["blue"], meta={"@click": f"app.goto_path({p.path!r})"}))
        t.append("[logs]", style=Style(color=P["blue"], meta={"@click": "app.key_cmd('logs')"}))
        self.add_block(Block(line, self.place.path, self.stamp(), True, t, data={"path": p.path, "reason": p.word}))

    def cmd_describe(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.query_one("#place-tabs", TabbedContent).active = "t-describe"

    def cmd_yaml(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.query_one("#place-tabs", TabbedContent).active = "t-yaml"

    def cmd_query(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        pattern = values.get("pattern", "/*/shop/deploy/*").split("/")
        found = [n for n in self.root.walk() if n.kind == "deploy" and len(n.path.split("/")) == len(pattern)
                 and all(p in ("*", q) for p, q in zip(pattern, n.path.split("/")))]
        t = Text(f"{'PATH':<40}{'STATUS':<22}IMAGE\n", style=f"bold {self.role('muted')}")
        for n in found:
            t.append(f"{n.path:<40}", style=self.role("emph"))
            t.append(f"{n.word:<22}", style=ACCENT.get(n.health, ""))
            t.append(dict(n.facts).get("image", "") + "\n")
        self.add_block(Block(line, "everywhere", self.stamp(), True, t,
                             data=[{"path": n.path, "status": n.word, "image": dict(n.facts).get("image")} for n in found]))

    def cmd_logs(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        pods = [p for t in targets for p in pods_of(t)][:8]
        body = Vertical(Static(classes="logs-title"), RichLog(wrap=False, markup=False, highlight=False))
        pid = self.add_tab(f"logs {self.place.name}", body, "logs", f"logs at {self.where(targets)}")
        self.logs[pid] = {"pods": pods, "paused": False, "held": [], "where": self.where(targets)}
        self.call_after_refresh(lambda: self.draw_logs_title(pid))

    def cmd_shell(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        pod = self.place if self.place.kind == "po" else (pods_of(self.place) or [self.place])[0]
        self.terminal_tab(f"sh {pod.name[-12:]}", f"kubectl exec -it {pod.name} -- /bin/sh", "/ $ ")

    def terminal_tab(self, title: str, argv: str, prompt: str) -> None:
        out = RichLog(wrap=True, markup=False, highlight=False)
        out.write(Text("EMBEDDED TERMINAL (mock): the real program runs here, in this tab, with its own keys.",
                       style=f"bold {self.role('muted')}"))
        out.write(Text(f"$ {argv}", style=self.role("muted")))
        out.write(Text(prompt, style=self.role("body")))
        self.add_tab(title, out, "terminal", argv)

    def cmd_tunnel(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        local, _, remote = str(values.get("ports", "9000:8080")).partition(":")
        t = Text.assemble(("● ", P["green"]), (f"localhost:{local}", f"bold {self.role('emph')}"),
                          (f" → {self.place.label}:{remote or local}\n", self.role("body")),
                          ("[copy address] ", Style(color=P["blue"], meta={"@click": f"app.copy('localhost:{local}')"})),
                          ("[stop]", Style(color=P["blue"], meta={"@click": "app.show_running"})))
        self.running.append(("tunnel", f"localhost:{local} → {self.place.path}:{remote or local}", ""))
        self.draw_top()
        self.add_block(Block(line, self.place.path, self.stamp(), True, t, data={"local": int(local or 0)}))

    def action_copy(self, text: str) -> None:
        self.copy_to_clipboard(text)
        self.notify(f"Copied {text}")

    def cmd_kubectl_console(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.console_tab("kubectl", None)

    def cmd_helm_console(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.console_tab("helm", None)

    def cmd_psql_console(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.console_tab("psql", self.place)

    def cmd_psql_terminal(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        env = env_of(self.place)
        self.terminal_tab("psql", f"psql -h orders.{env.name if env else ''}.internal -U app orders", "orders=> ")

    def console_tab(self, kind: str, fixed: Node | None) -> None:
        existing = [c for c in self.query(Console) if c.kind == kind and c.fixed is None and fixed is None]
        if existing:
            self.show_work(existing[0].pane_id)
            existing[0].query_one(".console-line", Input).focus()
            return
        pid_guess = f"w-console-{self.tab_count + 1}"
        console = Console(self, kind, fixed, pid_guess)
        self.add_tab(kind if fixed is None else f"{kind} {ns_of(fixed).name if ns_of(fixed) else ''}", console,
                     "console", f"{kind} console")
        self.call_after_refresh(lambda: console.query_one(".console-line", Input).focus())

    def cmd_restart(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        t = Text()
        for target in targets:
            t.append(f"deployment.apps/{target.name} restarted\n", style=self.role("body"))
        self.add_block(Block(line, self.where(targets), self.stamp(), True, t))

    def cmd_scale(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.add_block(Block(line, self.where(targets), self.stamp(), True,
                             Text(f"deployment.apps/{self.place.name} scaled to {values.get('replicas')}")))

    def cmd_trigger(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.add_block(Block(line, self.place.path, self.stamp(), True,
                             Text(f"job.batch/{self.place.name}-manual-{time.strftime('%H%M%S')} created")))

    def cmd_refresh(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        recompute(self.root)
        self.go(self.place, record=False)
        self.notify("Read again.")

    def cmd_login(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.action_login()

    def action_login(self) -> None:
        env = env_of(self.place)
        name = env.name if env else "demo-staging"
        out = RichLog(wrap=True, markup=False, highlight=False)
        for row in ("EMBEDDED TERMINAL (mock): aws sso login runs here; it opens your browser.",
                    f"$ aws sso login --profile {name}",
                    "Attempting to automatically open the SSO authorization page in your default browser.",
                    "Then enter the code:  QWER-TYUI"):
            out.write(Text(row, style=self.role("body")))
        pid = self.add_tab(f"log in {name}", out, "terminal", f"aws sso login ({name})")

        def finished() -> None:
            out.write(Text(f"✓ Logged in to {name}. This tab closes itself; the page reads again.", style=P["green"]))
            self.expired.discard(name)
            self.go(self.place, record=False)
            self.set_timer(1.5, lambda: self._close(pid))
        self.set_timer(2.5, finished)

    def _close(self, pid: str) -> None:
        try:
            self.query_one("#work", TabbedContent).remove_pane(pid)
        except Exception:
            return
        self.running = [r for r in self.running if r[2] != pid]
        self.draw_top()

    def cmd_guide(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        page = Markdown((GUIDE / "README.md").read_text(), open_links=False, classes="guide")
        self.add_tab("guide", VerticalScroll(page), "guide", "the guide")

    @on(Markdown.LinkClicked, ".guide")
    def guide_link(self, event: Markdown.LinkClicked) -> None:
        """A link between guide pages opens the page in the same tab."""
        target = GUIDE / event.href.split("#")[0]
        if event.href.split("#")[0].endswith(".md") and target.is_file():
            event.markdown.update(target.read_text())
            event.markdown.parent.scroll_home(animate=False)  # type: ignore[union-attr]

    def cmd_keys(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        self.push_screen(KeysScreen(self))

    def cmd_leave(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        if not self.running:
            self.exit()
            return
        kinds_count: dict[str, int] = {}
        for kind, _, _ in self.running:
            kinds_count[kind] = kinds_count.get(kind, 0) + 1
        body = "These stop when bcome closes: " + ", ".join(f"{n} {k}{'s' if n != 1 else ''}"
                                                             for k, n in kinds_count.items()) + "."
        self.push_screen(AskScreen(self, "Leave bcome?", body), lambda yes: yes and self.exit())

    def cmd_order(self, values: dict[str, Any], targets: list[Node], line: str) -> None:
        data = {"id": values.get("item_id"), "status": "paid", "total": 42.0, "items": 1}
        if values.get("include") == "full":
            data["lines"] = [{"sku": values.get("item_id"), "qty": 1, "price": 42.0}]
        t = Text.assemble(("200 OK", P["green"]), ("  88 ms\n", self.role("muted")))
        t.append(json.dumps(data, indent=2), style=self.role("body"))
        self.add_block(Block(line, self.place.path, self.stamp(), True, t, data=data))

    # ── blocks: again, copy, json ──
    def block(self, ident: int) -> BlockView | None:
        return next((b for b in self.query(BlockView) if id(b) == ident), None)

    def action_theme(self) -> None:
        self.mode = "light" if self.mode == "dark" else "dark"
        self.theme = f"bcome-{self.mode}"
        self.go(self.place, record=False)

    def on_key(self, event: Any) -> None:
        focused = self.focused
        if isinstance(focused, BlockView) and event.key in ("a", "c", "j"):
            {"a": self.screen_block_again, "c": self.screen_block_copy, "j": self.screen_block_json}[event.key](id(focused))
            event.stop()

    def screen_block_again(self, ident: int) -> None:
        view = self.block(ident)
        if view is not None:
            self.run_cmdline(view.block.line)

    def screen_block_copy(self, ident: int) -> None:
        view = self.block(ident)
        if view is not None:
            text = view.block.body.plain or "\n".join(f"{n.path}  {w.plain}" for n, _, w in view.block.rows)
            self.copy_to_clipboard(text)
            self.notify(f"Copied {len(text.splitlines())} lines as text")

    def screen_block_json(self, ident: int) -> None:
        view = self.block(ident)
        if view is not None:
            text = json.dumps(view.block.data, indent=2)
            self.copy_to_clipboard(text)
            self.notify(f"Copied as JSON ({len(text.splitlines())} lines)")


# The block head's [again] [copy] [json] are @click actions on the screen; route them to the app.
def _route(name: str) -> Callable[..., None]:
    def handler(self: Any, ident: int) -> None:
        getattr(self.app, f"screen_block_{name}")(ident)
    return handler


from textual.screen import Screen  # noqa: E402

for _name in ("again", "copy", "json"):
    setattr(Screen, f"action_block_{_name}", _route(_name))


def fake_yaml(n: Node) -> str:
    kind = {"deploy": "Deployment", "po": "Pod", "svc": "Service", "ing": "Ingress", "hpa": "HorizontalPodAutoscaler",
            "cj": "CronJob", "ds": "DaemonSet", "sts": "StatefulSet", "ctr": "Pod"}.get(n.kind, n.kind)
    lines = [f"apiVersion: v1", f"kind: {kind}", "metadata:", f"  name: {n.name}",
             f"  namespace: {ns_of(n).name if ns_of(n) else ''}", "  labels:", f"    app: {n.name.split('-')[0]}",
             "spec:"]
    lines += [f"  {k.replace(' ', '_')}: {v}" for k, v in n.facts]
    return "\n".join(lines)


def fake_describe(n: Node) -> str:
    rows = [f"Name:         {n.name}", f"Namespace:    {ns_of(n).name if ns_of(n) else ''}",
            f"Status:       {n.word}"] + [f"{k.title() + ':':<14}{v}" for k, v in n.facts]
    return "\n".join(rows) + "\n\nEvents:  see the Events tab"


def fake_events(n: Node) -> str:
    if n.health == BAD:
        return "14m  Warning  Failed    Failed to pull image: tag not found\n13m  Normal   BackOff   Back-off pulling image"
    return "6m   Normal   Pulled    Container image already present\n6m   Normal   Started   Started container app"


if __name__ == "__main__":
    BcomeApp(sys.argv[1] if len(sys.argv) > 1 else "/").run()
