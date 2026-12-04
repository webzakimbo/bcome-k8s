"""A mock-up of `bcome ui` (D38): a full-screen, mouse-driven, live interface.

Invented data only: it never runs kubectl or aws, and contacts no cluster.
Colours come only from bcome's PALETTE (D37).

Run from this folder:  .venv/bin/python bcome_ui_mockup.py [PATH]
"""
from __future__ import annotations

import asyncio
import os
import random
import subprocess
import shlex
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from bcome.ui.theme import PALETTE as P  # noqa: E402

from rich.text import Text  # noqa: E402
from textual import events, on  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual.command import DiscoveryHit, Hit, Hits, Provider  # noqa: E402
from textual.containers import Horizontal, Vertical, VerticalScroll  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.suggester import SuggestFromList, Suggester  # noqa: E402
from textual.theme import Theme  # noqa: E402
from textual.widgets import Button, DataTable, Input, RichLog, Sparkline, Static  # noqa: E402

# ─── Theme: surfaces from the base tones, accents for meaning ────────────────────────────

ROLES: dict[str, dict[str, str]] = {
    "dark": {"page": P["base03"], "raised": P["base02"], "body": P["base0"], "muted": P["base01"], "emph": P["base1"]},
    "light": {"page": P["base3"], "raised": P["base2"], "body": P["base00"], "muted": P["base1"], "emph": P["base01"]},
}


def make_theme(mode: str) -> Theme:
    r = ROLES[mode]
    return Theme(
        name=f"bcome-{mode}", primary=P["blue"], secondary=P["cyan"], accent=P["magenta"],
        warning=P["yellow"], error=P["red"], success=P["green"],
        foreground=r["body"], background=r["page"], surface=r["page"], panel=r["raised"], boost=r["raised"],
        dark=mode == "dark",
        variables={
            **r,
            # Textual derives shades of these; pin the ones its widgets use to palette colours.
            "block-cursor-background": r["raised"], "block-cursor-foreground": r["emph"],
            "block-cursor-text-style": "bold",
            "block-cursor-blurred-background": r["raised"], "block-cursor-blurred-foreground": r["body"],
            "block-cursor-blurred-text-style": "none", "block-hover-background": r["raised"],
            "scrollbar": r["raised"], "scrollbar-hover": r["muted"], "scrollbar-active": P["blue"],
            "scrollbar-background": r["page"], "scrollbar-background-hover": r["page"],
            "scrollbar-background-active": r["page"], "scrollbar-corner-color": r["page"],
            "input-cursor-background": r["emph"], "input-cursor-foreground": r["page"],
            "input-selection-background": r["raised"], "border": P["blue"], "border-blurred": r["raised"],
            "screen-selection-background": r["raised"], "screen-selection-foreground": r["emph"],
        },
    )


# ─── Health: always a glyph, a word and a colour ─────────────────────────────────────────

OK, WARN, BAD, NEUTRAL, PENDING = "ok", "warn", "bad", "neutral", "pending"
GLYPH = {OK: "✓", WARN: "!", BAD: "✗", NEUTRAL: "·", PENDING: "◌"}
ACCENT = {OK: P["green"], WARN: P["yellow"], BAD: P["red"], PENDING: P["blue"]}
RANK = {NEUTRAL: 0, OK: 1, PENDING: 1, WARN: 2, BAD: 3}
STREAMS = [P["cyan"], P["green"], P["blue"], P["magenta"], P["yellow"], P["orange"]]
WORKLOADS = ("deploy", "sts", "ds")


@dataclass(eq=False, repr=False)
class Node:
    name: str
    kind: str
    path: str
    parent: Node | None = None
    children: list[Node] = field(default_factory=list)
    health: str = NEUTRAL
    word: str = ""
    info: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)
    related: list[Node] = field(default_factory=list)
    protected: bool = False
    series: list[float] = field(default_factory=list)
    series_label: str = ""
    restarts: int = 0
    env: Node | None = None
    app_name: str = ""
    ns_name: str = ""
    desired: int = 0
    stalled: bool = False

    def __repr__(self) -> str:  # the default would print the whole estate through parent and children
        return f"Node({self.path})"

    @property
    def label(self) -> str:
        return self.name if self.kind in ("root", "env", "ns", "app", "ctr") else f"{self.kind}/{self.name}"

    def add(self, child: Node) -> Node:
        child.parent = self
        child.env = self.env if self.kind != "root" else child
        self.children.append(child)
        return child

    def walk(self) -> Iterator[Node]:
        yield self
        for c in self.children:
            yield from c.walk()

    def chain(self) -> list[Node]:
        out, n = [], self
        while n:
            out.append(n)
            n = n.parent
        return out[::-1]


# ─── An invented estate ──────────────────────────────────────────────────────────────────

ENVS = [("demo-dev", "123456789012", False, "1.43"), ("demo-staging", "123456789013", False, "1.43"),
        ("demo-prod", "123456789014", True, "1.42")]
APPS = {
    "shop": [("checkout", 3, True, True, True), ("payments", 2, True, False, False),
             ("cart", 2, True, False, False), ("storefront", 3, True, True, True)],
    "search": [("search-api", 2, True, True, False), ("indexer", 0, False, False, False)],
    "ops": [("ingress-controller", 2, True, False, False), ("metrics-agent", 0, False, False, False)],
}


def _hex(rng: random.Random, n: int) -> str:
    return "".join(rng.choice("0123456789abcdef") for _ in range(n))


def _suffix(rng: random.Random) -> str:
    return "".join(rng.choice("bcdfghjklmnpqrstvwxz2456789") for _ in range(5))


def build_estate(rng: random.Random) -> Node:
    root = Node("/", "root", "/")
    for env_name, account, protected, version in ENVS:
        env = Node(env_name, "env", f"/{env_name}", protected=protected)
        root.add(env)
        env.facts = [("account", account), ("region", "eu-west-1"), ("cluster", f"{env_name}-cluster"),
                     ("profile", env_name), ("protected", "yes · changes need the name typed" if protected else "no")]
        for ns_name, apps in APPS.items():
            ns = env.add(Node(ns_name, "ns", f"/{env_name}/{ns_name}"))
            for app_name, replicas, svc, ing, hpa in apps:
                app = ns.add(Node(app_name, "app", f"{ns.path}/app/{app_name}", app_name=app_name, ns_name=ns_name))
                base = f"{env_name}/{ns_name}"
                ver = version if app_name == "checkout" else f"2.{rng.randint(0, 9)}"
                if app_name == "indexer":
                    cj = app.add(Node("indexer", "cj", f"/{base}/cj/indexer"))
                    failed = env_name == "demo-dev"
                    cj.health, cj.word = (BAD, "last run failed") if failed else (OK, "last run ok")
                    cj.info = "*/15 * * * *"
                    cj.facts = [("schedule", "*/15 * * * *"), ("last run", "6m ago"),
                                ("last result", "failed: exit code 1" if failed else "succeeded"),
                                ("image", f"indexer:{ver}")]
                    continue
                if app_name == "metrics-agent":
                    ds = app.add(Node("metrics-agent", "ds", f"/{base}/ds/metrics-agent", desired=3))
                    ds.facts = [("image", f"metrics-agent:{ver}"), ("nodes", "3 of 3 scheduled")]
                    _pods(rng, ds, 3, f"metrics-agent:{ver}", base)
                    continue
                dep = app.add(Node(app_name, "deploy", f"/{base}/deploy/{app_name}", desired=replicas))
                dep.facts = [("image", f"{app_name}:{ver}"), ("strategy", "RollingUpdate · 25% surge"),
                             ("revision", str(rng.randint(8, 40)))]
                _pods(rng, dep, replicas, f"{app_name}:{ver}", base)
                if env_name == "demo-staging" and app_name == "checkout":
                    dep.stalled = True
                    bad = dep.add(Node(f"{app_name}-{_hex(rng, 9)}-{_suffix(rng)}", "po", ""))
                    bad.path = f"/{base}/po/{bad.name}"
                    bad.health, bad.word, bad.info = BAD, "ImagePullBackOff", f"{app_name}:1.44 · 0 restarts · 14m"
                    bad.facts = [("image", f"{app_name}:1.44"), ("node", "ip-10-0-2-71.eu-west-1.compute.internal"),
                                 ("reason", "ImagePullBackOff: tag 1.44 not found"), ("since", "14m")]
                    bad.series, bad.series_label = [0.0] * 30, "restarts, last 30 refreshes"
                if env_name == "demo-prod" and app_name == "payments":
                    flaky = dep.children[0]
                    flaky.restarts = 4
                if svc:
                    s = app.add(Node(app_name, "svc", f"/{base}/svc/{app_name}", health=NEUTRAL, word="ClusterIP"))
                    s.info = "8080/TCP"
                    s.facts = [("type", "ClusterIP"), ("cluster ip", f"172.20.{rng.randint(0, 255)}.{rng.randint(1, 254)}"),
                               ("ports", "8080/TCP → http"), ("selects", f"app={app_name}")]
                    s.related = [*dep.children]
                    dep.related.append(s)
                    if ing:
                        i = app.add(Node(app_name, "ing", f"/{base}/ing/{app_name}", word="alb"))
                        host = f"{app_name}.{env_name}.example.test"
                        i.info = host
                        i.facts = [("host", host), ("paths", f"/ → svc/{app_name}:8080"), ("class", "alb")]
                        i.related = [s]
                        s.related.append(i)
                if hpa:
                    h = app.add(Node(app_name, "hpa", f"/{base}/hpa/{app_name}"))
                    h.health, h.word, h.info = OK, f"{replicas} replicas", "cpu 41% / 70%"
                    h.facts = [("target", f"deploy/{app_name}"), ("replicas", f"min 2 · max 6 · now {replicas}"),
                               ("cpu", "41% of a 70% target")]
                    h.related = [dep]
                    dep.related.append(h)
    for n in root.walk():
        if n.kind == "po":
            n.related = [*n.children, n.parent, *[r for r in n.parent.related if r.kind == "svc"]]
        if n.kind == "ctr":
            n.related = [n.parent]
    return root


def _pods(rng: random.Random, owner: Node, count: int, image: str, base: str) -> None:
    rs = _hex(rng, 9)
    for _ in range(count):
        name = f"{owner.name}-{rs}-{_suffix(rng)}" if owner.kind == "deploy" else f"{owner.name}-{_suffix(rng)}"
        pod = owner.add(Node(name, "po", f"/{base}/po/{name}"))
        pod.health, pod.word = OK, "Running"
        pod.series, pod.series_label = [0.0] * 30, "restarts, last 30 refreshes"
        node = f"ip-10-0-{rng.randint(1, 3)}-{rng.randint(10, 250)}.eu-west-1.compute.internal"
        pod.facts = [("image", image), ("node", node), ("pod ip", f"10.0.{rng.randint(1, 3)}.{rng.randint(10, 250)}"),
                     ("started", f"{rng.randint(1, 9)}h ago")]
        names = ["app", "envoy"] if owner.name == "checkout" else ["app"]
        for c in names:
            ctr = pod.add(Node(c, "ctr", f"{pod.path}/{c}", health=OK, word="running"))
            ctr.facts = [("image", image if c == "app" else "envoy:1.31"), ("state", "running"),
                         ("ports", "8080" if c == "app" else "9901")]


def recompute(root: Node) -> None:
    """Fill words, info and rolled-up health, bottom up."""
    for n in reversed(list(root.walk())):
        if n.kind == "po":
            n.info = f"{n.facts[0][1].split(':')[-1]} · {n.restarts} restart{'s' if n.restarts != 1 else ''}"
            if n.health != BAD and n.word != "ImagePullBackOff":
                n.health = WARN if n.restarts >= 3 else OK
        elif n.kind in WORKLOADS:
            ready = sum(1 for p in n.children if p.health in (OK, WARN))
            n.series.append(float(ready))
            n.series = n.series[-30:]
            n.series_label = "ready replicas, last 30 refreshes"
            facts = [f for f in n.facts if f[0] != "replicas"]
            n.facts = [facts[0], ("replicas", f"{ready}/{n.desired} ready"), *facts[1:]]
            if n.health == PENDING:
                continue
            if n.stalled:
                n.health, n.word = WARN, "rollout stalled"
                n.info = f"{ready}/{n.desired} ready · progress deadline exceeded 14m ago"
            else:
                n.health = OK if ready >= n.desired else WARN
                n.word = f"{ready}/{n.desired} ready"
                n.info = n.facts[0][1]
        elif n.kind in ("env", "ns", "app"):
            found = problems(n)
            worst = max((RANK[p.health] for p in found), default=1)
            n.health = {1: OK, 2: WARN, 3: BAD}[worst]
            n.word = "healthy" if not found else f"{len(found)} problem{'s' if len(found) > 1 else ''}"
            pods = sum(1 for d in n.walk() if d.kind == "po")
            if n.kind == "app":
                imgs = sorted({dict(d.facts)["image"] for d in n.walk() if d.kind in (*WORKLOADS, "cj")})
                n.info = " · ".join(imgs)
                n.facts = [("images", ", ".join(imgs)), ("pods", str(pods))]
            elif n.kind == "ns":
                n.info = f"{len(n.children)} apps · {pods} pods"
                n.facts = [("apps", str(len(n.children))), ("pods", str(pods)), ("problems", str(len(found)))]
            else:
                n.info = f"{n.facts[0][1]} · {len(n.children)} namespaces · {pods} pods"


