# bcome developer guide

bcome is a console and CLI for browsing and operating AWS EKS clusters. You describe your clusters once in a project directory, then move around them like a filesystem (`cd prod/shop/deploy/store`), see health at every level, open shells, tail the logs of one pod or a whole app, tunnel to services, drop into kubectl or Helm already pointed at where you are, and add your own commands as plugins.

This guide was installed with `bcome guide`. Re-run `bcome guide --force` after upgrading bcome to refresh it.

## Contents

| Page | What it covers |
|---|---|
| [Setup](01-setup.md) | Prerequisites, installing bcome, AWS SSO, first run |
| [Project layout](02-project-layout.md) | The `bcome/` directory and what each file does |
| [networks.yml](03-networks.md) | Declaring environments and clusters |
| [Settings](04-settings.md) | `bcome-eks.yml`: kubeconfig, binaries, protected environments, app labels |
| [Navigation](05-navigation.md) | Paths, kinds, related resources, apps, `go`, completion |
| [Commands](06-commands.md) | Every built-in command |
| [Views](07-views.md) | Your own hierarchies in `k8_hierarchy.yml`, as places you can walk and act on |
| [Plugins](08-plugins.md) | Writing your own commands in Python |
| [Troubleshooting](09-troubleshooting.md) | Common errors and their fixes |
| [Agents](10-agents.md) | Serving AI agents with `bcome mcp`: the tools, the limits, the settings |
| [Full-screen view](11-full-screen.md) | `ui`: one place at a time, full screen, for iTerm2 |

## Quick start

```sh
pipx install "git+https://github.com/webzakimbo/bcome-k8s.git@v0.3.1"   # a release; see Setup for other options
# or the latest main: pipx install "git+ssh://git@github.com/webzakimbo/bcome-k8s.git"
cd my-project
mkdir -p bcome
$EDITOR bcome/networks.yml       # declare at least one cluster, see networks.yml
aws sso login --profile <profile>
bcome                            # interactive shell
```

Inside the shell:

```text
bcome ❯ ls                       # environments
bcome ❯ cd dev/store            # a namespace
dev store ❯ ls                  # what's in it, with health
dev store ❯ cd app/catalog-api    # everything belonging to one app
dev store app/catalog-api ❯ logs  # every pod of the app at once
dev store app/catalog-api ❯ k     # a kubectl shell for this namespace (helm: a Helm shell)
dev store kubectl ❯ get pods -o wide
dev store kubectl ❯ \q
dev store app/catalog-api ❯ help  # commands available here; COMMAND --help explains one
```

The same commands work from your shell for scripts: `bcome dev/store/po ls -o json`.
