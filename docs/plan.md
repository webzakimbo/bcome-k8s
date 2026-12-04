# Plan

Last updated: 4 December 2026. The one list of work: what's done, what's next, what's waiting. [status.md](status.md) says where things stand; [decisions.md](decisions.md) says why. Update this file when a task starts (`[~]`), finishes (`[x]`) or changes, in the same change as the work.

**Paused on 4 December 2026:** see [status.md](status.md#paused-4-december-2026) for where this stopped and how to resume.

Marks: `[x]` done, `[~]` in progress, `[ ]` to do. Each milestone says which decisions it carries out; each task is done only when the definition of done in `.kiro/steering/project.md` holds (tests first, help and completion, guide, framework docs).

## Where we're headed

bcome gains three surfaces on one foundation:

1. **A data layer** that returns nodes, objects and health findings (with reasons and since-times) as data, which every surface draws from.
2. **`bcome mcp`** (D36): read-only tools for AI agents, shaped around "something specific" (`find`, `get`, `query`) and "what's wrong" (`status`, `explain`).
3. **The bcome app** (D38–D42, reshaped by D61): `bcome` opens a full-screen, mouse-driven, live app on Textual that replaces the shell, in any terminal: the place and what's below, a grouped command menu, one work area of tabs (output, logs, consoles for kubectl, Helm and plugins, terminal programs), tunnels held by bcome, and an inline AI chat over ACP that uses `bcome mcp` as its tools. The one-off CLI stays for scripts and agents.

Order: data layer, then tunnels in the shell (useful on their own), then the MCP tools and server, then `ui`, then the chat. The order is a proposal, to confirm with the user when starting each milestone.

## M0. Research and decisions (done, 3–4 December 2026)

- [x] SRE workflow research: four gaps worth closing. `reports/Bcome SRE workflow gaps.md`
- [x] MCP server research and decision D36. `reports/bcome MCP server.md`, branch `research/mcp`
- [x] Solarized base tones in `PALETTE` (D37). Branch `palette-base-tones`
- [x] Full-screen interface research (iTerm2, Python frameworks, UX principles, mddog, ACP) and decisions D38–D42. `reports/bcome full-screen interface.md`, branch `research/full-screen-interface`
- [x] Three mock-ups of `ui` in Textual over invented data: list and details (rejected: it blurred "where am I"), the node page, then the kubectl pane, tunnels, splits and chat. The last is in `experiments/ui_mockup/` (see its README)
- [x] ~~Merge into `main`~~: not wanted. This work stays on branches, tagged as dev versions, possibly forked (D52)

## M1. The data layer (done, branch `m1-data-layer`)

Carries out the foundation of D36 and D38. Useful in the CLI before any MCP or `ui`.

- [x] **Findings as data.** Beside `Status(text, health)` in `k8s/model.py`, a finding: path, severity (warn, bad), reason code (CrashLoopBackOff, ImagePullBackOff, a failed job, a pending pod, a rollout not progressing, repeated warning events), and since-time where known. Existing renderers keep working
- [x] **Stalled rollouts read as unhealthy.** Deployment status uses the `Progressing` condition (`ProgressDeadlineExceeded`), not only ready against desired. The open bug from the 3 December research
- [x] **Data beside drawing for the built-ins `ui` and MCP need:** listings, `env`, `events`. Each command's handler calls a data function, then renders it. `describe` stays kubectl's text; its data counterpart is `get` (M4)
- [x] **`-o json` on those commands**, from the same data (the UX review item). `ls` keeps Kubernetes' fields and adds a `bcome` block
- [x] Docs: architecture (the data layer), decisions (D43), development (how to add a reason; data first, then drawing), guide (`06-commands.md`), changelog, status

## M2. Tunnels held by bcome, in the shell (D40) (done, branch `m2-tunnels`)

- [x] A tunnel registry in the bcome process: target path, local and remote ports, held by (user or plugin), status (connecting, up, reconnecting, failed, pod gone), start time; `kubectl port-forward` through `Backend.spawn`
- [x] `tunnel` in the shell runs in the background
- [x] On an app, a workload or a `workon` selection, one tunnel per pod, each on its own local port
- [x] Kept alive: a service tunnel reconnects by itself, with backoff; a pod tunnel goes `down` and `tunnels restart` moves it to a sibling pod (D44)
- [x] `tunnels`, `tunnels stop ID|all`, `tunnels restart ID` (a command of its own: `tunnel`'s first word is a path); quitting says how many tunnels it closes
- [x] One-shot `bcome PATH tunnel` from the user's shell stays in the foreground, as today (D44)
- [x] `ctx.port_forward` tunnels join the registry ("held by plugin NAME"); fixed local ports per place in `bcome-eks.yml` (`tunnel_ports`). A plugin holding a tunnel beyond its command waits for M8
- [x] Tests with a fake `spawn` (`tests/fakes.py` `FakeProc`); `PluginSession.tunnels` unchanged for projects; help, completion of tunnel numbers, guide (`04-settings.md`, `05-navigation.md`, `06-commands.md`, `08-plugins.md`, `09-troubleshooting.md`), docs (D44)

## M3. `status` and `explain` in the CLI, and `@check` (D36, MCP report step 2) (done, branch `m3-status`)

- [x] `status PATH`: findings rolled up the tree, only what isn't OK, ranked, each with the path to look at next
- [x] `explain PATH`: status and conditions, recent events, rollout state, related objects, last log lines of failing containers
- [x] `@check` for plugins: selector-scoped, gets a `Ctx`, returns findings; failures reported and skipped; testable with `bcome.testing`
- [x] Where thresholds live: built-in defaults plus a `status:` key in `bcome-eks.yml` (`restarts`, `pending`, `ignore`) (D45). Repeated warning events come with `explain`

## M4. `find`, `get` and `query` in the CLI (D36, step 3) (done, branch `m4-query`)

- [x] `find TEXT`: names to paths, with kind and status, across environments (from `search.py`, without the jump)
- [x] `get PATH [FIELDS]`: one object as data, optionally JSONPath fields
- [x] `query PATTERN FIELDS`: one row per match across paths, from `workon` patterns and JSONPath; unreadable branches reported per branch

## M5. `bcome mcp` (D36, step 4) (in progress, branch `m5-mcp`)

- [x] The optional extra `bcome-eks[mcp]` on the official SDK's low-level server (`mcp==2.3.0`); `bcome mcp` without it stops with an install hint
- [x] Serves the five tools as structured content
- [x] Plugin commands that opt in (`mcp=True`, read-only only; `sensitive=True`) (D49)
- [x] `mcp:` in `bcome-eks.yml`: `environments` (none served when absent; the command line may only narrow), `sensitive` (log lines, env values, Secret values; off by default)
- [x] No `k`/`helm` passthrough; `ask` raises a usage error, `attach` is refused; a fresh `Session` per call, worker threads, cancellation kills kubectl. Done in the tool core (`mcp_tools.py`, D48): five read-only tools, a fresh session per call, prompts refused; calls run in worker threads; cancelling a call doesn't yet stop its kubectl (it ends at kubectl's request timeout)
- [x] `bcome --help` lists `bcome mcp`, a guide page (`10-agents.md`), tests with `FakeBackend`, the SDK's in-memory client and the real command over stdio
- [ ] Tried on dev with Claude Code through `.mcp.json` (the user's go-ahead first)

## Feedback from testing the dev tag (4 December 2026)

The user installed `v0.4.0.dev1` on the machine with the client project and tried it against dev.

- [x] `find` hung on an unreachable environment: commands that read several environments now skip one after `environment_timeout` and kill its calls (D50)
- [x] Install problems on that machine (Homebrew Python refused by uv; `pipx --force` ignoring `--python`): troubleshooting page and README
- [x] `find` was in the menus. `explain` wasn't offered at an environment, where the user ran it after `status`: it now works wherever `status` does, explaining the worst problems there (D51)
- [x] The rest of the checklist: all fine on dev, MCP through a stdio client script (no MCP client on that machine); see status.md, Verified
- [x] `bcome mcp tools|instructions|call`: the tools without an MCP client, built in (D52); the user's script, `bcome-agent`, did this from outside
- [x] Install troubleshooting: `PIPX_DEFAULT_PYTHON` for machines whose default Python uv refuses

## M6. A spike of `ui` in a real iTerm2 (D38) (done, branch `m6-ui`, `v0.4.0.dev3`)

- [x] The optional extra `bcome-eks[ui]` with Textual pinned exactly; `ui` without it stops with an install hint
- [x] `ui` takes turns with the prompt_toolkit shell in one process and returns to the place reached; checked in a real pseudo-terminal (D53)
- [x] Checked by the user in iTerm2 (4 December 2026: all good; asked for the bar's commands to run, M7)
- [x] A Textual theme built in `ui/theme.py` from `PALETTE` (D37), Textual's derived shades overridden, and a test that every colour the interface resolves is in the palette
- [x] Light and dark: from `COLORFGBG` at start, `t` to switch (D53). Following iTerm2's theme changes live (DSR 996, DECSET 2031) later
- [x] One node page over the real tree; the outcome so far recorded as D53

## M7. `ui`: the node page and panes (D39) (stopped for D61; what remains moves to A1–A5)

- [x] Run commands from the page: the bar's commands clickable, `:` to type one, output in a pane beside BELOW, a prompt as a dialog, commands that need the terminal stepping aside (`Command.terminal`) (D54)

- [x] The node page: header (status, facts, problems below), BELOW, the commands-here bar from each `Command`'s `applies`, the key bar; `enter`, `esc`, `-`, the breadcrumb; live refresh with age and staleness (D53–D55; the sparkline moved to Later: it needs history)
- [x] The behaviour contract: one table of keys and mouse actions that drives `?`, the key bars and a Pilot test per row (`page.KEYS`; the guide's table is checked against it)
- [x] Panes beside a narrowed BELOW; the kubectl and Helm pane reusing `toolshell.py` (completion, pipes, `\`, changes confirmed), blocks, scope following both ways (D57)
- [ ] The kubectl pane: output linked to the tree (click a name to go there); history kept per cluster across sessions
- [ ] The `:` command line through `Session.run_line`, the command log, `Ctrl-P` "go to"
- [x] Logs in a pane (multi-pod streams, pause and "↓ N new"), following beside other commands; `ctrl+c` stops a streaming command (D56)
- [x] Plugin surfaces: `@command(..., ui=)` with the default, `"panel"` and `"terminal"` (D54, D58; `ctx.lines` for consoles)
- [x] `bcome.testing` runs commands as `ui` would (`ui_surface`, `run_in_ui`, D59) without Textual; guide page; `help ui`

## M8. ~~`ui`: the running list and splits (D40, D41)~~ superseded by A1–A5 (D61)

Its parts move: the running list into A3 (the work area holds what runs), terminal programs into A4.

## A0. Principles and the parity checklist (D61)

- [x] Principles recorded (D61); dev tags replaced by the `dev` branch (D60)
- [~] The parity checklist: what a person can do in the shell, as needs; how the app does each is decided item by item (`cd` suits a command line, the app needs no `cd` to move between namespaces). Agreed in principle with the user. Proposals for the open rows are in the mock-up `experiments/app_mockup/` (its README maps each row), for the user to try and settle:

  | A person needs to… | In the shell today | In the app |
  |---|---|---|
  | see where they are, which environment, whether it is protected | the prompt, its colour | proposed: breadcrumb, red band, the place's card |
  | move down, up, back, and to any place they can name | `cd`, `..`, `cd -`, typing a path with completion | proposed: `enter`/`esc`/`-`, the breadcrumb, `/` go to |
  | find something by name, and choose when several match | `find`, `go` | proposed: `/` go to, matches listed |
  | see what is below, as a list or a tree | `ls`, `tree`, views | proposed: the place's Below, Tree and Health tabs |
  | act on many places at once, and see what is selected | `workon` | proposed: `m` marks, select all from go to, a `◉ N selected ×` chip |
  | discover what they can run here, and how | `help`, `help COMMAND`, completion | the grouped menu (D61) |
  | learn the techniques | `guide` | proposed: the guide in a work-area tab |
  | read health, explain problems, query many places | `status`, `explain`, `get`, `query` | proposed: blocks whose rows go there, actions on explain, a form for query |
  | look at an object | `describe`, `yaml`, `env`, `decode`, `events` | proposed: the object's own tabs (YAML, Describe, Events…) |
  | read and follow logs | `logs` | the logs tab |
  | get into a container | `shell`, `exec` | a terminal tab |
  | reach a port | `tunnel`, `tunnels` | proposed: a form, a block with copy address, the `⇄ N running` count |
  | change things, confirming in protected environments | `restart`, `scale`, `trigger`, the name typed | proposed: the menu (marked changes), a form, a red dialog for the name |
  | use kubectl and Helm, with pipes and scope | `k`, `helm` and their shells | consoles (D61) |
  | use a team's tools and CLIs (`psql`, `redis-cli`) | plugin commands, `ctx.lines`, `ctx.attach` | consoles and terminal tabs (D61) |
  | answer questions commands ask | prompts | dialogs (D61) |
  | take output elsewhere | `-o json`, `-o yaml`, copying from the terminal | proposed: `[copy]` and `[json]` on every block, to the clipboard |
  | repeat what they did | history | proposed: the menu's RECENT group, `[again]` on blocks, console history |
  | log in again | `login` | proposed: `[Log in]` where the expiry shows, run in a terminal tab |
  | refresh what they see | `reload` | refresh (D55) |
  | leave | `exit`, Ctrl-D | proposed: `q`, saying what will stop |

## A1. The layer between commands and front-ends (D61)

- [ ] Typed results, messages with actions, and questions (`ConfirmProtected`, `Choose`, `Value`, `Lines`), with a text front-end that keeps the CLI's output byte for byte (the existing tests guard it)
- [ ] Built-ins moved to it: no hint that names syntax, no prompt sentences, no banners; `help` as data the menu draws
- [ ] `ctx` on the same layer; `ui=` still accepted

## A2. The app as `bcome` (D61)

- [ ] `bcome` with no command opens the app; `bcome PATH` opens it there; Textual in the core install; any terminal (light/dark without `COLORFGBG`, 256 colours, narrow widths), checked in Terminal.app and a Linux terminal as well as iTerm2
- [ ] The grouped menu modal: groups as `help`, only what works here, filter, help beside it, single keys, `:` kept
- [ ] Forms from `Param`s for commands that need input (choices, flags, completion, the protected band)
- [ ] Go to: type a path with completion and history; `-`; `ls`/`tree` as views of the place
- [ ] The selection (`workon`) shown while set, changed from the menu
- [ ] Questions as native dialogs; messages with their actions as buttons

## A3. One work area (D61)

- [ ] Tabs beside the place: Output (a block per command, any author), Logs, consoles, terminals; the place takes the width when none is open
- [ ] What runs (tunnels, followed logs, consoles, plugin processes) listed with stop and restart, and a count in the header

## A4. Consoles and terminal programs (D61)

- [ ] A console: a tab with a prompt, scoped to where you are and following you, history and completion; kubectl and Helm as built-in consoles (pipes, scope shown, changes confirmed)
- [ ] Plugin consoles: a plugin exposing a CLI (`psql`, `redis-cli`), line by line (`ctx.lines`) or as the real program in a terminal tab
- [ ] A terminal tab: an embedded terminal for `exec -it`, `psql`, `kubectl edit` and plugin `ui="terminal"`; an iTerm2 split as an option; stepping aside only as a last resort

## A5. Retire the shell (D61)

- [ ] Every item of the parity checklist done and tried by the user on dev
- [ ] The prompt_toolkit shell and tool shells removed; the CLI one-offs kept
- [ ] The guide rewritten around the app (navigation, commands, plugins, troubleshooting)

## M9. The AI chat (D42), as a tab in the work area (D61)

- [ ] Agent profiles (name, argv, environment) in `bcome-eks.yml`, with prerequisite checks
- [ ] An ACP client on `agent-client-protocol` (asyncio), launched per chat; `bcome mcp` passed as a stdio MCP server in `session/new`; file and terminal methods declined; the agent's own tools restricted in a dedicated workspace
- [ ] The side panel: context of where you are with each prompt, streamed answers, a foldable tool-call trace, permission cards with the agent's options, stop cancels, paths as "go to" links, agent text rendered as `Text`
- [ ] Tried on dev with one agent (the user's go-ahead first)

## Later

- [ ] `ui`: a sparkline of a place's health over time on the node page (needs bcome to keep history; D55)

- [ ] Phase 3: read the cluster with an in-process client (token via boto3/STS), removing the ~0.5–1 s token delay per call; `bcome ctx` to hand bcome's context to other tools (after `ui`, D38)
- [ ] An embedded terminal in a pane, if splits feel wrong in use (D41)
- [ ] Pixel charts in their own extra (iTerm2 static images only)
- [ ] `status`: what changed recently near a problem; custom resources through `status.conditions`
- [ ] Writes through MCP on unprotected environments
- [ ] MCP prompts from a project's `bcome/` (procedures such as "triage an app")

## Backlog (not scheduled)

- [ ] **Plugin capability check.** When a project plugin needs a newer bcome, users see `Internal error: AttributeError: 'Ctx' object has no attribute 'cluster'`. Let plugins declare what they need (e.g. `bcome.plugins.require("cluster", "aws")`, or a `bcome.__version__` check) and fail at load time with "needs a newer bcome, reinstall". Bump the version. Small, and was the usual first pick
- [ ] **First run on dev** of everything since 2 December, in this order: the kubectl shell (`get`, a pipe, `edit`, `exec -it`, Ctrl-C during `logs -f`, an expired SSO session, Tab completion of names in a large namespace); `logs` on an app and a namespace (does kubectl's `--prefix` look like `[pod/NAME/CONTAINER] `; how 20 concurrent `aws eks get-token` calls behave); `helm list` through bcome's kubeconfig; the spinner against real latency; `workon` across two clusters and confirmation order on a protected environment; timing `tree /` on a large estate
- [ ] **`logs` on a workload shows one pod:** `logs deploy/x` is `kubectl logs deployment/x`, while `logs` on the app shows every pod (D25). Decide whether workloads should show every pod
- [ ] **`events --name`:** events for something that no longer exists (a deleted debug pod)
- [ ] **From the UX review:** `events -w` means warnings where kubectl's `-w` means watch; global options only work before the path (`bcome dev ls --debug` fails); keys are pure white, which vanishes on a light terminal (the base tones, D37, can fix this); no completion script for the user's own shell; kubectl failures on the terminal get no hint (an expired session during `logs` shows kubectl's raw error)
- [ ] **From the SRE workflow research:** working across environments (compare, verify a version everywhere, ordered changes; plugins can't attach above a cluster); from a Kubernetes object to the AWS resource behind it; status, relations and navigation for custom and cluster-scoped kinds; a record, a preview, hooks and composition around commands. `query` (M4) and `status` (M3) close part of the first and third
- [ ] **Not yet decided:** `pathways` as a built-in, GKE clusters, Helm chart and repository orchestration from metadata
- [ ] **In the main user's project, not here:** its RDS plugin's pgpass line names one database, so `\c other_db` fails; `*` as the database field fixes it
- [ ] **For the user, not the agent:** ask GitHub Support to purge cached views and unreachable commits of the rewritten history for `webzakimbo/bcome-k8s`
