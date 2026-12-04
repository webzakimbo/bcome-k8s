# Development

## Rules

The binding list is [.kiro/steering/project.md](../.kiro/steering/project.md). In short:

- **Definition of done** (D30), with the same weight as the tests:
  1. **General and extensible:** works for every user; anything that varies between teams goes through an extension point (plugins, selectors, settings, views), never hard-coded.
  2. **Documented for the user where they will look:** in the CLI (`help`, `help COMMAND`, `--help`, completion) for anything runnable; in the user guide for techniques and patterns.
  3. **Framework docs current in the same change:** architecture, decisions, development, status, and the plugin reference for public API.

- **Test first.** Write the failing test, run it and see it fail, then write the code.
- **Tests and coverage.** `pytest` must pass with coverage at or above 85% (`--cov-fail-under=85` in `pyproject.toml`).
- **Never call a real cluster or AWS from tests.** `tests/conftest.py` also points `AWS_CONFIG_FILE` at a missing file, so tests never read your real AWS config.
- **Errors.** Only `BcomeError` subclasses reach users.
- **Colours.** Only `ui/theme.py` defines them. Cluster text is rendered as `Text`.
- **Subprocesses.** Call them with argv lists, never shell strings or `str.split()`.
- **Secrets.** Never put them in argv, on disk, or in logs.