def problems(node: Node) -> list[Node]:
    out = [d for d in node.walk() if d.kind in (*WORKLOADS, "cj", "po") and d.health in (WARN, BAD)]
    return sorted(out, key=lambda d: -RANK[d.health])


def pods_of(node: Node) -> list[Node]:
    return [d for d in node.walk() if d.kind == "po"]


# ─── Navigation keys: the same everywhere ────────────────────────────────────────────────

NAV = [  # key, shown as, action, help, in the key bar
    ("enter", "enter", "descend", "go into the highlighted item (or click it twice)", True),
    ("escape", "esc", "up", "close a pane, else go up one level (cd ..)", True),
    ("minus", "-", "previous", "go back to the previous place (cd -)", False),
    ("colon", ":", "command", "open the command line: any bcome command, run here", True),
    ("ctrl+p", "^p", "command_palette", "go to any place by name", True),
    ("c", "c", "cmdlog", "show or hide the command log", False),
    ("p", "p", "pause", "pause or resume live refresh", False),
    ("t", "t", "theme", "switch between light and dark", False),
    ("w", "w", "running", "show what bcome is running for you: tunnels, follows", False),
    ("ctrl+a", "^a", "ask", "open or close the AI chat beside you", True),
    ("question_mark", "?", "keys", "list every key, and the commands here", True),
    ("q", "q", "quit", "quit, back to the bcome shell", True),
]

# ─── Commands: each declares where it applies, as the command table does ─────────────────

RESOURCES = {"deploy", "ds", "svc", "ing", "hpa", "cj", "po"}


@dataclass
class Cmd:
    key: str
    name: str
    applies: set[str]
    help: str
    writes: bool = False
    terminal: bool = False  # needs the terminal: the full-screen view steps aside
    plugin: str = ""        # set for a project's plugin command

    def here(self, node: Node) -> bool:
        if self.plugin == "api":  # a plugin's Selector: services in the shop namespace
            return node.kind == "svc" and node.path.split("/")[2] == "shop"
        if self.plugin == "rds":  # apps with a database: payments
            return node.kind == "app" and node.name == "payments"
        return node.kind in self.applies


BCOME_COMMANDS = [
    Cmd("l", "logs", {"ns", "app", "deploy", "ds", "po", "ctr"}, "follow the logs of every pod here"),
    Cmd("d", "describe", RESOURCES, "describe this resource"),
    Cmd("e", "events", {"ns", "app", "deploy", "ds", "po", "cj"}, "recent events here"),
    Cmd("x", "exec", {"po", "ctr"}, "open a shell in the container, in a split beside this", terminal=True),
    Cmd("f", "tunnel", {"app", "deploy", "ds", "svc", "po"}, "forward a local port here, one per pod"),
    Cmd("r", "restart", {"deploy", "ds"}, "restart this workload, one pod at a time", writes=True),
    Cmd("a", "api", {"svc"}, "list the service's API routes", plugin="api"),
    Cmd("b", "rds", {"ns", "app"}, "the app's database: a tunnel, then psql in a split", plugin="rds"),
    Cmd("k", "kubectl", {"env", "ns", "app", *RESOURCES, "ctr"}, "kubectl in a pane, scoped here"),
    Cmd("h", "helm", {"env", "ns", "app"}, "Helm in a pane, scoped here"),
]
REFRESH_SECONDS = 5
STALE_SECONDS = 15
KIND_WORD = {"root": "estate", "env": "environment", "ns": "namespace", "app": "app", "deploy": "deployment",
             "ds": "daemonset", "svc": "service", "ing": "ingress", "hpa": "autoscaler", "cj": "cronjob",
             "po": "pod", "ctr": "container"}
BELOW_WORD = {"root": "environments", "env": "namespaces", "ns": "apps", "app": "resources", "deploy": "pods",
              "ds": "pods", "po": "containers", "svc": "selected pods", "ing": "backends", "hpa": "target"}


# ─── Widgets ─────────────────────────────────────────────────────────────────────────────

class Crumb(Static):
    def __init__(self, node: Node, here: bool) -> None:
        super().__init__(Text(node.label if node.kind != "root" else "/"), classes="crumb here" if here else "crumb")
        self.node = node

    def on_click(self) -> None:
        self.app.cd(self.node)  # type: ignore[attr-defined]


class Hint(Static):
    """A key hint that is also a button."""

    def __init__(self, shown: str, words: str, action: str, tag: str = "") -> None:
        text = Text.assemble((shown, f"bold {P['blue']}"), " ", words)
        if tag:
            text.append(f" {tag}", style=P["magenta"])
        super().__init__(text)
        self.action = action

    async def on_click(self) -> None:
        await self.app.run_action(self.action)


class PaneTitle(Static):
    def on_click(self) -> None:
        self.app.follow_logs()  # type: ignore[attr-defined]


def status_text(app: BcomeUI, n: Node) -> Text:
    if n.health == NEUTRAL:
        return Text.assemble((GLYPH[NEUTRAL], app.role("muted")), " ", (n.word, app.role("muted")))
    colour = ACCENT[n.health]
    word_style = app.role("body") if n.health == OK else (f"bold {colour}" if n.health == BAD else colour)
    return Text.assemble((GLYPH[n.health], colour), " ", (n.word, word_style))


@dataclass(eq=False, repr=False)
class Tunnel:
    id: int
    target: Node
    label: str
    local: int
    remote: int
    held_by: str
    status: str = "connecting"  # connecting, up, reconnecting, pod gone
    started: float = field(default_factory=time.monotonic)

    def __repr__(self) -> str:
        return f"Tunnel({self.id} {self.local}->{self.label})"

    @property
    def address(self) -> str:
        return f"localhost:{self.local}"


TUNNEL_LOOK = {"connecting": ("◌", P["blue"]), "up": ("●", P["green"]), "reconnecting": ("◌", P["yellow"]),
               "pod gone": ("✗", P["orange"])}


class Act(Static):
    """A small clickable glyph that calls back."""

    def __init__(self, glyph: str, tip: str, callback: object) -> None:
        super().__init__(Text(glyph), classes="act")
        self.tooltip, self.callback = tip, callback

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.callback()  # type: ignore[operator]


class Indicator(Static):
    def on_click(self) -> None:
        self.app.action_running()  # type: ignore[attr-defined]


# ─── Overlays ────────────────────────────────────────────────────────────────────────────

class ConfirmScreen(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; background: $page 70%; }
    #dialog { width: 76; height: auto; background: $raised; padding: 1 2; }
    #dialog.protected { border-left: thick $error; }
    #dialog .title { color: $emph; text-style: bold; }
    #dialog .body { color: $body; margin: 1 0; }
    #dialog .argv { color: $muted; background: $page; padding: 0 1; margin-bottom: 1; }
    #dialog .ask { color: $body; }
    #dialog Input { border: none; background: $page; height: 1; margin: 0 0 1 0; padding: 0 1; }
    #buttons { height: 1; align-horizontal: right; }
    #buttons Button { margin-left: 2; min-width: 12; }
    """
    BINDINGS = [Binding("escape", "cancel"), Binding("q", "cancel")]

    def __init__(self, title: str, body: str, argv: str, env: Node, verb: str) -> None:
        super().__init__()
        self.title_, self.body, self.argv, self.env, self.verb = title, body, argv, env, verb

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="protected" if self.env.protected else ""):
            yield Static(Text(self.title_), classes="title")
            yield Static(Text(self.body), classes="body")
            yield Static(Text("$ " + self.argv), classes="argv")
            if self.env.protected:
                yield Static(Text.assemble((f"{self.env.name} is protected. ", f"bold {P['red']}"),
                                           f"Type {self.env.name} to confirm:"), classes="ask")
                yield Input(placeholder=self.env.name, id="typed", compact=True)
            with Horizontal(id="buttons"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(self.verb, id="ok", variant="error", compact=True, disabled=self.env.protected)

    def on_mount(self) -> None:
        self.query_one("#typed" if self.env.protected else "#cancel").focus()

    @on(Input.Changed, "#typed")
    def typed(self, event: Input.Changed) -> None:
        self.query_one("#ok", Button).disabled = event.value != self.env.name

    @on(Input.Submitted, "#typed")
    def submitted(self, event: Input.Submitted) -> None:
        if event.value == self.env.name:
            self.dismiss(True)

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


class KeysScreen(ModalScreen[None]):
    DEFAULT_CSS = """
    KeysScreen { align: center middle; background: $page 70%; }
    #keys-box { width: 74; height: auto; background: $raised; padding: 1 2; }
    """

    def compose(self) -> ComposeResult:
        app: BcomeUI = self.app  # type: ignore[assignment]
        out = Text.assemble((f"Commands at {app.here.label}", f"bold {app.role('emph')}"), "\n\n")
        for c in app.commands_here():
            out.append_text(Text.assemble((f"{c.key:>7}", f"bold {P['blue']}"), "   ", (f"{c.name:<10}", app.role("emph")),
                                          (c.help, app.role("body")),
                                          (f"  plugin" if c.plugin else "", P["magenta"]),
                                          ("  asks first" if c.writes else "", P["orange"]), "\n"))
        out.append_text(Text.assemble("\n", ("Moving", f"bold {app.role('emph')}"), "\n\n"))
        for _, shown, _, help_, _ in NAV:
            out.append_text(Text.assemble((f"{shown:>7}", f"bold {P['blue']}"), "   ", (help_, app.role("body")), "\n"))
        out.append_text(Text("\nArrows move the highlight; it never changes where you are. Click a crumb to go up "
                             "to it. Option-drag selects text natively in iTerm2.", style=app.role("muted")))
        yield Static(out, id="keys-box")

    def on_key(self, event: events.Key) -> None:
        event.stop()
        self.dismiss(None)

    def on_click(self) -> None:
        self.dismiss(None)


# ─── The command palette: explicit "go to" jumps ─────────────────────────────────────────

class PlacesProvider(Provider):
    async def discover(self) -> Hits:
        app: BcomeUI = self.app  # type: ignore[assignment]
        for n in problems(app.root)[:6]:
            yield DiscoveryHit(Text(f"go to {n.path}"), partial(app.cd, n), help=f"{GLYPH[n.health]} {n.word}")

    async def search(self, query: str) -> Hits:
        app: BcomeUI = self.app  # type: ignore[assignment]
        matcher = self.matcher(query.replace(" ", ""))  # "stag chec" finds /demo-staging/…/checkout
        for n in app.root.walk():
            if n.kind == "root":
                continue
            score = matcher.match(n.path)
            if score > 0:
                yield Hit(score, matcher.highlight(n.path), partial(app.cd, n),
                          help=f"go to this {KIND_WORD[n.kind]} · {GLYPH[n.health]} {n.word}")


# ─── The kubectl (and Helm) pane: today's tool shells, as blocks ─────────────────────────

CHANGES = {"apply", "create", "delete", "edit", "patch", "replace", "scale", "label", "annotate", "rollout",
           "set", "cordon", "drain", "taint"}
TERMINAL = {"edit", "exec", "attach", "run", "debug"}  # port-forward is held by bcome instead (D40)
KUBECTL_VERBS = ["get", "describe", "logs", "top", "events", "rollout", "scale", "delete", "edit", "exec",
                 "port-forward", "apply", "api-resources", "explain", "version"]
HELM_VERBS = ["list", "status", "history", "get", "upgrade", "rollback", "uninstall"]
KIND_ALIASES = {"po": "po", "pod": "po", "pods": "po", "deploy": "deploy", "deployment": "deploy",
                "deployments": "deploy", "svc": "svc", "service": "svc", "services": "svc", "ing": "ing",
                "ingress": "ing", "ingresses": "ing", "hpa": "hpa", "cj": "cj", "cronjob": "cj", "cronjobs": "cj",
                "ds": "ds", "daemonset": "ds", "daemonsets": "ds"}
API_NAME = {"po": "pod", "deploy": "deployment.apps", "svc": "service", "ing": "ingress.networking.k8s.io",
            "hpa": "horizontalpodautoscaler.autoscaling", "cj": "cronjob.batch", "ds": "daemonset.apps"}


@dataclass
class Scope:
    env: Node
    ns: Node | None

    def same(self, other: Scope | None) -> bool:
        return other is not None and other.env is self.env and other.ns is self.ns

    def words(self) -> str:
        return f"{self.env.name}{' · -n ' + self.ns.name if self.ns else ' · no namespace'}"


@dataclass
class BlockSpec:
    line: str
    scope: Scope | None
    lines: list[tuple[Text, Node | None]] = field(default_factory=list)
    status: str = "ok"      # ok, error, cancelled, following, stopped, handed, divider
    secs: float = 0.0
    follow: list[Node] = field(default_factory=list)


def scope_of(node: Node) -> Scope | None:
    chain = node.chain()
    env = next((n for n in chain if n.kind == "env"), None)
    ns = next((n for n in chain if n.kind == "ns"), None)
    return Scope(env, ns) if env else None


class LineWidget(Static):
    """One output line; a line naming a resource is a link to its node."""

    def __init__(self, text: Text, node: Node | None) -> None:
        super().__init__(text, classes="out link" if node else "out")
        self.node = node
        if node:
            self.tooltip = f"go to {node.path}"

    def on_click(self) -> None:
        if self.node:
            self.app.cd(self.node)  # type: ignore[attr-defined]


class HeadButton(Static):
    def __init__(self, glyph: str, what: str, block: BlockWidget) -> None:
        super().__init__(Text(glyph), classes="head-button")
        self.what, self.block = what, block
        self.tooltip = {"copy": "copy the output", "rerun": "run again", "stop": "stop following"}[what]

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.app.block_action(self.block, self.what)  # type: ignore[attr-defined]


class BlockHead(Horizontal):
    def __init__(self, block: BlockWidget) -> None:
        super().__init__(classes="block-head")
        self.block = block

    def on_click(self) -> None:
        body = self.block.query_one(".block-body")
        body.display = not body.display


class BlockWidget(Vertical):
    def __init__(self, spec: BlockSpec, tool: str) -> None:
        super().__init__(classes="block divider" if spec.status == "divider" else "block")
        self.spec, self.tool = spec, tool

    def compose(self) -> ComposeResult:
        app: BcomeUI = self.app  # type: ignore[assignment]
        s = self.spec
        if s.status == "divider":
            yield Static(Text(f"── {s.line} ──", style=app.role("muted")), classes="divider-line")
            return
        with BlockHead(self):
            yield Static(Text.assemble(("▸ ", P["blue"]), (s.line, f"bold {app.role('emph')}")), classes="head-line")
            yield Static(self.status_text(), classes="head-status")
            if s.status == "following":
                yield HeadButton("■", "stop", self)
            yield HeadButton("⧉", "copy", self)
            yield HeadButton("↻", "rerun", self)
        with Vertical(classes="block-body"):
            for text, node in s.lines:
                yield LineWidget(text, node)

    def status_text(self) -> Text:
        app: BcomeUI = self.app  # type: ignore[assignment]
        s = self.spec
        return {
            "ok": Text.assemble(("✓ ", P["green"]), (f"{s.secs:.1f}s", app.role("muted"))),
            "error": Text.assemble(("✗ ", P["red"]), (f"{s.secs:.1f}s", app.role("muted"))),
            "cancelled": Text.assemble(("✗ ", P["orange"]), ("cancelled at confirmation", P["orange"])),
            "following": Text.assemble(("● ", P["green"]), ("following", P["green"])),
            "stopped": Text.assemble(("■ ", app.role("muted")), ("stopped", app.role("muted"))),
            "handed": Text.assemble(("⇄ ", P["blue"]), ("terminal handed over, and back", app.role("muted"))),
            "split": Text.assemble(("⊞ ", P["blue"]), ("opened in a split beside bcome ui", app.role("muted"))),
            "held": Text.assemble(("⇄ ", P["blue"]), ("held by bcome · w lists it", app.role("muted"))),
        }[s.status]

    def add_line(self, text: Text, node: Node | None = None) -> None:
        bodies = self.query(".block-body")
        if bodies:  # not yet built: compose will draw it from the spec
            bodies.first().mount(LineWidget(text, node))

    def refresh_status(self) -> None:
        self.query_one(".head-status", Static).update(self.status_text())
        if self.spec.status != "following":
            for b in self.query(HeadButton):
                if b.what == "stop":
                    b.remove()


class ToolSuggester(Suggester):
    """Completes the last word: verbs, then kinds, then names from the cached namespace."""

    def __init__(self, app: BcomeUI) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self.bcome = app

    async def get_suggestion(self, value: str) -> str | None:
        if not value or value.endswith(" ") or value.startswith("\\"):
            return None
        words = value.split(" ")
        last = words[-1]
        tool = self.bcome.console_tool
        if len(words) == 1:
            pool = KUBECTL_VERBS if tool == "kubectl" else HELM_VERBS
        elif tool == "kubectl" and len(words) == 2 and words[0] in ("get", "describe", "delete", "scale", "edit"):
            pool = ["pods", "deploy", "svc", "ing", "hpa", "cj", "ds", "events", "namespaces"]
        else:
            pool = [n.name for n in self.bcome.scope_resources()] + [
                f"{n.kind}/{n.name}" for n in self.bcome.scope_resources() if n.kind != "po"]
        hit = next((p for p in pool if p.startswith(last) and p != last), None)
        return " ".join([*words[:-1], hit]) if hit else None


class ToolInput(Input):
    """The pane's prompt: Tab takes the suggestion, up and down walk the history."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.history: list[str] = []
        self.at = 0

    def on_key(self, event: events.Key) -> None:
        if event.key == "tab" and self._suggestion:
            self.value = self._suggestion
            self.cursor_position = len(self.value)
        elif event.key == "up" and self.history:
            self.at = max(0, self.at - 1)
            self.value = self.history[self.at]
            self.cursor_position = len(self.value)
        elif event.key == "down" and self.history:
            self.at = min(len(self.history), self.at + 1)
            self.value = self.history[self.at] if self.at < len(self.history) else ""
            self.cursor_position = len(self.value)
        else:
            return
        event.prevent_default()
        event.stop()


