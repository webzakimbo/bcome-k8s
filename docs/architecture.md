# Architecture

bcome is a single Python package (`src/bcome`) with three runtime dependencies: rich (output), prompt_toolkit (the shell), PyYAML and jsonpath-ng (configuration and views). It talks to clusters only through the `kubectl` and `aws` binaries.

## Request flow

```text
bcome [--root] [--debug] [PATH] [COMMAND ARGS…]          cli.py
  │
  ├─ guide …                         → guide/ install, no project needed
  ├─ load project                    config.py: networks.yml, bcome-eks.yml|bcome.yml, k8_hierarchy.yml
  ├─ build command table             commands/builtin.py → commands/table.py
  ├─ load plugins                    plugins.py: <project>/bcome/plugins/*.py (scoped commands)
  ├─ build tree                      tree.py: RootNode → ClusterNode(s), one Kubectl backend each
  └─ Session                         session.py
       ├─ no args, a terminal        → shell.py run_shell (prompt_toolkit loop)
       ├─ no args, piped stdin       → one line per command
       ├─ COMMAND …                  → session.run_argv at the root
       └─ PATH [COMMAND …]           → resolve PATH, then shell there or run the command
                                        (`k` or `helm` with no arguments → toolshell.py run_tool_shell,
                                         a loop of its own)
```

`Session.run_argv` is the single place where a command runs, for both the shell and the CLI:

1. `shlex` splitting (shell only) and the command lookup. An unknown word that looks like a path navigates instead. If an earlier command changed the cluster, `revalidate` first points `cwd` at fresh nodes (see Freshness).
2. If a `workon` selection is set and the command was given no path, it runs on the selection instead (see "Selections" below), unless its `many` is `ignore`. Otherwise:
3. `--help` or `-h` re-dispatches as `help COMMAND`, unless the command is `verbatim` or the flag belongs to a command line being passed on (`exec -- ls --help`). Otherwise `CommandTable.parse`: the declared `Param`s, giving `UsageError` with the usage line on failure.
3. Resolve `[PATH]` to a node. For scoped plugin commands, re-pick the registration that applies to that node.
4. `check_applies`: the command's predicate on the node.
5. `confirm_write` if the command `writes` and the environment is protected.
6. Run the handler `(session, node, args)`. If the command `writes` and succeeded, `Session.changed(node)` drops the cache for that namespace.
7. **The error boundary** (`Session.guarded`): every `BcomeError` is rendered as `✗ message` and `→ hint` (exit 1). `KeyboardInterrupt` gives "Interrupted" (130). Anything else gives "Internal error" with the traceback only under `--debug`. The tool shells run each of their lines through the same boundary.

## Selections (`selection.py`, `Session._run_on_selection`)

`workon` stores absolute path patterns in `Session.selection`; a segment may hold `*`, `?` or `[...]`. They are patterns, not nodes, so a selection survives pods being replaced: every use re-resolves them.

- **Resolving:** `resolve_many(root, patterns, workers=1)` walks one segment at a time, expanding globs against `children()`; with `workers` the places of a segment are expanded in parallel (each may be a kubectl call), keeping their order. `workon`, `query` and `tree`'s pattern lookups use `WORKERS` (8). A branch whose cluster can't be read becomes a problem for that branch; the other branches still resolve.
- **Navigation:** `Session.navigate` refuses a node unless `covers(selection, path)` says it is selected, above something selected, or below it. `covers` compares segments with `fnmatch`, so it never calls a cluster; `ls` and `tree` use it for their ● and ○ marks.
- **Dispatch:** each `Command` declares `many` (`each`, `together`, `one`, `ignore`, or a function of its parsed args, as `k` uses) and `per` (`node`, `namespace`, `cluster`). `_run_on_selection` resolves the patterns, lifts each node to the `per` level and drops duplicates, picks the scoped plugin registration for each target, skips targets the command doesn't apply to, and puts protected environments last.
- **Changes:** when `writes` is set, or `changes(args)` says so (`k` and `helm` classify their command line), `_confirm_all` asks once per protected cluster before anything runs, and `confirm_write` skips clusters already confirmed for this command.
- **`each`:** runs the handler per target with `session.targets = [target]`, under `render.target_heading`, catching `BcomeError` per target. A change stops at the first failure unless `--keep-going` (stripped from the line by `_dispatch`, and only accepted with a selection).
- **`together`:** runs the handler once with `session.targets` holding every target; plugins read it as `ctx.targets`. `logs` uses this: `_logs_of_pods` batches one kubectl per pod by cluster, and `Session.run_streams` runs the clusters side by side in threads, with SIGINT ignored by bcome so Ctrl-C reaches every kubectl.