## Setup and running

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest                     # full suite with coverage
.venv/bin/python -m pytest tests/test_tree.py --no-cov -k apps   # one area, fast
.venv/bin/bcome --root ../some-project --debug dev ls            # by hand, logging every kubectl/aws call
```

The `dev` extra includes the MCP SDK (`mcp`, also the optional `mcp` extra for users), so the whole suite runs; without it `tests/test_mcp_server.py` is skipped and `bcome mcp` stops with an install hint. Only `mcp_server.py` imports the SDK, inside its functions.

If PyPI is unreachable (some VPNs block it), add `--offline` to `uv pip install`, or set `UV_OFFLINE=1`. That works once the packages are in uv's cache.

## Test layout

| File | Covers |
|---|---|
| `test_config.py`, `test_views_spec.py` | config loading and validation |
| `test_model.py` | kinds, status and health, containers, selectors |
| `test_kubectl.py` | argv construction, registration, error classification, stdin, `aws`, SSO profile chain |
| `test_tree.py` | node tree, relations, apps, resolution, completion |
| `test_views_engine.py` | every retrieval type against the real example hierarchy |
| `test_command_table.py` | parsing, usage, scoped registration |
| `test_session.py` | every built-in command, end to end against `tests/fakes.py` |
| `test_shell.py`, `test_cli.py` | prompt, completion, the shell loop, CLI dispatch, plugin loading |
| `test_selection.py` | `workon`: patterns, resolution across environments, `cd` limits, dispatch with `many`/`per`, confirmation, logs together, plugins |
| `test_toolshell.py` | the kubectl and Helm shells: scope, pipes, backslash commands, protected environments, prompt, completion |
| `test_plugins.py`, `test_testing.py`, `test_http.py`, `test_portforward.py`, `test_search.py` | plugin API, test helpers, HTTP, tunnels, `go` |
| `test_ui.py` | palette, rendering, escaping, no truncation |
| `test_guide.py` | the user guide: install command, links, examples, completeness |

Fixtures:

- `tests/factories.py` builds Kubernetes objects.
- `tests/fakes.py` has an in-memory namespace with a deployment, pods, a service, an ingress, a cronjob, a job, an autoscaler, a secret and Kong CRDs. It re-exports `bcome.testing.FakeBackend`.
- `tests/test_session.py`'s `Harness` runs lines and captures output.

## How to…

### Add a built-in command

1. Write tests in `tests/test_session.py`: output, the kubectl calls recorded on `h.backend`, where it applies and where it doesn't.
2. Add a `cmd_<name>(session, node, args)` handler in `commands/builtin.py`, and register a `Command` in `build_table()` with its `Param`s, `applies` predicate and group. Set `writes=True` if it changes anything.
3. Declare what it does with a `workon` selection: `many=` (`each` is the default; `together`, `one`, or `ignore` for navigation) and, if it works on a whole namespace or environment, `per=`. `help COMMAND` shows the result, and the table in "Working on a selection" in `06-commands.md` must list it.
4. Give the `Command` a `where=` matching the "Where" column of `src/bcome/guide/06-commands.md`, and document it there. `test_guide.py` fails until both agree.
5. If it shows data, build the data first in a function of its own and render from it, then offer `OUTPUT` (`-o json|yaml`) through `_emit`. Objects keep Kubernetes' fields and add bcome's view under `bcome` (`_with_view`); test the data shape in `TestDataOutput`.
6. Update `docs/architecture.md` if it changes how things fit together, and add a decision if you chose between alternatives (D30).

### Add to what `status` reports

Built-in rules go in `k8s/model.py` (an object's own health and reason, D43) or `findings.py` (judgements that need the project's `StatusSettings`, D45), tested in `test_model.py` and `test_findings.py`. What only a team knows belongs in that project's `@check` (D46), not here. `TestChecks` in `test_plugins.py` shows how a check is exercised through `PluginSession`.

### Test `ui`

`tests/test_ui_page.py` tests what a page shows (`ui/page.py`) and the theme without Textual. `tests/test_ui_fullscreen.py` drives `NodePage` with Textual's Pilot in `asyncio.run` (no pytest plugin), over the fake cluster; it is skipped without the extra. Read the screen inside the `run_test` block: once it closes the widgets are gone (the tests' `Screen` takes a snapshot). `tests/test_ui_runner.py` tests running commands from the page without Textual (`ui/runner.py`); the Pilot tests in `test_ui_fullscreen.py` cover the bar, `:`, the dialog and stepping aside (with `suspend` and `run_in_terminal` replaced). `PluginSession.ui_surface`/`run_in_ui` are the public way for projects to test how `bcome ui` runs their commands; keep them working without Textual. To test a plugin panel, load a plugin that uses `ctx.lines` into the harness's table (`hp` in `test_ui_fullscreen.py`), open it with `run_line`, wait for `app.panel_state == "waiting"`, and send lines with `submit_panel_line`. Backends implement `captured(tool, args, on_line, namespace, pipeline, stop)` for the panes; `FakeBackend` records `captured_calls` and plays `captured_lines`. In Pilot tests, type into the kubectl pane with `type_in` (it names keys such as `backslash`), or call `submit_tool_line`. To test the logs pane, replace the backend's `stream` with one that prints its lines then waits on its `stop` (`blocking_stream` in `test_ui_fullscreen.py`). To test refresh, give `NodePage` a small `refresh=` (seconds); `TestHeader` does. To add or change a key, edit `page.KEYS`, add its action to `NodePage`, its row to the guide's Keys table, and its test to `EFFECTS` in `test_ui_fullscreen.py`. A built-in command that needs the terminal sets `terminal=` on its `Command`; `test_ui_runner.TestTerminal` lists which do. To check the hand-over between the shell and `ui` in a real terminal, run `.venv/bin/bcome` under `pty.fork()` with a stand-in `kubectl` (see D53).

### Test tunnels

`Harness` in `tests/test_session.py` replaces the backend's `spawn` with one that records the call in `h.spawned` and returns a `FakeProc` (`tests/fakes.py`) in `h.procs`, and gives the session a `Tunnels` whose ports are always free and ready. Its foreground wait ends at once, as Ctrl-C would. Set `h.session.holds_tunnels = True` for the shell's background behaviour; set a proc's `exit_code` to make its tunnel go down. `tests/test_tunnels.py` tests the registry alone.

### Extend the plugin API

1. Add tests to `tests/test_plugins.py`, and to `tests/test_testing.py` if the fake backend needs to support it.
2. Add the method or property to `Ctx` in `plugins.py`. If it needs a new backend call, add it to the `Backend` protocol (`k8s/store.py`), to `Kubectl`, and to `bcome.testing.FakeBackend`.
3. Document it in the `ctx` reference in `src/bcome/guide/08-plugins.md`. `test_guide.py` requires every public `Ctx` member to be there.
4. Projects that use the new member need the new bcome. Say so in the release notes, since older installs fail with `AttributeError` (see [status.md](status.md)).

### Add a setting or a networks.yml field

1. Add tests in `tests/test_config.py`.
2. Add the key to `_SETTINGS_KEYS` or `_CLUSTER_KEYS` and the field to `Settings` or `ClusterConfig`, with validation.
3. Document it in `04-settings.md` or `03-networks.md`. `test_guide.py` enforces this.
4. If another tool reading `networks.yml` or `bcome.yml` could reject the key, it belongs in `bcome-eks.yml` only (decision D12).

### Add a kind, relation or health rule

Edit `k8s/model.py` (`KINDS`, `_STATUS`, `_INFO`) and `k8s/relations.py` (`related`, `RELATED_KINDS`), with tests in `test_model.py` and `test_tree.py`. Update the kinds and relations tables in `05-navigation.md`.

A health rule that reports a problem gives its `Status` a `reason` (Kubernetes' code if it has one, else a short CamelCase code of bcome's) and a `since` from the condition's `lastTransitionTime` where there is one (`_condition`, `_since`). Test both, as `TestReasons` does; `tests/factories.py` has `condition()` and a `conditions=` argument for pods and deployments. Add a new code to the health section of `05-navigation.md` if users will see it (D43).

### Change the user guide

Edit `src/bcome/guide/*.md`. Every example block marked `# bcome/networks.yml`, `# bcome/bcome-eks.yml`, `# bcome/k8_hierarchy.yml` or `# bcome/plugins/<file>.py` is loaded by `test_guide.py`, so keep that first line on new examples. Projects refresh their copy with `bcome guide --force`.

## Releasing

There is no PyPI release. Releases are git tags on `git@github.com:webzakimbo/bcome-k8s.git`, `vMAJOR.MINOR.PATCH`, with a GitHub release carrying the changelog entry. Users pin one with `pipx install "git+https://github.com/webzakimbo/bcome-k8s.git@vX.Y.Z"`.

1. Set the version in `pyproject.toml` and `src/bcome/__init__.py` (no `.dev` suffix), and in the pinned install examples in `README.md`, `src/bcome/guide/01-setup.md` and `src/bcome/guide/README.md`. `test_guide.py` checks the setup guide and the changelog.
2. Add a `## X.Y.Z` section at the top of `CHANGELOG.md`: what changed for users and for plugin authors, and anything that needs action on upgrade.
3. Run the full suite, commit, and push to `main`.
4. Tag and publish: `git tag -a vX.Y.Z -m "bcome X.Y.Z"`, `git push origin vX.Y.Z`, then `gh release create vX.Y.Z --title "bcome X.Y.Z" --notes-file <that changelog section>`.
5. Versioning: bump MINOR when the plugin API or a command changes, PATCH for fixes, and MAJOR when a plugin or project file written for the previous release would stop working. Projects can then tell from the version whether their plugins will run.

Until a release is cut, `main` may carry `X.Y.Z.dev0`. A dev tag for testing on another machine (`vX.Y.Z.devN`) sets that version in `pyproject.toml` and `src/bcome/__init__.py`, says so under `## Unreleased` in the changelog, and is pushed as a tag only (`git push origin vX.Y.Z.devN`), with no GitHub release; the guide keeps naming the last release. If PyPI is blocked, install from a clone checked out at the tag: `UV_OFFLINE=1 pipx install --force --python "$(uv python find --managed-python 3.12)" <clone>`.

## Debugging

- **`--debug`:** logs every kubectl and aws argv (never stdin input) and shows tracebacks for internal errors.
- **Kubeconfig:** bcome's own is `~/.kube/bcome-eks`. Deleting it is safe; contexts are recreated on next use.
- **Shell history:** `~/.cache/bcome-eks/history`, with `kubectl-history` and `helm-history` beside it for the tool shells. All are created readable by their owner only.