def fake_kubectl(app: BcomeUI, scope: Scope, argv: list[str]) -> tuple[list[tuple[Text, Node | None]], bool]:
    """Invented kubectl output for the mock-up. Returns lines (with the node a line names) and success."""
    body, muted = app.role("body"), app.role("muted")
    rows: list[tuple[Text, Node | None]] = []

    def plain(s: str, node: Node | None = None, style: str | None = None) -> None:
        rows.append((Text(s, style=style or body), node))

    def err(s: str) -> tuple[list[tuple[Text, Node | None]], bool]:
        rows.append((Text(s, style=P["red"]), None))
        return rows, False

    if not argv:
        return err("error: you must specify a command; try `get pods`")
    verb, args = argv[0], argv[1:]
    flags = [a for a in args if a.startswith("-")]
    words = [a for a in args if not a.startswith("-")]
    label = next((a.split("=", 1)[1] for a in args if a.startswith("app=")), None)
    if "-l" in args and args.index("-l") + 1 < len(args):
        label = args[args.index("-l") + 1].split("=", 1)[-1]
        words = [w for w in words if w != args[args.index("-l") + 1]]
    pool = app.scope_resources()
    if verb in ("version",):
        plain("Client Version: v1.34.2")
        plain("Server Version: v1.34.1-eks-3025e55")
        return rows, True
    if verb == "api-resources":
        plain("NAME           SHORTNAMES   APIVERSION        NAMESPACED   KIND", style=muted)
        for n, s, v, k in (("pods", "po", "v1", "Pod"), ("services", "svc", "v1", "Service"),
                           ("deployments", "deploy", "apps/v1", "Deployment"),
                           ("ingresses", "ing", "networking.k8s.io/v1", "Ingress")):
            plain(f"{n:<15}{s:<13}{v:<18}{'true':<13}{k}")
        return rows, True
    if verb in ("get", "describe", "delete", "scale", "top") and not scope.ns and words[:1] not in (["namespaces"],
                                                                                                   ["ns"], ["nodes"]):
        plain("No resources found in default namespace.", style=muted)
        return rows, True
    if verb == "get":
        if not words:
            return err("error: you must specify the type of resource to get")
        what = words[0].split("/")[0]
        if what in ("namespaces", "ns"):
            plain("NAME     STATUS   AGE", style=muted)
            for ns in scope.env.children:
                plain(f"{ns.name:<9}Active   41d", ns)
            return rows, True
        if what == "nodes":
            plain("NAME                                        STATUS   ROLES    AGE   VERSION", style=muted)
            for i in (23, 71, 150):
                plain(f"ip-10-0-{i % 3 + 1}-{i}.eu-west-1.compute.internal   Ready    <none>   9d    v1.34.1")
            return rows, True
        if what == "events":
            plain("LAST SEEN   TYPE      REASON      OBJECT", style=muted)
            for p in [p for p in pool if p.kind == "po"][:5]:
                bad = p.health == BAD
                plain(f"{app.rng.randint(1, 9)}m          {'Warning' if bad else 'Normal ':<9} "
                      f"{'BackOff   ' if bad else 'Pulled    '}  pod/{p.name}", p,
                      style=P["yellow"] if bad else body)
            return rows, True
        kind = KIND_ALIASES.get(what)
        if not kind:
            return err(f'error: the server doesn\'t have a resource type "{what}"')
        items = [n for n in pool if n.kind == kind]
        name = words[0].split("/", 1)[1] if "/" in words[0] else (words[1] if len(words) > 1 else None)
        if name:
            items = [n for n in items if n.name == name]
            if not items:
                return err(f'Error from server (NotFound): {API_NAME[kind].split(".")[0]}s "{name}" not found')
        if label:
            items = [n for n in items if n.name.startswith(label)]
        if "yaml" in " ".join(args):
            for n in items[:1]:
                plain(f"apiVersion: {'apps/v1' if kind in ('deploy', 'ds') else 'v1'}")
                plain(f"kind: {API_NAME[kind].split('.')[0].capitalize()}")
                plain("metadata:")
                plain(f"  name: {n.name}", n)
                plain(f"  namespace: {scope.ns.name}")
                plain("spec:")
                for k, v in n.facts:
                    plain(f"  {k.replace(' ', '')}: {v}")
            return rows, True
        if not items:
            plain(f"No resources found in {scope.ns.name} namespace.", style=muted)
            return rows, True
        header = {"po": "NAME                               READY   STATUS             RESTARTS   AGE",
                  "deploy": "NAME            READY   UP-TO-DATE   AVAILABLE   AGE",
                  "ds": "NAME            DESIRED   CURRENT   READY   AGE",
                  "svc": "NAME            TYPE        CLUSTER-IP      PORT(S)    AGE",
                  "ing": "NAME            CLASS   HOSTS                                ADDRESS   AGE",
                  "hpa": "NAME            REFERENCE              TARGETS   MINPODS   MAXPODS   REPLICAS",
                  "cj": "NAME            SCHEDULE       SUSPEND   ACTIVE   LAST SCHEDULE"}[kind]
        plain(header, style=muted)
        for n in items:
            f = dict(n.facts)
            if kind == "po":
                ready = "0/1" if n.health == BAD else "1/1"
                line = f"{n.name:<35}{ready:<8}{n.word:<19}{n.restarts:<11}2h"
            elif kind in ("deploy", "ds"):
                r = f.get("replicas", "0/0").split(" ")[0]
                line = f"{n.name:<16}{r:<8}{n.desired:<13}{r.split('/')[0]:<12}12d"
            elif kind == "svc":
                line = f"{n.name:<16}{'ClusterIP':<12}{f.get('cluster ip', ''):<16}{'8080/TCP':<11}41d"
            elif kind == "ing":
                line = f"{n.name:<16}{'alb':<8}{f.get('host', ''):<37}{'k8s-…':<10}41d"
            elif kind == "hpa":
                line = f"{n.name:<16}{'Deployment/' + n.name:<23}{'41%/70%':<10}{'2':<10}{'6':<10}3"
            else:
                line = f"{n.name:<16}{'*/15 * * * *':<15}{'False':<10}{'0':<9}6m"
            plain(line, n, style=(P["red"] if n.health == BAD else P["yellow"] if n.health == WARN else body))
        return rows, True
    if verb == "describe":
        target = app.find_in_scope(words)
        if not target:
            return err(f"Error from server (NotFound): {' '.join(words) or 'resource'} not found")
        plain(f"Name:         {target.name}", target)
        plain(f"Namespace:    {scope.ns.name}")
        for k, v in target.facts:
            plain(f"{(k.capitalize() + ':'):<14}{v}")
        plain("Events:       <none>" if target.health != BAD else "Events:       Warning  BackOff  2m  kubelet",
              style=muted if target.health != BAD else P["yellow"])
        return rows, True
    if verb == "top":
        plain("NAME                               CPU(cores)   MEMORY(bytes)", style=muted)
        for p in [p for p in pool if p.kind == "po"][:8]:
            plain(f"{p.name:<35}{app.rng.randint(2, 180):>3}m         {app.rng.randint(40, 600):>4}Mi", p)
        return rows, True
    if verb == "logs":
        target = app.find_in_scope(words)
        if not target or target.kind != "po":
            return err(f'error: pod "{words[0] if words else ""}" not found' if words else
                       "error: expected 'logs POD_NAME'")
        for _ in range(6):
            rows.append((fake_line(app.rng, target, app), None))
        return rows, True
    if verb in ("rollout", "scale", "delete"):
        target = app.find_in_scope(words[1:] if verb == "rollout" else words)
        if not target:
            return err(f"Error from server (NotFound): {' '.join(words)} not found")
        api = API_NAME[target.kind]
        done = {"rollout": "restarted", "scale": "scaled", "delete": "deleted"}[verb]
        plain(f'{api}/{target.name} {done}' if verb != "delete" else f'{api.split(".")[0]} "{target.name}" deleted',
              target)
        return rows, True
    return err(f'error: unknown command "{verb}" for "kubectl"')


