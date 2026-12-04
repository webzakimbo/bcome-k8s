# Status

Last updated: 4 December 2026. Update this file whenever a piece of work starts, finishes or changes direction. It is the first thing to read when resuming. The task list (done, next, waiting) is [plan.md](plan.md).

## Paused (4 December 2026)

The user paused this branch to regain control of the work. Where it stopped:

**On `dev` (GitHub), built and tested (1,208 tests, coverage 95%):**

- The original shell (`bcome`), with M1–M5: health as data and `-o json|yaml`, tunnels held by bcome, `status`, `explain`, `@check`, `find`, `get`, `query`, and `bcome mcp` (with `bcome mcp call` for agents without an MCP client). M1–M5 were tried by the user on dev and found fine.
- A separate full-screen interface, `bcome ui` (M6–M7, D53–D59): the node page; commands run from it into an output pane; a keys contract; refresh; a logs pane; a kubectl and Helm pane; plugin panels (`ui="panel"`, `ctx.lines`); `ui=` per call; `bcome.testing`'s `ui_surface` and `run_in_ui`. Only M6 was tried by the user in iTerm2; the panes have not been tried against a real cluster.

**Decided, not built:** D61, one app replacing the shell (any terminal; no shell text in the app; a grouped menu modal; one work area of tabs; consoles for kubectl, Helm and plugin CLIs; terminal programs in a tab). The plan was rewritten as A0–A5 (plan.md). A0's parity checklist is agreed as needs; a mock-up in `experiments/app_mockup/` proposes how the app does each open row, waiting for the user to try it. A1 has not started.

**Working practice:** work goes to the `dev` branch, no dev tags (D60). On 4 December a committed editor swap file was removed from `dev`'s history with the user's agreement (force-push; a local backup branch `backup/dev-before-swap-removal` keeps the old state).

**Also:** the MCP surface on the original shell, without any full-screen UI, is on its own branch `cli-mcp` (from `dev-feedback`): see its status.md.

**To resume:** the user decides whether D61 goes ahead as planned. If so, they try the app mock-up and settle the A0 rows, then A1 starts.

## Where things stand

- **Repository:** `git@github.com:webzakimbo/bcome-k8s.git` (public, MIT), branch `main`. Its history starts at the first public commit; earlier private history is not published. History and tags `v0.2.0`–`v0.3.1` were rewritten on 3 December 2026 to remove mentions of the tools bcome descends from (D35), and the releases recreated; old clones need `git fetch --tags --force && git reset --hard origin/main`.
- **Tests:** 1208 pass, coverage 95.6% (gate: 85%).
- **Version:** the last release is `0.3.1` (`v0.3.1`); the first was `v0.2.0`. Releases follow `docs/development.md#releasing`. Unreleased work (M1–M7, D36 onwards, version `0.4.0.dev6`) is on the long-running branch `dev` on GitHub, which other machines install from; dev tags are not cut, and the six cut earlier were deleted (D60).
- **Main user:** a private client project, kept outside this repository, with its own plugins, tests and docs.
- **Branches:** `main` is at `5e25f7a` (0.3.1) and matches `origin/main`. All work since then is on `dev` (pushed to GitHub, the long-running development branch): work there, push there. It grew from eleven stacked local branches (`research/mcp` … `m7-ui`), kept locally for history. This work is not to be merged into `main` or released (D52), and may be forked.

### Done

