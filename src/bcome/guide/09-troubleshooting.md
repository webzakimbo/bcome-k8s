# Troubleshooting

Run any command with `bcome --debug` to see each kubectl and aws call, its exit status, and the traceback behind an "Internal error".

## Errors

| You see | Cause | Fix |
|---|---|---|
| `You must be logged in to the server (Unauthorized)` → `Your AWS session has expired` | the SSO session for that profile expired | `login` inside the environment, or `aws sso login --profile <profile>` |
| `Error loading SSO Token` | never logged in with that profile on this machine | as above |
| `Unable to connect to the server: … i/o timeout` → `Check your VPN or network` | the cluster API is private and you aren't on the VPN | connect to the VPN and retry |
| `'kubectl' not found on PATH` | kubectl isn't installed, or is somewhere else | install it, or set `kubectl_bin` in [settings](04-settings.md) |
| `'helm' not found on PATH` | Helm isn't installed; only `helm` needs it | install Helm 3, or set `helm_bin` in [settings](04-settings.md) |
| `/prod/store has 57 pods to show; logs streams 20 at most` | `logs` on a namespace runs one kubectl for each pod | go to an app or a workload, or pass `--max-pods` |
| `/prod/store is outside the selection` | a `workon` selection is set, and `cd` only goes to selected places, above or below them | `workon --add PATH`, or `workon --clear` |
| `'shell' works on one place, and a selection is set` | shells need one target | give a path (`shell po/x`), or `workon --clear` |
| `stopped after the first failure; 2 targets not run: …` | a change across a selection failed on one target | fix it and run again, or add `--keep-going` |
| `No bcome/networks.yml found in … or any parent directory` | you aren't inside a project | `cd` into one, or use `--root` / `BCOME_ROOT` |
| `bcome/networks.yml: 'prod' has unknown key …` | a typo or unsupported key | fix it; the message lists what is allowed ([networks.yml](03-networks.md)) |
| `Your role lacks permission for this action` | Kubernetes RBAC (`Forbidden`) | ask for access, or use a profile with more rights |
| `No 'store' in /prod` → `Available: …` | the path doesn't exist; the hint lists what does | check spelling, Tab-complete, or `reload` if it was just created |
| `'logs' doesn't apply to …` | the command is for another kind of thing | `help` lists what works where you are |
| `Not confirmed; nothing was changed.` | a protected-environment prompt got a different answer, or none (a script with nothing on standard input) | type the environment name exactly; a script confirms by sending it on standard input |
| `! bcome/plugins/x.py: plugin failed to load: …` | the plugin raised an exception on import | fix the error shown; other plugins still load ([Plugins](08-plugins.md)) |
| `Command name 'ls' is already registered` | a plugin used a built-in name. Built-ins added in 0.4: `status`, `explain`, `find`, `get`, `query`, `tunnels` | rename the plugin command |
| `Couldn't read /prod: prod didn't answer within 10s, so it was skipped` | a command reading several environments gave up on one: off the VPN, logged out, or the cluster is down. The others are still shown | connect, or `bcome prod login`; `environment_timeout` in [settings](04-settings.md) sets the wait |
| `Tunnel to service/x failed` → kubectl's message | the service or port doesn't exist, or no pod is running | check with `ls`, or pass `PORTS` explicitly |

## Installing

| You see | Cause | Fix |
|---|---|---|
| `Broken Python installation, platform.mac_ver() returned an empty value` | pipx creates the environment with uv, which refuses some Homebrew Python builds | install with a Python uv manages: `uv python install 3.12`, then `pipx install --python "$(uv python find --managed-python 3.12)" "git+https://github.com/webzakimbo/bcome-k8s.git@vX.Y.Z"` |
| `--python is ignored when --force is passed` → `A virtual environment already exists` | pipx won't change an existing install's Python with `--force` | `pipx uninstall bcome-eks`, then the install above without `--force`. Your project and settings are untouched |

To avoid both for good, tell pipx which Python to use: add `export PIPX_DEFAULT_PYTHON="$(uv python find --managed-python 3.12)"` to your shell profile (`~/.zshrc`), open a new terminal, and `pipx install --force "git+…@vX.Y.Z"` works from then on.

## Another tool stops working after you edit the project

A tool that shares the project may reject keys it doesn't know. If it fails with `Unexpected value for key 'protected'` (or `namespaces`), move that setting out of `networks.yml`: use `protected: [prod]` in `bcome/bcome-eks.yml` instead. See [Project layout](02-project-layout.md#sharing-a-project-with-other-tools).

## Things are slow

- The first call to each cluster runs `aws eks update-kubeconfig`; after that, each kubectl call spends roughly half a second to a second getting a token from `aws eks get-token`. Every resource in a namespace is loaded in one call and cached, so moving around a namespace you've opened is instant.
- Tab completion may load a cluster's namespaces or a namespace's resources the first time; after that it uses the cache.
- `reload` is only needed when you want fresh data.
- Commands that read several environments wait at most `environment_timeout` (10 seconds) for each, then skip it; see [settings](04-settings.md).

## Reset

- bcome's kubeconfig is `~/.kube/bcome-eks` (or your `kubeconfig` setting). Deleting it is safe: bcome recreates each context on next use.
- Shell history is `~/.cache/bcome-eks/history`; the kubectl and Helm shells keep `kubectl-history` and `helm-history` beside it.