def fake_helm(app: BcomeUI, scope: Scope, argv: list[str]) -> tuple[list[tuple[Text, Node | None]], bool]:
    body, muted = app.role("body"), app.role("muted")
    if not scope.ns:
        return [(Text("Error: a namespace is needed here: go into one first", style=P["red"]), None)], False
    apps = [a for a in scope.ns.children]
    verb = argv[0] if argv else ""
    if verb in ("list", "ls"):
        out = [(Text("NAME            REVISION   UPDATED            STATUS     CHART", style=muted), None)]
        for a in apps:
            out.append((Text(f"{a.name:<16}{app.rng.randint(4, 40):<11}{'3 days ago':<19}{'deployed':<11}"
                             f"{a.name}-1.{app.rng.randint(0, 9)}.0", style=body), a))
        return out, True
    if verb in ("status", "history") and len(argv) > 1:
        a = next((x for x in apps if x.name == argv[1]), None)
        if not a:
            return [(Text(f"Error: release: not found", style=P["red"]), None)], False
        if verb == "status":
            return [(Text(f"NAME: {a.name}", style=body), a), (Text("STATUS: deployed", style=body), None),
                    (Text(f"NAMESPACE: {scope.ns.name}", style=body), None)], True
        return [(Text("REVISION   STATUS       DESCRIPTION", style=muted), None),
                (Text("27         superseded   Upgrade complete", style=body), None),
                (Text("28         deployed     Upgrade complete", style=body), None)], True
    return [(Text(f'Error: unknown command "{verb}" for "helm"', style=P["red"]), None)], False


def run_pipe(lines: list[tuple[Text, Node | None]], pipeline: str) -> list[tuple[Text, Node | None]]:
    """The mock-up imitates a few pipelines; bcome hands the right-hand side to sh -c."""
    words = pipeline.split()
    if words[:1] == ["grep"] and len(words) > 1:
        ci = "-i" in words
        pat = words[-1]
        return [(t, n) for t, n in lines if (pat.lower() in t.plain.lower() if ci else pat in t.plain)]
    if words[:2] == ["wc", "-l"]:
        return [(Text(str(len(lines))), None)]
    if words[:1] == ["head"]:
        return lines[: int(words[-1].lstrip("-n") or 10) if words[-1].lstrip("-n").isdigit() else 10]
    return lines


# ─── The app ─────────────────────────────────────────────────────────────────────────────

CSS = """
Screen { color: $body; }
#top { height: 1; padding: 0 1; }
#top.protected { background: $error; }
#crumbs { width: 1fr; height: 1; }
.crumb { width: auto; color: $body; pointer: pointer; }
.crumb:hover { text-style: underline; color: $emph; }
.crumb.here { color: $emph; text-style: bold; }
.sep { width: auto; color: $muted; }
#live { width: auto; color: $muted; }
#top.protected .crumb, #top.protected .sep, #top.protected #live { color: $page; }

#body { height: 1fr; }
#content { width: 1fr; }
#here { height: auto; background: $raised; padding: 1 2; margin: 1 1 0 1; }
#work { height: 1fr; margin-top: 1; }
#below { width: 1fr; }
#below.narrow { width: 40; }
#indicator { width: auto; pointer: pointer; }
#indicator:hover { text-style: underline; }
#running { width: 1fr; height: 1fr; margin: 0 1 0 0; display: none; background: $page; }
#run-title { height: 1; background: $raised; padding: 0 2; }
#run-rows { height: 1fr; padding: 1 1; }
.run-row { height: 1; }
.run-line { width: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }
.act { width: auto; min-width: 3; padding: 0 1; color: $muted; pointer: pointer; }
.act:hover { color: $emph; background: $raised; }
#chat { width: 54; display: none; background: $raised; margin: 1 1 0 0; padding: 1 2; }
#chat-title { height: auto; }
#chat-agent { height: auto; margin-bottom: 1; }
#chat-log { height: 1fr; scrollbar-size-vertical: 1; }
.chat-line, .chat-answer { height: auto; margin-bottom: 1; }
.chat-you { height: auto; margin: 1 0; }
.chat-call { height: auto; }
.chat-link { height: 1; pointer: pointer; }
.chat-link:hover { background: $page; }
#chat-prompt { height: 1; background: $page; padding: 0 1; }
#chat-name { width: auto; margin-right: 1; color: $primary; text-style: bold; }
#chat-in { border: none; height: 1; background: $page; padding: 0; width: 1fr; }
#here-text { width: 1fr; height: auto; }
#spark-box { width: 34; height: auto; margin-left: 2; }
#spark-label { color: $muted; }
Sparkline { height: 2; }
Sparkline > .sparkline--max-color { color: $warning; }
Sparkline > .sparkline--min-color { color: $muted; }
Sparkline.ready > .sparkline--max-color { color: $success; }
Sparkline.ready > .sparkline--min-color { color: $error; }

#below-title { height: 1; color: $muted; padding: 0 2; }
#table { height: 1fr; margin: 0 1; }
DataTable { background: $page; scrollbar-size-vertical: 1; }
DataTable:focus { background-tint: $page 0%; }
DataTable > .datatable--header { background: $page; color: $muted; text-style: bold; }

#pane { height: 13; margin: 1 1 0 1; background: $raised; display: none; }
#pane-title { height: 1; padding: 0 2; color: $muted; pointer: pointer; }
#pane RichLog { background: $raised; padding: 0 2; scrollbar-size-vertical: 1; }

#cmdbar { height: 1; background: $raised; padding: 0 1; display: none; margin: 1 1 0 1; }
#cmd-prompt { width: 2; color: $primary; text-style: bold; }
#cmd { border: none; height: 1; background: $raised; padding: 0; width: 1fr; }

#commands { height: 1; background: $raised; padding: 0 2; margin: 1 1 0 1; }
.commands-label { width: auto; color: $muted; text-style: bold; margin-right: 2; }
#keys { height: 1; padding: 0 2; margin-top: 1; }
Hint { width: auto; margin-right: 3; color: $muted; pointer: pointer; }
#commands Hint { color: $body; }
Hint:hover { background: $page; color: $emph; }
#keys Hint:hover { background: $raised; }
#brand { width: 1fr; text-align: right; color: $muted; }

#console { width: 1fr; height: 1fr; margin: 0 1 0 0; display: none; }
#scope { height: 1; background: $raised; padding: 0 2; }
#scope.flash { background: $warning; }
#blocks { height: 1fr; padding: 0 1; scrollbar-size-vertical: 1; }
.intro { padding: 1 1; }
.block { height: auto; margin-top: 1; }
.block-head { height: 1; pointer: pointer; }
.block-head:hover { background: $raised; }
.head-line { width: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }
.head-status { width: auto; margin-left: 2; }
.head-button { width: 3; color: $muted; pointer: pointer; margin-left: 1; text-align: center; }
.head-button:hover { color: $emph; background: $page; }
.block-body { height: auto; padding-left: 2; }
.out { height: auto; text-wrap: nowrap; text-overflow: ellipsis; }
.out.link { pointer: pointer; }
.out.link:hover { background: $raised; text-style: underline; }
.divider-line { height: 1; }
#tool-prompt { height: 1; background: $raised; padding: 0 1; }
#tool-name { width: auto; margin-right: 1; }
#tin { border: none; height: 1; background: $raised; padding: 0; width: 1fr; }
CommandPalette { background: $page 70%; }
CommandPalette > Vertical { background: $raised; &:dark { background: $raised; } }
CommandPalette #--input { border: blank; background: $raised; }
CommandPalette #--input Input { background: $raised; }
CommandList { background: $raised; border-bottom: blank; }
CommandList > .option-list--option { color: $body; text-style: none; }
CommandList > .option-list--option-highlighted { background: $page; color: $emph; text-style: bold; }
CommandPalette > .command-palette--help-text { color: $muted; text-style: not bold; }
CommandPalette > .command-palette--highlight { color: $primary; text-style: bold; }
SearchIcon { color: $primary; }
Toast { background: $raised; color: $body; }
"""


