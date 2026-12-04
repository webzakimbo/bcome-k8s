# Commands

`help` lists the commands that make sense where you are; `help COMMAND` explains one, and so does `COMMAND --help` (or `-h`). Commands work the same in the shell and from your own shell (`bcome [PATH] COMMAND …`).

`[PATH]` means the command runs where you are unless you give a path. A command used somewhere it doesn't apply says so, e.g. `'logs' doesn't apply to /prod/store/svc/catalog-api (svc)`, and `help logs` says where it does: the "Where" column below.

## Navigate

| Command | Where | What it does |
|---|---|---|
| `ls [PATH] [-o {json,yaml}]` | anywhere | list what is here with health. `-o` prints the data for scripts: Kubernetes' fields as they are, with bcome's path and status (text, health, reason, since) under `bcome` |
| `cd [TARGET]` | anywhere | move (`..` up, `-` back, `/` or nothing for the top) |
| `ui [PATH]` | anywhere | open the [full-screen view](11-full-screen.md) of a place, for iTerm2; `q` brings you back to the shell at the place you reached. Needs the `ui` extra |
| `go TERM` | anywhere | jump to the best match for part of a name. See [Navigation](05-navigation.md#finding-things-go) |
| `find TERM [PATH] [--limit LIMIT] [-o {json,yaml}]` | anywhere | every match for part of a name (or of a path, with a `/`), best first, with its type and status, without going there. Everywhere unless given a place: it reads every namespace below, in parallel, like `status`; an environment that can't be read is named. Shows 20 unless `--limit` says more. `-o` gives the matches as data |
| `tree [PATH] [--depth DEPTH] [--view VIEW]` | anywhere | draw what is below a path, 3 levels by default. A namespace is drawn as one hierarchy: the project's `default_view`, or else its workloads (deployments, statefulsets and daemonsets with their pods, cronjobs with their jobs, jobs and pods nothing else owns), so each object appears once. From `/` or a cluster it goes down through every environment and namespace, loading them in parallel; an environment that can't be read is marked ✗ and the rest is drawn. `--view VIEW` draws every namespace with that view instead, from a namespace, a cluster or `/`; `tree PATH/view/NAME` draws a view of one namespace. See [Views](07-views.md) |
| `workon [--add \| --drop \| --clear] [PATHS...]` | anywhere | select paths that commands given no path then act on, across namespaces and environments. With no arguments, show the selection and what it matches now. See [Working on a selection](#working-on-a-selection) |

## Inspect

| Command | Where | What it does |
|---|---|---|
| `status [PATH] [-o {json,yaml}]` | anywhere | what isn't OK at and below a place, worst first: broken before degraded, the longest-standing first. Each problem has its path (where to look next), how long it has lasted and its reason code. From `/` or an environment it reads every namespace below, in parallel; an environment that can't be read is named and the rest are still checked. What counts as a problem can be tuned in [settings](04-settings.md#status), and plugins can add their own findings with [`@check`](08-plugins.md#check). `-o` gives the findings as data |
| `query PATTERN [FIELDS...] [-o {json,yaml}]` | anywhere | one row per object or container a pattern matches, across environments, with the fields asked for (as for `get`; `status` if none). Patterns are `workon`'s: relative or absolute, `*` matches within one segment, a kind list gives its objects. `query '/*/store/deploy/catalog-api' .spec.template.spec.containers[*].image` shows the image in every environment at once. A place that can't be read is named and the rest still answer. `-o` gives the rows as data |
| `get [PATH] [FIELDS...] [-o {json,yaml}]` | a resource or container | the object as data (YAML, or JSON with `-o json`), with bcome's path and status under `bcome`; or only the fields asked for. A field is one of bcome's (`path`, `name`, `kind`, `namespace`, `env`, `status`, `health`, `reason`, `since`, `age`) or JSONPath into the object as kubectl writes it (`.spec.replicas`, `{.metadata.labels}`, `.spec.containers[*].image`). One field prints just its value, for scripts: `bcome get prod/store/deploy/catalog-api .spec.replicas`; a list prints one item per line. Several fields, or `-o`, print a mapping. A match is the value, several a list, none `null` |
| `explain [PATH] [--limit LIMIT] [-o {json,yaml}]` | anywhere | explain what's wrong. At a resource or container, everything about it in one go: its status and how long, its conditions, a workload's rollout (ready, updated, available, revision, progress, images), its pods' containers (state, restarts, last exit), recent events about it and its pods, the last 20 log lines of containers that are failing (from the previous run when one has restarted), and what it is related to. At any other place (`/`, an environment, a namespace, an app): what `status` finds there, with the worst 5 problems (`--limit`) explained that way; a crashing pod is explained once and covers its workload's problem. The usual next step after `status`. `-o` gives the same as data |
| `describe [PATH]` | a resource or container | `kubectl describe`. On a container, describes its pod |
| `yaml [PATH]` | a resource or container | the object as YAML, without `managedFields` |
| `env [PATH] [-o {json,yaml}]` | a pod or container | a container's environment variables; references show as `<secretKeyRef name/key>`, never resolved. `-o` gives the same as data |
| `decode [PATH] [-k KEY] [-o {json,yaml}]` | a secret | the secret's values decoded from base64. `-k KEY` prints that one value and nothing else, for piping. Values that aren't text show as `<binary, N bytes>`. `read` is another name for it |
| `events [PATH] [-w] [-o {json,yaml}]` | a cluster, namespace, app, resource or container | recent events, oldest first. `-w` shows warnings only. On a cluster, all namespaces. `-o` gives each event as data, with the bcome path of the object it is about |

## Interact

These hand your terminal to kubectl. Ctrl-C stops them and returns you to bcome.

| Command | Where | What it does |
|---|---|---|
| `logs [PATH] [-f] [--no-follow] [--tail TAIL] [-c CONTAINER] [-a] [-p] [--max-pods MAX_PODS]` | a pod, container, workload or job; or a namespace, app, pod list or view | the last 100 lines, then new lines as they arrive until Ctrl-C. When output is piped it prints and stops; `--no-follow` does that at a terminal too, and `-f` forces following. Shows the app container: the pod's `kubectl.kubernetes.io/default-container` annotation, else its only non-init container. `-c` picks another, `-a` shows every container (sidecars and init containers included) with a prefix. `-p` shows the previous (crashed) container. On a namespace, an app or a pod list it shows [every pod at once](#logs-of-several-pods) |
| `shell [PATH] [-c CONTAINER] [--command COMMAND]` | a pod, container or workload | `kubectl exec -it … /bin/sh`. On a workload it picks a ready pod. `--command bash` for another shell |
| `exec [PATH] [-c CONTAINER] COMMAND...` | a pod, container or workload | run one command: `exec -- ls -la /tmp`. Put the path before `--`: `exec po/catalog-api-x -- env` |
| `tunnel [PATH] [PORTS]` | a pod, container, service, workload or app | `kubectl port-forward`. `PORTS` is `8080` or `9000:8080` (local:remote); without it, the first port of the service or container. A workload, an app or a selection gets one tunnel per pod, on local ports counting up from the first (`9000`, `9001`, …, skipping any in use), at most 20; pods that can't serve (crashing, pending, finished) are skipped and named. In the bcome shell the tunnel runs in the background, held by bcome until you stop it or leave bcome, so you can open several and keep working; `tunnels` lists them. From your own shell (`bcome PATH tunnel`) it stays in the foreground until Ctrl-C |
| `tunnels [{stop,restart}] [NUMBER\|all] [-o {json,yaml}]` | anywhere | the tunnels bcome holds: number, local address, path, target, status and age. A tunnel to a service reconnects by itself when its pod goes (`reconnecting`, then `up`); a tunnel to a pod is `down`, with kubectl's last word, when its pod goes. `tunnels stop 2` stops one, `tunnels stop all` every one, `tunnels restart 2` starts one again: if its pod has gone, it moves to another pod of the same workload or app, on the same local port, and says which. `-o` gives them as data |
| `k [ARGS...]` | inside a cluster | on its own, open the [kubectl shell](#the-kubectl-shell). With arguments, run that one kubectl command against this cluster, and this namespace when you are in one: `k get pods -o wide`, `k top pods`. `kubectl` is another name for it |

| `helm [ARGS...]` | inside a cluster | the same for Helm: on its own, open a [Helm shell](#the-helm-shell); with arguments, run that one helm command: `helm ls`, `helm get values catalog-api` |

## Change

These ask for confirmation in a [protected environment](04-settings.md#protected-environments).

| Command | Where | What it does |
|---|---|---|
| `restart [PATH]` | a deployment, statefulset or daemonset | `kubectl rollout restart` |
| `scale [PATH] REPLICAS` | a deployment or statefulset | set the replica count (0 or more) |
| `trigger [PATH]` | a cronjob | create a Job from it now, named `<cronjob>-manual-<timestamp>` |

## Session

| Command | Where | What it does |
|---|---|---|
| `reload [PATH]` | anywhere | fetch fresh data from the cluster |
| `login` | inside a cluster | `aws sso login --profile <profile>` for this environment |
| `help [COMMAND]` | anywhere | list commands, or explain one |
| `exit` (or `quit`) | anywhere | leave bcome; Ctrl-D does the same |

## Working on a selection

`workon` picks a set of places once; afterwards, commands given no path act on all of them. It is how you run the same thing in several namespaces or environments without a loop.

```text
dev shop ❯ workon /*/shop/app/checkout          # the checkout app in every environment
dev shop [3 selected] ❯ describe                # each one in turn, under a heading per path
dev shop [3 selected] ❯ logs                    # all their pods in one stream, labelled env/namespace/pod
dev shop [3 selected] ❯ k get pods -o wide      # once for each selected namespace
dev shop [3 selected] ❯ restart                 # confirms prod first, then runs dev, staging, prod
dev shop [3 selected] ❯ workon --clear
```

**Choosing what to select.** `workon PATHS...` replaces the selection; `--add` adds to it, `--drop` removes patterns from it, `--clear` empties it, and `workon` on its own lists each pattern with what it matches now. Paths are relative to where you are or absolute, and `*` (also `?` and `[...]`) matches within one segment: `po/order-*`, `app/*`, `/*/shop/app/checkout`. A selection may span environments. It holds the patterns you typed, not the objects they found, so it stays right as pods are replaced: each command looks the patterns up again. A pattern that matches nothing when you add it is refused.

**How commands use it.** A path given to a command always wins: `describe deploy/x` describes `deploy/x` alone. Without a path, `help COMMAND` says what the command does with a selection:

| With a selection, a command given no path… | Commands |
|---|---|
| runs on each selected target in turn | `get`, `describe`, `yaml`, `env`, `decode`, `events`, `exec`, `restart`, `scale`, `trigger`, and plugin commands unless they say otherwise |
| runs once for each selected namespace, or environment | `k ARGS...`, `helm ARGS...` (namespace); `login` (environment) |
| runs on all of them at once | `logs`, `tunnel` (one tunnel per pod), `status` and `explain` (one report) |
| is refused, because it needs one place | `shell`, and `k` or `helm` without arguments (the shells) |
| ignores it | `ls`, `cd`, `go`, `ui`, `find`, `query`, `tree`, `reload`, `help`, `workon`, `tunnels`, `exit` |

- **Targets a command doesn't apply to** are skipped, and the skipped paths are listed. If none apply, the command says so.
- **Output** of each target comes under a `── /path ──` heading. `-o json|yaml` needs a single target.
- **Failures.** A read carries on to every target and lists the ones that failed at the end. A change stops at the first failure and lists what it didn't reach; `--keep-going` runs the rest anyway. The exit status is that of the first failure.
- **Protected environments** among the targets are each confirmed once, before anything runs: answer no to any and nothing changes. Targets in protected environments run last.
- **An environment that can't be reached** is reported, and the other targets still run.

**Staying inside it.** While a selection is set, `cd`, `go` and typing a path only go to selected places, to what is above them (so you can always go up to `/`) or to what is below them. `ls` and `tree` mark selected rows with ● and rows with something selected below them with ○. The prompt shows how many places are selected (`[3 selected]`), and the bottom bar the patterns. The selection lasts until you change it or leave bcome.

## Logs of several pods

On a namespace, an app or a pod list (`/prod/store`, `app/catalog-api`, `po`), `logs` follows every pod there at once. Each line starts with its pod, in a colour of its own:

```text
prod store app/catalog-api ❯ logs
catalog-api-7d9f-x2k4 │ GET /store/SKU123 200 12ms
catalog-api-7d9f-m8q1 │ GET /health 200 1ms
catalog-api-7d9f-x2k4 │ POST /store 201 48ms
```

- **History** is 10 lines for each pod unless you pass `--tail`.
- **Which pods:** every pod that hasn't finished. Completed pods (old job runs) are left out; go to one to read it.
- **How many:** 20 at most, because each pod is one kubectl process. Past that, `logs` says how many there are and how to go on: narrow down to an app or a workload, or raise the limit with `--max-pods`.
- **Containers:** the same rule as for one pod. With `-a`, each line names its container after the pod.
- **A pod that can't be read** (still starting, no such container) shows kubectl's message on its own line, and the rest carry on. If any failed, `logs` says how many when it ends.
- **Ctrl-C** stops them all and returns you to bcome. Piped, it prints the history and stops: `bcome prod/store logs --tail 50 | grep ERROR`.

On a workload (`deploy/catalog-api`), `logs` is still kubectl's own `logs deployment/…`, which picks one of its pods. For all of them, use the app or `po`.

## The kubectl shell

`k` on its own opens a kubectl shell: a prompt where every line is a kubectl command, already pointed at the cluster you are in and, inside a namespace, at that namespace.

```text
dev store/deploy ❯ k

    ▐▆   kubectl   /dev/store
    Each line runs as kubectl in namespace store of demo-dev-cluster.
    \? help · \q back to bcome

