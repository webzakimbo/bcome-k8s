# Design decisions

Each entry says what was decided and why. Newest at the bottom. Change a decision by adding a new entry that replaces it, not by editing history.

## D1. A small core: one way to move, one address, one command list

The navigation and console are built around four rules, because consoles of this kind become confusing when they break them:

- one way to change what you see (`cd`), not several overlapping modes;
- a unique address for every resource;
- a real shell, where any name (hyphens included) can be typed;
- one list of commands that dispatch, help and completion all read.

The project files (`bcome/`) and the view file format (`k8_hierarchy.yml`) are documented formats, kept stable so projects don't have to change them.

## D2. One path per thing, like a filesystem

`env/namespace/kind/name/related…/container`, with kubectl short names for kinds. There is no focus mode. Related resources (`deploy/x/<pod>`) give drill-down, and views are only for drawing (`view NAME`), never a mode you are in.

## D3. One command table for shell, CLI, help and completion

Commands are declared once with typed `Param`s and an `applies` predicate. This keeps dispatch, menus and the console from drifting apart, and it makes `bcome PATH COMMAND …` and the shell behave identically.

## D4. A real shell, not a Python REPL

prompt_toolkit with `shlex` parsing, Tab completion of commands, paths, options and plugin arguments, history, an environment-coloured prompt, and a toolbar. A Python REPL would force identifier-safe names and side effects in `__repr__`.

## D5. kubectl and the aws CLI, not client libraries (for now)

Every cluster call goes through `kubectl`, and every AWS call through the `aws` CLI. There is no boto3 and no Kubernetes Python client, even for plugins (`ctx.aws`).

- **Why:** fewer dependencies in the user's pipx environment, the same credential chain users already have, and exactly the behaviour users see with kubectl.
- **Cost:** about 0.5–1 s per kubectl call, spent getting a token from `aws eks get-token`. Mitigated by loading a namespace in one call and caching.
- **Future:** phase 3 may replace reads with an in-process client (see [status.md](status.md)).

## D6. No token in argv or on disk

The kubeconfig bcome writes (`~/.kube/bcome-eks`, its own file) uses the `aws eks get-token` exec plugin. A `--token` argument would show in process listings, and a stored token would sit on disk in plain text. bcome never touches `~/.kube/config`.

## D7. Strict configuration

Unknown keys, wrong types and missing fields stop bcome at startup with the file, key and what was expected. A typo that is silently ignored is hard to find.

## D8. Users never see tracebacks

Only `BcomeError` subclasses cross into the session. Each has a message and an optional hint (`→ …`). Anything else is an "Internal error", with the traceback available under `--debug`.

## D9. Solarized palette, one definition

The colours are the Solarized palette, defined only in `ui/theme.py`. Text from clusters is rendered as `Text`, never as markup, so names and messages containing `[...]` are shown as they are.

## D10. Protected environments

Changes (`writes=True` commands, `ctx.confirm`) in a protected environment require typing the environment's name. Anything else, or no terminal, cancels. Protection can be set in `networks.yml` (`protected: true`) or in settings (`protected: [prod]`, see D12).

## D11. Plugins are scoped, project-owned, and use a public API only

- **Location:** project commands live in the project (`<project>/bcome/plugins/`), never in this repository. The tool knows nothing about any one project.
- **Scoping:** commands are scoped by a `Selector`, so one name (`api`) can be registered per service. A plugin can't shadow a built-in.
- **Public API:** plugins import only `bcome.plugins` (and `bcome.errors`), so the internals can change.
- **Failures:** a broken plugin is reported as a warning and skipped.

## D12. `bcome/bcome-eks.yml` for settings other tools don't understand

Other tools may read `networks.yml` and `bcome.yml` from the same project directory and reject keys they don't know. So bcome reads `bcome-eks.yml` when it exists (instead of `bcome.yml`), and settings only bcome knows (`protected`, `app_labels`) go there.

## D13. Apps as a first-class grouping

`/env/ns/app/<name>` groups everything belonging to one application. It uses labels (`app_labels`, default `app.kubernetes.io/name`, `app`, `k8s-app`), then selectors and routing. This is where service-level plugin commands naturally attach, and it matches how people think about services.

## D14. The user guide ships in the package and is tested

`bcome guide` installs it into any workspace, so docs match the installed version. Tests load every example and require every command, setting, cluster field, retrieval type and `ctx` member to be documented, so the guide can't silently drift.

## D15. `bcome.testing` is public

Projects test their plugins with `PluginSession` and `FakeBackend` against their real `bcome/` directory, without a cluster. Project plugin tests live in the project (D11).

## D16. `cd` goes anywhere, including containers and other leaves

An earlier version refused, but containers are exactly where `logs`, `shell`, `exec` and `env` are most useful without a path.

## D17. `logs` follows by default at a terminal, and picks the app container

`logs` shows the last 100 lines and keeps streaming, but only when output is a terminal, so pipes and scripts don't hang. With no `-c`, it uses the `kubectl.kubernetes.io/default-container` annotation, or else the only non-init container, so Kuma or Datadog sidecars don't interleave. `-a` shows every container and raises `--max-log-requests`.

## D18. `login` follows the AWS profile chain

Environment profiles are often chained roles (`role_arn` + `source_profile`) with no SSO settings of their own, and `aws sso login --profile <chained>` fails. `login` and the expired-session hint resolve the chain to the profile that holds the SSO settings.

## D19. Secrets go over stdin

`ctx.kubectl(args, input=…)` exists so plugins can pass tokens and passwords to a pod without command-line arguments, pod specs, logs or the screen. A project's RDS plugin, for example, uses it to write a 0600 pgpass file. The input is never logged.

## D20. Agents work on dev only

AI agents working on this tool, or on projects that use it, may only contact the dev environment, and must ask before changing anything there. Other environments are run by people. Recorded in `.kiro/steering/`.

## D21. `k` opens a kubectl shell

`k` with no arguments opens a sub-shell where every line is a kubectl command. `k ARGS…` still runs one command, for scripts and quick use.

- **Scope is the cluster and namespace of where you are,** shown in the prompt (`dev store kubectl ❯`). Deeper levels (a deployment, a pod) scope to their namespace. Injecting a resource or a label selector into arbitrary kubectl lines would mean guessing kubectl's grammar; completion offers the names instead.
- **A backslash runs a bcome command** (`\ls`, `\cd PATH`), and `\q`, `\?`, `\r` are shortcuts. A fixed list of passed-through names (such as `tree`) would clash with kubectl plugins such as `kubectl tree`; a prefix can't.
- **Pipes:** kubectl is still called with an argv list. Only the text the user typed after `|` goes to `sh -c`, so the rule about shell strings holds for everything bcome builds itself.
- **`k` is verbatim:** every word after it reaches kubectl untouched. Before this, `k -n kube-system get pods` and `k exec pod -- ls` were rejected by the option parser.