class BcomeUI(App[None]):
    CSS = CSS
    TITLE = "bcome ui"
    COMMANDS = {PlacesProvider}
    BINDINGS = ([Binding(k, a, h, show=False) for k, _, a, h, _ in NAV if a != "command_palette"]
                + [Binding(c.key, f"run('{c.name}')", c.help, show=False) for c in BCOME_COMMANDS])

    def __init__(self, start: str | None) -> None:
        super().__init__()
        self.rng = random.Random(7)
        self.root = build_estate(self.rng)
        recompute(self.root)
        self.mode = "dark"
        self.start = start
        self.here: Node = self.root
        self.previous: Node | None = None
        self.loaded: set[str] = set()
        self.load_token = 0
        self.last_refresh = time.monotonic()
        self.refreshing = False
        self.paused = False
        self.flash: dict[str, float] = {}
        self.pane_mode = ""
        self.log_pods: list[Node] = []
        self.new_lines = 0
        self.log_source: Node | None = None
        self.console_tool = ""
        self.console_scope: Scope | None = None
        self.sessions: dict[str, list[BlockSpec]] = {}
        self.following: tuple[BlockSpec, BlockWidget] | None = None
        self.slot = ""  # what shares the main area with BELOW: "", "console" or "running"
        self.tunnels: list[Tunnel] = []
        self.tunnel_ids = 0
        self.quit_armed = False
        self.chat_open = False
        self.register_theme(make_theme("dark"))
        self.register_theme(make_theme("light"))
        self.theme = "bcome-dark"

    def role(self, name: str) -> str:
        return ROLES[self.mode][name]

    @property
    def main(self):  # noqa: ANN201 - the browsing screen, whatever is on top of it
        return self.screen_stack[0]

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return dict(ROLES["dark"])

    # ── layout ──
    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Horizontal(id="crumbs")
            yield Indicator(id="indicator")
            yield Static(id="live")
        with Horizontal(id="body"):
          with Vertical(id="content"):
            with Horizontal(id="here"):
                yield Static(id="here-text")
                with Vertical(id="spark-box"):
                    yield Static(id="spark-label")
                    yield Sparkline([], id="spark", summary_function=max)
            with Horizontal(id="work"):
              with Vertical(id="below"):
                yield Static(id="below-title")
                yield DataTable(id="table", cursor_type="row", show_row_labels=False)
              with Vertical(id="running"):
                yield Static(id="run-title")
                yield VerticalScroll(id="run-rows")
              with Vertical(id="console"):
                yield Static(id="scope")
                yield VerticalScroll(id="blocks")
                with Horizontal(id="tool-prompt"):
                    yield Static(id="tool-name")
                    yield ToolInput(id="tin", compact=True,
                                    placeholder="tab completes · ↑ history · | pipes · \\ runs a bcome command · esc closes")
            with Vertical(id="pane"):
                yield PaneTitle(id="pane-title")
                yield RichLog(id="cmdlog", wrap=False, markup=False)
                yield RichLog(id="logs", wrap=False, markup=False, max_lines=2000)
            with Horizontal(id="cmdbar"):
                yield Static(Text(":"), id="cmd-prompt")
                yield Input(id="cmd", compact=True, placeholder="any bcome command, run here · → accepts · esc closes",
                            suggester=SuggestFromList(["ls", "cd ", "go ", "help", "clear", "tunnels", "tunnel stop ",
                                                       "tunnel restart ", *(c.name for c in BCOME_COMMANDS)]))
            yield Horizontal(id="commands")
          with Vertical(id="chat"):
            yield Static(id="chat-title")
            yield Static(id="chat-agent")
            yield VerticalScroll(id="chat-log")
            with Horizontal(id="chat-prompt"):
                yield Static(Text("ask ›"), id="chat-name")
                yield Input(id="chat-in", compact=True, placeholder="ask about where you are · esc closes")
        with Horizontal(id="keys"):
            for _, shown, action, _, in_bar in NAV:
                if in_bar:
                    yield Hint(shown, {"descend": "go in", "up": "up", "command": "command", "command_palette": "go to",
                                       "keys": "keys", "quit": "quit", "ask": "ask"}[action], action)
            yield Static(Text("bcome ui · mock-up · invented data"), id="brand")

    def on_mount(self) -> None:
        self.set_columns()
        self.main.query_one("#chat-agent", Static).update(Text.assemble(
            ("agent ", self.role("muted")), ("claude", self.role("body")), (" over ACP · tools ", self.role("muted")),
            ("bcome mcp", self.role("body")), (" (read-only, logs off)\nmock-up: no agent runs; answers are canned "
                                               "from the invented data", self.role("muted"))))
        start = resolve(self.root, self.start) if self.start else None
        self.cd(start or resolve(self.root, "/demo-dev/shop/app/checkout"), record=False)
        self.set_interval(1, self.tick_clock)
        self.set_interval(REFRESH_SECONDS, self.refresh_data)
        self.set_interval(0.25, self.stream_log)
        self.main.query_one("#logs", RichLog).display = False
        self.main.query_one("#tin", ToolInput).suggester = ToolSuggester(self)

    # ── where you are ──
    def cd(self, node: Node, record: bool = True, select: Node | None = None, focus: bool = True) -> None:
        """Go to a node. The one way the place changes, as `cd` is in the shell."""
        if record and node is not self.here:
            self.previous = self.here
        came_from = self.here
        self.here = node
        if select is None and came_from.parent is node:
            select = came_from  # going up: the cursor lands where you came from
        self.draw_crumbs()
        self.draw_here()
        self.draw_commands()
        self.draw_below(select)
        if self.console_tool:
            new = scope_of(node)
            if new is None:
                self.close_console()
                self.notify("You left the cluster, so the kubectl pane closed.", timeout=3)
            elif not new.same(self.console_scope):
                self.stop_following()  # a follow belongs to the scope it started in
                env_changed = new.env is not self.console_scope.env
                self.console_scope = new
                if env_changed:
                    self.rebuild_blocks()
                else:
                    self.add_block(BlockSpec(f"scope is now {new.words()}", new, status="divider"))
                self.draw_scope(flash=True)
        if self.slot == "running":
            self.draw_running()
        if self.chat_open and record:
            self.chat_moved()
        if focus:
            self.focus_main()

    def focus_main(self) -> None:
        if self.console_tool:
            self.main.query_one("#tin", ToolInput).focus()
        else:
            self.main.query_one("#table", DataTable).focus()

    def draw_crumbs(self) -> None:
        crumbs = self.main.query_one("#crumbs", Horizontal)
        crumbs.remove_children()
        parts: list[Static] = []
        chain = self.here.chain()
        for i, n in enumerate(chain):
            if i > 1:
                parts.append(Static(Text(" › "), classes="sep"))
            elif i == 1:
                parts.append(Static(Text(" "), classes="sep"))
            parts.append(Crumb(n, here=n is self.here))
        crumbs.mount_all(parts)
        env = chain[1] if len(chain) > 1 else None
        self.main.query_one("#top", Horizontal).set_class(bool(env and env.protected), "protected")
        self.tick_clock()

    def draw_here(self) -> None:
        n = self.here
        text = Text.assemble((n.label if n.kind != "root" else "your estate", f"bold {self.role('emph')}"), "   ",
                             (KIND_WORD[n.kind], self.role("muted")), "   ", status_text(self, n))
        if n.facts and not self.slot:
            text.append("\n\n")
            width = max(len(k) for k, _ in n.facts) + 2
            for k, v in n.facts:
                text.append(f"{k:<{width}}", style=self.role("muted"))
                text.append(f"{v}\n", style=self.role("body"))
            text.rstrip()
        if n.kind in ("root", "env", "ns", "app") and not self.slot:
            found = problems(n)
            text.append("\n\n")
            if not found:
                text.append_text(Text.assemble((GLYPH[OK], P["green"]), (" nothing wrong below", self.role("muted"))))
            else:
                text.append(f"PROBLEMS BELOW · {len(found)}\n", style=f"bold {self.role('muted')}")
                for p in found[:5]:
                    rel = p.path[len(n.path):].lstrip("/") if p.path.startswith(n.path) else p.path
                    text.append_text(Text.assemble(status_text(self, p), "  ", (rel, self.role("body")), "\n"))
                text.rstrip()
        mine = self.tunnels_under(n)
        if mine:
            text.append("\n\n" if not self.slot else "   ")
            text.append_text(Text.assemble(("⇄ ", P["blue"]), (mine[0].address, f"bold {self.role('body')}"),
                                           (f" → {mine[0].label}:{mine[0].remote}", self.role("muted")),
                                           (f"   and {len(mine) - 1} more" if len(mine) > 1 else "", self.role("muted"))))
        self.main.query_one("#here-text", Static).update(text)
        box = self.main.query_one("#spark-box", Vertical)
        box.display = bool(n.series) and not self.slot
        if n.series:
            self.main.query_one("#spark-label", Static).update(Text(n.series_label))
            spark = self.main.query_one("#spark", Sparkline)
            spark.data = list(n.series)
            spark.set_class(n.kind in WORKLOADS, "ready")

    def commands_here(self) -> list[Cmd]:
        return [c for c in BCOME_COMMANDS if c.here(self.here)]

    def draw_commands(self) -> None:
        bar = self.main.query_one("#commands", Horizontal)
        bar.remove_children()
        here = self.commands_here()
        items: list[Static] = [Static(Text(f"AT {self.here.label.upper() if self.here.kind != 'root' else '/'}"),
                                      classes="commands-label")]
        if not here:
            items.append(Static(Text("no commands here: go in to do something", style=self.role("muted"))))
        for c in here:
            items.append(Hint(c.key, c.name, f"run('{c.name}')", tag="plugin" if c.plugin else ""))
        bar.mount_all(items)

    def draw_below(self, select: Node | None = None) -> None:
        n = self.here
        table = self.main.query_one("#table", DataTable)
        title = self.main.query_one("#below-title", Static)
        ns = next((c for c in n.chain() if c.kind == "ns"), None)
        if ns and ns.path not in self.loaded:  # first visit to a namespace: kubectl is still answering
            self.loaded.add(ns.path)
            self.load_token += 1
            token = self.load_token
            table.clear()
            for _ in range(min(len(n.children), 6) or 2):
                cells = ["", Text("━" * 18, style=self.role("raised")), Text("━━━━━━━━", style=self.role("raised")),
                         Text("━" * 26, style=self.role("raised"))]
                table.add_row(*cells[: len(table.columns)])
            title.update(Text.assemble(("◌ ", P["blue"]), (f"loading {ns.path} …", self.role("muted"))))
            self.set_timer(0.45 + self.rng.random() * 0.4, partial(self._loaded, token, select))
            return
        table.clear()
        for c in n.children:
            table.add_row(*self.row_cells(c), key=c.path)
        if n.children:
            title.update(Text(f"BELOW · {len(n.children)} {BELOW_WORD.get(n.kind, 'items')}".upper(),
                              style=f"bold {self.role('muted')}"))
            target = select if select in n.children else n.children[0]
            table.move_cursor(row=n.children.index(target))
        else:
            title.update(Text("NOTHING BELOW · this is a leaf: its commands are in the bar below",
                              style=self.role("muted")))

    def _loaded(self, token: int, select: Node | None) -> None:
        if token == self.load_token:
            self.draw_below(select)

    def highlighted(self) -> Node | None:
        table = self.main.query_one("#table", DataTable)
        if not self.here.children or table.row_count == 0:
            return None
        try:
            key = table.coordinate_to_cell_key((table.cursor_row, 0)).row_key.value
        except Exception:  # noqa: BLE001 - skeleton rows
            return None
        return next((c for c in self.here.children if c.path == key), None)

    def row_cells(self, n: Node) -> tuple[Text, ...]:
        on = n is self.highlighted_cache
        mark = Text("▌", style=P["blue"]) if on else Text(" ")
        name = Text(n.label, style=self.role("emph") if on else self.role("body"))
        name.append(" ›", style=self.role("muted"))
        if self.tunnels_under(n):
            name.append(" ⇄", style=P["blue"])
        status = status_text(self, n)
        if n.path in self.flash and time.monotonic() - self.flash[n.path] < 2.5:
            status.stylize(f"on {self.role('raised')} bold")
        if self.slot:  # narrow, beside a pane: the glyph says enough
            return mark, name, Text(GLYPH[n.health], style=ACCENT.get(n.health, self.role("muted")))
        return mark, name, status, Text(n.info, style=self.role("muted"))

    def set_columns(self) -> None:
        table = self.main.query_one("#table", DataTable)
        table.clear(columns=True)
        table.add_column(" ", key="mark", width=1)
        table.add_column("NAME", key="name")
        table.add_column("" if self.slot else "STATUS", key="status")
        if not self.slot:
            table.add_column("INFO", key="info")

    def set_slot(self, slot: str) -> None:
        """What shares the main area with BELOW, which narrows beside it."""
        if slot == self.slot:
            return
        if self.slot == "console" and slot != "console":
            self.stop_following()
            self.console_tool = ""
        self.slot = slot
        self.main.query_one("#below", Vertical).set_class(bool(slot), "narrow")
        self.main.query_one("#console", Vertical).styles.display = "block" if slot == "console" else "none"
        self.main.query_one("#running", Vertical).styles.display = "block" if slot == "running" else "none"
        selected = self.highlighted()
        self.set_columns()
        self.draw_below(selected)
        self.draw_here()

    highlighted_cache: Node | None = None

    @on(DataTable.RowHighlighted)
    def moved(self, event: DataTable.RowHighlighted) -> None:
        self.highlighted_cache = next((c for c in self.here.children if c.path == event.row_key.value), None)
        self.redraw_rows()

    @on(DataTable.RowSelected)
    def chosen(self, event: DataTable.RowSelected) -> None:
        node = next((c for c in self.here.children if c.path == event.row_key.value), None)
        if node:
            self.cd(node, focus=not self.slot)  # with a pane open, keep walking BELOW

    def redraw_rows(self) -> None:
        table = self.main.query_one("#table", DataTable)
        for n in self.here.children:
            if n.path in table.rows:
                for col, cell in zip(("mark", "name", "status", "info"), self.row_cells(n)):
                    table.update_cell(n.path, col, cell)

    # ── live data ──
    def tick_clock(self) -> None:
        age = int(time.monotonic() - self.last_refresh)
        protected = self.main.query_one("#top", Horizontal).has_class("protected")
        live = Text("PROTECTED   ", style="bold") if protected else Text()
        if self.refreshing:
            live.append_text(Text.assemble(("◌ ", P["blue"] if not protected else ""), "refreshing"))
        elif self.paused:
            live.append_text(Text(f"‖ paused · data {age}s old", style=P["yellow"] if not protected else "bold"))
        elif age > STALE_SECONDS:
            live.append_text(Text(f"! stale · {age}s old", style=P["yellow"] if not protected else "bold"))
        else:
            live.append_text(Text.assemble(("● ", P["green"] if not protected else ""), f"live · updated {age}s ago"))
        self.main.query_one("#live", Static).update(live)
        self.draw_indicator()
        if self.slot == "running":
            self.draw_running()
        if self.flash:
            self.redraw_rows()

    def refresh_data(self) -> None:
        if self.paused or self.refreshing:
            return
        self.refreshing = True
        self.tick_clock()
        self.set_timer(0.5 + self.rng.random() * 0.5, self._refreshed)  # kubectl and a token, roughly

    def _refreshed(self) -> None:
        self.refreshing = False
        pods = pods_of(self.root)
        flaky = next(p for p in pods if p.env.name == "demo-prod" and p.parent.name == "payments")
        if flaky.health == BAD:
            flaky.health, flaky.word, flaky.restarts = WARN, "Running", flaky.restarts + 1
        elif self.rng.random() < 0.5:
            flaky.health, flaky.word = BAD, "CrashLoopBackOff"
        changed = [flaky]
        for t in self.tunnels:
            if t.target is flaky and t.status in ("up", "reconnecting"):
                t.status = "reconnecting" if flaky.health == BAD else "up"
        if self.rng.random() < 0.6:
            p = self.rng.choice([p for p in pods if p.health == OK])
            p.restarts += 1
            changed.append(p)
        for p in pods:
            p.series = [*p.series[-29:], float(p.restarts)]
        before = {n.path: (n.health, n.word) for n in self.root.walk()}
        recompute(self.root)
        changed += [n for n in self.root.walk() if before.get(n.path) != (n.health, n.word)]
        now = time.monotonic()
        for n in changed:
            self.flash[n.path] = now
        self.flash = {k: v for k, v in self.flash.items() if now - v < 3}
        self.last_refresh = now
        self.redraw_rows()
        self.draw_here()
        self.tick_clock()

    # ── bottom pane: command log and logs ──
    def open_pane(self, mode: str) -> None:
        self.pane_mode = mode
        self.main.query_one("#pane", Vertical).styles.display = "block"
        self.main.query_one("#cmdlog", RichLog).display = mode == "commands"
        self.main.query_one("#logs", RichLog).display = mode == "logs"
        self.draw_pane_title()

    def close_pane(self) -> None:
        self.pane_mode = ""
        self.main.query_one("#pane", Vertical).styles.display = "none"

    def draw_pane_title(self) -> None:
        title = self.main.query_one("#pane-title", PaneTitle)
        if self.pane_mode == "commands":
            title.update(Text.assemble(("COMMAND LOG", "bold"), "  what ran, newest last · c hides"))
        elif self.pane_mode == "logs" and self.log_source:
            state = (Text.assemble(("‖ paused", f"bold {P['yellow']}"), " · ",
                                   (f"↓ {self.new_lines} new, click to follow", P["yellow"]))
                     if self.new_lines else Text("● following", style=P["green"]))
            title.update(Text.assemble(("LOGS", "bold"), "  ", self.log_source.path,
                                       f" · {len(self.log_pods)} pods · ", state, "  · esc closes"))

    def log_command(self, where: Node, words: str, argv: list[str], output: list[Text], ok: bool = True,
                    open_pane: bool = True) -> None:
        log = self.main.query_one("#cmdlog", RichLog)
        log.write(Text.assemble(("▸ ", P["blue"]), (datetime.now().strftime("%H:%M:%S"), self.role("muted")), "  ",
                                (where.path, self.role("body")), "  ", (words, f"bold {self.role('emph')}")))
        log.write(Text("  $ " + " ".join(argv), style=self.role("muted")))
        for line in output:
            log.write(Text("  ") + line)
        log.write(Text.assemble(("  ✓ " if ok else "  ✗ ", P["green"] if ok else P["red"]),
                                (f"{0.3 + self.rng.random():.1f}s", self.role("muted"))))
        log.write(Text(""))
        if open_pane and self.pane_mode != "commands":
            self.open_pane("commands")

    def follow_logs(self) -> None:
        log = self.main.query_one("#logs", RichLog)
        log.auto_scroll = True
        log.scroll_end(animate=False)
        self.new_lines = 0
        self.draw_pane_title()

    def stream_log(self) -> None:
        if self.following and self.rng.random() < 0.6:
            spec, widget = self.following
            line = fake_line(self.rng, spec.follow[0], self)
            spec.lines.append((line, None))
            blocks = self.main.query_one("#blocks", VerticalScroll)
            at_bottom = blocks.scroll_y >= blocks.max_scroll_y - 1
            widget.add_line(line)
            if at_bottom:
                self.call_after_refresh(blocks.scroll_end, animate=False)
        if self.pane_mode != "logs" or not self.log_pods:
            return
        log = self.main.query_one("#logs", RichLog)
        i = self.rng.randrange(len(self.log_pods))
        pod = self.log_pods[i]
        at_bottom = log.scroll_y >= log.max_scroll_y - 1
        log.auto_scroll = at_bottom
        log.write(Text.assemble((f"[{_short_pod(pod)}] ", STREAMS[i % len(STREAMS)]), fake_line(self.rng, pod, self)))
        if not at_bottom:
            self.new_lines += 1
            self.draw_pane_title()
        elif self.new_lines:
            self.new_lines = 0
            self.draw_pane_title()

    # ── the command line ──
    @on(Input.Submitted, "#cmd")
    def run_line(self, event: Input.Submitted) -> None:
        line = event.value.strip()
        event.input.value = ""
        self.close_cmd()
        if line:
            self.run_command_line(line)

    def close_cmd(self) -> None:
        self.main.query_one("#cmdbar", Horizontal).styles.display = "none"
        self.focus_main()

    def run_command_line(self, line: str) -> None:
        words = line.split()
        name, args = words[0], words[1:]
        here = self.here
        if name == "cd":
            target = resolve(here, args[0] if args else "/")
            if target:
                self.cd(target)
            else:
                self.log_command(here, line, ["bcome", *words], [
                    Text(f"✗ No such place: {args[0]}", style=f"bold {P['red']}"),
                    Text("→ ^p finds any place by name", style=P["blue"])], ok=False)
        elif name == "go" and args:
            hits = sorted((n for n in self.root.walk() if args[0] in n.name), key=lambda n: len(n.path))
            self.cd(hits[0]) if hits else self.notify(f"Nothing matches {args[0]}", severity="warning")
        elif name == "ls":
            rows = [Text.assemble((f"{n.label:<36}", self.role("body")), status_text(self, n)) for n in here.children]
            self.log_command(here, line, ["bcome", here.path, "ls"], rows)
        elif name == "clear":
            self.main.query_one("#cmdlog", RichLog).clear()
        elif name == "tunnels":
            self.action_running()
        elif name == "tunnel" and args[:1] in (["stop"], ["restart"]):
            which = args[1] if len(args) > 1 else ""
            chosen = self.tunnels[:] if which == "all" else [t for t in self.tunnels if str(t.id) == which]
            if not chosen:
                self.notify(f"No tunnel {which or '(give an ID or all)'}. :tunnels lists them.", severity="warning")
            for t in chosen:
                self.stop_tunnel(t) if args[0] == "stop" else self.restart_tunnel(t)
        elif name == "help":
            out = [Text.assemble((f"{c.name:<10}", f"bold {P['blue']}"), (c.help, self.role("body")),
                                 ("  plugin" if c.plugin else "", P["magenta"])) for c in self.commands_here()]
            out += [Text.assemble((f"{w:<10}", f"bold {P['blue']}"), (h, self.role("body"))) for w, h in (
                ("cd PATH", "go to a place"), ("go TEXT", "go to the best match"), ("ls", "list what is below"))]
            self.log_command(here, line, ["bcome", here.path, "help"], out)
        else:
            cmd = next((c for c in BCOME_COMMANDS if c.name == name), None)
            if cmd is None:
                self.log_command(here, line, ["bcome", *words], [
                    Text(f"✗ Unknown command: {name}", style=f"bold {P['red']}"),
                    Text("→ :help lists the commands here", style=P["blue"])], ok=False)
            else:
                self.action_run(name)

    # ── actions ──
    def action_descend(self) -> None:
        node = self.highlighted()
        if node:
            self.cd(node)

    def action_up(self) -> None:
        if self.main.query_one("#cmdbar", Horizontal).styles.display != "none":
            self.close_cmd()
        elif self.chat_open and self.focused is self.main.query_one("#chat-in", Input):
            self.action_ask()
        elif self.console_tool:
            self.close_console()
        elif self.slot == "running":
            self.set_slot("")
            self.focus_main()
        elif self.pane_mode:
            self.close_pane()
        elif self.here.parent:
            self.cd(self.here.parent)

    def action_previous(self) -> None:
        if self.previous:
            self.cd(self.previous)

    def action_command(self) -> None:
        self.main.query_one("#cmdbar", Horizontal).styles.display = "block"
        self.main.query_one("#cmd", Input).focus()

    def action_cmdlog(self) -> None:
        self.close_pane() if self.pane_mode == "commands" else self.open_pane("commands")

    def action_pause(self) -> None:
        self.paused = not self.paused
        self.tick_clock()

    def action_theme(self) -> None:
        self.mode = "light" if self.mode == "dark" else "dark"
        self.theme = f"bcome-{self.mode}"
        self.cd(self.here, record=False, select=self.highlighted())

    def action_keys(self) -> None:
        self.push_screen(KeysScreen())

    def action_run(self, name: str) -> None:
        """Run a command at the place you are, never at the highlighted row."""
        cmd = next(c for c in BCOME_COMMANDS if c.name == name)
        n = self.here
        if not cmd.here(n):
            where = ", ".join(sorted(KIND_WORD[k] for k in cmd.applies))
            self.notify(f"{name} doesn't apply at a {KIND_WORD[n.kind]}. It works at: {where}.",
                        severity="warning", timeout=4)
            return
        getattr(self, f"cmd_{name}")(n)

    def cmd_logs(self, n: Node) -> None:
        self.log_source, self.log_pods, self.new_lines = n, pods_of(n if n.kind != "ctr" else n.parent)[:6], 0
        self.main.query_one("#logs", RichLog).clear()
        self.open_pane("logs")
        self.follow_logs()

    def cmd_describe(self, n: Node) -> None:
        out = [Text.assemble((f"{k + ':':<14}", self.role("muted")), (v, self.role("body"))) for k, v in n.facts]
        self.log_command(n, "describe", kubectl(n, "describe", n.kind, n.name), out)

    def cmd_events(self, n: Node) -> None:
        rows = ["LAST SEEN  TYPE     REASON      OBJECT"]
        for p in (pods_of(n) or [n])[:4]:
            rows.append(f"{self.rng.randint(1, 9)}m         "
                        + ("Warning  BackOff     " if p.health == BAD else "Normal   Pulled      ") + p.label)
        self.log_command(n, "events", kubectl(n, "events"), [Text(r, style=self.role("body")) for r in rows])

    def cmd_api(self, n: Node) -> None:
        routes = [("GET", f"/{n.name}", "list"), ("GET", f"/{n.name}/{{id}}", "fetch one"),
                  ("POST", f"/{n.name}", "create"), ("GET", "/health", "liveness")]
        out = [Text.assemble((f"{m:<6}", f"bold {P['cyan']}"), (f"{p:<26}", self.role("body")), (d, self.role("muted")))
               for m, p, d in routes]
        self.log_command(n, "api  (plugin)", ["bcome", n.path, "api"], out)

    def cmd_exec(self, n: Node) -> None:
        pod = n if n.kind == "po" else n.parent
        ctr = n.name if n.kind == "ctr" else "app"
        argv = kubectl(pod, "exec", "-it", pod.name, "-c", ctr, "--", "sh")
        self.open_terminal(argv, lambda how: self.log_command(n, "exec", argv, [Text(how, style=self.role("muted"))],
                                                              open_pane=False))

    def cmd_kubectl(self, n: Node) -> None:
        self.open_console("kubectl")

    def cmd_helm(self, n: Node) -> None:
        self.open_console("helm")

    # ── the kubectl / Helm pane ──
    def open_console(self, tool: str) -> None:
        scope = scope_of(self.here)
        if scope is None:
            self.notify("Go into an environment first: kubectl needs a cluster.", severity="warning")
            return
        self.close_pane()
        self.stop_following()
        self.set_slot("console")
        self.console_tool, self.console_scope = tool, scope
        self.draw_here()
        self.draw_scope(flash=False)
        self.rebuild_blocks()
        self.focus_main()

    def close_console(self) -> None:
        self.set_slot("")
        self.focus_main()

    def draw_scope(self, flash: bool) -> None:
        s = self.console_scope
        assert s
        body, muted = self.role("body"), self.role("muted")
        text = Text.assemble((self.console_tool, f"bold {self.role('emph')}"), ("   context ", muted),
                             (s.env.name, f"bold {body}"), ("   namespace ", muted),
                             (s.ns.name, f"bold {body}") if s.ns else ("none: go into one", P["yellow"]), "   ",
                             ("PROTECTED: changes ask for the name", f"bold {P['red']}") if s.env.protected
                             else ("changes run without asking", muted))
        scope = self.main.query_one("#scope", Static)
        scope.set_class(flash, "flash")
        if flash:  # a short band, readable: the same words in the page colour on yellow
            scope.update(Text(f"{text.plain}   ← the scope moved", style=f"bold {self.role('page')}"))
            self.set_timer(1.6, partial(self.redraw_scope))
        else:
            scope.update(text)
        name = "k ›" if self.console_tool == "kubectl" else "helm ›"
        self.main.query_one("#tool-name", Static).update(Text(name, style=f"bold {P['blue']}"))

    def redraw_scope(self) -> None:
        if self.console_tool:
            self.draw_scope(flash=False)

    def session_key(self) -> str:
        assert self.console_scope
        return f"{self.console_tool}:{self.console_scope.env.name}"

    def rebuild_blocks(self) -> None:
        blocks = self.main.query_one("#blocks", VerticalScroll)
        blocks.remove_children()
        specs = self.sessions.setdefault(self.session_key(), [])
        widgets: list[Static | BlockWidget] = []
        if not specs:
            tries = ("get pods   ·   get pods | grep check   ·   describe deploy/checkout   ·   logs -f POD   ·   "
                     "rollout restart deploy/checkout   ·   \\cd ..") if self.console_tool == "kubectl" else (
                     "list   ·   status checkout   ·   history checkout")
            widgets.append(Static(Text.assemble(
                (f"{self.console_tool} runs here, through bcome's kubeconfig. Each command becomes a block: click "
                 "its line to fold it, ⧉ copies, ↻ runs it again. Names in the output are links.\n\nTry:  ",
                 self.role("muted")), (tries, self.role("body"))), classes="intro"))
        widgets += [BlockWidget(spec, self.console_tool) for spec in specs]
        blocks.mount_all(widgets)
        self.call_after_refresh(blocks.scroll_end, animate=False)

    def add_block(self, spec: BlockSpec) -> BlockWidget:
        self.sessions.setdefault(self.session_key(), []).append(spec)
        blocks = self.main.query_one("#blocks", VerticalScroll)
        for intro in blocks.query(".intro"):
            intro.remove()
        widget = BlockWidget(spec, self.console_tool)
        blocks.mount(widget)
        self.call_after_refresh(blocks.scroll_end, animate=False)
        return widget

    def scope_resources(self) -> list[Node]:
        s = self.console_scope
        if not s or not s.ns:
            return []
        return [n for n in s.ns.walk() if n.kind in set(KIND_ALIASES.values())]

    def find_in_scope(self, words: list[str]) -> Node | None:
        pool = self.scope_resources()
        if not words:
            return None
        if "/" in words[0]:
            kind, name = words[0].split("/", 1)
            return next((n for n in pool if n.kind == KIND_ALIASES.get(kind) and n.name == name), None)
        if len(words) >= 2 and words[0] in KIND_ALIASES:
            return next((n for n in pool if n.kind == KIND_ALIASES[words[0]] and n.name == words[1]), None)
        return next((n for n in pool if n.name == words[0] and n.kind == "po"), None) or next(
            (n for n in pool if n.name == words[0]), None)

    def stop_following(self) -> None:
        if self.following:
            spec, widget = self.following
            spec.status = "stopped"
            widget.refresh_status()
            self.following = None

    @on(Input.Submitted, "#tin")
    def tool_submitted(self, event: Input.Submitted) -> None:
        line = event.value.strip()
        tin = self.main.query_one("#tin", ToolInput)
        tin.value = ""
        if line:
            tin.history.append(line)
            tin.at = len(tin.history)
            self.run_tool_line(line)

    def run_tool_line(self, line: str) -> None:
        if line.startswith("\\"):
            self.run_command_line(line[1:].strip() or "help")
            return
        self.stop_following()
        scope = self.console_scope
        assert scope
        command, bar, pipeline = line.partition("|")
        try:
            argv = shlex.split(command)
        except ValueError as exc:
            self.add_block(BlockSpec(line, scope, [(Text(f"✗ {exc}", style=P["red"]), None)], "error"))
            return
        verb = argv[0] if argv else ""
        spec = BlockSpec(line, scope, secs=0.3 + self.rng.random() * 0.8)
        kubectl_tool = self.console_tool == "kubectl"
        where = scope.ns or scope.env
        full = kubectl(where, *argv) if kubectl_tool else ["helm", "--kube-context", f"…-{scope.env.name}-cluster",
                                                            *(["--namespace", scope.ns.name] if scope.ns else []), *argv]
        if kubectl_tool and verb in TERMINAL:
            def opened(how: str) -> None:
                spec.status = "split" if how.startswith("opened in") else "handed"
                self.add_block(spec)
            self.open_terminal(full, opened)
            return
        if kubectl_tool and verb == "port-forward":
            target = self.find_in_scope([w for w in argv[1:] if not w.startswith("-") and ":" not in w and
                                         not w.isdigit()])
            ports = next((w for w in argv[1:] if w.replace(":", "").isdigit()), "8080")
            local, _, remote = ports.rpartition(":")
            if not target:
                spec.lines, spec.status = [(Text("error: port-forward needs a pod, service or deploy here",
                                                 style=P["red"]), None)], "error"
                self.add_block(spec)
                return
            t = self.add_tunnel(target, int(remote), "the kubectl pane", int(local) if local else None)
            spec.status = "held"
            spec.lines = [(Text.assemble(("⇄ ", P["blue"]), (t.address, f"bold {self.role('body')}"),
                                         (f" → {target.label}:{remote}", self.role("muted"))), target)]
            self.add_block(spec)
            return
        if kubectl_tool and verb == "logs" and ("-f" in argv or "--follow" in argv):
            target = self.find_in_scope([w for w in argv[1:] if not w.startswith("-")])
            if not target or target.kind != "po":
                spec.lines, spec.status = [(Text("error: logs -f needs a pod name here", style=P["red"]), None)], "error"
                self.add_block(spec)
                return
            spec.status, spec.follow = "following", [target]
            spec.lines = [(fake_line(self.rng, target, self), None) for _ in range(3)]
            self.following = (spec, self.add_block(spec))
            return
        changes = (verb in CHANGES) if kubectl_tool else verb in ("upgrade", "rollback", "uninstall", "install")

        def run() -> None:
            lines, ok = (fake_kubectl if kubectl_tool else fake_helm)(self, scope, argv)
            if bar and pipeline.strip():
                lines = run_pipe(lines, pipeline.strip())
            spec.lines, spec.status = lines, "ok" if ok else "error"
            self.add_block(spec)
            if ok and changes:
                for _, node in lines:
                    if node:
                        self.flash[node.path] = time.monotonic()

        if changes and scope.env.protected:
            target = self.find_in_scope(argv[2:] if verb == "rollout" else argv[1:]) or where
            screen = ConfirmScreen(f"Run this in {scope.env.name}?",
                                   f"It changes {target.label} in a protected environment.",
                                   " ".join(full), scope.env, "Run")

            def done(ok: bool | None) -> None:
                if ok:
                    run()
                else:
                    spec.status = "cancelled"
                    self.add_block(spec)
                self.focus_main()

            self.push_screen(screen, done)
            return
        run()

    def block_action(self, block: BlockWidget, what: str) -> None:
        spec = block.spec
        if what == "copy":
            self.copy_to_clipboard("\n".join(t.plain for t, _ in spec.lines))
            self.notify(f"Copied {len(spec.lines)} lines.", timeout=2)
        elif what == "rerun":
            self.run_tool_line(spec.line)
        elif what == "stop":
            self.stop_following()

    def hand_over(self, argv: list[str]) -> None:
        """Commands that need the terminal: the full-screen view steps aside, then comes back."""
        try:
            if self.is_headless:
                raise RuntimeError("no terminal")
            with self.suspend():
                print("\n  bcome ui has stepped aside. In bcome this would now run:\n")
                print("    " + " ".join(argv) + "\n")
                input("  (mock-up) press Enter to return to bcome ui ")
        except Exception:  # noqa: BLE001 - no terminal to hand over (headless tests)
            self.notify("Would hand the terminal to: " + " ".join(argv[:4]) + " …", timeout=3)
        if not self.console_tool:  # the kubectl pane records it as a block instead
            self.log_command(self.here, argv[-1], argv, [Text("terminal handed over, and back", style=self.role("muted"))])

    # ── tunnels held by bcome (D40) ──
    def tunnels_under(self, n: Node) -> list[Tunnel]:
        return [t for t in self.tunnels if t.target is n or n in t.target.chain()]

    def add_tunnel(self, target: Node, remote: int, held_by: str, local: int | None = None,
                   label: str | None = None) -> Tunnel:
        used = {t.local for t in self.tunnels}
        if local is None or local in used:
            local = 18080
            while local in used:
                local += 1
        self.tunnel_ids += 1
        t = Tunnel(self.tunnel_ids, target, label or target.label, local, remote, held_by)
        self.tunnels.append(t)
        self.set_timer(0.5 + self.rng.random() * 0.6, partial(self._tunnel_up, t))
        self.log_command(target, f"tunnel {t.address}", kubectl(target, "port-forward", f"{target.kind}/{target.name}",
                                                                f"{local}:{remote}"),
                         [Text(f"held by bcome as tunnel {t.id}, for {held_by}", style=self.role("muted"))],
                         open_pane=False)
        self.after_tunnels_changed()
        return t

    def _tunnel_up(self, t: Tunnel) -> None:
        if t in self.tunnels and t.status in ("connecting", "reconnecting"):
            t.status = "up"
            self.after_tunnels_changed()

    def stop_tunnel(self, t: Tunnel) -> None:
        if t in self.tunnels:
            self.tunnels.remove(t)
            self.notify(f"Stopped tunnel {t.id}: {t.address}.", timeout=2)
            self.after_tunnels_changed()

    def restart_tunnel(self, t: Tunnel) -> None:
        t.status, t.started = "reconnecting", time.monotonic()
        if t.target.kind == "po":
            t.label = t.target.label  # a replaced pod: move to the pod that took its place
        self.set_timer(0.6, partial(self._tunnel_up, t))
        self.after_tunnels_changed()

    def after_tunnels_changed(self) -> None:
        self.draw_indicator()
        self.redraw_rows()
        self.draw_here()
        if self.slot == "running":
            self.draw_running()

    def draw_indicator(self) -> None:
        ind = self.main.query_one("#indicator", Indicator)
        follows = int(bool(self.following)) + int(self.pane_mode == "logs")
        if not self.tunnels and not follows:
            ind.display = False
            return
        ind.display = True
        text = Text()
        if self.tunnels:
            bad = any(t.status != "up" for t in self.tunnels)
            text.append(f"⇄ {len(self.tunnels)}", style=f"bold {P['yellow'] if bad else P['blue']}")
        if follows:
            text.append(f"  ● {follows} following", style=P["green"])
        text.append("   ")
        ind.update(text)

    def cmd_tunnel(self, n: Node) -> None:
        targets = [n] if n.kind in ("po", "svc") else pods_of(n)
        made = [self.add_tunnel(t, 8080, "you") for t in targets]
        first, last = made[0].local, made[-1].local
        self.notify(f"⇄ {len(made)} tunnel{'s' if len(made) > 1 else ''}: localhost:{first}"
                    f"{f'–{last}' if last != first else ''}. w lists them.", timeout=4)
        self.action_running()

    def action_running(self) -> None:
        if self.slot == "running":
            self.set_slot("")
            self.focus_main()
            return
        self.close_pane()
        self.set_slot("running")
        self.draw_running()

    def draw_running(self) -> None:
        rows = self.main.query_one("#run-rows", VerticalScroll)
        rows.remove_children()
        follows: list[tuple[str, object]] = []
        if self.following:
            follows.append((f"logs -f {self.following[0].follow[0].label}", self.stop_following))
        if self.pane_mode == "logs" and self.log_source:
            follows.append((f"logs {self.log_source.path}", self.close_pane))
        self.main.query_one("#run-title", Static).update(Text.assemble(
            ("RUNNING", "bold"), f"  {len(self.tunnels)} tunnel{'s' if len(self.tunnels) != 1 else ''}"
            f" · {len(follows)} follow{'s' if len(follows) != 1 else ''}   ",
            ("held by bcome until you stop them or quit · esc closes", self.role("muted"))))
        widgets: list[Horizontal | Static] = []
        if not self.tunnels and not follows:
            widgets.append(Static(Text("Nothing running. f at an app, workload, service or pod opens a tunnel; "
                                       "port-forward in the kubectl pane does too.", style=self.role("muted")),
                                  classes="intro"))
        now = time.monotonic()
        for t in self.tunnels:
            glyph, colour = TUNNEL_LOOK[t.status]
            age = int(now - t.started)
            line = Text.assemble((f"{t.id:>2} ", self.role("muted")), (glyph + " ", colour),
                                 (f"{t.address:<16}", f"bold {self.role('body')}"),
                                 (f"→ {t.label}:{t.remote}", self.role("body")),
                                 (f"   {t.status} · {age // 60}m{age % 60:02d}s · {t.held_by}",
                                  colour if t.status != "up" else self.role("muted")))
            row = Horizontal(Static(line, classes="run-line"),
                             Act("↗", "open in a browser", partial(self.open_url, f"http://{t.address}")),
                             Act("⧉", "copy the address", partial(self._copy, t.address)),
                             Act("→", "go to the target", partial(self.cd, t.target)),
                             Act("↻", "move to the new pod" if t.status == "pod gone" else "restart",
                                 partial(self.restart_tunnel, t)),
                             Act("■", "stop", partial(self.stop_tunnel, t)), classes="run-row")
            widgets.append(row)
        for words, stop in follows:
            widgets.append(Horizontal(Static(Text.assemble(("   ● ", P["green"]), (words, self.role("body")),
                                                           ("   following", self.role("muted"))), classes="run-line"),
                                      Act("■", "stop", stop), classes="run-row"))
        if self.tunnels:
            widgets.append(Horizontal(Static(Text(""), classes="run-line"),
                                      Act("■ stop all", "stop every tunnel", self.stop_all), classes="run-row"))
        rows.mount_all(widgets)

    def _copy(self, text: str) -> None:
        self.copy_to_clipboard(text)
        self.notify(f"Copied {text}.", timeout=2)

    def stop_all(self) -> None:
        n = len(self.tunnels)
        self.tunnels.clear()
        self.notify(f"Stopped {n} tunnels.", timeout=2)
        self.after_tunnels_changed()

    def action_quit(self) -> None:
        if self.tunnels and not self.quit_armed:
            self.quit_armed = True
            self.notify(f"{len(self.tunnels)} tunnels are open and will close. Press q again to quit.",
                        severity="warning", timeout=3)
            self.set_timer(3, partial(setattr, self, "quit_armed", False))
            return
        self.exit()

    # ── programs that need a terminal: a split beside bcome ui (D41) ──
    def open_terminal(self, argv: list[str], done: object) -> None:
        """Open a program in an iTerm2 split; step aside where that can't be done."""
        line = " ".join(argv)
        in_iterm = os.environ.get("TERM_PROGRAM") == "iTerm.app" or os.environ.get("LC_TERMINAL") == "iTerm2"
        if self.is_headless:
            self.notify(f"Would open in a split: {line[:60]} …", timeout=3)
            done(f"opened in a split (headless test: nothing opened): {line}")  # type: ignore[operator]
            return
        if os.environ.get("BCOME_UI_TERMINAL", "split") == "split" and in_iterm:
            self.run_worker(partial(self._split, argv, done), thread=True, group="split")
            return
        self.hand_over(argv)
        done("handed the terminal over, and back")  # type: ignore[operator]

    def _split(self, argv: list[str], done: object) -> None:
        shown = " ".join(argv)
        script = ("printf '\\n  bcome ui opened this split. In bcome it would run:\\n\\n    %s\\n\\n"
                  "  (mock-up: nothing was run)\\n\\n  press Enter to close this pane ' " + shlex.quote(shown)
                  + "; read x")
        command = "/bin/sh -c " + shlex.quote(script)
        quoted = command.replace("\\", "\\\\").replace('"', '\\"')
        result = subprocess.run(["osascript", "-e", 'tell application "iTerm2"',
                                 "-e", "tell current session of current window",
                                 "-e", f'split vertically with default profile command "{quoted}"',
                                 "-e", "end tell", "-e", "end tell"],
                                capture_output=True, text=True, timeout=30)

        def report() -> None:
            if result.returncode == 0:
                self.notify("Opened in a split beside bcome ui.", timeout=3)
                done(f"opened in a split: {shown}")  # type: ignore[operator]
            else:
                self.notify(f"Couldn't split iTerm2: {result.stderr.strip()[:90]}. Stepping aside instead.",
                            severity="warning", timeout=5)
                self.hand_over(argv)
                done("handed the terminal over, and back")  # type: ignore[operator]

        self.call_from_thread(report)

    def cmd_rds(self, n: Node) -> None:
        """A mock plugin: a tunnel to the app's database, held by bcome, then psql in a split."""
        t = self.add_tunnel(n, 5432, "the rds plugin", 15432, label="rds payments-db (via pod rds-proxy)")
        argv = ["psql", "-h", "localhost", "-p", str(t.local), "-U", "readonly", "payments"]
        self.open_terminal(argv, lambda how: self.log_command(n, "rds  (plugin)", argv, [
            Text(f"tunnel {t.id} {t.address} held by bcome for the rds plugin", style=self.role("muted")),
            Text(how, style=self.role("muted"))], open_pane=False))

    # ── the AI chat (D42): a side panel that follows you; canned in the mock-up ──
    def action_ask(self) -> None:
        chat = self.main.query_one("#chat", Vertical)
        self.chat_open = not self.chat_open
        chat.styles.display = "block" if self.chat_open else "none"
        if self.chat_open:
            self.draw_chat_title()
            if not self.main.query_one("#chat-log", VerticalScroll).children:
                self.chat_say(Text("Ask about what you're looking at. I see where you are and read the estate "
                                   "through bcome's read-only tools; I can't change anything.",
                                   style=self.role("muted")))
            self.main.query_one("#chat-in", Input).focus()
        else:
            self.workers.cancel_group(self, "chat")
            self.focus_main()

    def draw_chat_title(self) -> None:
        self.main.query_one("#chat-title", Static).update(Text.assemble(
            ("ASK", f"bold {self.role('emph')}"), ("  about ", self.role("muted")), (self.here.path, self.role("body"))))

    def chat_moved(self) -> None:
        self.draw_chat_title()
        self.chat_say(Text(f"── you're now at {self.here.path} ──", style=self.role("muted")))

    def chat_say(self, text: Text, node: Node | None = None, classes: str = "chat-line") -> Static:
        log = self.main.query_one("#chat-log", VerticalScroll)
        w = LineWidget(text, node) if node else Static(text, classes=classes)
        if node:
            w.add_class("chat-link")
        log.mount(w)
        self.call_after_refresh(log.scroll_end, animate=False)
        return w

    @on(Input.Submitted, "#chat-in")
    def chat_submitted(self, event: Input.Submitted) -> None:
        question = event.value.strip()
        event.input.value = ""
        if question:
            self.chat_say(Text.assemble(("you  ", f"bold {P['blue']}"), (question, self.role("body"))),
                          classes="chat-you")
            self.run_worker(self.chat_turn(question, self.here), group="chat", exclusive=True)

    async def chat_turn(self, question: str, here: Node) -> None:
        calls, answer, links = canned_answer(self, here)
        for call, note in calls:
            row = self.chat_say(Text.assemble(("  ◌ ", P["blue"]), (call, self.role("muted"))), classes="chat-call")
            await asyncio.sleep(0.5 + self.rng.random() * 0.5)
            row.update(Text.assemble(("  ✓ ", P["green"]), (call, self.role("muted")),
                                     (f"   {note}" if note else "", P["yellow"])))
        out = self.chat_say(Text(""), classes="chat-answer")
        shown = ""
        for word in answer.split(" "):
            shown += word + " "
            out.update(Text(shown.rstrip(), style=self.role("body")))
            await asyncio.sleep(0.025)
        for node, why in links:
            self.chat_say(Text.assemble(("  → ", P["blue"]), (node.path, f"underline {self.role('body')}"),
                                        (f"   {why}", self.role("muted"))), node)

    def cmd_restart(self, n: Node) -> None:
        argv = kubectl(n, "rollout", "restart", f"{n.kind}/{n.name}")
        screen = ConfirmScreen(f"Restart {n.label} in {n.env.name}?",
                               f"Replaces its {len(n.children)} pods one at a time. Traffic keeps flowing if "
                               f"the readiness checks pass.", " ".join(argv), n.env, "Restart")

        def done(ok: bool | None) -> None:
            if not ok:
                self.notify("Nothing changed.", timeout=2)
                return
            n.health, n.word = PENDING, "restarting…"
            self.flash[n.path] = time.monotonic()
            self.draw_here()
            self.log_command(n, "restart", argv, [Text(f"{n.kind}/{n.name} restarted", style=self.role("body"))])
            self.set_timer(2.5, partial(self._restarted, n))

        self.push_screen(screen, done)

    def _restarted(self, n: Node) -> None:
        for t in self.tunnels:
            if t.target in n.children:
                t.status = "pod gone"
        for p in n.children:
            p.name = f"{n.name}-{_hex(self.rng, 9)}-{_suffix(self.rng)}"
            p.path = p.path.rsplit("/", 1)[0] + "/" + p.name
            p.restarts, p.health, p.word = 0, OK, "Running"
        n.health = OK
        recompute(self.root)
        self.flash[n.path] = time.monotonic()
        if self.here is n:
            self.cd(n, record=False)
        self.notify(f"{n.label} restarted: {len(n.children)} new pods ready.", title="✓ Done", timeout=4)