| Phase | What |
|---|---|
| 1 | Config and validation, the node tree and paths, kubectl backend with exec-plugin auth, model and health, view engine (`k8_hierarchy.yml`), command table, 20 built-in commands, prompt_toolkit shell, Solarized rendering, CLI |
| 2 | Plugin API (`@command`, `Ctx`, scoped commands, `Selector`), plugin loading, `app` grouping, fuzzy `go` (the 21st built-in), HTTP and port-forward helpers, `bcome-eks.yml` with `protected:` and `app_labels:` |
| Guide | 10-page user guide shipped in the package, `bcome guide [DIR] [--force]`, tests that keep it accurate |
| Since | `bcome.testing` for projects; completion that sees earlier words; `cd` into containers; short image names in pod listings; `logs` follow-by-default and app-container selection; `ctx.cluster`, `ctx.aws`, `ctx.attach`, `ctx.kubectl(input=)`; `login` follows the AWS profile chain; `ctx.out` keeps lines whole |
| kubectl shell | `k` with no arguments opens a kubectl sub-shell scoped to the cluster and namespace (D21): its own prompt, history, completion, pipes, backslash for bcome commands. `k ARGS…` passes everything to kubectl untouched. kubectl changes are confirmed in protected environments (D22) |
| Shells, logs and polish (2 December) | `helm` and the Helm shell (D24); `logs` on a namespace, app or pod list, every pod at once (D25); `decode` for Secrets; errors and warnings on stderr (D23); `--help` / `-h` on every command (D28); a spinner while waiting (D27); the cache dropped after a change (D26); completion of option values, with descriptions in the menu; history files private; a `klass` key in `k8_hierarchy.yml` is accepted and ignored. `FakeBackend` gained `piped_calls`, `helm_calls`, `stream_calls` and `stream_lines`
| workon (3 December) | `workon` selects path patterns, across namespaces and environments; commands given no path act on them as each declares (`many`, `per`), plugins included; `cd` stays inside the selection (D31). Also covers running one command in several containers (`exec` on a selection). Not yet run on a real cluster: worth checking `logs` across two clusters at once, and confirmation order on a real protected environment |
| Views as paths (3 December) | `view/NAME/...` in every namespace: items you can `cd` to, select and run commands on; the `view` command is gone. `tree` draws one hierarchy per namespace (`default_view`, else workloads) and recurses from `/` and clusters, loading in parallel (D34). Not yet run on a real cluster: worth timing `tree /` on a large estate |
| Research and decisions (3–4 December) | SRE workflow gaps; an MCP server, decided not built (D36); the palette's base tones (D37); a full-screen interface `ui`, decided not built (D38–D42), after three mock-ups. Reports in `reports/`, sources in `research_notes/`, the order of work in [plan.md](plan.md) |
| Health as data, M1 (4 December, unreleased) | `Status` carries a `reason` code and a `since` time; problems become `Finding`s with a JSON shape; a rollout past its progress deadline reads `3/3 stalled` instead of healthy, and `ReplicaFailure` is bad (D43). With `-o json|yaml` on `events` and `env`, and bcome's view added to `ls -o` under `bcome`. M1 |
| Tunnels held by bcome, M2 (4 December, unreleased) | In the shell `tunnel` runs in the background and `tunnels` lists, stops and restarts them; the toolbar shows them. A workload, an app or a selection gets one tunnel per pod. Service tunnels reconnect by themselves; pod tunnels move to a sibling on restart. Plugins' tunnels are listed; `tunnel_ports` fixes local ports. One-shot CLI use stays in the foreground (D44). Checked with real background processes, not yet against a cluster |
| Status, explain and checks, M3 (4 December, unreleased) | `status` lists what isn't OK at and below a place, worst first, with thresholds under `status:` in `bcome-eks.yml`; `explain` gathers everything about one thing; plugins add findings with `@check` (D45, D46). Not yet run on a real cluster: worth timing `status /` |
| find, get and query, M4 (4 December, unreleased) | `find` lists matches for part of a name everywhere; `get` gives one object or chosen fields (bcome's own or JSONPath); `query` gives one row per match of a pattern across environments. Patterns resolve in parallel; options can follow an optional list of words (D47) |
| Own terms (3 December, v0.3.1) | Code, tests and docs no longer name the tools bcome descends from; compatibility (`bcome-eks.yml`, `klass`, `orchestration/` ignored) is described by what it does, and file and package names are unchanged (D35). History and tags rewritten to match |

### Verified against a real cluster (dev)

- `ls`, `tree`, `help`, `view`, `api` listings, `rds` discovery, `describe`, `token`.
- `cd` into a container, and `logs` following on a live pod.
- Shell Tab completion, in a pseudo-terminal.
- An interactive psql session through a project's RDS plugin, done by the user.
- **M1–M5 and the fixes from testing them** (4 December, `v0.4.0.dev2`, by the user on the machine with the client project, against dev): `status` and `explain` at an environment, a namespace and an object; `find` from `/` with prod unreachable (skipped after `environment_timeout`); `get` and `query`; `-o json` on `ls`, `events` and `env`; tunnels in the shell (background, one per pod, a service tunnel reconnecting after a rollout restart, `tunnels restart` moving a pod tunnel to a sibling, closing on exit); `bcome mcp` driven over stdio by a small client script (that machine has no MCP client), including the `sensitive` switch. All fine.

These are proven only with fakes: `shell`, `exec`, `restart`, `scale`, `trigger` against a real cluster, `bcome mcp` from Claude Code itself, and anything on uat or prod.

Nothing from 2 December has touched a real cluster. It was written without cluster access and checked two ways: the test suite, and the real `bcome` driven in a pseudo-terminal against stand-in `kubectl` and `helm` scripts. That covered the tool shells (prompt, scope, pipes, `\cd`, `\r`, Tab completion, protected-environment confirmation), `logs` of three pods at once with Ctrl-C, the spinner, `decode`, `--help`, the completion menu's descriptions, and stderr staying out of piped output.

## Open work

Everything still to do, in order, with what's done and what's waiting, is in [plan.md](plan.md). Now: rethinking after M7 (D61): the app replaces the shell, in any terminal; a layer between commands and front-ends so no shell text reaches the app; a grouped menu modal; one work area of tabs; consoles (kubectl, Helm, plugins, custom) and terminal programs inside the app. Plan rewritten as A0–A5. A0's checklist is agreed as needs; a mock-up with a proposal for each open row is in `experiments/app_mockup/` for the user to try, then the rows are settled and A1 starts. All work is on the `dev` branch (D60).

## The `ui` mock-ups

`experiments/ui_mockup/` holds the third mock-up of `ui`: one Textual app over an invented estate, outside the package and the test suite, never running kubectl or aws. Its README says how to run it (its own virtualenv with Textual 8.2.8, not the project's) and what to try. It shows the node page, live refresh, the kubectl and Helm pane, tunnels and the running list, programs opened in an iTerm2 split, mock `api` and `rds` plugins, and the chat panel with canned answers. `smoke.py`, `smoke_console.py` and `smoke_more.py` drive it headless. The first two mock-ups were not kept; the report and D39 describe why the first was replaced.

## Next step when resuming

1. Check out the newest branch (see Branches above) and `git status` for uncommitted work.
2. Read [plan.md](plan.md) and [decisions.md](decisions.md); for `ui` and MCP, the reports in `reports/`.
3. Run `.venv/bin/python -m pytest`. It must pass before you change anything.
4. Confirm with the user the next task in plan.md (M1 unless they say otherwise), mark it `[~]`, and work test first. Tick tasks in plan.md as they finish, in the same commit.