## D22. kubectl changes are confirmed in protected environments

This closes a gap in D10: `k delete …` in a protected environment ran without asking, while `restart` asked. Now `k` and the kubectl shell confirm any command that isn't on a list of read verbs (`get`, `describe`, `top`, `rollout status`, …) or in-pod verbs (`logs`, `exec`, `port-forward`, `cp`, as the built-in `logs`, `shell` and `exec` don't ask either). Unknown verbs and kubectl plugins count as changes; `--dry-run` and `--help` don't. The answer is read as for `restart`, `scale` and `trigger`: a script that sends nothing is refused, and one that sends the environment's name confirms (D29).

## D23. Diagnostics go to stderr

Errors, warnings, hints and the waiting spinner are written to stderr; a command's output goes to stdout. Before this an error went into whatever stdout was piped to, so `bcome ls … -o json | jq` got error text. `Session.report` is the one way to print a diagnostic. `ctx.warning` in plugins goes there too. Tests and `bcome.testing` keep a single console, so `run()` still returns everything a user would see.

## D24. Helm gets the same shell as kubectl

`helm` opens a shell built from the same loop as `k` (D21), with the same scope rule, prompt, pipes and backslash commands; `helm ARGS…` runs one command. helm is pointed at bcome's own kubeconfig and context, so it uses the same exec-plugin login (D6) and nothing new is stored.

- **Confirmation** in protected environments (D22) covers `install`, `upgrade`, `uninstall`, `rollback`, `test` and unknown plugins.
- **One shell at a time:** a shell opened inside a shell is a mode inside a mode, so it is refused; one command for the other tool works behind a backslash.
- **Not built in:** chart and repository orchestration driven by project metadata. Projects that want it can write a plugin.

## D25. `logs` on several pods runs one kubectl per pod

At a namespace, an app or a pod list, `logs` starts `kubectl logs pod/NAME` for every unfinished pod and prints the lines together, each with its pod in a colour of its own.

- **Why not one `kubectl logs -l selector`:** an app's pods aren't always describable by one selector (different label keys, first key wins), and a namespace has no selector that means "everything". One process per pod is also the exact command already proven for a single pod.
- **Cost:** a process and a token for each pod, so there is a limit (20, `--max-pods`). Past it, `logs` refuses and says how to narrow down.
- **Lines are read by bcome,** not left to share the terminal, so they never interleave mid-line and can carry the pod's name and colour.
- **Workloads are unchanged:** `logs` on a deployment is still `kubectl logs deployment/x`, which picks one pod. Whether that should also show every pod is open (see [status.md](status.md)).

## D26. The cache is dropped after a change, not refreshed

When a command that changes the cluster succeeds (a `writes=True` command, or a kubectl or helm line classed as a change), bcome forgets what it cached for that namespace. It fetches nothing at that moment: the next command that looks pays for one read. Refreshing eagerly would cost a second after every write, including each line of a run of kubectl changes.

`cwd` may then point at a node that was replaced, so the next command re-resolves it by path first. That step tolerates a cluster that can't be reached, otherwise an expired login right after a write would stop `login` itself from running.

## D27. Waiting is shown, by the main thread only

Every kubectl or aws call that bcome waits on shows a spinner naming the call, on stderr, when stderr is a terminal. A call takes half a second to a second (D5), longer on first contact, and a silent wait looks like a hang. Calls made from Tab completion's thread stay silent, because the prompt owns the screen then.

## D28. Every command answers `--help` and `-h`

`COMMAND --help` shows what `help COMMAND` shows, before any check of where the command applies and before any confirmation. Two exceptions keep flags from being stolen: `k` and `helm` pass everything on, so `k --help` is kubectl's help; and for commands that carry another command line (`exec`), only a leading `--help` counts.

## D29. Confirmation is read from standard input, terminal or not

This replaces the words "or no terminal" in D10. A protected change is confirmed by the environment's name arriving on standard input. bcome does not check that standard input is a terminal: `echo prod | bcome prod/store/deploy/catalog-api restart` confirms, and a script that sends nothing, or anything else, changes nothing.

- **Why:** running without a terminal is a valid way to operate bcome (pipelines, scheduled jobs, other tools driving it). Typing the name guards against acting on the wrong environment by accident; a script that sends the name has stated its target as deliberately as a person would.
- **Stricter rules are a project's to add:** a plugin command can refuse to run without a terminal, or apply any other rule of its own, before it calls `ctx.confirm`. bcome has no hook yet for putting such a rule around a built-in command.
- **Found by:** the 3 December research, which showed the guide and D22 saying a change was always refused without a terminal when the code had never done that. The guide and D22 now say what the code does.

## D30. The definition of done covers generality and documentation, not only tests

Set by the user on 3 December 2026, as part of the operating model for this repository (recorded in `.kiro/steering/project.md`). A change is done when, in addition to passing tests with coverage:

1. **It is general and extensible.** It works for every user, and whatever varies between teams is reached through an extension point rather than hard-coded. bcome's premise is an easier surface plus a framework for layering domain tooling; a feature that serves one project, or that a project cannot extend, works against the second half.
2. **It is documented for the user where they will look.** Runnable things in the CLI itself (`help`, `help COMMAND` with `where:`, `--help`, completion); techniques and patterns in the user guide.
3. **The framework documentation is current**, in the same change: architecture, decisions, development, status, and the plugin reference for any public API.

These carry the same weight as the testing rules: work that meets the tests but not these is unfinished.

## D31. `workon`: one selection of path patterns that commands with no path act on

There is one way to narrow what commands act on: `workon` with `--add`, `--drop` and `--clear`, decided by the user on 3 December 2026 together with the points below.

- **Implicit:** a command given no path acts on the selection. An explicit path always wins. The prompt shows `[N selected]` and the toolbar the patterns, because a silent redirection is how one acts on the wrong thing.
- **Spans environments:** a pattern may cover several clusters (`/*/shop/app/checkout`). This is the first step on the cross-environment gap from the 3 December research.
- **`cd` stays inside it**: selected places, what is above them and what is below them.
- **Patterns, not objects:** stored as typed and resolved at each use, because pods are renamed on every rollout. A pattern must match something when added; later it may match nothing, and `workon` says so.
- **Each command declares what a selection means for it** (`many`, `per`) instead of one rule for all: describing each target, streaming all logs together, one `kubectl` per namespace, one login per environment, and refusing for shells and tunnels. Plugins declare the same, defaulting to `each`, so existing plugins work on a selection unchanged. This is the framework hook the definition of done (D30) asks for.
- **Safety:** protected environments are confirmed once each, all before anything runs, and run last. A change stops at the first failure unless `--keep-going`; reads carry on. `-o` needs a single target until commands return structured data (item 3 of the ranked list).
- **Navigation commands ignore the selection** (`ls`, `tree`, `cd`, `go`, `reload`), so moving around never acts on it; `ls` and `tree` mark it instead.
- **One command in several containers** is `exec` on a selection of containers.