def canned_answer(app: BcomeUI, here: Node) -> tuple[list[tuple[str, str]], str, list[tuple[Node, str]]]:
    """What a real agent might answer, built from the invented estate. Tool calls, the answer, links."""
    found = problems(here) or [n for n in [here, *here.children] if n.health in (WARN, BAD)]
    calls = [(f"status {here.path}", "")]
    if not found:
        pods = pods_of(here)
        images = sorted({dict(d.facts).get("image", "") for d in here.walk() if d.kind in WORKLOADS})
        calls.append((f"query {here.path}/**/po  .status.containerStatuses[*].restartCount", ""))
        return calls, (f"Nothing is wrong at {here.path}. {len(pods)} pod{'s' if len(pods) != 1 else ''} running"
                       f"{', images ' + ', '.join(i for i in images if i) if images else ''}. If something feels off, "
                       "ask me about a specific symptom (latency, errors) and I'll look closer."), []
    p = found[0]
    calls.append((f"explain {p.path}", "log lines withheld: mcp.sensitive is off" if p.kind == "po" else ""))
    if p.word == "ImagePullBackOff" or p.word == "rollout stalled":
        pod = p if p.kind == "po" else next((c for c in p.children if c.word == "ImagePullBackOff"), p)
        dep = pod.parent if pod.kind == "po" else p
        return calls, (f"The rollout of {dep.name} to 1.44 is stuck. Its new pod can't pull {dep.name}:1.44: the "
                       "tag isn't in the registry, so it has been in ImagePullBackOff for 14 minutes and the progress "
                       "deadline has passed. The 1.43 pods are still serving, so users shouldn't notice yet. Check the "
                       f"image was pushed, or roll back with `kubectl rollout undo deploy/{dep.name}`. I can only read, "
                       "so that's yours to run."), [(pod, "the pod that can't start"), (dep, "the stalled deployment")]
    if p.kind == "po" and (p.health == BAD or p.restarts >= 3):
        sibling = next((c for c in p.parent.children if c is not p and c.health == OK), None)
        return calls, (f"{p.name} keeps restarting: {p.restarts} restarts, {p.word} right now. Its events say "
                       "BackOff restarting failed container, after the container started and ran for a while, so it "
                       "fails at run time rather than on start. Log lines are off for me, so I can't see why: `l` "
                       "here shows them to you. "
                       + (f"The other replica, {sibling.name}, is healthy, so the service is degraded, not down."
                          if sibling else "")), [(p, "the restarting pod")] + ([(sibling, "a healthy replica")]
                                                                               if sibling else [])
    if p.kind == "cj":
        return calls, (f"{p.name}'s last run failed with exit code 1 six minutes ago; the next run is due at the "
                       "next quarter hour. The failed job's logs would say why; log lines are off for me, so open "
                       "them with `l` on the job."), [(p, "the failing cronjob")]
    return calls, f"{p.label} reports {p.word}.", [(p, "")]