**Two consoles.** `Session.out` prints a command's output on `console` (stdout). `Session.report` prints diagnostics (errors, warnings, hints) on `err`, which the CLI points at stderr. A session built without `err` (tests, `bcome.testing`) uses one console for both.

**Freshness.** `Session.changed(node)` reloads the node's namespace (or its cluster, outside a namespace), which only empties caches, and marks the session stale. The next `_dispatch` calls `revalidate`, which re-resolves `cwd` and `previous` by path, moving up with a warning if the place has gone. If the cluster can't be asked at that moment the stale nodes stay, so `help` and `login` still run. `reload` uses the same code, strictly.

## The node tree (`tree.py`)

Every place has exactly one path. Nodes are built lazily and cached.

| Node | Path | Children |
|---|---|---|
| `RootNode` (a `GroupNode`) | `/` | environments from `networks.yml` |
| `CollectionNode` (a `GroupNode`) | `/emea` | its environments |
| `ClusterNode` | `/prod` | `NamespaceNode`s: from `kubectl get namespaces`, or the `namespaces:` allow-list |
| `NamespaceNode` | `/prod/shop` | `AppsNode` (if any apps), `ViewsNode` (if there is a views file) and one `KindNode` per kind with resources |
| `AppsNode` | `/prod/shop/app` | `AppNode` per app (`k8s/apps.py`) |
| `AppNode` | `/prod/shop/app/x` | `KindNode`s limited to the app's members |
| `KindNode` | `/prod/shop/deploy` | `ResourceNode` per resource; segment is the kubectl short name |
| `ResourceNode` | `/prod/shop/deploy/x` | related resources (`k8s/relations.py`) or containers |
| `ContainerNode` | `…/po/x/app` | none (a leaf) |
| `ViewsNode` | `/prod/shop/view` | `ViewNode` per view in `k8_hierarchy.yml` |
| `ViewNode` | `/prod/shop/view/paths` | the view's top items, built by `views/engine.py` from the namespace's cache |
| `ViewResourceNode` (a `ResourceNode`) | `…/view/paths/public` | an object reached through a view: every resource command applies; children are the view's next level |
| `ViewContainerNode` (a `ContainerNode`) | `…/checkout-abc/app` | a `container` item under a pod |
| `ViewItemNode` | `…/view/services/x/http` | an abstract item (port, rule, path); segment is its `name`, else `label-N` |

- **Resolution:** `resolve(start, text)` handles `/`, `..`, `.`, absolute and relative paths. `NotFoundError` hints list what does exist.
- **Completion:** `complete_path` completes one segment at a time and swallows `BcomeError`, so a cluster that can't be reached gives no candidates instead of an error.
- **Navigation:** `cd` may go to any node, leaves included, so commands can run on a container without a path.
- **Protection:** `protected` comes from the environment's `ClusterConfig` and is inherited by every node below it.

## Cluster data (`k8s/`)