## D32. The repository is public: MIT licence, and no client details anywhere in it

Decided by the user on 3 December 2026, ahead of publishing the repository on GitHub.

- **Licence:** MIT (`LICENSE`, declared in `pyproject.toml`).
- **No real organisation's details:** names, cluster names, account IDs, namespaces, service names and hostnames from any user's systems never go into code, tests, docs or commit messages. Examples use neutral names: environments `dev` and `prod` on `demo-dev-cluster` and `demo-prod-cluster`, accounts `123456789012` and `210987654321`, namespace `shop`, app `checkout`. Recorded in the steering rules.
- **The agent's dev-only rule (D20) keeps its real target out of the repository:** the cluster and account it may contact are in `.kiro/steering/local.md`, which is gitignored.

## D33. Releases are git tags, with a changelog

Decided on 3 December 2026 so users can pin a version. There is no PyPI package; a release is a tag `vX.Y.Z` on the public repository with a GitHub release, and `CHANGELOG.md` says what changed. MINOR changes with the plugin API or commands, PATCH with fixes, MAJOR when a project's plugins or files would stop working. The steps are in `docs/development.md#releasing`, and `test_guide.py` checks that the setup guide's pinned install and the changelog name the current version. This replaces the open "release hygiene" item.

## D34. Views are paths, and `tree` draws one hierarchy at every level

Decided by the user on 3 December 2026. This replaces the part of D2 that said views are "only for drawing".

- **Views are places:** `/env/ns/view/NAME/...`. Resource items are resources, containers are containers, abstract items (ports, rules, paths) are nodes you can walk through. So `cd`, `workon`, `logs`, `describe` and plugins work on what a view finds, without a mode: it is one more way in, as `app` is. The `view` command is removed; `ls view` lists the views and `tree view/NAME` draws one.
- **`tree` at a namespace draws one hierarchy,** not every way in: a namespace's children (`app`, each kind, `view`) reach the same objects, so drawing them all repeated each pod up to nine times. It draws `default_view`, or the built-in workloads (workloads → pods → containers, cronjobs → jobs → pods, and what nothing else owns), so each object appears once at its real path. `tree --view NAME` draws another view for one command, for one namespace or every namespace below a cluster or `/`; a session-wide choice of view was considered and not built, because it would be another piece of hidden state.
- **`tree` recurses everywhere and honours `--depth`,** from `/` and clusters too, which it didn't before (it stopped at namespace names to avoid contacting clusters). It loads clusters and namespaces in parallel; `namespaces:` limits them, and an environment that can't be read is shown as `✗` without stopping the rest.

## D35. bcome is described on its own terms

Decided by the user on 3 December 2026. Code, tests and docs don't name the tools bcome descends from or describe it as a port of one. Compatibility stays and is described by what it does: settings in `bcome-eks.yml` for projects whose `networks.yml` and `bcome.yml` other tools also read (D12), a `klass` key in views accepted and ignored, `orchestration/` ignored. The names already in use (`bcome-eks.yml`, `~/.kube/bcome-eks`, `~/.cache/bcome-eks`, the package name `bcome-eks`) are kept, so existing installs and projects keep working. D1 was rewritten in place for this, an exception to adding new entries instead. Recorded in the steering rules.

## D36. `bcome mcp`: an MCP server for agents, shaped around questions, read-only and limited to listed environments

Decided by the user on 3 December 2026, from the research in `reports/bcome MCP server.md`. bcome will serve AI agents over the Model Context Protocol, as a `bcome mcp` command speaking stdio. Not yet built.

- **Shaped around two questions, not the command table:** "I want to know something specific" (`find`, `get`, `query`) and "something is wrong, what?" (`status`, then `explain`). Mirroring the 24 built-in commands would give agents output drawn for people and one call per object. The five tools are CLI commands too, built on a data layer that returns nodes, objects and health findings (with reasons) as data, which the CLI renders and the server returns as structured content.
- **Projects extend it:** plugins add findings to `status` with `@check`, and serve a read-only plugin command to agents by opting in (`@command(..., mcp=True)`). Opt-in, because a command written for a person may prompt, attach a terminal or print secrets. Views already reach the tools, since they are paths.
- **An optional extra:** `bcome-eks[mcp]` installs the official `mcp` SDK, used through its low-level server API so that schemas are written from bcome's own data. The core install keeps its dependencies (D5); `bcome mcp` without the extra stops with a hint saying how to install it. Writing the protocol by hand was rejected: it would mean following two protocol eras (2025-11-25 and the stateless 2026-07-28) and every later revision ourselves.
- **Read-only:** only reads are served. Writes on unprotected environments may come later, once commands that hand stdout to kubectl capture their output when there is no terminal (stdio reserves stdout for the protocol). Protected environments are never changed through the server.
- **Environments are allow-listed in `bcome-eks.yml`:** only those under `mcp: environments:` are served, and none when the key is absent. A command-line option may narrow the list, never widen it, so a client configuration can't grant more than the project does. This gives D20 a mechanism as well as a rule.
- **Sensitive data behind its own switch** (`mcp: sensitive:`, off by default): log lines, container environment values and Secret values put credentials or untrusted text, where instructions get planted, into the model's context.
- **No kubectl or Helm passthrough:** `k ARGS…` and `helm ARGS…` are not served. A free-form flag line is how another Kubernetes MCP server let a planted log line send a user's token to an attacker (CVE-2026-47250). Agents that have a shell can still run kubectl themselves.
- **Stateless and enforced by bcome:** every tool takes explicit paths or patterns, since the protocol keeps no session (`cd` and `workon` are not tools). The limits are bcome's own, not left to tool annotations or client approval, which the MCP specification says clients must not rely on from untrusted servers.

## D37. The palette includes Solarized's base tones

Decided by the user on 3 December 2026, while researching a full-screen interface. `PALETTE` in `ui/theme.py` held only Solarized's accents (plus a plain white and grey), which is enough for coloured text on the user's own background but not for a designed interface: surfaces, raised panels, borders, selection and secondary text need the eight base tones, `base03` (darkest) to `base3` (lightest). They are added under their Solarized names. On a dark background `base03`/`base02` are surfaces and `base01` is secondary text; on a light one `base3`/`base2` and `base1` take those roles, so whatever uses them must know which background it is on. No existing style uses them yet, so current output is unchanged. Colours still exist only in `theme.py`.

## D38. `bcome ui`: a full-screen interface on Textual, with its own command line

Decided by the user on 3 December 2026, from the research in `reports/bcome full-screen interface.md`. Not yet built.