# ─── Small helpers ───────────────────────────────────────────────────────────────────────

def _short(action: str) -> str:
    return {"open": "open", "jump": "jump", "logs": "logs", "command": "command", "command_palette": "find",
            "keys": "keys", "quit": "quit"}.get(action, action)


def _relative(base: Node, n: Node) -> str:
    rel = n.path[len(base.path):].lstrip("/") if n.path.startswith(base.path) else n.path
    return rel.rsplit("/", 2)[0] + "/  " if rel.count("/") >= 2 else ""


def _short_pod(pod: Node) -> str:
    return pod.name.rsplit("-", 1)[-1] if pod.parent and pod.parent.kind == "deploy" else pod.name


def kubectl(n: Node, *args: str) -> list[str]:
    env = n.env or n
    account = dict(env.facts).get("account", "123456789012")
    argv = ["kubectl", "--kubeconfig", "~/.kube/bcome-eks", "--context", f"bcome-{account}-{env.name}-cluster"]
    ns = next((c.name for c in n.chain() if c.kind == "ns"), None)
    if ns:
        argv += ["-n", ns]
    return argv + list(args)


def fake_line(rng: random.Random, pod: Node, app: BcomeUI) -> Text:
    owner = pod.parent.name if pod.parent else "app"
    if pod.health == BAD or (pod.health == WARN and rng.random() < 0.3):
        return Text.assemble(("ERROR ", f"bold {P['red']}"), (f"{owner}: upstream connect error, retrying in 2s",
                                                              app.role("body")))
    if rng.random() < 0.08:
        return Text.assemble(("WARN  ", P["yellow"]), (f"{owner}: slow response from cache ({rng.randint(300, 900)}ms)",
                                                       app.role("body")))
    route = rng.choice(["/health", f"/{owner}", f"/{owner}/items", f"/{owner}/v2/session"])
    code = rng.choice([200] * 12 + [201, 204, 304, 404])
    return Text.assemble(("INFO  ", app.role("muted")),
                         (f"GET {route} {code} {rng.randint(2, 80)}ms", app.role("body")))


def resolve(start: Node, text: str) -> Node | None:
    node = start
    if text.startswith("/"):
        while node.parent:
            node = node.parent
    parts = [p for p in text.split("/") if p and p != "."]
    i = 0
    while i < len(parts):
        seg = parts[i]
        if seg == "..":
            node = node.parent or node
            i += 1
            continue
        nxt = next((c for c in node.children if c.name == seg and c.kind in ("env", "ns", "app", "ctr")), None)
        if nxt is None and i + 1 < len(parts):
            nxt = next((c for c in node.children if c.kind == seg and c.name == parts[i + 1]), None)
            i += 1
        if nxt is None and seg == "app":
            i += 1
            continue
        if nxt is None:
            return None
        node = nxt
        i += 1
    return node


if __name__ == "__main__":
    BcomeUI(sys.argv[1] if len(sys.argv) > 1 else None).run()
