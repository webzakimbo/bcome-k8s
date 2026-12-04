# bcome

A console and CLI for browsing and operating AWS EKS clusters. You describe your clusters once in a project directory (`bcome/networks.yml`), then move around them like a filesystem (`cd prod/store/deploy/catalog-api`), see health at every level, tail logs, open shells and tunnels, drop into kubectl or Helm scoped to where you are, and add project-specific commands as Python plugins.

- **Using bcome:** the user guide, in [`src/bcome/guide/`](src/bcome/guide/README.md), ships with the package. `bcome guide` copies it into any workspace.
- **Working on bcome:** [docs/](docs/), listed below.

## Install

```sh
pipx install "git+https://github.com/webzakimbo/bcome-k8s.git@v0.3.1"   # a release (see CHANGELOG.md)
pipx install "git+ssh://git@github.com/webzakimbo/bcome-k8s.git"           # or the latest main
# or from a checkout, with a Python uv manages (pipx uninstall bcome-eks first to change an install's Python):
pipx install --python "$(uv python find --managed-python 3.12)" .
```

The command is `bcome`. Python 3.12+, `kubectl` and AWS CLI v2 are required. See [Setup](src/bcome/guide/01-setup.md) for SSO, the VPN and project discovery, and [Troubleshooting](src/bcome/guide/09-troubleshooting.md) for install problems behind a VPN that blocks PyPI.

## Develop

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest          # every test must pass; coverage must stay at or above 85%
.venv/bin/bcome --root /path/to/a/project
```

Work test-first: write a failing test, watch it fail, then write the code. See [docs/development.md](docs/development.md).

## Documentation for contributors

| Doc | What it covers |
|---|---|
| [docs/status.md](docs/status.md) | where the project stands, what is unfinished, what comes next: **read this first when resuming** |
| [docs/architecture.md](docs/architecture.md) | modules, data flow, the node tree, commands, plugins, rendering, authentication |
| [docs/decisions.md](docs/decisions.md) | the design decisions and why they were made |
| [docs/development.md](docs/development.md) | how to change things: tests, adding commands, extending the plugin API, the guide, releasing |
| [src/bcome/guide/](src/bcome/guide/README.md) | the user guide (installed into projects with `bcome guide`) |
| [.kiro/steering/project.md](.kiro/steering/project.md) | the rules every change follows |

## Layout

```text
src/bcome/
  cli.py            entry point: global options, `bcome guide`, path-or-command dispatch
  session.py        where you are, the error boundary, protected-environment confirmation
  shell.py          prompt_toolkit shell: prompt, completion, toolbar, history (bcome's and the tool shells')
  toolshell.py      the kubectl and Helm shells (`k`, `helm`): scope, pipes, change confirmation, completion
  tree.py           the navigable node tree and path resolution
  search.py         fuzzy `go`
  selection.py      `workon` patterns: resolving them across environments, and what they cover
  config.py         networks.yml, bcome-eks.yml / bcome.yml, strict validation
  errors.py         the only exceptions that reach users
  commands/         the command table and the built-in commands
  k8s/              kubectl/aws backend, model (kinds, health), store, relations, apps
  views/            k8_hierarchy.yml parsing and the view engine
  ui/               Solarized theme and renderers
  plugins.py        public plugin API: @command, Ctx, Param, Selector
  testing.py        public test helpers for projects' plugins
  http.py, portforward.py   helpers behind ctx.http and ctx.port_forward
  guide/            the user guide (Markdown, shipped as package data)
tests/              pytest, one file per module or feature
```

## Licence

[MIT](LICENSE).