- **The command is `ui`.** A built-in that opens a full-screen, mouse-driven, live view at the current place or a given path (`bcome demo-dev/shop ui`). The line shell (D4) stays the default; the two take turns in one process, and leaving `ui` returns to the prompt at the place reached.
- **Built on Textual, as an optional extra** (`bcome-eks[ui]`), pinned to one exact version. The core install keeps its dependencies (D5); `ui` without the extra stops with a hint saying how to install it, as D36 does for `mcp`. Textual's single maintainer is an accepted risk: screens use a thin layer of our own, and the line shell remains a complete fallback.
- **It has a command line.** `:` opens a line at the bottom that runs any bcome command through `Session.run_line`, with the shell's completion, at the place shown. Output goes to the command log pane; commands that need the terminal (`exec`, `shell`, `edit`, `k` and `helm` with no arguments) suspend the full-screen view and come back to it. So the interface is complete on its own, while one command table (D3) still serves both.
- **The in-process cluster client (phase 3) comes after.** Until then refreshes cost a token call per cluster and run every few seconds in worker threads, never blocking the screen.
- **It shares the MCP plan's first step** (D36): nodes, objects and findings as data, with stalled rollouts fixed, comes before the interface is built.
- **Colours come only from `PALETTE`** (D37): the Textual theme is built in `ui/theme.py`, its derived shades overridden, and a test checks that every colour the interface resolves is in the palette.

## D39. `bcome ui` is built on the node page; panes open beside what's below

Decided by the user on 4 December 2026, after trying the first mock-up. Not yet built. The first mock-up showed a list and the selected row's details side by side, acted on the highlighted row, and jumped sideways through related items. It blurred "where am I", which is what makes the shell easy to use. Replaces the layout in the report's first version.

