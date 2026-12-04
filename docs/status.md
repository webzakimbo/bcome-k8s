# Status

Last updated: 4 December 2026. Update this file whenever a piece of work starts, finishes or changes direction. It is the first thing to read when resuming. The task list (done, next, waiting) is [plan.md](plan.md).

## Where things stand

- **Repository:** `git@github.com:webzakimbo/bcome-k8s.git` (public, MIT), branch `main`. Its history starts at the first public commit; earlier private history is not published. History and tags `v0.2.0`–`v0.3.1` were rewritten on 3 December 2026 to remove mentions of the tools bcome descends from (D35), and the releases recreated; old clones need `git fetch --tags --force && git reset --hard origin/main`.
- **Tests:** 794 pass, coverage 96.2% (gate: 85%).
- **Version:** `0.3.1` (`v0.3.1`); the first tagged release was `v0.2.0`. Releases follow `docs/development.md#releasing`.
- **Main user:** a private client project, kept outside this repository, with its own plugins, tests and docs.
- **Branches:** `main` is at `5e25f7a` (0.3.1) and matches `origin/main`. The work since then is on three local branches, stacked, none pushed or merged:
  1. `research/mcp` (off `main`): the MCP research and D36.
  2. `palette-base-tones` (off 1): Solarized's base tones in `PALETTE` (D37), with its test. The only code change.
  3. `research/full-screen-interface` (off 2): the full-screen interface research, D38–D42, and [plan.md](plan.md).

  Work from branch 3, which contains the other two. Merging it into `main` needs the user's go-ahead.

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
| Own terms (3 December, v0.3.1) | Code, tests and docs no longer name the tools bcome descends from; compatibility (`bcome-eks.yml`, `klass`, `orchestration/` ignored) is described by what it does, and file and package names are unchanged (D35). History and tags rewritten to match |

### Verified against a real cluster (dev)

- `ls`, `tree`, `help`, `view`, `api` listings, `rds` discovery, `describe`, `token`.
- `cd` into a container, and `logs` following on a live pod.
- Shell Tab completion, in a pseudo-terminal.
- An interactive psql session through a project's RDS plugin, done by the user.

These are proven only with fakes: `shell`, `exec`, `tunnel`, `restart`, `scale`, `trigger` against a real cluster, and anything on uat or prod.

Nothing from 2 December has touched a real cluster. It was written without cluster access and checked two ways: the test suite, and the real `bcome` driven in a pseudo-terminal against stand-in `kubectl` and `helm` scripts. That covered the tool shells (prompt, scope, pipes, `\cd`, `\r`, Tab completion, protected-environment confirmation), `logs` of three pods at once with Ctrl-C, the spinner, `decode`, `--help`, the completion menu's descriptions, and stderr staying out of piped output.

## Open work

Everything still to do, in order, with what's done and what's waiting, is in [plan.md](plan.md). Now: nothing in progress. Next: M1, the data layer shared by `bcome mcp` and `ui`, starting with stalled rollouts reading as unhealthy.

## Not in the repository

**The `ui` mock-ups** are local to the user's machine, in `experiments/ui_mockup/`, which `.git/info/exclude` keeps out of git. A fresh clone does not have them; the report and D39–D42 describe what they showed.

- `bcome_ui_mockup.py`: one Textual app over an invented estate (`demo-dev`, `demo-staging`, `demo-prod` protected; namespaces `shop`, `search`, `ops`). It never runs kubectl or aws, and takes colours from bcome's `PALETTE`. It shows the node page, live refresh, the kubectl and Helm pane, tunnels and the running list, programs opened in an iTerm2 split (which only print what would run), a mock `rds` plugin, and the chat panel with canned answers.
- Run: `cd experiments/ui_mockup && .venv/bin/python bcome_ui_mockup.py [PATH]`. `BCOME_UI_TERMINAL=aside` steps aside instead of splitting.
- Its own virtualenv, not the project's: `python3.12 -m venv experiments/ui_mockup/.venv && experiments/ui_mockup/.venv/bin/pip install textual==8.2.8`. It imports `src/bcome/ui/theme.py` by path.
- Headless checks: `smoke.py` (node page), `smoke_console.py` (kubectl pane), `smoke_more.py` (tunnels, running list, rds, chat, quitting), each run with the mock-up's `.venv/bin/python`.
- Screenshots: `app.save_screenshot()` writes SVG; render with `qlmanage -t -s 1400 -o OUT FILE.svg` (Quick Look). `rsvg-convert` drops spaces between styled runs, so its output misleads.

## Next step when resuming

1. Check out `research/full-screen-interface` (see Branches above) and `git status` for uncommitted work.
2. Read [plan.md](plan.md) and [decisions.md](decisions.md); for `ui` and MCP, the reports in `reports/`.
3. Run `.venv/bin/python -m pytest`. It must pass before you change anything.
4. Confirm with the user the next task in plan.md (M1 unless they say otherwise), mark it `[~]`, and work test first. Tick tasks in plan.md as they finish, in the same commit.
