# Status

Last updated: 3 December 2026. Update this file whenever a piece of work starts, finishes or changes direction. It is the first thing to read when resuming.

## Where things stand

- **Repository:** `git@github.com:webzakimbo/bcome-k8s.git` (public, MIT), branch `main`. Its history starts at the first public commit; earlier private history is not published. History and tags `v0.2.0`–`v0.3.1` were rewritten on 3 December 2026 to remove mentions of the tools bcome descends from (D35), and the releases recreated; old clones need `git fetch --tags --force && git reset --hard origin/main`.
- **Tests:** 794 pass, coverage 96.2% (gate: 85%).
- **Version:** `0.3.1` (`v0.3.1`); the first tagged release was `v0.2.0`. Releases follow `docs/development.md#releasing`.
- **Main user:** a private client project, kept outside this repository, with its own plugins, tests and docs.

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
| Own terms (3 December, v0.3.1) | Code, tests and docs no longer name the tools bcome descends from; compatibility (`bcome-eks.yml`, `klass`, `orchestration/` ignored) is described by what it does, and file and package names are unchanged (D35). History and tags rewritten to match |

### Verified against a real cluster (dev)

- `ls`, `tree`, `help`, `view`, `api` listings, `rds` discovery, `describe`, `token`.
- `cd` into a container, and `logs` following on a live pod.
- Shell Tab completion, in a pseudo-terminal.
- An interactive psql session through a project's RDS plugin, done by the user.

These are proven only with fakes: `shell`, `exec`, `tunnel`, `restart`, `scale`, `trigger` against a real cluster, and anything on uat or prod.

Nothing from 2 December has touched a real cluster. It was written without cluster access and checked two ways: the test suite, and the real `bcome` driven in a pseudo-terminal against stand-in `kubectl` and `helm` scripts. That covered the tool shells (prompt, scope, pipes, `\cd`, `\r`, Tab completion, protected-environment confirmation), `logs` of three pods at once with Ctrl-C, the spinner, `decode`, `--help`, the completion menu's descriptions, and stderr staying out of piped output.

## Open work

| Item | Notes |
|---|---|
| Plugin capability check | When a project plugin needs a newer bcome, users see `Internal error: AttributeError: 'Ctx' object has no attribute 'cluster'`. Better: a supported way for plugins to declare what they need (e.g. `bcome.plugins.require("cluster", "aws")`, or a `bcome.__version__` check) and fail at load time with "needs a newer bcome, reinstall". Bump the version when doing this |
| pgpass for any database | The main user's RDS plugin writes a pgpass line for one database, so `\c other_db` fails. Using `*` as the database field fixes it; the token works for any database on the cluster. A change in that project, not in the tool |
| `events --name` | Show events for something that no longer exists (e.g. a deleted debug pod) |
| First run on dev | Everything in the last two "Done" rows is unproven on a real cluster. Worth trying, in this order: the kubectl shell (`get`, a pipe, `edit`, `exec -it`, Ctrl-C during `logs -f`, an expired SSO session, Tab completion of names in a large namespace); `logs` on an app and on a namespace (does kubectl's `--prefix` look like `[pod/NAME/CONTAINER] `, which the container label relies on; how 20 concurrent `aws eks get-token` calls behave); `helm list` through bcome's kubeconfig; the spinner against real latency |
| `logs` on a workload shows one pod | `logs deploy/x` is still `kubectl logs deployment/x`, which picks one pod, while `logs` on the app shows them all (D25). Decide whether workloads should show every pod too |
| Not yet decided | `pathways` as a built-in, context export (already planned as `bcome ctx`), GKE clusters, Helm chart and repository orchestration from metadata |
| From the UX review | Not done: `-o json` beyond `ls` (`events`, `env`, `view`); `events -w` means warnings where kubectl's `-w` means watch; global options only work before the path (`bcome dev ls --debug` fails); keys are pure white, which would vanish on a light terminal; no completion script for the user's own shell; kubectl failures on the terminal get no hint (an expired session during `logs` shows kubectl's raw error) |
| A stalled rollout reads as healthy | Deployment status compares ready with desired replicas and ignores rollout conditions (`k8s/model.py`), so a rollout stuck with the old replicas still serving shows green. Found by the 3 December research |
| From the SRE workflow research (3 December) | Four gaps that fit the tool's premise and that kubectl, k9s and stern don't already close: working across environments (compare, verify a version everywhere, ordered changes; plugins can't attach above a cluster); getting from a Kubernetes object to the AWS resource behind it; status, relations and navigation for custom and cluster-scoped kinds, which plugins can't add; and a record, a preview, hooks and composition around commands. The report and its notes are in `reports/` and `research_notes/`. Not yet decided what to build |
| MCP server (decided, not built; branch `research/mcp`) | Decided in D36: `bcome mcp` over stdio as an optional extra, shaped around two questions rather than the command table: `find`, `get`, `query` (something specific) and `status`, `explain` (what is wrong), also as CLI commands; `@check` lets plugins add findings, and plugin commands opt in with `mcp=True`. Read-only, environments allow-listed under `mcp:` in `bcome-eks.yml`, sensitive data behind its own switch, no `k`/`helm` passthrough. Research in `reports/bcome MCP server.md`, sources in `research_notes/bcome MCP server/`. Next: step 1 of the report's order, the data layer (findings with reasons, stalled rollouts fixed), then `status`/`explain` in the CLI |
| Full-screen interface (decided, not built; branch `research/full-screen-interface`) | Decided in D38: `ui` opens a full-screen, mouse-driven, live view at the current place, built on Textual in the optional extra `bcome-eks[ui]`, taking turns with the line shell. It has its own `:` command line running any bcome command, output in a command log pane. Design: a fixed layout (breadcrumb, list and details, key bar), a `Ctrl-P` palette, jump labels over relations, history, Solarized surfaces from the base tones (D37), light and dark followed, refresh with age shown. Report in `reports/bcome full-screen interface.md`, sources in `research_notes/bcome full-screen interface/`. Next: the data layer shared with the MCP plan (D36) and the stalled-rollout fix, then a spike in a real iTerm2 (shell and Textual taking turns, the palette, hover). The MCP server stays parked |
| GitHub cache of rewritten history | GitHub still serves the commits from before the 3 December rewrites by their IDs. Ask GitHub Support to purge cached views and unreachable commits for `webzakimbo/bcome-k8s`. Done by the user, not the agent |
| Phase 3 | Read the cluster with an in-process client (token via boto3/STS), removing the ~0.5–1 s token delay per call. Add `bcome ctx` to hand bcome's context to other tools. Comes after the full-screen interface (D38). Optional: cross-environment comparisons |

## Next step when resuming

1. Read [decisions.md](decisions.md) and the open work above, and check `git status` for uncommitted work.
2. Run `.venv/bin/python -m pytest`. It must pass before you change anything.
3. Ask the user which open item to take. The usual order was: the plugin capability check (small, prevents confusing errors), then whatever the main user's project needs, then phase 3.
