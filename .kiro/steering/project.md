# bcome: project rules

Before starting work, read `docs/status.md` (where things stand), `docs/plan.md` (the task list: done, next, waiting) and `docs/decisions.md` (why things are as they are). Update `docs/status.md` when work starts, finishes or changes direction, tick or add tasks in `docs/plan.md` in the same change as the work, and add a decision to `docs/decisions.md` when you make one.

#[[file:docs/status.md]]

#[[file:docs/plan.md]]

## Definition of done

A change is done only when all three of these hold, alongside the testing rules below. They carry the same weight as passing tests: work that misses one is not finished.

1. **General and extensible.** It works for every user of bcome, not for one project, cluster or team. Behaviour that varies between teams is reached through an extension point (plugins, `Selector`, settings in `bcome-eks.yml`, views), never hard-coded. When adding a capability, ask how a project would extend or override it, and provide that path.
2. **Documented for the user where they will look.** Anything a user can run appears in the CLI itself, at the right place: listed by `help` where it applies, explained by `help COMMAND` / `COMMAND --help` (with `where:`), offered by completion. Techniques and patterns that are not a single command (writing a plugin, protecting a command, structuring views) go in the user guide (`src/bcome/guide/`). Most features need both.
3. **Framework documentation kept current.** In the same change: `docs/architecture.md` (how it works), `docs/decisions.md` (why, as a new entry), `docs/development.md` (how to change it), `docs/status.md` (where things stand), `docs/plan.md` (the task, ticked), and the plugin reference in `src/bcome/guide/08-plugins.md` for any public API. `tests/test_guide.py` enforces what it can; the rest is checked by hand before calling the work done.

## Rules

- Python 3.12+, `from __future__ import annotations` in every module, typed signatures.
- Test first: write a failing pytest test, run it and see it fail, then write the code.
- `pytest` enforces 85% coverage (`--cov-fail-under=85`). All tests must pass.
- Colours: the Solarized palette in `src/bcome/ui/theme.py` only. No hex values or ANSI codes anywhere else.
- Cluster-derived text is rendered as `rich.text.Text`, never interpolated into markup.
- kubectl/aws are called with argv lists, never shell strings or `str.split()`.
- Tokens never appear in argv or on disk: kubeconfig uses the `aws eks get-token` exec plugin.
- Only `BcomeError` subclasses cross into the shell/CLI layer; users never see tracebacks.
- Run tests: `.venv/bin/python -m pytest`
- Plugins: `<project>/bcome/plugins/*.py`, written only against `bcome.plugins` (`command`, `Ctx`, `Param`, `VALUES`). Files starting with `_` are helpers, importable as `bcome_plugins._name`. Plugin commands are scoped: one name may be registered for several selectors, but never over a built-in.
- New settings go in `bcome/bcome-eks.yml`, never `networks.yml` or `bcome.yml`: other tools that read a project's files may reject keys they don't know there, and a project's checkout may be shared with them (D12).
- The tool knows nothing about any one project. Project-specific commands (for example a team's service `api` commands) live in that project's `bcome/plugins/` and are tested in that project with `bcome.testing`. Never add a project's plugins, data or tests to this repo.
- HARD RULE for the agent: interact only with the environment the user has named as dev, recorded in `.kiro/steering/local.md` (untracked: it names real clusters and accounts, which never go in this repository). No calls of any kind to other clusters or accounts. Changes on dev need the user's go-ahead per action. If `local.md` is missing, contact no cluster at all and ask.
- Describe bcome on its own terms: never name the tools it descends from or call it a port (D35).
- Never put a real organisation's names, cluster names, account IDs, namespaces, service names or hostnames in this repository: code, tests, docs and commit messages use neutral examples (`demo-dev-cluster`, `123456789012`, `shop`, `checkout`). The repository is public.