- **`kubectl.py` `Kubectl`, one per environment:**
  - **Registration:** `ensure_registered` creates the context once with `aws eks update-kubeconfig --kubeconfig ~/.kube/bcome-eks --alias bcome-<account>-<cluster>`. That writes an exec-plugin user (`aws eks get-token`), so no token is ever stored or passed in argv.
  - **Calls:** `get_json`, `text(input=…)`, `interactive`, `piped` (kubectl's output through a local pipeline), `stream` (several kubectl processes at once, line by line), `helm`, `spawn` (port-forward), `aws`.
  - **Waiting:** every captured call runs inside `self.busy(label)`. The CLI sets `busy` to a spinner on stderr when stderr is a terminal. Only the main thread announces, because Tab completion asks the cluster from a thread while the prompt owns the screen.
  - **Cancelling:** by default captured calls run through `_run_tracked` (subprocess.run, but remembering the process), so `cancel()` can kill what an environment is still waiting on (D50). Tests that pass their own `run` are unaffected.
  - **Errors:** `classify` turns stderr into `AuthError`, `NetworkError`, `NotFoundError` or `KubectlError`, each with a hint.
  - **Login:** `sso_profile` follows `source_profile` chains in the AWS config, for `login` and the expired-session hint.
- **`store.py` `NamespaceStore`:** loads all "bulk" kinds of a namespace in one `kubectl get pods,deployments,… -o json`. It fetches other kinds (secrets, CRDs) on demand, caches everything until `reload`, and is thread-safe because completion runs in a thread. `Backend` is the protocol `Kubectl` and the test fakes implement.
- **`model.py`:**
  - `Kind` (names, short names, bulk or not) and `Resource` (accessors, age, `status`, `info`).
  - `Status` / `Health` (ok, warn, bad, neutral) per kind. A `Status` is for people (`text`, `health`) and data (`reason`, a stable code; `since`, when the condition began, from the condition's `lastTransitionTime` or a timestamp). `Status.to_dict()` gives plain data; `status.problem` is true for warn and bad.
  - `Finding` (path, kind, status) and `finding(path, resource)`, which is `None` unless the resource has a problem: the shape `status`, `explain`, `-o json` and agents use (D43).
  - Deployments read their conditions as well as their replica counts: `ReplicaFailure` is bad, and a `Progressing` condition of `ProgressDeadlineExceeded` is a stalled rollout (`3/3 stalled`), a warning while the old replicas serve and bad when none are ready. StatefulSets and DaemonSets have no such condition and use replica counts.
  - `Container` (merges spec and status) and `selector_matches` (matchLabels and matchExpressions).
- **`relations.py`:** what is "below" a resource. Workloads and services go to selected pods, pods to containers, cronjobs to jobs, jobs to pods, ingresses to backend services, autoscalers to their target.
- **`apps.py`:** groups a namespace into apps. First by `app_labels`, own or pod-template labels. Then selectors (workloads and services join the app of the pods they select), then ingresses and autoscalers join through their targets.

## Commands (`commands/`)

- **`table.py`:**
  - **`Command`:** name, summary, group, handler, `Param`s, `applies` predicate, `writes`, `prepare` hook, `scoped`.
  - **`CommandTable`:** registration (scoped commands may share a name; nothing may shadow a built-in) and `get(name, node)`.
  - **Parsing:** a small purpose-built parser, with optional positionals before required ones, `rest` positionals, `--`, negative numbers, and `--opt=value`. An optional `rest` (`get FIELDS…`, `workon PATHS…`, a plugin's `VALUES`) still takes the command's own options among its words; a required one (`exec COMMAND…`) keeps everything after it, and `--` ends options for both. It also produces the `usage` and `details` used by `help`.
- **`builtin.py`:** all 24 built-in commands and their rendering. Each declares where it applies, so `help` and completion only offer what works at the current node.
- **Data, then drawing:** commands that offer `-o json|yaml` (`ls`, `env`, `events`, `decode`) build their data first (`_raw_of`, `_env_data`, `_event_records`) and either emit it (`_emit`) or render a table from it, so the two can't disagree. `ls` keeps Kubernetes' objects as they are and adds bcome's view under a `bcome` key (`_with_view`: path and `Status.to_dict()`); event records carry the bcome path of their object, or `None` for a kind bcome doesn't list (D43).
- **`verbatim` commands:** `k` and `helm` set `verbatim=True`, so the table hands every word after the name to the tool untouched (leading flags and `--` included) instead of parsing options.
- **`logs` on several pods:** at a namespace, an app or a pod list, or on a selection, `_logs_of_pods` builds one `kubectl logs pod/NAME …` for each pod, grouped by cluster (with `-n` on each when a cluster's pods span namespaces), and runs them together through `Session.run_streams` → `Backend.stream`. Each line comes back with the index of its pod and is printed with that pod's colour and a label naming as much of `env/namespace/pod` as is needed to tell them apart (`render.stream_line`).

## Tool shells (`toolshell.py`)

`k` and `helm` with no arguments run `run_tool_shell(session, tool)`: a read loop whose lines are command lines for that tool. A `Tool` (`KUBECTL`, `HELM`) holds what differs: its name, which command lines change the cluster, and its completion candidates.

- **Scope:** always `session.cwd`: the cluster's context, plus the namespace when inside one (`-n` for kubectl, `--namespace` for helm, both through bcome's kubeconfig). `\cd` changes `cwd`, so it moves the scope; the shell closes if `cwd` leaves the cluster.
- **Lines:** `split_pipe` cuts at the first unquoted `|`. The left side is `shlex`-split into the tool's argv; the right side, the user's own text, goes to `sh -c` (`Backend.piped`, or `Backend.helm(pipeline=…)`). A leading backslash sends the rest of the line to `Session.run_line` as a bcome command; opening a second tool shell from inside one is refused.
- **Changes:** `Tool.changes(argv)` is an allow-list of verbs that read or work locally; anything else calls `Session.confirm_write` first, so protected environments ask, and on success `Session.changed`. One-shot `k ARGS…` and `helm ARGS…` use the same `run_tool`.
- **Reading lines:** with `Session.interactive` (a terminal on stdin and stdout, set in `cli.py`) the reader is `shell.tool_reader`: its own prompt, toolbar, `ToolCompleter` and history file. Otherwise it reads through `Session.ask`, which is what tests and piped input use.
- **Completion:** `kubectl_candidates` (verbs, kinds, names, `kind/name`) reads only the cached `NamespaceStore` and never sends a guessed kind to the cluster. `helm_candidates` offers commands and subcommands and never asks the cluster.

## Asking for something specific (`find`, `get`, `query`)

The CLI half of D36's "I want to know something specific" (D47).

- **`find TERM [PATH]`** (`_find_data`): from `/` (the default, not where you are) or a place, `_prefetch` loads every namespace below in parallel, then it gathers environments, clusters, namespaces and each namespace's apps and resources once (`search._namespace_contents`), never descending into apps or resources, which would repeat them under other paths. `search.rank` orders them as `go` does. It returns the first `--limit` (20) with their type and status, the total, and what couldn't be read.

- **Fields** (`fields.py`): `compile_field` turns a word into a `Field`: one of bcome's own (`BCOME_FIELDS`: path, name, kind, namespace, env, status, health, reason, since, age), or JSONPath, accepted as kubectl writes it (`.spec.replicas`, `{.metadata.labels}`, `$.x`) and parsed by jsonpath-ng without the leading `$.`. A bad one is a `UsageError` naming the choices. `value(field, subject, now)` reads it from a `Subject` (an object or a container, with its path and status): one match is the value, several a list, none `None`.
- **`get PATH [FIELDS…]`** (`cmd_get`): no fields gives `_raw_of(node)` (Kubernetes' fields plus `bcome`) as YAML or JSON; one field prints just its value (a list one item per line), for scripts; several, or `-o`, a mapping. `_get_prepare` treats a first word that looks like a field as a field, so `get .spec.replicas` works here.

- **`query PATTERN [FIELDS…]`** (`_query_data`): the pattern is made absolute from where you are (`selection.absolute`) and resolved with `resolve_many(..., workers=TREE_WORKERS)`; a kind list stands for its objects; each object or container becomes a row of `path` and the fields (`status` by default). Branches that can't be read are listed, the rest still answer.

## The full-screen view (`ui/fullscreen.py`, `ui/page.py`)

`ui` (D38, D53): a Textual app, in the `ui` extra, opened from the shell or the CLI.

- **Taking turns with the shell:** `cmd_ui` runs `fullscreen.run_page(session, node)` after prompt_toolkit's prompt has returned, so only one of them owns the terminal; Textual's `run()` uses the alternate screen and gives it back on exit. The page returns the node it was left at, and `cmd_ui` navigates there. Without a terminal (`Session.interactive`) it refuses; without Textual (imported with `importlib` so tests can hide it) it gives the install hint.
- **A node page** (`NodePage`): the path (a red band for protected environments), the place with its facts, what is below in a `DataTable`, and the commands that apply (`page.commands_at`, as `help` lists them). `page.rows_of` and `page.facts_of` hold what is shown, without Textual, so they are tested without the extra. Loading what is below runs in a worker thread (`run_worker(thread=True)`) and results arrive through `call_from_thread`; a token drops results for a place already left.
- **Keys: the behaviour contract** (`page.KEYS`): one row per key with its label, words, Textual key names, action and mouse equivalent. It generates `NodePage.BINDINGS`, the key bar and the `?` overlay (`KeysScreen`); `test_ui_page` checks the guide's Keys table lists every row, and `test_ui_fullscreen.TestContract` has a Pilot test per row (adding a row without one fails). Rows without keys (`enter`, `↑ ↓`) are done by the `DataTable` itself.
- **Freshness** (D55): `set_interval(ui.refresh)` calls `action_refresh`, which runs `_load(refresh=True)` in the `load` worker group: `Session.changed(place)` drops the cache, `Session.nearest(path)` finds the place again (or the level above), then `rows_of`. `_fill` keeps the old rows and sets `_stale` on an error, and redraws the title, which a 1-second interval also redraws for the age. A token drops results for a place already left. The breadcrumb (`_draw_top`) gives each part an `@click` to `action_goto`.
- **`ui` per call** (D59): a plugin's `ui` function becomes `Command.terminal` and `Command.panel` callables (`needs_terminal(args)`, `needs_panel(args)`), checked by `surface_for`; an invalid result raises `UsageError`, which `run_line` shows in the output pane. `bcome.testing.PluginSession.ui_surface` calls `surface_for`, and `run_in_ui` calls `run_captured` (with `read_line` for a panel, `tool` for kubectl/helm) or `run` for a terminal command.
- **Plugin panels** (D58): `surface_for` returns "panel" for a `Command.panel` (plugins' `ui="panel"`); `open_panel` shows `#panel` (classes `with-panel` on `#middle` and `#here` narrow the list and hide the header) and runs `run_captured(..., read_line=)` in the `panel` worker group. `read_line` asks the page for a prompt (`_panel_prompt`) and blocks on a `queue.Queue` fed by `PanelLine`; `None` means end (`EOFError`). `runner._Capture` undoes the capture and releases the session lock while it waits. `Ctx.lines` reads `Session.read_line` when set, else `Session.ask`.
- **The kubectl and Helm pane** (D57): `surface_for` sends `k`/`helm` lines (unless `Tool.wants_terminal`) to `open_tool`, which shows `#tool-pane` (title from `toolshell.tool_scope`, `ToolLine` with history, `ToolSuggester` calling `tool.candidates` in a thread with a stand-in `cwd`). `submit_tool_line` runs `run_captured(..., tool=)`, which calls `run_tool_line` instead of `run_line`, writing to `#tool-out`; TTY lines go to `run_in_terminal(..., tool=)` under `suspend`. `Outcome.leave` from a tool line (`\q`) closes the pane rather than the page. Focus: `AUTO_FOCUS` is the list (the prompts are hidden Inputs until wanted), and reloading the page never takes the cursor from a prompt that is showing (`_typing`). In captured mode `Session.run_interactive` calls `backend.captured`, which `Kubectl` runs through `run_streams` (a pipeline via `/bin/sh -c`).
- **The logs pane** (D56): `surface_for` sends `logs` (unless `--no-follow`) to `open_logs`, which runs `runner.follow_logs` in the `logs` worker group with its own `threading.Event`. `follow_logs` checks `applies`, builds `builtin.log_plan` (the shell's `logs` uses the same plan), and streams each cluster's group side by side through `backend.stream(..., stop=)`, rendering each line with its own Console (not the session's). Lines arrive through `call_from_thread` and are dropped if their event isn't the current one (replaced logs). Paused lines are held in `_log_held`. `on_unmount` sets the event. `kubectl.run_streams` polls the event while it waits and terminates the processes when it is set.
- **Running commands** (D54, `ui/runner.py`, no Textual): the bar's names carry `@click` actions (`action_bar`), and `:` opens `CommandLine`. `run_line` asks `needs_terminal` (parses the line, then `Command.needs_terminal(args)`). Most commands go to `run_captured` in a worker thread: it points the shared session's `console`/`err` at a Console writing whole lines (colour on, `is_terminal` off, so nothing follows or spins), `ask` at `AskScreen` through `call_from_thread`, sets `cwd` to the page's place, `holds_tunnels` and `captured`, and restores all of it afterwards. With `captured`, `Session.run_interactive` streams kubectl's output back as lines instead of handing it the terminal, and `Ctx.attach` refuses. Commands with `terminal` (`shell`, `exec`, `k`, `helm`, `logs -f`, `login`, plugins with `ui="terminal"`) run through `run_in_terminal` inside `App.suspend()`, then wait for `enter`. Afterwards the page follows the session's `cwd` (`cd`, `go`) or reloads where it is.
- **Colours:** `ui/theme.py` builds the Textual theme arguments (`ui_theme`) from `PALETTE` and `UI_ROLES` (page, raised, body, muted and emphasis from the base tones, D37), pinning the variables Textual's widgets use; a test checks every colour is in the palette. `terminal_background` reads `COLORFGBG` (iTerm2 sets it) to start light or dark.

## Agents (`mcp_tools.py`)

What `bcome mcp` serves (D36, D48), written without the MCP SDK so it is tested on its own.

- **`AgentTools(project, table, backend_factory, only=())`** refuses to start when `mcp: environments` is empty, or when `only` (the command line) names an environment the project doesn't list. It builds its own tree from the project reduced to those clusters and their collections, so other environments don't exist for it: they can't be reached, not merely filtered out.
- **`specs()`** gives the five tools (`find`, `get`, `query`, `status`, `explain`) with JSON Schemas and descriptions that name the served environments and the path and field grammar. **`call(name, arguments)`** checks the arguments against the schema (the SDK doesn't), then, one call at a time (a lock), reloads the tree so every answer is fresh and runs the data function on a fresh `Session` whose `ask` refuses (`_no_prompt`).
- **Sensitive data** (`mcp: sensitive`, off by default): `redact` hides Secret values, container environment values and the `last-applied-configuration` annotation in what `get` and `query` read (`builtin._subject(node, redact)`); `explain` reads no logs (`logs=False`) and hides event messages.

- **Plugin commands** (D49): `@command(..., mcp=True)` sets `Command.mcp` (refused with `writes=True`); `sensitive=True` serves it only with `mcp: sensitive`. `AgentTools._plugins` groups the served ones by name, `_plugin_spec` turns their `Param`s into a schema (`_param_schema`: flag → boolean, `int` → integer, choices → enum, a rest → array, `VALUES` → object of strings) plus a required `path`, and `_plugin` turns the arguments back into argv for `Session.run_argv` (options, then positionals), with output and errors captured. Sessions for agents set `Session.agent`, so `ctx.attach` and `run_interactive` refuse and `ask` refuses.
- **`mcp_server.py`** is the only module that imports the SDK, and only inside `build_server` and `serve`, so the core install and normal startup never load it; a missing extra is an `ImportError` the CLI turns into an install hint. `build_server` uses the low-level `Server` with `tools.specs()` as hand-written schemas, annotations saying read-only (not relied on, D36), and runs each call in a worker thread (`anyio.to_thread.run_sync`). A result is `structuredContent` plus the same JSON as text; a `BcomeError` is `isError` with its message and hint. `serve` runs it over the SDK's `stdio_server`, which points file descriptor 1 at stderr while serving, so nothing but the protocol reaches stdout.
- **`bcome mcp tools | instructions | call TOOL [JSON]`** (`cli._mcp_once`, D52): the same `AgentTools`, called once in-process, for agents with only a shell; no SDK and no protocol. JSON on stdout, errors on stderr, exit 1 for a tool error and 2 for a usage problem. `AgentTools.instructions` is shared with the server.
- **`bcome mcp [--only ENV,…]`** (`cli._mcp`) runs after the project and its plugins are loaded and before any session, with no spinner. `mcp` is a CLI-only word, so no environment may be called that.

## Status (`findings.py`, `cmd_status`)

`status PATH` reports what isn't OK at and below a place (D45).

- **What it reads** (`_status_resources`): from `/`, a collection or a cluster, every namespace below, loaded in parallel by `tree`'s `_prefetch`; a namespace, `app` or `view` list: that namespace; an app or a kind list: its resources; a resource: itself and what it selects or owns; a view: everything below it; a container: its pod. Each object is keyed by its canonical path (`/env/ns/SHORT/name`), so it is reported once. Places that can't be read are collected, not raised, so the rest are still checked. With a selection (`many="together"`) it is the union.
- **What it reports** (`findings.findings_for`): the `Finding` of every object with a problem (D43), adjusted by `Settings.status` (`StatusSettings`): a pod still starting (`STARTING` reasons) is dropped until it has been at it longer than `pending`; a healthy-looking pod restarted `restarts` times or more becomes a `Restarting` warning, since its last restart; reasons in `ignore` are dropped. `rank` puts bad before warn, then the longest-standing first, then those with no start time, then by path.
- **Output:** a table of problem, path, how long and reason, then a count; `-o json|yaml` gives `{path, findings, namespaces, unreadable}`. `-o` is allowed with a selection for `together` commands, which print one result.

- **`explain` at a place** (`_explain_place_data`, D51): anywhere that isn't an object, it runs `_status_data` and explains the worst findings that are objects, up to `--limit` (`EXPLAIN_LIMIT`, 5), skipping pods already covered by an explained workload, and workloads whose failing pod was explained (`_tunnel_owner`). Findings that aren't objects (a plugin's, at an app) are listed, not explained. `_explain_lines` draws one explained object, for both modes. It runs `together` on a selection.
- **`explain PATH`** at an object (`_explain_data`, `cmd_explain`) gathers one thing: its status, conditions, `_rollout` for workloads, the containers of its pods (`_log_sources`, so a service, a job or a cronjob's jobs count too), the namespace's events about it and its pods (the last 10), the last 20 log lines of failing containers (bad, or restarted and not ok; `--previous` when restarted), and its related nodes. `logs=False` leaves log lines out, for callers that mustn't see them (agents with sensitive data off, D36). Events or logs that can't be read are listed under `unavailable`, never an error.

- **Plugin checks** (`@check`, D46): `bcome.plugins.check` registers a `Check` (name, selector, what kind of place it visits: `namespace`, `app` or resource short names) in `CommandTable.checks`; `load_plugins` refuses a name used twice. `status` (`_run_checks`) runs each at the places it visits within what was read (a namespace or app at or below a place asked about, a resource whose canonical path was read) where its selector matches, with a `Ctx` whose `command` is `check NAME`. `ctx.finding` builds a `Finding` with `source="check NAME"`. Results join bcome's own findings before `ignore` and `rank`; exceptions and non-findings become `check_errors`, shown as warnings.

## Environments that don't answer (`parallel.py`)

Commands that read several environments at once (D50): `_prefetch` (`tree`, `status`, `find`) and `resolve_many` with `seconds` (`query`, `workon`, `tree`'s patterns) run their work through `parallel.within(items, work, workers, seconds)`, which returns what finished, what failed with a `BcomeError`, and what was still running when `Settings.environment_timeout` (10 s) ran out. `too_slow(node, seconds)` turns one of those into a `NetworkError` naming the environment and the fix, and calls its backend's `cancel()`, so the stuck `aws eks get-token` or kubectl is killed rather than left to its own 90-second limit. The rest of the answer carries on, with the skipped environment listed as unreadable.

## Tunnels (`tunnels.py`)

`Session.tunnels` is a `Tunnels` registry: the `kubectl port-forward` processes this bcome process holds (D40, D44).

- **Opening:** `Tunnels.open(backend, namespace, target, path, remote, local, held_by)` refuses a local port another tunnel holds or another program listens on (`port_is_free`, which ignores TIME_WAIT), starts kubectl through `Backend.spawn`, and returns once `localhost:LOCAL` answers. If kubectl exits first or isn't ready in time it raises `KubectlError` / `NetworkError` with kubectl's last line, and holds nothing.
- **A `Tunnel`:** number, bcome path, kubectl target, namespace, ports, `held_by` (`you`, or a plugin), status (`connecting`, `up`, `down`), `detail` (kubectl's last word when it stopped), start time and process. `to_dict()` is what `tunnels -o json` prints.
- **Watching:** `check()` notices a kubectl that has exited: a service tunnel (`Tunnel.heals`) becomes `reconnecting`, a pod tunnel `down`, each with kubectl's last line. It starts nothing, so the shell's toolbar calls it each time it draws (`⇄ 2 tunnels (1 down, 1 reconnecting)`), and `tunnels` before it lists. `keep_alive()` also retries reconnecting tunnels that are due, backing off (`RECONNECT_DELAYS`: 1, 2, 5, 10, then every 30 s). `watch()` runs `keep_alive` every second on a daemon thread; the shell starts it and `Session.close()` stops it. `hold` uses `keep_alive` too, so a one-shot service tunnel survives a rollout.
- **Moving a pod tunnel:** a tunnel records its `owner`, the workload or app it was opened at, or for a pod opened on its own the workload whose pods include it (`_tunnel_owner`). `tunnels restart N` (`_restart_tunnel`) drops that namespace's cache, and if the pod has gone or can't serve, moves the tunnel to the first servable pod of the owner that no other tunnel reaches, on the same local port, saying so. `stop(t)`, `stop_all()`.
- **Background or foreground:** `run_shell` sets `Session.holds_tunnels`, so `tunnel` in the shell returns at once and the tunnel stays. Elsewhere (`bcome PATH tunnel`, piped input) `tunnel` calls `Tunnels.hold([t])`, which polls until Ctrl-C or until the tunnel goes down, then stops it.
- **Lifetime:** `Session.close()` stops everything held and says how many; `run_shell` and the CLI call it on the way out, so no tunnel outlives the process.
- **One per pod:** `cmd_tunnel` takes `session.targets` (`many="together"`, so a `workon` selection arrives whole) and turns each into what it reaches (`_tunnel_targets`): a pod or a service itself, every pod of a workload or an app otherwise, each with the path it is reached by below that place. Duplicates are dropped by cluster, namespace and kubectl target. Pods that can't serve (`_cannot_serve`: not running, or bad health) are skipped and named. The first tunnel gets the given local port (or the remote one), the rest `Tunnels.next_free` from there; at most `MAX_TUNNELS` (20). One failing doesn't stop the rest; it is reported as a warning.
- **Plugins:** `Ctx.port_forward` still runs `bcome.plugins.port_forward` (which `PluginSession.tunnels` replaces in projects' tests), and `record`s the tunnel in the registry for as long as its block runs, held by `plugin NAME` (`Ctx.command`), then `forget`s it. `tunnels` lists it but won't stop or restart it. A `local_port` another tunnel holds is refused first (`ensure_unheld`).
- **Fixed ports:** `tunnel_ports` in `bcome-eks.yml` (`Settings.tunnel_ports`, absolute path patterns to ports) gives the local port when no `PORTS` are typed: `_fixed_port` matches the pod's path, else the place the tunnels start from, with `selection.covers`. A workload's first pod gets the port and the rest count up.
- **Completion:** `tunnels stop|restart` completes the numbers of the tunnels you hold (`_tunnel_numbers`), and `all` for stop.
- **Thread safety:** the list is guarded by a lock, because prompt_toolkit draws the toolbar while commands change the registry.

## Plugins (`plugins.py`)

- **Loading:** `load_plugins(dir, table)` imports every `<project>/bcome/plugins/*.py` as `bcome_plugins.<name>`, a synthetic package, so `_helper.py` files are importable. Import failures and name clashes are returned as `ConfigError`s and shown as warnings; they never stop bcome.
- **`@command`:** builds a scoped `Command` whose `applies` is a `Selector` (env and namespace globs, kinds, name glob, labels). Plugin commands never apply at `/` or in a collection.
- **`Ctx`:**
  - **Where it runs:** `node`, `env`, `namespace`, `resource`, `cluster`, `protected`.
  - **Input:** `value`, `ask`, `confirm`.
  - **Cluster:** `kubectl(input=…)`, `get_json`, `attach`, `aws`, `service`, `port_forward`, `http`.
  - **Output:** `out`, `info`, `success`, `warning`, `table`, `show`, `repeat`.
  - Plugins must use only `bcome.plugins` and `bcome.errors`.
- **`testing.py`:** `PluginSession` runs a real session over a project directory against `FakeBackend`, with scripted `aws_results` and recorded calls (`interactive_calls`, `piped_calls`, `helm_calls`, `stream_calls`). `tunnels(port)` redirects `ctx.port_forward` to a local test server.

## `tree` (`commands/builtin.py` `cmd_tree`)

- **One hierarchy per namespace:** `_namespace_shape` returns the items of `--view`, else of `default_view`, or the built-in workloads (deploy, sts, ds; cj; jobs no cronjob owns; pods nothing covers). Every other node draws its `children()`.
- **Depth** counts levels below the starting place; environments use a level, collections don't.
- **Loading:** `_prefetch` first loads every reached cluster's namespace list, then every reached namespace's bulk resources, each in a thread pool (`TREE_WORKERS`), with one spinner. Failures are kept by path and drawn as a `✗` row, so one unreachable environment doesn't stop the rest.

## Views (`views/`)

- **`spec.py`:** parses and strictly validates `k8_hierarchy.yml`. Top-level mappings are allowed as YAML anchors. It checks the seven retrieval types and compiles every JSONPath at load time.
- **`engine.py`:** `build_view(view, store)` returns `ViewItem` trees. `tree.view_item_nodes` turns them into nodes (`ViewResourceNode`, `ViewContainerNode`, `ViewItemNode`), so views are paths: navigable, selectable with `workon`, and drawn by `tree`.

## Output (`ui/`)

- **`theme.py`:** the only place colours exist: the Solarized `PALETTE` (the accents, plus the eight base tones `base03`–`base3` for surfaces, borders and secondary text, not yet used by any style), the rich `THEME` (`bc.*` styles) and `PROMPT_STYLES`. `make_console` disables colour when output isn't a terminal or `NO_COLOR` is set, and uses 240 columns when piped.
- **`render.py`:** title lines and trees (glyphs `▐▆`, `├───╸`, `└───╸`); tables (identifier columns never wrap, only the last column does); key/value grids; `✗ / ! / ✓` messages; `stream_line` for lines from several sources; `busy`, the spinner.
- **Escaping:** text from clusters is always a `rich.text.Text`, never markup. `ctx.out(str)` prints literally and unwrapped.

## Configuration (`config.py`)

- **Project root:** `--root`, then `$BCOME_ROOT`, then the nearest parent containing `bcome/networks.yml`.
- **Files:** `networks.yml` gives `CollectionConfig` / `ClusterConfig`. Settings come from `bcome/bcome-eks.yml` if present, else `bcome/bcome.yml`. `protected:` in settings marks clusters, alongside `protected: true` in `networks.yml`.
- **Validation:** unknown keys, wrong types and missing fields are `ConfigError`s naming the file and key.

## The user guide (`guide/`)

Ten Markdown pages shipped as package data. `bcome guide [DIR] [--force]` copies them into a workspace. `tests/test_guide.py` keeps them honest:

- every config and plugin example in them is loaded with the real loaders;
- the plugin-testing example runs under pytest;
- every built-in command, setting, cluster field, retrieval type and `ctx` member must be documented;
- links must resolve.