dev store kubectl ❯ get pods -o wide
dev store kubectl ❯ get secret db-creds -o json | jq '.data | keys'
dev store kubectl ❯ \cd ../payments
dev payments kubectl ❯ rollout status deploy/payments-api
dev payments kubectl ❯ \q
dev payments ❯
```

| You type | What happens |
|---|---|
| a kubectl command, without the word `kubectl` | it runs with this cluster's context and this namespace. At a cluster there is no namespace, so pass `-n` or `-A`. A `-n` of your own wins |
| `get pods \| grep api` | kubectl's output is piped through local commands |
| `\ls`, `\tree`, `\cd PATH`, `\events -w`, … | a backslash runs a bcome command. `\cd` moves what the shell is scoped to, and the prompt follows. Leaving the cluster (`\cd /`) closes the shell |
| `\r` | log in again (the same as `login`) |
| `\?` | help |
| `\q`, `exit`, `quit` or Ctrl-D | back to bcome |
| a line starting with `#` | nothing: it is a comment |

- **Scope.** The prompt shows what kubectl is pointed at: the environment, the namespace, then `kubectl`. Anywhere inside a namespace (on a deployment, a pod, a container) the scope is that namespace.
- **Completion.** Tab completes kubectl verbs, kinds (the ones this namespace has come first), resource names and `kind/name`. After a backslash it completes bcome commands and paths.
- **History** is kept apart from bcome's, in `~/.cache/bcome-eks/kubectl-history`.
- **Protected environments.** A command that can change the cluster asks you to type the environment's name first. Reads (`get`, `describe`, `top`, `rollout status`, …), commands that work inside a pod (`logs`, `exec`, `port-forward`, `cp`) and anything with `--dry-run` or `--help` don't ask. A verb bcome doesn't know, such as a kubectl plugin, is treated as a change. `k ARGS...` follows the same rule.
- **Fresh data afterwards.** When a command that changes the cluster succeeds, bcome forgets what it had cached for that namespace, so `\ls` or the next `ls` shows the result.
- **Ctrl-C** clears the line or stops the running kubectl command; it never leaves the shell.