- **One place, as in the shell.** The screen is the node you are at: its status and facts at the top, what's below it in the middle, and a bar of the commands that apply at this node (each `Command`'s `applies`, as `help` shows). The highlight only highlights; `enter` goes in, `esc` closes a pane or goes up (the cursor lands where you came from), `-` returns to the previous place (`cd -`). Commands act on where you are, never on the highlighted row.
- **Jumps are explicit:** only `Ctrl-P` and `:go` move you elsewhere, and both say "go to". Relations are a resource's children, so they are reached by going in.
- **Panes open beside BELOW.** A full-height pane takes the main area while BELOW shrinks to a narrow column of names and status, so you can keep descending; the pane's scope follows you. `esc` closes it.
- **kubectl and Helm are panes** (`k`, `h`), replacing the full-screen tool shells inside `ui`. A scope line always shows context, namespace and whether changes ask first. Each command is a block (line, output, status, time) that can be folded, copied or run again. Completion, history, pipes and `\` for bcome commands work as in the tool shells (D21, D24); protected changes ask for the name (D22). Names in `get` output link to their nodes. `\cd` and navigation move the scope both ways, and a change of scope is always shown. One session per cluster and tool, kept until bcome exits.
- **Plugins declare their surface** with `@command(..., ui=...)`: the default puts output in the command log, `"panel"` gives a full-height pane fed by `ctx.table`/`ctx.show`, and `"terminal"` opens an interactive program (see D41). No plugin writes Textual code.

## D40. Tunnels are held by bcome, and a running list controls them

Decided by the user on 4 December 2026. Not yet built. Today `tunnel` holds the terminal until Ctrl-C, one at a time, and `ctx.port_forward` lasts only while its command runs. Users need several tunnels at once (a CLI on one target while debugging another) and a clean way to control them from inside bcome.

- **A registry in the bcome process.** `tunnel` starts `kubectl port-forward` in the background (`Backend.spawn`) and records it: target path, local and remote ports, who holds it (the user or a plugin), status (connecting, up, reconnecting, failed, pod gone) and start time. Tunnels survive moving between `ui` and the shell, and never outlive the process; quitting says how many it closes.
- **Several at once, one local port each,** to any mix of targets. `tunnel` on an app, a workload or a selection opens one per pod.
- **Kept alive:** a tunnel to a service or workload is restarted when its pod goes; a tunnel to a pod that has gone says so and offers a sibling.
- **Controlled inside bcome:** `tunnels`, `tunnel stop ID|all` and `tunnel restart ID` in the shell; in `ui` a `⇄ N` indicator opens the running list, with open, copy, go to, restart and stop per tunnel, and nodes show their tunnels. The running list also holds the other long-lived things bcome does for the user: log follows, plugin processes and, later, agent sessions. The command log is what was done; the running list is what is still going.
- **One-shot CLI use stays in the foreground:** `bcome PATH tunnel` from the user's own shell behaves as today.
- **Extension points:** plugin tunnels join the registry ("held by rds"); fixed local ports per target can be set in `bcome-eks.yml`.

## D41. Interactive programs open in a terminal split beside `ui`

Decided by the user on 4 December 2026. Not yet built. `exec -it`, `kubectl edit` and a plugin's `psql` need a real terminal, while the user keeps debugging in `ui`, so taking the whole terminal (stepping aside) is not enough, and an embedded terminal emulator is costly and easy to get half right.

- **On iTerm2, bcome splits the window** (through `osascript` or iTerm2's Python API) and runs the program in the new pane: full fidelity, with `ui` still usable beside it. Tunnels it relies on stay in the running list.
- **How a terminal is opened is a setting** in `bcome-eks.yml` (a command template), so other terminals and tmux can be supported by configuration. Without one, bcome steps aside and comes back.
- bcome can't watch a program in another pane: the running list shows the tunnels a program uses, not the program; the command log records what was opened where.

## D42. An inline AI chat in `ui`, over ACP, with `bcome mcp` as its tools

Decided by the user on 4 December 2026. Not yet built. Un-parks the MCP plan (D36), which becomes a dependency.

- **A side panel that follows you:** full height on the right, toggled with one key, open while you navigate. Each prompt carries where you are (path, status, problems, what's below). Paths in answers are "go to" links, never moves.
- **Agent Client Protocol** through the `agent-client-protocol` Python SDK (asyncio, pydantic only), in the `ui` extra. The agent is launched as a subprocess from a profile (name, argv, environment) set in `bcome-eks.yml`: Claude through its ACP adapter, Kiro, Gemini or another; credentials stay with the agent.
- **bcome's tools are `bcome mcp`,** passed as a stdio MCP server in `session/new`, so the read-only limits of D36 (listed environments, sensitive data off, no kubectl passthrough) apply to the chat too. bcome declines ACP's file and terminal methods and restricts the agent's own tools in a dedicated workspace, as the user's acp-chat-drop-in does.
- **Shown as it happens:** streamed answers, a foldable trace of tool calls, and permission requests as cards with the agent's own options. Stop cancels the turn. Agent text is untrusted and rendered as `Text`.

## D43. Health carries a reason and a since-time; problems are findings

Decided on 4 December 2026, as the first step of the data layer (M1 in plan.md) that `bcome mcp` (D36) and `ui` (D38) share.

- **`Status` keeps its `text` and `health`** and gains `reason` and `since`, both optional, so every existing caller keeps working. `reason` is a stable code: Kubernetes' own where it gives one (`CrashLoopBackOff`, `ImagePullBackOff`, `ProgressDeadlineExceeded`, `FailedCreate`, `BackoffLimitExceeded`, `Unschedulable`), otherwise bcome's (`NotReady`, `Pending`, `Terminating`, `Failed`). It is empty when nothing is wrong. Codes, not sentences, so agents, `ui` and plugin checks can match on them; the sentence stays in `text`.
- **`since` comes from what Kubernetes records:** the `lastTransitionTime` of the condition behind the problem (`Ready` for a pod, `Available` or `Progressing` for a deployment, `Failed` for a job, `PodScheduled` for an unschedulable pod), the deletion timestamp for a terminating pod, a container's `finishedAt`, else creation. It is `None` where there is nothing to read; bcome never guesses.
- **A finding is a problem at a path:** `Finding(path, kind, status)`, made only for warn and bad. Its `to_dict()` is the JSON shape for findings everywhere.
- **A rollout past its progress deadline is a problem** even while the old replicas serve: `3/3 stalled`, a warning, bad when no replica is ready. Ready against desired alone showed it healthy. A ReplicaSet that can't create pods (`ReplicaFailure`) is bad. StatefulSets and DaemonSets keep replica counts: they report no progress deadline.
- **Commands give the data they draw** with `-o json|yaml`, built once and either emitted or rendered. On `ls`, Kubernetes' objects stay exactly as they were, so existing scripts keep working, and bcome's view is added under a `bcome` key (path, and the status as data); reshaping the output was rejected for that reason. `events` records carry the bcome path of the object they are about, so a script or an agent can go from an event to the object. `describe` stays kubectl's text: its data counterpart is `get` (M4).

## D44. Tunnels: a registry in the session, controlled with `tunnels`

Decided on 4 December 2026, while building the first part of D40 (M2 in plan.md).

- **`tunnels`, not `tunnel stop`:** `tunnel`'s first word is a path, so `tunnel stop 1` would look for a place called `stop`. `tunnels` lists what bcome holds, `tunnels stop N|all` and `tunnels restart N` control it, and `-o json|yaml` gives the same as data. D40's `tunnel stop` and `tunnel restart` mean these.
- **Background in the shell, foreground elsewhere, one mechanism:** both go through the registry. In the shell `tunnel` returns at once; from the user's own shell (`bcome PATH tunnel`) the command waits until Ctrl-C or the tunnel goes down (exit status 1, with kubectl's last line), as before. Moving one-shot use onto the registry, rather than keeping `run_interactive`, gives both the same readiness check and errors.
- **A tunnel is ready when its local port answers,** as `ctx.port_forward` already decided; until then, or if kubectl exits, nothing is held.
- **A local port is refused** if another tunnel holds it or another program listens on it, with a hint naming the other tunnel or a free alternative. A port bcome itself just closed (TIME_WAIT) is not "in use".
- **One tunnel per pod, never a hidden choice:** a workload, an app or a selection gets one tunnel per pod (kubectl's own `deployment/x` picks one pod silently, which hides which replica you reach). Local ports count up from the first, skipping ports in use, so they are predictable; at most 20 at once, like `logs`. Pods that can't serve (crashing, pending, finished) are skipped and named rather than failing later. A service stays one tunnel: reaching any of its pods is what a service means.
- **Down is shown, not hidden:** kubectl exiting is shown with its last line, in `tunnels` and the shell's toolbar.
- **Plugins' tunnels are seen, not controlled:** a plugin's `ctx.port_forward` is listed while its block runs, held by `plugin NAME`, so its port is known and `ui` can show it; `tunnels` won't stop or restart it, since it ends with the plugin's command. Projects' tests are unchanged: `PluginSession.tunnels` still replaces the port-forward. A plugin holding a tunnel beyond its command (the RDS case of D41) comes with splits in M8.
- **Fixed local ports are a setting:** `tunnel_ports` in `bcome-eks.yml` maps path patterns (as `workon` takes them) to local ports, so bookmarks and local config keep working across sessions and environments. Typed ports win; a workload's pods count up from its port.
- **A service tunnel heals itself, a pod tunnel doesn't:** kubectl's port-forward to a service ends when the pod it picked goes, but the service is still there, so bcome reconnects it in the background with backoff (`reconnecting`, then `up`, counting reconnects). A pod tunnel is about that pod: when it goes, the tunnel is `down`, and `tunnels restart N` moves it to a pod of the same workload or app, on the same local port, saying which. Moving silently would change what a debugging session is looking at.

## D45. `status`: problems only, worst first, tunable per project

Decided on 4 December 2026, building M3 (plan.md) on D36 and D43. The MCP report left open where thresholds live and what counts as a problem.

- **Only what isn't OK.** `status PATH` lists findings (D43) at and below a place, each with its canonical path, how long it has lasted and its reason, so a healthy estate gives one line and a broken one a ranked list. Bad before warn; within each, the longest-standing first (the oldest problem is usually the cause), then by path.
- **Thresholds are project settings, under `status:` in `bcome-eks.yml`** (D12), with defaults that suit most teams: `restarts: 5` (a pod that keeps restarting is reported though it looks healthy now), `pending: 5m` (a pod still starting is not a problem during a rollout), `ignore: []` (reason codes a team never wants to see). They live under `status:` rather than `mcp:` because the CLI, `ui` and agents all use them.
- **Each object's own health stays as it is.** Thresholds change what `status` reports, not what `ls` shows: `ls` is a picture of now, `status` is a judgement.
- **Reading is broad and doesn't stop:** from `/` it reads every namespace in parallel, as `tree` does; a place that can't be read is named, the rest are still checked.
- **`explain` is the next step:** for one resource or container, what a person would gather with `describe`, `events`, `logs --previous` and `ls`: status, conditions, rollout, containers with their last exit, recent events about it and its pods, the last log lines of failing containers (from the previous run when one has restarted, which is where a crash's reason is), and relations. Healthy containers' logs aren't read: they cost a call each and say nothing about the problem. What can't be read is noted, not raised.
- **Not yet:** repeated warning events across a whole estate cost one more kubectl call per namespace, so `status` doesn't read events; `explain` reads them for the one thing it looks at. Custom resources and what changed recently are later (plan.md).
- **A new built-in name.** A project plugin already named `status` or `explain` no longer loads, since built-ins can't be shadowed (D11); the changelog says so.

## D46. `@check`: plugins add findings to `status`

Decided on 4 December 2026, completing M3 (plan.md); the extension point the MCP report (D36) called for, so that `status` knows what each team knows.

- **Same selector as `@command`** (`env`, `namespace`, `kind`, `named`, `labels`), so teams already know how to aim it. Without `kind` a check runs once per namespace, which suits estate-wide signals (certificates, quotas); `kind="app"` and resource kinds aim it at the things it is about.
- **Only within what `status` looks at:** `status prod/store/app/orders` runs that app's checks, not every check in the namespace. A check costs whatever calls it makes, so a narrow question stays cheap.
- **A check returns findings, it doesn't print.** `ctx.finding(text, health, reason, since)` gives the same shape as bcome's own (D43), with `source: "check NAME"`, so findings from bcome and from plugins rank together, `ignore` applies to both, and agents see one list.
- **A failing check is reported and skipped,** like a plugin that fails to load: `status` must still answer when one team's check is broken.
- **Check names are unique in a project,** so `source` says which check spoke. Checks are listed by `status` itself ("checks: …") rather than by a command of their own.

## D47. `find`, `get` and `query`: asking for something specific

Decided on 4 December 2026, building M4 (plan.md), the CLI half of D36's first question.

- **`find` is `go` without the jump, everywhere by default.** It ranks as `go` does, but reads every namespace below the place asked about (the whole estate by default, not where you are), in parallel, and lists matches with their type and status. Reading everything costs what `status /` costs; a place narrows it. `go` stays as it is: it searches what is loaded, so it is instant.
- **`get` gives one object as data, or the fields asked for.** A field is one of bcome's own names (path, name, kind, namespace, env, status, health, reason, since, age), so the answers bcome computes are as easy to ask for as Kubernetes' fields, or JSONPath written as kubectl writes it (the leading `.`, `{}` and `$` are optional), so people and agents use what they know. One field prints just its value, for scripts; several a mapping. One match is the value, several a list, none null: the shape follows the data, not the request.
- **Options can follow an optional list of words** (`get PATH FIELDS… -o json`, `workon PATHS… --add`). Only a required list (`exec COMMAND…`) keeps everything after it, since that belongs to the command it runs. `--` still ends options.
- **`query` is how one question is asked of many places:** a `workon` pattern and fields give one row per match, across environments, so "is the same version everywhere?" is one call (`query '/*/store/deploy/catalog-api' .spec.template.spec.containers[*].image`). It answers part of the SRE research's cross-environment gap with a general mechanism rather than a compare command. Patterns resolve in parallel, segment by segment, which `workon` now does too.

## D48. `bcome mcp`: how D36's limits are built

Decided on 4 December 2026, building M5 (plan.md).

- **Unlisted environments don't exist for the server.** It builds its own tree from the project reduced to the environments under `mcp: environments` (and their collections), rather than filtering answers from the full tree: filtering would still contact the other clusters, and a bug in a filter would leak. With none listed it refuses to start. A command-line list may only narrow the project's.
- **Fresh, one at a time:** every call reloads the tree, so an agent never acts on minutes-old data (the cost is a kubectl call per namespace read, D5), and calls run one at a time, so a reload never pulls data from under another call. Each call gets its own `Session`, so nothing (a place, a selection) carries between calls, as the stateless protocol expects.
- **Sensitive means:** Secret values, container environment values, kubectl's `last-applied-configuration` annotation (which can hold both), log lines and event messages. References (`secretKeyRef`) stay. Event reasons stay: they are short codes, not text from inside the cluster.
- **Arguments are checked by bcome** against each tool's schema, since the SDK doesn't; a bad call is an error with a hint, never a traceback.
- **No prompts:** a tool that would ask is refused with "pass the value as an argument". Elicitation waits for writes (D36).
- **The SDK is imported only when serving,** from one module; without the extra, `bcome mcp` says how to add it (`pipx inject bcome-eks "mcp==2.3.0"`). The SDK is pinned exactly, as Textual will be (D38): its API changed a lot in 2026.
- **Not yet:** cancelling a call doesn't stop the kubectl it is waiting on; the call ends at kubectl's own `request_timeout`. Plugin commands for agents (`mcp=True`) come next.

## D49. Plugin commands for agents opt in

Decided on 4 December 2026, completing D36's plan for plugins (M5).

- **`@command(..., mcp=True)`** serves a plugin command as a tool of the same name. Opt-in, because a command written for a person may prompt, attach the terminal or print secrets. Only commands that only read may opt in: `mcp=True` with `writes=True` doesn't load, while the server is read-only.
- **Its schema comes from its `Param`s,** and a call becomes argv for the command table's own parser, so a command behaves the same for an agent as in the shell: the same parsing, `applies`, error boundary. The agent adds a `path`; scoped registrations of one name are one tool whose description lists where each applies.
- **What it prints is the answer.** Plugin output is text (rendered without colour, 240 columns, as when piped); a failure is a tool error with bcome's message and hint.
- **No terminal, no prompts:** an agent's session refuses `ask` and `ctx.attach`, with hints saying what to do instead.
- **`sensitive=True`** keeps a command off unless the project's `mcp: sensitive` is true.

## D50. Don't wait for an environment that doesn't answer

Decided on 4 December 2026, from testing the dev tag on the user's machine: `find` from `/` hung on an environment that couldn't be reached.

- **Why it hung:** every kubectl or aws call has a 90-second process limit, and kubectl's own `--request-timeout` doesn't cover the `aws eks get-token` it runs for credentials, which is what stalls when an environment is unreachable or logged out. A command reading every environment waited for the slowest.
- **A deadline per environment for commands that read several** (`status`, `find`, `tree`, `query`, `workon`): `environment_timeout` in `bcome-eks.yml`, 10 seconds by default. One that hasn't answered by then is skipped and named, with the fix (VPN, `bcome ENV login`), like an environment that fails; the rest of the answer is shown.
- **What it was running is killed,** not left to finish in the background: `Kubectl` remembers its running processes so they can be cancelled, and nothing lingers to hold the shell or delay exit.
- **Commands on one place keep the 90-second limit:** when you ask about one environment, a slow answer is still the answer you want.

## D51. `explain` works wherever `status` does

Decided by the user on 4 December 2026, from testing the dev tag: at an environment they ran `status`, then `explain`, which wasn't offered there. A command appears in the menus where it can be used, and the natural next step after `status` has to be usable where `status` is.

- **At a place** (`/`, a collection, an environment, a namespace, an app, a list), `explain` shows what `status` finds there and explains the worst problems, five by default (`--limit`), as it explains one object.
- **Each cause once:** a workload explained covers its pods; a failing pod explained covers the workload it makes unhealthy (its rollout is in the pod's explanation's context). Findings that aren't objects (a plugin's check on an app) are listed, not explained.
- **At an object or container** it is unchanged. The MCP tool of the same name takes places too, with the same limits on sensitive data.
- **The principle, recorded:** every command is offered by `help` and completion exactly where it works (the definition of done, item 2). When a user expects a command somewhere, consider making it work there rather than leaving it absent.

## D52. This line of work stays on a branch; agents get the tools from a shell too

Decided by the user on 4 December 2026, after testing `v0.4.0.dev2` on dev.

- **Not merged into `main`, not released.** M1–M5 and what follows (the full-screen interface) stay on their own branches, tagged as dev versions when there is something to try, and may be forked into a separate project. Two reasons: serving agents beyond dev and uat needs the security team's approval, and the full-screen interface (D38–D41) is designed for iTerm2, so it makes bcome Mac-only. `main` stays the general, released bcome. Sessions must not merge or release this work without being asked.
- **`bcome mcp tools | instructions | call TOOL [JSON]`:** the agent tools from a shell, with the same limits, for agents without an MCP client (the user's machine with the client project has none, and used a client script). It calls `AgentTools` directly, so it needs neither the SDK nor the protocol; the answer is JSON on stdout, and exit statuses tell a tool error (1) from a usage problem (2), as the user's script did.

## D53. The first `ui`: a node page, taking turns with the shell

Decided on 4 December 2026, building M6 (plan.md), the spike D38 called for.

- **What it is:** `ui` (anywhere, in the `ui` extra with Textual 8.2.8 pinned) opens one node page (D39) over the real tree: the path, the place and its facts, what is below with health as glyph, word and colour, and the commands that apply there. `enter` goes in, `esc` up, `-` back, `t` light/dark, `q` back to the shell at the place reached.
- **Taking turns works:** the shell calls the page after its prompt returns, the page uses the alternate screen and returns the node it was left at. Checked in a real pseudo-terminal: the shell, `ui`, a move and `q`, then the shell at the new place, still working. To be confirmed by the user in iTerm2.
- **Light or dark from `COLORFGBG`,** which iTerm2 sets, rather than an OSC 11 query: no terminal round trip before the app starts, and `t` corrects a wrong guess. DSR 996 / DECSET 2031 (following theme changes live) wait for a later step.
- **Data stays apart from drawing:** `ui/page.py` has no Textual in it, as D43's data layer has no rendering; the app only draws.
- **Not yet:** running commands from the bar, the panes (kubectl, logs, the running list), live refresh, the chat. They follow in M7–M9 once the user has tried this.

## D54. `ui` runs commands: in a pane, a dialog, or the terminal

Decided on 4 December 2026, after the user tried `v0.4.0.dev3` in iTerm2 and asked whether the bar's commands could be run: a bar of commands that can't be used breaks the rule that menus show what works where you are.

- **Where a command's output goes:** to a pane beside what is below, not over the page, so the place stays in view. Commands run at the page's place through the shell's own session (`run_line`), so parsing, `applies`, confirmations and errors are the shell's; nothing is re-implemented for the page.
- **The bar runs, `:` types:** clicking a name runs it, or opens the command line with the name typed when the command needs more words. `ls`, `cd` and `exit` leave the bar, since the page and its keys do them; `:cd` and `:go` still move the page.
- **Prompts as a dialog:** `Session.ask` is pointed at a modal for the command's length, so typing a protected environment's name works as in the shell.
- **The terminal is declared, not guessed:** `Command.terminal` (a bool or a function of the arguments, as `logs -f`) marks what needs a keyboard and screen of its own; the page steps aside for it (`App.suspend`) and comes back on `enter`. Guessing from kubectl arguments would be wrong both ways. Plugins declare it with `@command(..., ui="terminal")`; the default, `"pane"`, leaves room for the `"panel"` surface of M7. A plugin that calls `ctx.attach` inside the pane stops with a message naming the fix, rather than fighting the page for the terminal.
- **kubectl without a terminal:** while captured, `run_interactive` streams kubectl's output back as lines (`restart`, `scale`, `trigger`, one pod's `logs`); helm and pipelines need the terminal and say so.
- **One at a time:** a second command waits for the first; stopping a running one, and long-running output (`logs -f` in a pane), come with the logs pane.

## D55. The page stays fresh: refresh, age and staleness; a breadcrumb

Decided on 4 December 2026, building M7.

- **Refresh by re-reading, not watching:** every `ui: refresh` (15 seconds by default, a setting in `bcome-eks.yml` like the others, `0s` off) the page forgets what is cached for its namespace or cluster (`Session.changed`, as after a change) and reads what is below again, in a worker. One `kubectl get` per place shown is cheap and works the same for every kind; watches (`kubectl get -w`, or the in-process client of D38) can come later behind the same call. `r` refreshes at once.
- **Age and staleness are shown, never hidden:** the header says how long ago the rows were read. A failed refresh keeps the last rows and says "stale" with the reason, rather than emptying the page while a cluster is briefly unreachable. A refresh waits while a command runs or a dialog is open, and never takes the cursor from the command line.
- **A place that has gone** (a pod replaced by its deployment) moves the page to the nearest level above, with a notice: `Session.nearest`, the same rule the shell uses after a reload.
- **Problems below are counted** in the header (broken, degraded) from the rows' own health, so a long list says at once whether anything in it needs you.
- **The path is a breadcrumb:** each part is clickable, the mouse equivalent of `esc` repeated.
- **Not yet:** a sparkline of the place's history needs history bcome doesn't keep; it moves to Later.

## D56. Logs follow in a pane of their own; streams can be stopped

Decided on 4 December 2026, building M7.

- **Its own pane, beside everything else:** `logs` in `ui` opens a logs pane that keeps following while you move and run other commands, the case the user described of debugging one thing while doing another. It doesn't go through the shared session's console (which a running command points at the output pane); `ui/runner.follow_logs` builds the same streams as the shell's `logs` (`builtin.log_plan`, shared by both) and renders lines itself, so the two never interleave. One logs pane at a time: a new `logs` replaces it.
- **Pause, not scroll-lock:** `p` holds new lines and counts them (`↓ N new`), `p` again shows them. Holding is bounded (20,000 lines), as is the pane (5,000).
- **Stopping is an event, not a signal:** `run_streams` takes a `threading.Event`; setting it terminates the streams, which count as having ended normally, as Ctrl-C does in the shell. The event goes through `Kubectl.stream` and `Session.run_streams`, and `Session.stop` carries it for a command run into the output pane, so `ctrl+c` there stops what it streams. Calls that don't stream (a `kubectl get`) are not stopped this way.
- **`logs -f` no longer steps aside:** following is the logs pane's job; `--no-follow` goes to the output pane.

## D57. kubectl and Helm in a pane: the tool shell, beside the page

Decided on 4 December 2026, building M7.

- **The tool shell, not a new one:** the pane's lines go through `toolshell.run_tool_line`, the `k` shell's own handling, so `\` for bcome commands, pipes, a habitual `kubectl`, confirmation of changes in protected environments and the hints are the same in both. Completion is the tool's own `candidates`, offered as a suggestion (`→`), computed off the event loop because it may read the namespace.
- **Output comes back as lines:** `Backend.captured(tool, args, on_line, namespace, pipeline, stop)` runs kubectl or helm with stdout and stderr streamed back (a pipeline through `/bin/sh -c`, as the shell's pipes run locally), stoppable with `ctrl+c`. While captured, `Session.run_interactive` uses it for everything, so `restart`, `scale` and one pod's `logs --no-follow` take the same path; it replaces D54's "helm and pipelines need the terminal".
- **A TTY is declared by the line:** `Tool.wants_terminal` (kubectl: `-i`/`-t`/`--stdin`/`--tty`, `edit`, `attach`; helm: never) sends a line to the terminal, as `Command.terminal` does for bcome commands; with a pipe it stays in the pane. `k` itself is now `terminal` only for such lines.
- **Scope follows both ways:** a line runs at the page's place, so moving the page moves the pane's namespace, and `\cd` in the pane moves the page (the outcome's place, as for `:cd`). `\q` closes the pane.
- **Not yet:** output linked to the tree (clicking a name in `get pods` output to go there), and remembering history per cluster across sessions; the pane keeps this session's lines.

## D58. Plugin panels: a console written once, a full-height panel in `ui`

Decided on 4 December 2026, building M7; the user asked for plugins (an RDS client) to have a full-height place in the interface, and D39 said plugins would declare it without writing Textual code.

- **`@command(..., ui="panel")` and `ctx.lines(prompt)`:** a console-style command reads the user's lines with `ctx.lines` and prints with the usual `ctx` calls. In the shell the lines come from the prompt (`Session.ask`); in `ui` a panel opens beside a narrowed list (34 columns, the header hidden for height) with its own prompt (`Session.read_line`). Ending is the same everywhere: `\q`, `exit`, `quit`, Ctrl-D, or `x` closing the panel. The plugin doesn't know which it is in.
- **The session is lent, not held:** a panel's command waits for its user most of the time, so it holds the session only while it handles a line. `runner._Capture` applies the pane's console, prompts and place, and a lock (`_SESSION`) keeps any two commands from sharing the session; while the command waits in `read_line`, the capture is undone and the lock released, so the page, other commands and refresh carry on. A line typed while another command runs waits for it.
- **One panel at a time, bound to where it was opened.** A new panel command ends the one before (if it is waiting); closing a busy one ends it at its next line. Leaving `ui` ends it.
- **Not yet:** a plugin choosing its panel's width or showing something other than text (tables and messages render as in the shell); several panels.

## D59. `ui` per call, and testing how `bcome ui` runs a project's commands

Decided on 4 December 2026, from a review of the plugin guide by an agent upgrading a project's plugins.

- **`ui` can be a function of the arguments** (`ctx.args`), returning `"pane"`, `"panel"` or `"terminal"`, as `Command.terminal` already could for built-ins (`logs -f`). One command whose actions differ (print for `check`, attach for `psql`) no longer has to be split or give every action the terminal. A function that returns anything else is a `UsageError` naming the plugin, shown in the output pane.
- **The guide says when the check happens:** `bcome ui` chooses the surface before the command starts, but the refusal inside the pane happens only when `ctx.attach` is called, after the command's earlier steps (confirmations, aws calls, pods started). Declaring `ui` is how authors avoid wasted work; bcome can't know in advance what a plugin will call.
- **`PluginSession.ui_surface(line)` and `run_in_ui(line)`:** where `bcome ui` would run a line, and running it that way (captured, questions and `ctx.lines` from `answers`, `ctx.attach` refused), without Textual. Projects test their declarations where their plugins live. The runner's surface for the output pane is called `"pane"`, the plugin word.
- **The guide names `bcome ui`,** matching its messages, and says what `sys.stdin.isatty()` gives in each place and what agents can't do (questions, `ctx.lines`, `ctx.attach`).

## D60. One long-running `dev` branch; no dev tags

Decided by the user on 4 December 2026. Dev tags (`v0.4.0.dev1`–`dev6`) were cut so another machine could install a fixed point; with a tag per step they piled up. Instead:

- **Work is pushed to `dev` on GitHub** and other machines install from it (`@dev`). It holds everything since 0.3.1; the stacked local branches it grew from stay only as local history.
- **No dev tags.** The six were deleted from GitHub and locally. Releases (`vX.Y.Z` with a GitHub release) are unchanged, and still not made from this work (D52).
- **Before each push:** the suite passes and the diff is checked for private names, as for tags.

## D61. One app replaces the shell: principles

Decided by the user on 4 December 2026, after trying the panes and plugin panels: the full-screen view had become an alternative to the shell, with the shell's text leaking into it, a flat command bar that loses the groups and won't scale, and surfaces chosen per plugin. Supersedes the parts of D38–D41 and D53–D58 that conflict.

- **A replacement, not an alternative.** `bcome` (no command) opens the app; `bcome ui` goes away. The one-off CLI (`bcome PATH COMMAND`, `-o json`) stays: it is what scripts, pipes and `bcome mcp` agents use, not a UI for people. Everything a person did in the shell gets a home in the app first (a parity checklist in plan.md); then the prompt_toolkit shell is retired.
- **Any terminal.** The app works in any modern terminal (Terminal.app, Linux, over SSH), light or dark; iTerm2 features (splits, theme reports) are extras, never required. Textual becomes a core dependency. This replaces D52's "just Mac" for the UI; the rest of D52 (not merged into `main`, not released) stands.
- **No old UI in the new one.** Commands stop speaking terminal text to people. A layer between commands and front-ends carries typed things: results as data (tables, trees, documents, findings), messages with actions (a hint becomes a command offered as a button, not syntax to type), and questions (`ConfirmProtected`, `Choose`, `Value`, `Lines`). The app draws them natively; the CLI draws them as text, unchanged. Plugins' `ctx` is already this shape and changes little. `help` becomes the menu; banners, `\` escapes and "press enter" go.
- **The menu is a grouped modal.** One key (and a footer button) opens it: commands grouped as `help` groups them, plugin groups as their own headings, only what works here (the rule of D51), type to filter across groups, the highlighted command's help beside the list, and a form built from its `Param`s when it needs input. Frequent commands get single keys, shown there. `:` stays for typing a command in the CLI's grammar.
- **One work area.** The place on the left; on the right one area of tabs, used by every command whoever wrote it: an Output tab where each one-shot command adds a block (command, where it ran, result, status), and a tab for each long-lived thing (followed logs, consoles, terminal programs, later the chat). With nothing open, the place has the whole width. `ui="pane"`/`"panel"` lose their meaning; `ui=` stays accepted.
- **Consoles inside the app.** What the shell hosted (the kubectl and Helm shells, and a plugin that exposes a CLI, such as a `psql` or `redis-cli` client) becomes a console: a tab with its own prompt, scoped to where you are and following you, with history and completion. kubectl and Helm are built in; plugins expose theirs, either line by line (`ctx.lines`) or as the real program, which runs in a terminal tab (an embedded terminal). Other programs that take the terminal (`exec -it`, `kubectl edit`) use the terminal tab too, with an iTerm2 split as an option and stepping aside only as a last resort.
- **Parity means functions, not mechanisms** (the user, same day). Everything a person can do in the shell must be possible in the app, but how it is triggered there is decided per function: `cd` suits a command line, while in the app moving between namespaces needs no `cd` at all. The checklist names what a person needs; the app's way of doing each is settled item by item.

