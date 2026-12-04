# Changelog

Releases are git tags (`vX.Y.Z`). Pin one with:

```sh
pipx install "git+https://github.com/webzakimbo/bcome-k8s.git@vX.Y.Z"
```

## Unreleased

Dev tags carry everything below, for testing (this line of work is not released, D52): `v0.4.0.dev1`; `v0.4.0.dev2` (environments that don't answer are skipped; `explain` works at places); `v0.4.0.dev3` (`bcome mcp call` without an MCP client; the first `ui`); `v0.4.0.dev4` (`ui` runs commands, `?`, refresh); `v0.4.0.dev5` (`ui`'s logs and kubectl panes, plugin panels, the guide on extras and plugins in `ui`); `v0.4.0.dev6` (`ui=` per call, `PluginSession.ui_surface` and `run_in_ui`, the plugin guide's gaps closed). Install with `pipx install --force "git+https://github.com/webzakimbo/bcome-k8s.git@v0.4.0.dev6"`; for `bcome mcp`, add `pipx inject bcome-eks "mcp==2.3.0"`; for `ui`, `pipx inject bcome-eks "textual==8.2.8"`.

**Added**

- Plugins: `ui=` can be a function of the arguments, for a command whose actions differ (print for some, the terminal for others). `bcome.testing`: `PluginSession.ui_surface(line)` and `run_in_ui(line)` test how `bcome ui` runs a project's commands.
- Guide: setup lists the optional extras and what to do after upgrading; the plugin guide says how plugin commands run in the full-screen view and to talk to the user only through `ctx`.
- Plugins: `@command(..., ui="panel")` and `ctx.lines(prompt)` for console-style commands (a SQL client): the shell reads their lines from the prompt, `ui` gives them a full-height panel with its own prompt while the rest of the page stays usable.
- `ui`: kubectl and Helm in a pane beside the page (`k`, `:k`, `:helm`): the `k` shell's rules (pipes, `\` for bcome, confirmations), completion, history, its namespace following the page and `\cd` moving it; lines that need a TTY step aside.
- `ui`: `logs` follows in a pane of its own that keeps going while you move and run other commands; `p` pauses and counts new lines, `x` stops and closes. `ctrl+c` stops a command streaming into the output pane.
- `ui`: `?` lists the keys.
- `ui` stays fresh: it reads what is below again every 15 seconds (`ui: refresh` in `bcome-eks.yml`) or on `r`, shows how many things are broken or degraded and how old the reading is, keeps the last rows marked stale when a refresh fails, and moves up when the place has gone. Click a part of the path to go there.
- `ui` runs commands: click one in the bar or type `:` and a command line; output goes to a pane beside the page (`o` hides it), questions such as a protected environment's name open as a dialog, and commands that need the terminal (`shell`, `exec`, `k`, `helm`, `logs -f`, `login`) step aside and come back on `enter`.
- Plugins: `@command(..., ui="terminal")` for commands that need the terminal in `ui`; `ctx.attach` inside `ui`'s output pane says so instead of taking the terminal.
- `ui [PATH]`: a full-screen view of a place, for iTerm2 (the `ui` extra: `pipx inject bcome-eks "textual==8.2.8"`): the place and its facts, what is below with its health, the commands that apply; `enter` goes in, `esc` up, `-` back, `t` light/dark, `q` back to the shell where you ended up. See the guide's Full-screen view page.
- `environment_timeout` in `bcome-eks.yml` (default `10s`): commands that read several environments (`status`, `find`, `tree`, `query`, `workon`) skip one that hasn't answered by then, name it, and stop its calls, instead of waiting for it.
- `bcome mcp tools`, `bcome mcp instructions` and `bcome mcp call TOOL [JSON]`: the agent tools from a shell, with the same limits, for agents without an MCP client; no SDK needed.
- `@command(..., mcp=True)` serves a plugin command to agents as a tool (read-only commands only; `sensitive=True` keeps it behind `mcp: sensitive`).
- `bcome mcp`: serves AI agents (Claude Code and other MCP clients) five read-only tools over stdio: `find`, `get`, `query`, `status`, `explain`. Only the environments listed under `mcp: environments` in `bcome-eks.yml` are served; Secret values, environment values, log lines and event messages are hidden unless `mcp: sensitive: true`. Needs the optional extra: `pipx inject bcome-eks "mcp==2.3.0"`. See the guide's Agents page.
- `query PATTERN [FIELDS...]`: one row per object a `workon` pattern matches, across environments, with the fields asked for: `query '/*/shop/deploy/checkout' .spec.template.spec.containers[*].image` shows the image everywhere at once. Patterns (for `workon` too) now resolve in parallel.
- `get [PATH] [FIELDS...]`: one object as data, or only the fields asked for: bcome's own (`status`, `reason`, `age`, …) or JSONPath as kubectl writes it (`.spec.replicas`). One field prints just its value: `bcome get prod/shop/deploy/checkout .spec.replicas`.
- Options can now follow an optional list of words: `workon PATHS... --add` works as `workon --add PATHS...` does.
- `find TERM [PATH]`: every match for part of a name, everywhere unless given a place, with its type and status, without going there. `--limit`, `-o json|yaml`. A project plugin named `find`, `get` or `query` no longer loads.
- `@check` in plugins: findings a team knows about (a queue backlog, a certificate close to expiry) that `status` ranks with bcome's own; `ctx.finding(...)` builds them. A failing check is reported and skipped. Findings carry a `source` (`bcome` or `check NAME`).
- `explain` works anywhere `status` does: at an environment, a namespace or an app it shows what `status` finds and explains the worst problems (`--limit`, default 5), each cause once.
- `explain [PATH]`: everything about one resource or container in one go: status, conditions, rollout, containers and their last exits, recent events, the last log lines of failing containers, and relations. `-o json|yaml`.
- `status [PATH]`: what isn't OK at and below a place, worst first, each problem with its path, how long it has lasted and its reason code; from `/` or an environment it reads every namespace in parallel. `-o json|yaml`. What counts as a problem is tunable under `status:` in `bcome-eks.yml` (`restarts`, `pending`, `ignore`). A project plugin named `status` no longer loads: built-ins can't be shadowed.
- `tunnel_ports` in `bcome-eks.yml`: the local port `tunnel` uses at a place, by path pattern, when you don't give one.
- A plugin's `ctx.port_forward` is listed by `tunnels` while it runs, held by `plugin NAME`, and its local port can't be taken by another tunnel.
- `tunnels`: the tunnels bcome holds, with their status; `tunnels stop N|all` and `tunnels restart N`; `-o json|yaml`. A tunnel to a service reconnects by itself when its pod goes; `tunnels restart` moves a tunnel whose pod has gone to another pod of the same workload.
- `events -o json|yaml` and `env -o json|yaml`: the same as the tables, as data. Each event carries the bcome path of the object it is about.
- `ls -o json|yaml` adds bcome's view to each object, under `bcome`: its path, and its status as data (`text`, `health`, `reason`, `since`). Kubernetes' fields are unchanged.

**Changed**

- `tunnel` on a workload, an app or a `workon` selection opens one tunnel per pod, on local ports counting up from the first (`9000`, `9001`, …). Pods that can't serve are skipped and named. A deployment used to get one tunnel to whichever pod kubectl picked.
- In the bcome shell, `tunnel` runs in the background: bcome holds it until you stop it or leave, so you can open several and keep working. The toolbar shows how many are held and how many are down. From your own shell, `bcome PATH tunnel` stays in the foreground until Ctrl-C, and now exits with status 1 if the tunnel goes down.
- A deployment whose rollout is stuck past its progress deadline is no longer shown as healthy: it reads `3/3 stalled`, yellow while the old replicas still serve and red when none are ready. A deployment that can't create pods (`ReplicaFailure`) is red.

## 0.3.1

- Documentation describes bcome on its own terms; no change in behaviour, file names or settings.

## 0.3.0

**Changed** (the `view` command is removed: see below)

- Views are now places: every namespace has `view/NAME/...`, whose items you can `cd` to, select with `workon`, and run commands on (`logs` on a port or rule follows every pod below it). The `view` command is removed: use `ls view` to list views and `tree view/NAME` to draw one.
- `tree` at a namespace draws one hierarchy instead of every way in: the project's `default_view`, or the namespace's workloads, so each object appears once.
- `tree --view NAME` draws a namespace with another view, or every namespace with it when run from a cluster or `/`.
- `tree` now goes down from `/` and from a cluster through every environment and namespace, as `--depth` says, loading them in parallel. An environment that can't be read is marked `✗` and the rest is drawn.

## 0.2.1

Documentation only; no change to commands, plugins or configuration.

- The plugin guide and the project layout page now say that plugins are code that runs with your permissions (your AWS credentials and SSO session, your kubeconfig, your files) as soon as bcome starts in a project, so bcome should only be run in project directories you trust.

## 0.2.0

First public release. bcome is a navigable console and CLI for AWS EKS clusters, and a framework for adding your own commands as Python plugins. See the [user guide](src/bcome/guide/README.md).

**Using it**

- Every environment, namespace, app, resource and container has one path, like a filesystem: `/prod/shop/app/checkout/deploy/checkout`. `ls` shows health at every level; `tree`, `go` and Tab completion move you around.
- Inspect and act where you are: `describe`, `yaml`, `env`, `decode` (secrets), `events`, `logs` (one pod, or every pod of an app or namespace in one stream), `shell`, `exec`, `tunnel`, `restart`, `scale`, `trigger`.
- `k` and `helm` open kubectl and Helm shells already scoped to the cluster and namespace you are in, or run one command.
- `workon` selects paths, across namespaces and environments; commands given no path then act on all of them.
- Protected environments ask you to type their name before anything changes.
- `help`, `help COMMAND` and `COMMAND --help` say what each command does and where it applies. Errors and warnings go to stderr, so piped output stays clean.

**Extending it**

- Project plugins in `bcome/plugins/*.py`, written against `bcome.plugins`: commands scoped by environment, namespace, kind, name or label, with helpers for kubectl, aws, tunnels, HTTP, prompts and confirmation, and `many=` / `per=` to say how they act on a selection.
- `bcome.testing` runs plugins against an in-memory cluster, so they can be tested without one.
- Views in `bcome/k8_hierarchy.yml` draw custom resource trees.

**Requirements:** Python 3.12+, kubectl, AWS CLI v2; Helm 3 for the `helm` command.