## The Helm shell

`helm` works the same way for Helm: on its own it opens a shell where every line is a helm command for this cluster and namespace, and `helm ARGS...` runs one command.

```text
dev store ❯ helm
dev store helm ❯ list
dev store helm ❯ get values catalog-api | grep image
dev store helm ❯ history catalog-api
dev store helm ❯ \q
```

Everything in [the kubectl shell](#the-kubectl-shell) applies: the scope and the prompt, pipes, backslash commands, `\r`, `\?`, `\q`, its own history (`helm-history`). The differences:

- **It needs Helm 3** on your `PATH`, or `helm_bin` in [settings](04-settings.md). helm uses bcome's kubeconfig and context, so it reaches the cluster with the same login as kubectl.
- **Completion** covers helm's commands and their subcommands (`get values`, `repo update`, …), not release names.
- **Protected environments.** `install`, `upgrade`, `uninstall`, `rollback`, `test` and any plugin bcome doesn't know ask for the environment's name first. Reading releases (`list`, `status`, `get`, `history`, `diff`), local chart and repository work (`template`, `lint`, `repo`, `pull`, …) and anything with `--dry-run` don't.
- **One shell at a time.** From either shell, a single command for the other tool works behind a backslash (`\k get pods`, `\helm list`); to open the other shell, leave this one first.

## From your own shell

```sh
bcome                               # shell at the top
bcome prod/store                   # shell in a namespace
bcome prod/store k                 # kubectl shell in a namespace; leaving it returns to your shell
bcome prod/store/deploy ls         # one command at a path, then exit
bcome ls prod/store/po -o json     # or pass the path to the command
bcome guide [DIR] [--force]         # install this guide (no project needed)
bcome --root ~/my-project ls        # use a project from elsewhere
bcome --debug prod ls               # show every kubectl/aws call
```

Exit status is 0 on success and 1 when a command fails (2 for bad global options). For kubectl commands that bcome hands over to (`logs`, `k`, …), bcome exits with kubectl's status; the kubectl and Helm shells exit with the status of their last command.

Errors, warnings and the "waiting for the cluster" spinner go to stderr, so output you pipe stays clean: `bcome ls prod/store/po -o json | jq` gets JSON or nothing.

`-o json|yaml` gives the data the command draws from, so a script sees what you see. On `ls`, each object keeps Kubernetes' fields and gains a `bcome` block with its path and status: `text` as shown, `health` (`ok`, `warn`, `bad`, `neutral`), a `reason` code for a problem (`CrashLoopBackOff`, `ProgressDeadlineExceeded`, `NotReady`, …) and `since`, when it began, where Kubernetes records it. For example, every pod in trouble and why:

```sh
bcome ls prod/store/po -o json | jq -r '.[] | select(.bcome.status.reason != "") | "\(.bcome.path) \(.bcome.status.reason)"'
```

## Quoting

The shell splits arguments like a POSIX shell, so quote anything with spaces: `k get pods -l 'app in (a, b)'`. Everything after `k` reaches kubectl exactly as typed, flags and `--` included: `k -n kube-system get pods`, `k exec catalog-api-x -- ls -la`.

Nothing bcome sends to kubectl or helm goes through a system shell. The one place a system shell runs is the part after `|` in the kubectl and Helm shells, which is your own local pipeline (`sh -c`).
