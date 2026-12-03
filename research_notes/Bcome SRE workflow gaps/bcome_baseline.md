# bcome: baseline of current capabilities and limits

Scope and method. This is an inventory of what the tool does on 3 December 2026, read from its own repository at `the repository root`, branch `kubectl-helm-shells-and-parity`, HEAD `1ecd0f8`, working tree clean, version `0.2.0.dev0` (`src/bcome/__init__.py:3`). All paths below are relative to that root; `guide/` means `src/bcome/guide/`. The code is the authority; where guide and code differ it is said so. No cluster was contacted.

Four kinds of evidence are used and labelled:

- `path:line`: read from the file.
- **[test run]**: `.venv/bin/python -m pytest --no-cov` gave `722 passed` on 3 December 2026.
- **[probe A]**: an in-process script using the repository's own fakes (`tests/fakes.py`, `tests/test_session.py` `Harness`, `bcome.testing.FakeBackend`), kept outside the repository at `<scratch>/probe/probe.py`.
- **[probe B]**: the real `.venv/bin/bcome` binary run over an OS pipe against a throwaway project whose `kubectl_bin` and `aws_bin` point at stand-in shell scripts (no real kubectl, helm or aws ran; the stand-in aws was never called), at `<scratch>/pipeprobe/`.

One fact frames everything else: the branch holds one commit that `main` does not (`1ecd0f8`, 42 files, +2770/−140 against local `main`). `docs/status.md:7` says that work (Helm shell, multi-pod `logs`, `decode`, stderr split, `--help` on every command, spinner, cache drop after change) "has not been pushed or merged", and `docs/status.md:32` says none of it has touched a real cluster.

## 1. Navigation and model: what is addressable, what has status and relations, what is not addressable

### Takeaway
Every place has exactly one path: `/<environment>/<namespace>/<kind or app>/<name>/<related…>/<container>`. Namespaced objects of any kind kubectl accepts are addressable, but only 12 kinds are built in, 9 have a status rule and 9 have relations; everything else gets name and age only. Nothing at cluster scope other than the namespace list is modelled, and no node spans namespaces or environments.

### Cited Findings

Tree and paths
- Node types and children: `RootNode` `/` (environments from `networks.yml`); `CollectionNode`; `ClusterNode` (namespaces); `NamespaceNode` (`app` if any apps, plus one kind node per kind that has resources); `AppsNode`; `AppNode` (kind nodes limited to the app's members); `KindNode` (resources); `ResourceNode` (related resources or containers); `ContainerNode` (leaf) — `docs/architecture.md:42-52`; `src/bcome/tree.py:95-280`.
- Path example `/prod/store/deploy/catalog-api/catalog-api-7d9f-x2k4/app` and the `cd` forms (`..`, `-`, `/`, a bare path navigates) — `guide/05-navigation.md:5-24`; `src/bcome/session.py:176-178,217-223`.
- `cd` may go to any node, leaves included (containers, secrets) — `docs/decisions.md:79-81`.
- A cluster's children are only namespaces: from `kubectl get namespaces -o json`, or from the `namespaces:` allow-list with no call — `src/bcome/tree.py:129-137`. With the allow-list a namespace has no object behind it, so its STATUS and AGE are blank in the cluster listing — `src/bcome/tree.py:131-132`; `src/bcome/commands/builtin.py:216-219`.

Kinds
- Built-in kinds (12), with path segment: Pod `po`, Deployment `deploy`, StatefulSet `sts`, DaemonSet `ds`, Service `svc`, Ingress `ing`, CronJob `cj`, Job `job`, HorizontalPodAutoscaler `hpa`, PersistentVolumeClaim `pvc`, ConfigMap `cm`, Secret `secret` — `src/bcome/k8s/model.py:35-48`. Short name, plural, lowercase name and listed aliases all resolve — `src/bcome/k8s/model.py:30-32,58-59`.
- 11 of them (all but Secret) are "bulk": loaded in one call the first time a namespace is opened, `kubectl -n NS get pods,deployments,statefulsets,daemonsets,services,ingresses,cronjobs,jobs,horizontalpodautoscalers,persistentvolumeclaims,configmaps -o json` — `src/bcome/k8s/store.py:53-61`; `src/bcome/k8s/model.py:47-49`; exact argv seen in [probe B].
- Secrets and every other kind are fetched on demand, one `kubectl -n NS get <token> -o json` per kind — `src/bcome/k8s/store.py:68-83`.
- Other kinds (CRDs, and Kubernetes kinds outside the 12): any unknown path segment in a namespace is sent to kubectl as a kind token; if the API has it, a kind node is created from a "dynamic kind" whose plural and short name are the lowercased kind name — `src/bcome/tree.py:174-183`; `src/bcome/k8s/store.py:68-83`; `src/bcome/k8s/model.py:62-68`. [probe A]: `ls dev/shop/kongplugin` issued `(['get','kongplugin'],'shop')` and listed `rate-limit` with age and blank STATUS and INFO.
- A dynamic kind has: no status rule and no INFO (`src/bcome/k8s/model.py:183-191`, handlers are looked up by kind name in `_STATUS`/`_INFO`), no relations and is a leaf (`src/bcome/tree.py:255-257`), no place in the health roll-up (`src/bcome/commands/builtin.py:102-106`), no place in apps (`src/bcome/k8s/apps.py:31`), and appears in `ls` at the namespace only after it has been opened once (`src/bcome/k8s/store.py:91-96`).
- On a dynamic-kind resource the applicable built-ins are `ls cd go tree view describe yaml events k helm reload login help exit` — [probe A].

Status and health
- Status rules exist for 9 kinds: Pod, Deployment, StatefulSet, DaemonSet, Job, CronJob, HorizontalPodAutoscaler, PersistentVolumeClaim, Service — `src/bcome/k8s/model.py:266-276`. Ingress, ConfigMap and Secret have none.
- Pod: `Terminating` (warn); `Completed` (neutral); failed (bad); waiting reason in `CrashLoopBackOff, ImagePullBackOff, ErrImagePull, CreateContainerConfigError, CreateContainerError, InvalidImageName, RunContainerError, ErrImageNeverPull` (bad); any other waiting reason (warn); phase not Running (warn); `Running n/m` ok only when all containers are ready — `src/bcome/k8s/model.py:52-55,194-215`.
- Deployment and StatefulSet (same rule): `readyReplicas/spec.replicas`; ok when ready >= desired, bad when 0 ready, warn in between, neutral when desired is 0 — `src/bcome/k8s/model.py:218-229`. Only those two fields are read; `updatedReplicas`, `conditions` and generations are not consulted — `src/bcome/k8s/model.py:227-229`.
- DaemonSet: `numberReady/desiredNumberScheduled` — `src/bcome/k8s/model.py:232-233`. Job: Failed (bad), Complete (ok), Running or Pending (neutral) — `:236-244`. CronJob: the schedule, or `Suspended`, always neutral — `:247-250`. HPA: `current/desired (min-max)`, always neutral — `:253-257`. PVC: Bound ok, Pending warn, Lost bad — `:260-263`. Service: its type, neutral — `:275`.
- Container: Running (ok), Running (not ready) (warn), waiting (bad or warn by reason), terminated (neutral if exit 0, else bad) — `src/bcome/k8s/model.py:331-345`.
- INFO column per kind: Pod restart count; workloads' image short names; Service ports; Ingress hosts; CronJob "last run … ago" — `src/bcome/k8s/model.py:279-305`.
- The health roll-up (`3 ok · 1 bad`) counts only Pod, Deployment, StatefulSet, DaemonSet, Job and PVC — `src/bcome/commands/builtin.py:102-114`. It is shown per kind in a namespace listing and per app — `src/bcome/commands/builtin.py:221-238`.
- The cluster listing shows NAME, STATUS (namespace phase), AGE per namespace and no roll-up; the root listing shows ENV, TYPE, CLUSTER, ACCOUNT, REGION, NOTE from configuration only — `src/bcome/commands/builtin.py:197-220`. No listing produces a cluster-wide or cross-environment health summary.
- All status comes from fields of the cached objects. No code calls the metrics API or `kubectl top`: in `src/` the word `top` occurs only in the kubectl shell's verb lists — `src/bcome/toolshell.py:28,36` (grep, 3 Dec 2026).

Relations (what is below a resource)
- 9 kinds have relations: Deployment, StatefulSet, DaemonSet, Service to the pods matched by `spec.selector`; Pod to its containers (init containers included); CronJob to the Jobs it owns; Job to the pods it owns; Ingress to its backend services; HPA to its scale target when that is a built-in kind — `src/bcome/k8s/relations.py:8-35`; `src/bcome/k8s/model.py:361-370`.
- Related resources are themselves resource nodes, so paths chain: `ing/x/<svc>/<pod>/<container>`, `cj/x/<job>/<pod>/<container>` — `src/bcome/tree.py:259-267`.
- PVC, ConfigMap, Secret and all dynamic kinds have nothing below them — `src/bcome/tree.py:255-257`; `guide/05-navigation.md:69`.
- ReplicaSet is not a built-in kind; a Deployment's children are pods found by selector, with no ReplicaSet level — `src/bcome/k8s/model.py:35-48`; `src/bcome/k8s/relations.py:18-20`.

Apps
- `/env/ns/app/<name>` groups resources: (1) own labels or pod-template labels carrying one of `app_labels` (default `app.kubernetes.io/name`, `app`, `k8s-app`; first key present wins); (2) workloads and Services with no such label join the app of the pods they select; (3) Ingresses join through a backend service, HPAs through their target — `src/bcome/k8s/apps.py:9,29-66`; `guide/05-navigation.md:85-91`.
- Only bulk kinds are considered, so Secrets and custom resources are never app members; a resource that matches nothing is in no app (there is no "ungrouped" entry) — `src/bcome/k8s/apps.py:31,60-63`.

Finding things
- `go TERM` candidates: environments and collections, the current cluster's namespaces, namespaces already loaded in other clusters, and for the current namespace and every loaded one its apps and its top-level resources. Leaves are excluded, so ConfigMaps, Secrets, PVCs, dynamic-kind resources and containers are never found by `go` — `src/bcome/search.py:46-73`. The guide describes the scope but not the exclusion of leaves — `guide/05-navigation.md:106`.
- Ranking: exact > prefix > substring > letters in order; ties broken app > cluster/collection > namespace > workload > service > other > pod; an ambiguous result gives a numbered list of at most 10 — `src/bcome/search.py:13-43`; `src/bcome/commands/builtin.py:129-151`.
- Tab completion of paths, one segment at a time, with a description beside each candidate — `src/bcome/tree.py:310-327`; `src/bcome/shell.py:91-108`.

Freshness
- Data is cached from first load until `reload`, or until one of the user's own changes drops the namespace's cache; nothing refreshes on its own — `src/bcome/k8s/store.py:34-47`; `src/bcome/session.py:83-91`; `guide/05-navigation.md:118-122`. The word `watch` does not occur in `src/bcome/**/*.py` (grep, 3 Dec 2026).

Not addressable (observed)
- Cluster-scoped resources have no node: `ClusterNode.children()` returns only namespaces — `src/bcome/tree.py:129-137`. [probe A]: `ls dev/nodes` gives `No 'nodes' in /dev` with `Available: default, kong, shop`.
- Nothing spans namespaces: the store, relations, apps and views each work on one namespace — `src/bcome/k8s/store.py:34-39`; `src/bcome/tree.py:259-267`; `src/bcome/commands/builtin.py:346-351`.
- Nothing spans environments: each cluster node has its own backend and subtree; root and collections only list configuration — `src/bcome/tree.py:98-109`; `src/bcome/commands/builtin.py:197-211`.
- Events, Helm releases and AWS resources are not nodes; they are reached only through `events`, `helm` and plugin code (`ctx.aws`) — `src/bcome/commands/builtin.py:458-490,805-810`; `src/bcome/plugins.py:276-284`.
- The machine (Kubernetes node) a pod runs on, pod IP and resource requests are not columns of any listing; a pod row is NAME, STATUS, AGE, INFO (restarts) — `src/bcome/commands/builtin.py:245-247`; `src/bcome/k8s/model.py:298`. They are visible in `yaml` and `describe`.

### Inferences
- Cluster-scoped kinds may be listable under any namespace path. Any unknown segment is sent as `kubectl -n NS get <segment> -o json` (`src/bcome/k8s/store.py:77-78`), and kubectl ignores `-n` for cluster-scoped types, so `cd /env/<namespace>/nodes` would probably list nodes as a dynamic kind (name and age only, `describe` and `yaml` available, `events` filtered to that namespace and so likely empty). This is untested and undocumented: the fake backend models namespaced objects only ([probe A]: `ls dev/shop/nodes` is "not found" under the fake) and no guide page or test mentions it.
- A ReplicaSet, NetworkPolicy, ServiceAccount, PodDisruptionBudget or similar namespaced kind is reachable by typing its kubectl name (`cd rs`), as a dynamic kind with the limits listed above.

### Gaps
- How dynamic kinds behave on a real cluster (name collisions between API groups, cluster-scoped tokens) could not be checked: no cluster access, and the fakes do not model it.

## 2. Built-in commands: what each does, where, with which call, and what none covers

### Takeaway
There are 23 built-in commands plus the CLI-only `bcome guide`. They cover looking (listings with health, tree, describe, YAML, environment, decoded secrets, a snapshot of events), interacting (logs, shell, exec, port-forward, kubectl and Helm pass-through) and three changes (rolling restart, scale, run a CronJob now). No built-in shows resource usage, rollout status or history, node state, a live event stream, or a difference between two things; those are reachable only by typing kubectl or helm through `k` / `helm`.

### Cited Findings

Common mechanics
- The 23 commands are declared in one table — `src/bcome/commands/builtin.py:750-827`; count confirmed in `docs/architecture.md:81`. Code groups: Navigate, Inspect, Interact, Change, Session — `src/bcome/commands/builtin.py:36`.
- Every kubectl call is `<kubectl_bin> --kubeconfig <kubeconfig> --context bcome-<account_id>-<cluster_name> [--request-timeout 15s] [-n <namespace>] …` — `src/bcome/k8s/kubectl.py:197-207`. `--request-timeout` is added only to captured reads; interactive, piped, streamed and spawned calls have none — `src/bcome/k8s/kubectl.py:229-231,241,251,278`. Captured calls also have a 90 s process timeout — `src/bcome/k8s/kubectl.py:32,315`.
- `[PATH]` on a command means "run there instead of where I am"; the same commands work as `bcome PATH COMMAND …` or `bcome COMMAND PATH …` — `src/bcome/session.py:188`; `src/bcome/cli.py:116-129`.
- `help` lists only what applies at the current node; `COMMAND --help` / `-h` explains one — `src/bcome/commands/builtin.py:702-743`; `docs/decisions.md:143-145`.
- Which built-ins are offered where ([probe A], `CommandTable.for_node`; the test project has no collection, so that row rests on the code: every extra command requires `in_cluster`, which is false at `/` and in a collection alike, `src/bcome/commands/builtin.py:65-66`):

| At | Offered |
|---|---|
| `/` or a collection | `ls cd go tree view reload help exit` |
| a cluster | the above + `events k helm login` |
| a namespace | + `logs` |
| `app` (the list) | as a cluster (`events`, no `logs`) |
| one app | as a namespace (`events`, `logs`) |
| a kind list (`deploy`) | `ls cd go tree view k helm reload login help exit` (no `events`); the pod list `po` also has `logs` |
| Deployment | + `describe yaml events logs shell exec tunnel restart scale` |
| Pod, container | + `describe yaml env events logs shell exec tunnel` |
| Service | + `describe yaml events tunnel` |
| Ingress, HPA, custom resource | + `describe yaml events` |
| CronJob | + `describe yaml events trigger` |
| Job | + `describe yaml events logs` |
| Secret | + `describe yaml decode events` |

Look

| Command and options | Where | Exactly what it does | Source |
|---|---|---|---|
| `ls [PATH] [-o json\|yaml]` | anywhere | Lists the node's children with status. Makes no call of its own; reads through the tree (`get namespaces`, the bulk `get`, `get <kind>`). Columns: root ENV/TYPE/CLUSTER/ACCOUNT/REGION/NOTE; cluster NAME/STATUS/AGE; namespace KIND/COUNT/HEALTH; `app` APP/MEMBERS/HEALTH; kind NAME/STATUS/AGE/INFO; resource status, age, info then related resources or CONTAINER/STATUS/RESTARTS/IMAGE; container key/values | `builtin.py:154-158,195-297,755` |
| `cd [TARGET]` | anywhere | Move; `..`, `-` (previous place), `/` or nothing (top) | `builtin.py:119-126,756-757` |
| `go TERM` | anywhere | Fuzzy jump (section 1) | `builtin.py:129-151,758-759` |
| `tree [PATH] [--depth N]` (default 3) | anywhere | Draws children recursively. At the root: environments, no cluster call. At a cluster: namespaces only, whatever `--depth` is ([probe A]: `tree dev --depth 5` drew three namespace lines) | `builtin.py:300-333,760-761`; `tests/test_session.py:229-232` |
| `view [NAME] [PATH]` | anywhere; drawing needs a namespace | No name: list views. Name: draw that view for the namespace (section 4) | `builtin.py:336-360,762-764` |
| `describe [PATH]` | resource or container | `kubectl -n NS describe <plural> <name>`; on a container, its pod ([probe A]: `['describe','pods','checkout-abc']`) | `builtin.py:365-374,765-766` |
| `yaml [PATH]` | resource or container | The cached object as YAML without `managedFields`; on a container, its spec. No kubectl call | `builtin.py:97-99,377-379,767-768` |
| `env [PATH]` | pod or container | The container's declared `env` entries from the cached pod spec. `valueFrom` shows as `<secretKeyRef name/key>`, not resolved. `envFrom` is not read. On a pod a container is picked automatically; there is no `-c` | `builtin.py:401-406,769-770`; `model.py:327-358` |
| `decode [PATH] [-k KEY] [-o json\|yaml]` (alias `read`) | a Secret | Base64-decodes `data`. `-k` prints one value raw; binary values show as `<binary, N bytes>` | `builtin.py:409-455,771-773` |

(`builtin.py` = `src/bcome/commands/builtin.py`, `model.py` = `src/bcome/k8s/model.py`.)

Diagnose

| Command and options | Where | Exactly what it does | Source |
|---|---|---|---|
| `events [PATH] [-w\|--warnings]` | cluster, namespace, `app`, an app, resource, container (not a kind list) | One captured call, then a table sorted oldest first (AGE, TYPE, REASON, OBJECT, MESSAGE; NAMESPACE added at a cluster). Cluster: `kubectl get events -A -o json`. Resource or container (its pod): `kubectl -n NS get events --field-selector involvedObject.name=<name>,involvedObject.kind=<Kind> -o json`. Namespace, `app` and an app: `kubectl -n NS get events -o json`, the whole namespace, not filtered to the app ([probe A]) | `builtin.py:458-495,774-777` |
| `logs [PATH] [-f] [--no-follow] [--tail N] [-c C] [-a] [-p] [--max-pods N]` | pod, container, Deployment/StatefulSet/DaemonSet, Job; or namespace, app, pod list | Follows by default only when stdout is a terminal. One target: `kubectl -n NS logs <kind>/<name> --tail <100> [-c <container> \| --all-containers --prefix [--max-log-requests 20]] [--previous] [-f]` on the terminal. Default container: the `kubectl.kubernetes.io/default-container` annotation, else the only non-init container, else all containers. Namespace, app or pod list: one `kubectl logs pod/<name> --tail <10> …` per pod whose phase is not Succeeded, run together, each line prefixed with its pod in its own colour; refuses above `--max-pods` (default 20) | `builtin.py:500-592,778-788`; `kubectl.py:134-171`; [probe A] argv |
| `describe` | see Look | | |

(`kubectl.py` = `src/bcome/k8s/kubectl.py`.)

- On a workload, `logs` is kubectl's own `logs deployment/x`, which picks one pod — `docs/decisions.md:131`; `docs/status.md:42`; [probe A]: `['logs','deployment/checkout','--tail','100','-c','app']`.
- The multi-pod pod list is computed once, from the cache, when the command starts — `src/bcome/commands/builtin.py:521-553`. A pod created afterwards is not added to a running `logs`.
- `logs` has no `--since`, `--timestamps`, label-selector or text-filter option — `src/bcome/commands/builtin.py:778-788`.

Interact

| Command and options | Where | Exactly what it does | Source |
|---|---|---|---|
| `shell [PATH] [-c C] [--command CMD]` | pod, container, workload | `kubectl -n NS exec -it <pod> -c <container> -- <CMD>` (default `/bin/sh`). On a workload: one pod whose health is ok or warn (ok first), then its first healthy non-init container | `builtin.py:595-618,789-791` |
| `exec [PATH] [-c C] COMMAND...` | pod, container, workload | `kubectl -n NS exec -i <pod> -c <container> -- <COMMAND…>`; one container of one pod | `builtin.py:621-623,792-794` |
| `tunnel [PATH] [PORTS]` | pod, container, Service, Deployment, StatefulSet | `kubectl -n NS port-forward <kind>/<name> <local>:<remote>` in the foreground until Ctrl-C; default port is the Service's first port or the first container port; one port pair | `builtin.py:626-653,795-798` |
| `k [ARGS...]` (alias `kubectl`) | inside a cluster | With arguments: that kubectl command, words passed untouched, scoped to the cluster and (inside one) the namespace. Without: the kubectl shell (section 3) | `builtin.py:656-666,799-804`; `toolshell.py:175-182` |
| `helm [ARGS...]` | inside a cluster | The same for Helm: `<helm_bin> --kubeconfig <file> --kube-context <context> [--namespace NS] …` | `builtin.py:805-810`; `kubectl.py:256-273` |

(`toolshell.py` = `src/bcome/toolshell.py`.)

Change (the only built-ins marked `writes=True`)

| Command | Where | Exact call | Source |
|---|---|---|---|
| `restart [PATH]` | Deployment, StatefulSet, DaemonSet | `kubectl -n NS rollout restart <kind>/<name>` | `builtin.py:677-679,811-812` |
| `scale [PATH] REPLICAS` (0 or more) | Deployment, StatefulSet | `kubectl -n NS scale <kind>/<name> --replicas <n>` | `builtin.py:682-684,813-815` |
| `trigger [PATH]` | CronJob | `kubectl -n NS create job --from cronjob/<name> <name>-manual-<YYYYmmddHHMMSS>` (name cut to 63 characters) | `builtin.py:687-691,816-817` |

- After `restart`, bcome returns when kubectl returns; no `rollout status` call follows — `src/bcome/commands/builtin.py:677-679`.

Session

| Command | Where | What it does | Source |
|---|---|---|---|
| `reload [PATH]` | anywhere | Empties caches for that namespace or cluster (at `/`, every cluster) and re-resolves where you are | `builtin.py:696-699,818`; `tree.py:90-92,142-143,185-188` |
| `login` | inside a cluster | `aws sso login --profile <profile that holds the SSO settings>`; error if the environment has no `profile` | `builtin.py:670-672,819-820`; `kubectl.py:45-70,282-289` |
| `help [COMMAND]` | anywhere | List applicable commands by group, or explain one | `builtin.py:702-743,821-822` |
| `exit` (alias `quit`) | anywhere | Leave | `builtin.py:746-747,823` |
| `bcome guide [DIR] [--force]` | CLI only, no project needed | Copies the 10-page guide into `./docs/bcome` | `src/bcome/cli.py:28,102-103,163-177` |

Global CLI options: `--root PATH`, `--debug`, `--version`, `-h/--help`; they are parsed only before the path or command — `src/bcome/cli.py:84-101`; `docs/status.md:44`.

What no built-in covers (each checked against the full table at `src/bcome/commands/builtin.py:754-824`)
- Resource usage (CPU, memory): no command; `top` is only a pass-through verb (`k top pods`) — `src/bcome/toolshell.py:28,36`; `guide/06-commands.md:37`.
- Rollout status, history, undo, pause, resume: the only rollout call bcome builds is `rollout restart` — `src/bcome/commands/builtin.py:679`. `rollout status|history` are known to the kubectl shell as reads — `src/bcome/toolshell.py:40,54`.
- Node state: no node kind and no node command; `no` and `ns` exist only as completion words in the kubectl shell — `src/bcome/toolshell.py:55`.
- Events as a live stream: `events` is one `get events` call with no watch option; its `-w` means warnings — `src/bcome/commands/builtin.py:458-490,775`; `docs/status.md:44`.
- Events of an object that no longer exists: open item `events --name` — `docs/status.md:40`.
- Differences between two things (two resources, two environments, live against a manifest): no command; `diff` appears only as a read verb for `k` and `helm` — `src/bcome/toolshell.py:35,66`.
- Delete, edit, apply, patch, label, annotate, cordon, drain, copy files, debug containers, set image, suspend a CronJob: no built-in; each is available by typing it through `k`.
- Filtering, sorting or label selectors on listings: `ls` takes only `PATH` and `-o` — `src/bcome/commands/builtin.py:755`.
- Running one command in several containers or pods at once: `exec` and `shell` target one container — `src/bcome/commands/builtin.py:595-623`; listed as missing — `docs/status.md:43`.
- Several tunnels at once or a background tunnel: `tunnel` holds the terminal — `src/bcome/commands/builtin.py:632-641`; `src/bcome/k8s/kubectl.py:98-104`.

### Inferences
- `yaml` and `env` read the cache, so they show the object as it was when the namespace was loaded, not as it is now, until `reload` or one of the user's own changes — follows from `src/bcome/commands/builtin.py:377-379,401-406` and `src/bcome/k8s/store.py:34-47`.

### Gaps
- `shell`, `exec`, `tunnel`, `restart`, `scale`, `trigger` are proven only with fakes, never against a real cluster — `docs/status.md:30`. Multi-pod `logs` relies on kubectl's `--prefix` format `[pod/NAME/CONTAINER] `, which is unverified on a real cluster — `docs/status.md:41`.

## 3. The kubectl and Helm shells

### Takeaway
`k` and `helm` with no arguments open a prompt where each line is a kubectl or helm command already pointed at the current cluster and namespace, with pipes to local commands, backslash access to bcome commands, name completion from the cache, and confirmation of changing commands in protected environments. The scope stops at the namespace: the resource you are standing on is not injected, and a change is recognised by a verb list.

### Cited Findings

What they scope
- Scope is always the current node's cluster context plus its namespace when inside one (`-n` for kubectl, `--namespace` for helm), through bcome's own kubeconfig — `src/bcome/toolshell.py:269-277`; `src/bcome/k8s/kubectl.py:201-207,256-273`; `docs/architecture.md:89`.
- Deeper positions scope to their namespace only; injecting a resource or label selector was decided against — `docs/decisions.md:103`. [probe A]: `k get pods -o wide` on `/dev/shop/deploy/checkout` ran `(['get','pods','-o','wide'],'shop')`.
- At a cluster there is no namespace: the banner says "pass -n or -A, or kubectl uses 'default'" — `src/bcome/toolshell.py:276`. [probe A]: `k get nodes` at `/dev` ran with namespace `None`.
- Not available at `/` or in a collection — `src/bcome/commands/builtin.py:803,809`; [probe A]: `'k' doesn't apply to / (root)`.

What they add over typing kubectl or helm
- Context and namespace prefilled, with authentication through the exec plugin and no change to `~/.kube/config` — `guide/01-setup.md:88-97`.
- A prompt showing environment, namespace and tool (`dev store kubectl ❯`), a banner, and a toolbar — `src/bcome/shell.py:63-85`; `src/bcome/toolshell.py:280-287`.
- Pipes: the line is cut at the first unquoted `|`; the left side is run as an argv list, the right side goes to `sh -c` locally — `src/bcome/toolshell.py:140-158,244-262`; `src/bcome/k8s/kubectl.py:107-131`.
- Backslash commands: `\ls`, `\cd PATH` (moves the scope; leaving the cluster closes the shell), any bcome command including plugin commands, `\r` (login), `\?`, `\q` — `src/bcome/toolshell.py:85,209-241,290-302`.
- A habitual leading `kubectl`, `k` or `helm` on a line is dropped — `src/bcome/toolshell.py:251-252,376-385`.
- Completion (kubectl): verbs, `rollout` subcommands, kind spellings (kinds present in the namespace first, plus `ns`, `no`), resource names and `kind/name`, read only from the cached namespace — `src/bcome/toolshell.py:305-359`. Completion (helm): commands and subcommands only — `src/bcome/toolshell.py:362-373`.
- Separate private history files: `~/.cache/bcome-eks/kubectl-history`, `helm-history` (mode 0600) — `src/bcome/shell.py:58-60,235-240`.
- Protected environments: a line classed as a change asks for the environment's name first — `src/bcome/toolshell.py:175-182`. After a successful change the namespace cache is dropped — `src/bcome/toolshell.py:181-182`.
- A hint when a failed first word is a bcome command ("type \\NAME") — `src/bcome/toolshell.py:265-266`.
- `k ARGS…` and `helm ARGS…` run one line through the same code, for scripts — `src/bcome/commands/builtin.py:656-663`.

How a "change" is recognised
- kubectl reads (never confirmed): `api-resources, api-versions, cluster-info, completion, config, describe, diff, events, explain, get, help, kustomize, options, plugin, top, version, wait`; in-pod verbs (never confirmed): `attach, cp, exec, logs, port-forward, proxy`; read subcommands: `rollout history|status`, `auth can-i|whoami` — `src/bcome/toolshell.py:34-40`.
- Everything else, unknown verbs and kubectl plugins included, is a change; `--dry-run`, `--dry-run=<anything but none>`, `-h`, `--help` make any line harmless — `src/bcome/toolshell.py:104-137`.
- Helm reads: `completion, create, dep, dependency, diff, env, fetch, get, help, hist, history, inspect, lint, list, ls, package, plugin, pull, push, registry, repo, search, show, status, template, verify, version`; so `install, upgrade, uninstall, rollback, test` and unknown plugins are changes — `src/bcome/toolshell.py:65-69,128-130`.
- [probe A] classification results: confirmed as changes: `rollout undo`, `rollout restart`, `delete`, `apply`, `edit`, `drain`, `cordon`, `run`, `debug`, an unknown verb (`neat`), `helm upgrade|rollback|uninstall|test`, `helm secrets view`. Not treated as changes: `exec p -- rm -rf /`, `cp`, `attach`, `port-forward`, `proxy`, `wait`, `diff`, `delete … --dry-run=client`, `helm upgrade … --dry-run`, `helm diff upgrade`, `helm repo add`.

Limits
- No completion of flags (returns nothing when the word starts with `-`), of names for kinds not yet cached, or of Helm release names — `src/bcome/toolshell.py:307,347-359,362-373`; `guide/06-commands.md:131`.
- Only `|` is interpreted. The kubectl side is `shlex`-split and never passed to a shell, so `>`, `&&`, `$(…)` and globs on that side reach kubectl as literal words — `src/bcome/toolshell.py:244-262`; `guide/06-commands.md:156`.
- One shell at a time: opening the other tool's shell from inside one is refused; one command for the other tool works behind a backslash — `src/bcome/toolshell.py:227-236`.
- kubectl failures on the terminal get no bcome hint (an expired session during `logs` shows kubectl's raw error) — `docs/status.md:44`.
- Helm needs Helm 3 on `PATH` or `helm_bin`; chart and repository orchestration from metadata is not built in — `src/bcome/k8s/kubectl.py:267-273`; `docs/decisions.md:122`.
- None of the shell work has run against a real cluster; it was checked with tests and stand-in scripts — `docs/status.md:32,41`.

### Inferences
- A user's own `-n` on a line overrides bcome's because bcome's `-n` comes first in the argv and kubectl takes the last; the guide states the outcome ("A `-n` of your own wins", `guide/06-commands.md:101`), the code only fixes the order (`src/bcome/k8s/kubectl.py:205-207`).

### Gaps
- None beyond the unverified real-cluster behaviour above.

## 4. Views (`bcome/k8_hierarchy.yml`)

### Takeaway
A view is a named, read-only tree drawn for one namespace: a list of levels, each found from its parent by one of seven retrieval rules, with optional JSONPath "decorators". Views draw and nothing else: their items are not nodes, cannot be entered, and no command acts on them.

### Cited Findings
- Purpose, per the guide: "questions the built-in navigation doesn't answer directly: which pods sit behind each ingress path, which policies apply to each mesh service, which plugins each Kong consumer has" — `guide/07-views.md:3`.
- File shape: top-level `views` (list) and optional `default_view`; other top-level mappings are allowed as YAML anchors. View keys: `name`, `description`, `tree`. Element keys: `resource` or `abstract` (exactly one), `resources`, `decorators`, `retrieval` — `src/bcome/views/spec.py:26-28,89-153`.
- The first element is every resource of one kind in the namespace, with no retrieval and no filter; each later element needs a `retrieval` — `src/bcome/views/spec.py:137-140`; `src/bcome/views/engine.py:23-26`.
- Seven retrieval types: `json_path` (`paths`; optional `mergePaths`, `cherryPick`, ignored `klass`), `by_selector`, `by_owner_reference`, `by_reference` (`reference`), `by_annotation_names` (`annotation`), `by_label` (`label`, `parent_path`), `by_reverse_reference` (`match_path`, `parent_path`) — `src/bcome/views/spec.py:16-24`; `src/bcome/views/engine.py:75-128`.
- `abstract` elements (pieces of the parent such as rules, paths, ports) work only with `json_path` — `src/bcome/views/spec.py:142-143`.
- Any kind works as `resource`, custom resources included; kinds the cluster lacks show nothing — `src/bcome/views/engine.py:66-67`; `src/bcome/k8s/store.py:85-89`; `guide/07-views.md:116`.
- Each item shows label, name, a status when the built-in rules have one for it (a full object with `kind`, or an element labelled `container`), and decorators (first JSONPath match only) — `src/bcome/views/engine.py:29-56`; `src/bcome/commands/builtin.py:354-360`.
- Strict validation at startup; every JSONPath is compiled then — `src/bcome/views/spec.py:89-110,215-219`.
- A `klass` key in a views file is accepted and ignored — `src/bcome/views/spec.py:14-17`; `docs/status.md:21`.
- The test fixture defines ten views (workloads, jobs, simple, api, services, paths, certs, kong, kuma, kumagw), which shows the intended use: ingress routing, cert-manager chains, Kong consumers, Kuma policies — `tests/fixtures/k8_hierarchy.yml:38-168`.

Limits (from the code)
- Drawing only: `view` builds `ViewItem`s and renders a tree; they are not tree nodes, so there is no `cd` into them and no command runs on them — `src/bcome/commands/builtin.py:336-360`; `src/bcome/views/engine.py:13-20`; decision "views are only for drawing (`view NAME`), never a mode you are in" — `docs/decisions.md:18`.
- One namespace at a time: `view` needs a namespace and reads only that namespace's store — `src/bcome/commands/builtin.py:346-350`. A relation that crosses namespaces cannot be followed.
- No parameters: a view cannot be drawn for one resource or one app; it always starts from every resource of the first kind — `src/bcome/views/engine.py:23-26`.
- No conditions, filters, sorting or custom health rules in the schema — `src/bcome/views/spec.py:26-28` (the complete key sets).
- No machine-readable output: `view` has no `-o` — `src/bcome/commands/builtin.py:762-764`; `docs/status.md:44`.
- One file per project, the same for every environment and namespace — `src/bcome/config.py:19,227-228`.
- `default_view` is validated and marked "default" in the list of views, but `view` with no name lists the views; it does not draw the default — `src/bcome/commands/builtin.py:340-344`; `src/bcome/views/spec.py:107-110` (by grep, the only use of `default_view` outside `views/spec.py` is that marker, `src/bcome/commands/builtin.py:342`).

### Inferences
- A view reads the same cache as navigation (`namespace.store`), so it is as fresh as the last load of that namespace — from `src/bcome/commands/builtin.py:350` and `src/bcome/k8s/store.py:34-47`.

### Gaps
- None.

## 5. The plugin framework

### Takeaway
A plugin is a Python file in `<project>/bcome/plugins/` that registers commands with `@command`; each command is scoped by a selector to nodes inside a cluster and receives a `Ctx` with helpers for kubectl, the aws CLI, port-forward, HTTP, prompts and output. The framework adds commands only: there is no API to add nodes or kinds, columns or health rules, hooks around built-ins, background or scheduled work, shared state, command-to-command calls, structured output, or version requirements.

### Cited Findings

Public API (complete)
- Exports of `bcome.plugins`: `command`, `Ctx`, `Param`, `Selector`, `VALUES`, `load_plugins`, `Response` — `src/bcome/plugins.py:46`. Plugins should import only from `bcome.plugins` and `bcome.errors` — `guide/08-plugins.md:28`; `docs/decisions.md:60`.
- `@command(name, summary="", group="Plugins", *, env=None, namespace=None, kind=None, named=None, labels=None, params=None, writes=False)` — `src/bcome/plugins.py:113-139`. `summary` defaults to the first docstring line; `params` defaults to `(VALUES,)`. The `Command` fields `aliases`, `prepare`, `verbatim` and `note` are not settable through `@command` — `src/bcome/plugins.py:133-137` against `src/bcome/commands/table.py:44-60`.
- `Selector(env, namespace, kind, name, labels)`, all optional, strings are globs — `src/bcome/plugins.py:62-110`:
  - `env`: glob on the environment path without the leading slash (`"prod"`, `"emea/*"`) — `:92`.
  - `namespace`: glob on the namespace name; when set the node must be inside a namespace — `:94-96`.
  - `kind`: a string or tuple; a Kubernetes kind in any kubectl spelling (matched against the resource's kind tokens, so custom kinds work by lowercased name) or one of `cluster`, `namespace`, `app`, `apps`, `kind`, `container` — `:54-59,97-102`.
  - `name` (decorator argument `named`): glob on the node's own path segment — `:103-104`.
  - `labels`: exact key/value pairs on a resource's own labels; non-resource nodes never match — `:105-109`.
  - There are no selector fields for status or health, annotations, images, or app membership — `:63-70`.
- `Param(name, help="", positional=False, optional=False, rest=False, flag=False, type=str, default=None, choices=(), short=None, completes=None)` — `src/bcome/commands/table.py:19-41`. `completes` is a function `(session, node)` or `(session, node, words)`, or one of the strings `"path"`, `"container"`, `"view"`, `"command"` — `src/bcome/commands/table.py:31`; `src/bcome/shell.py:166-189`.
- `VALUES = Param("values", "key=value arguments", positional=True, rest=True, optional=True)` — `src/bcome/plugins.py:49`.
- `Ctx` members — `src/bcome/plugins.py:171-361`:
  - Attributes: `session`, `node`, `args`, `values` (the `key=value` words), `positionals` (other words) — `:174-185`.
  - Location: `env`, `namespace` (None above namespaces), `resource` (the object on a resource node, the pod on a container node, else None), `protected`, `backend`, `cluster` (the `networks.yml` entry: `name`, `cluster_name`, `region`, `account_id`, `profile`, `protected`) — `:189-223`.
  - Input: `ask(prompt)`, `value(name, prompt=None, required=False, default=None, choices=())`, `confirm(action)` — `:227-261`.
  - Cluster: `kubectl(args, namespace=None, input=None)` (captured output; `input` goes to stdin), `get_json(args, namespace=None)`, `attach(args, namespace=None)` (kubectl on the terminal, returns exit code), `aws(args, parse=True)`, `service(name=None)`, `port_forward(target, remote_port, local_port=None)` (context manager), `http(port, method, path, query=None, headers=None, body=None, timeout=60.0)` — `:265-320`.
  - Output: `out(*renderables)` (strings are printed literally, unwrapped), `info`, `success`, `warning` (stderr), `table(headers, rows)`, `show(response)`, `repeat(fn, label="Request")` — `:324-361`.
- `Response`: `status`, `reason`, `headers`, `text`, `elapsed_ms`, `json()`; a failed connection is status 0, not an exception — `src/bcome/http.py:18-62`.
- `ctx.http` always requests `http://127.0.0.1:<port><path>` — `src/bcome/plugins.py:319-320`.
- `ctx.port_forward` spawns `kubectl port-forward <target> <local>:<remote>` in the background for the duration of the `with` block, waits up to 10 s for the port, and always terminates it — `src/bcome/portforward.py:11,28-57`.
- Errors: raising a `bcome.errors` class shows `✗ message` and `→ hint`; any other exception shows as "Internal error" with the traceback only under `--debug` — `src/bcome/errors.py:4-38`; `src/bcome/session.py:157-167`.

Loading
- Every `<project>/bcome/plugins/*.py` is imported at startup in name order as `bcome_plugins.<name>`; files starting with `_` are helpers, importable by plugins — `src/bcome/plugins.py:142-168`; `src/bcome/cli.py:27,109-110`.
- That directory is the only source: there is no entry-point, pip-installed or per-user plugin location (grep for `entry_points`, `PLUGINS_DIR` in `src/`, 3 Dec 2026) — `src/bcome/cli.py:109`.
- A plugin that fails to import, or uses a built-in's name, is reported as a warning and skipped — `src/bcome/plugins.py:157-166`; [probe A]: `bcome/plugins/clash.py: Command name 'logs' is already registered`.
- Plugins load once per process; `reload` reloads cluster data only — `src/bcome/commands/builtin.py:696-699`.
- No plugins ship in this repository; project commands live in the project — `docs/decisions.md:56-61`; `.kiro/steering/project.md:18`.

Where plugin commands can be attached
- Any node inside a cluster: the cluster, a namespace, `app`, an app, a kind list, a resource of any kind (custom kinds included), a container — `src/bcome/plugins.py:54-59,88-110`.
- Never at `/` or in a collection: the selector returns False when the node has no cluster — `src/bcome/plugins.py:89-91`; `guide/08-plugins.md:53`. [probe A]: a selector-less command at `/` gives `'everywhere' doesn't apply to / (root)`, and `help` at `/` lists no plugin command.
- One node, so one cluster, per invocation: `Ctx` is built with a single node and `ctx.backend` is that node's cluster — `src/bcome/plugins.py:130-131,212-216`. The `env` glob decides in which environments a command is offered; it does not run a command across them.
- Two registrations may share a name when both are plugin commands; the first whose selector matches the node runs — `src/bcome/commands/table.py:76-95`. [probe A]: two overlapping `dup` registrations loaded without error and the first ran.
- A plugin command runs where you are unless it declares a `Param` named `path`, which the session resolves to the target node — `src/bcome/session.py:188`; [probe A]: `at deploy/checkout k=v` gave `node=/dev/shop/deploy/checkout`. From the CLI, `bcome PATH COMMAND` sets the place first — `src/bcome/cli.py:119-129`.
- Plugin commands get `help`, `--help`, Tab completion, their own `group` heading in `help`, and work from the tool shells behind a backslash — `src/bcome/commands/builtin.py:710-718`; `src/bcome/toolshell.py:237`.

What a plugin can and cannot do (each answered from the code)

| Question | Answer | Evidence |
|---|---|---|
| Add its own commands | Yes | `src/bcome/plugins.py:113-139` |
| Generate commands from data (one per service) | Yes, plain Python at import time | `guide/08-plugins.md:213-242` |
| Take arguments, flags, completions, prompts | Yes | `src/bcome/commands/table.py:19-41`; `src/bcome/plugins.py:233-257` |
| Call kubectl (captured or on the terminal), the aws CLI, open a tunnel, make HTTP calls through it | Yes | `src/bcome/plugins.py:265-320` |
| Be confirmed in protected environments | Yes: `writes=True` (asked before the handler; cache dropped after success) or `ctx.confirm` | `src/bcome/session.py:194-198`; `src/bcome/plugins.py:259-261` |
| Call Helm | No `ctx` helper. `ctx.backend` is exposed and the backend has a `helm` method | `src/bcome/plugins.py:212-216`; `src/bcome/k8s/store.py:22` |
| Add navigable nodes or kinds | No API. Node classes are fixed in `tree.py`; `KINDS` is a module constant | `src/bcome/plugins.py:46`; `src/bcome/k8s/model.py:35-48`; `src/bcome/tree.py:95-280` |
| Add columns or health rules to listings | No API. Rules are module dicts, columns are fixed in the listing code; the documented way is to edit bcome itself | `src/bcome/k8s/model.py:266-305`; `src/bcome/commands/builtin.py:195-278`; `docs/development.md:72-74` |
| Hook into, wrap or replace a built-in command, or add an option to one | No. A built-in's name cannot be registered again and dispatch has no hook points | `src/bcome/commands/table.py:76-84`; `src/bcome/session.py:170-198` |
| Run on a schedule or in the background | No. Handlers run synchronously inside dispatch; nothing schedules or daemonises. `ctx.repeat` re-runs on Enter | `src/bcome/session.py:196`; `src/bcome/plugins.py:349-361` |
| Share state between commands | No API; a fresh `Ctx` per invocation. Python module globals and `_helper` modules persist for the life of the process ([probe A]: a module counter went 1, 2 across two runs). Nothing persists between bcome processes | `src/bcome/plugins.py:130-131,142-168` |
| Call other commands | No public API. `ctx.session` is exposed ("normally you won't need it"); [probe A]: `ctx.session.run_line("ls -o json")` ran, printing to the console and returning only a bool, not the output | `src/bcome/plugins.py:175`; `guide/08-plugins.md:120`; `src/bcome/session.py:136-143` |
| Emit machine-readable output | No built-in support: plugin commands have no `-o` unless they declare one ([probe A]: `everywhere -o json` gives `unrecognized arguments: -o`). `ctx.out(str)` prints literally, so a plugin can print JSON itself | `src/bcome/plugins.py:324-331` |
| Declare version or capability requirements | No. A plugin needing a newer bcome fails at run time with `Internal error: AttributeError…`; open item | `docs/status.md:38` |
| Run at the top level, or across several environments or namespaces in one invocation | No (see above). `namespace=` on the kubectl helpers lets one command read other namespaces of the same cluster | `src/bcome/plugins.py:89-91,265-270` |
| React to events (startup, navigation, after another command) | No such hooks in dispatch or the shell loop | `src/bcome/session.py:170-198`; `src/bcome/shell.py:278-299` |

### Inferences
- Because a plugin is arbitrary Python inside the bcome process, it could reach internals (`ctx.session.root`, `ctx.backend.stream`, monkeypatching `_STATUS`), but the guide forbids relying on anything outside `bcome.plugins` and `bcome.errors` (`guide/08-plugins.md:28`), so none of that is supported behaviour.

### Gaps
- The plugins of the main user's private project (`docs/status.md:10,25`) live in another repository and were not read; this baseline says nothing about what they add.

## 6. Testing support for plugins (`src/bcome/testing.py`)

### Takeaway
`bcome.testing` is a public module that runs a real bcome session over a project's own `bcome/` directory against an in-memory cluster, with scripted answers, recorded kubectl, helm and aws calls, and a way to redirect tunnels to a local test server.

### Cited Findings
- Exports: `FakeBackend`, `PluginSession`, `item`, `service`, `deployment`, `pod` — `src/bcome/testing.py:32`. Declared public — `docs/decisions.md:75-77`.
- `PluginSession(project_root, namespaces, answers=(), crd_kinds=(), now=None)` loads the project's `networks.yml`, settings and plugins, and builds a session with a fixed clock — `src/bcome/testing.py:159-180`.
- `run(line)` and `run_at(path, line)` return what was printed; `cwd`, `prompts`, `load_errors`, `backend` are exposed — `src/bcome/testing.py:182-201`. Output and diagnostics share one console there — `docs/decisions.md:114`.
- `answers` feed prompts in order; when they run out the prompt is cancelled (EOFError) — `src/bcome/testing.py:182-186`.
- `tunnels(local_port)` makes every `ctx.port_forward` yield that port and collects `(target, remote_port, namespace)`; without it a tunnel raises an assertion — `src/bcome/testing.py:155-156,203-214`.
- `FakeBackend` records `calls`, `text_calls`, `text_inputs`, `interactive_calls`, `piped_calls`, `helm_calls`, `stream_calls`, `aws_calls`, `logins`; scriptable `text_result`, `exit_code`, `pipe_exit_code`, `stream_lines`, `aws_results` (keyed by the first two words; a dict, list, string or function) — `src/bcome/testing.py:65-156`.
- Object builders: `item(kind, name, namespace, **fields)`, `service`, `deployment`, `pod` — `src/bcome/testing.py:37-62`.
- Limits visible in the code: one `FakeBackend` serves every cluster, so every environment has the same namespaces (`:177`); `text_result` and `exit_code` are single values for all calls (`:81-82,105-109,124-126`); `get_json` answers only `get namespaces` and kind listings, and any other token that is not a built-in kind or in `crd_kinds` raises "not found", so `events` is not modelled (`:86-103`); there is no helper for Tab completion.
- The guide's testing example is itself executed by the test suite — `tests/test_guide.py:193`; `docs/architecture.md:126-131`.

### Inferences
- None.

### Gaps
- None.

## 7. Multi-environment behaviour

### Takeaway
Several environments can be declared, listed, grouped in collections and jumped between, and any command can target another environment by absolute path. Every command acts on exactly one node in one cluster; nothing compares or runs across clusters, and the only built-in read that spans namespaces is `events` at a cluster.

### Cited Findings
- Environments are top-level keys of `networks.yml`; collections (`parent:child` keys) nest them — `src/bcome/config.py:107-171`; `guide/03-networks.md:57-86`.
- `ls` at `/` or a collection lists environments (name, type, cluster name, account, region, protected, description) from configuration, with no cluster call — `src/bcome/commands/builtin.py:197-211`. `tree` at `/` likewise — `tests/test_session.py:229-232`.
- `ls / -o json` gives one record per environment: `name, type, cluster_name, account_id, region, profile, protected` — `src/bcome/commands/builtin.py:187-192`; [probe A].
- One backend per environment, each with its own context in bcome's kubeconfig — `src/bcome/cli.py:112`; `src/bcome/tree.py:102-105`; `src/bcome/k8s/kubectl.py:197-199`.
- Absolute paths reach any environment from anywhere (`logs /prod/store/po/x`); `cd -` returns to the previous place, which may be in another environment — `guide/05-navigation.md:26`; `src/bcome/session.py:80-81`.
- `go` searches all environments by name, but namespaces and contents only of the current cluster and of namespaces already opened — `src/bcome/search.py:46-63`.
- `events` at a cluster uses `-A` (all namespaces) — `src/bcome/commands/builtin.py:460-462`. No other built-in reads more than one namespace; multi-pod `logs` is within one namespace — `src/bcome/commands/builtin.py:521-530`.
- `reload` at `/` empties every cluster's cache — `src/bcome/tree.py:90-92`.
- `login` is per environment; with chained profiles one login can cover several — `src/bcome/k8s/kubectl.py:45-70`; `guide/01-setup.md:108`.
- Dispatch resolves one node and calls the handler with it; no built-in takes two paths — `src/bcome/session.py:188-196`; `src/bcome/commands/builtin.py:754-824`.
- Collections carry only `type` and `description`; the commands offered there are the same as at `/` (`ls cd go tree view reload help exit`), because every other command requires a cluster — `src/bcome/config.py:24`; `src/bcome/commands/builtin.py:65-66`; [probe A] at `/`.
- "Cross-environment comparisons" is listed as an optional Phase 3 item, not done — `docs/status.md:45`.

### Inferences
- From a script, the same command can be run per environment by calling `bcome <env>/… COMMAND` in a loop; bcome itself has no fan-out. This follows from the one-node dispatch (`src/bcome/session.py:188-196`) and the CLI form (`src/bcome/cli.py:116-129`).

### Gaps
- None.

## 8. Safety model

### Takeaway
Safety is one mechanism: an environment can be marked protected, and then commands classed as changes require typing the environment's name. There is no audit log, no dry-run of bcome's own commands, no permission pre-check and no finer grain than the whole cluster. The answer to the confirmation is read from standard input, so piped input that contains the environment's name confirms.

### Cited Findings

Protection
- Set per cluster with `protected: true` in `networks.yml`, or by listing names in `protected:` in settings; inherited by every node below — `src/bcome/config.py:158-160,220-226`; `src/bcome/tree.py:68-71`.
- The prompt: `<action> in PROTECTED environment '<env>'. Type '<env>' to continue:`; any other answer, EOF or Ctrl-C aborts with "Not confirmed; nothing was changed." — `src/bcome/session.py:122-134`. The name to type is the environment's last path segment — `src/bcome/session.py:127`.
- The shell prompt shows a protected environment in red with `⚠` — `src/bcome/shell.py:38,68`.

What is confirmed (protected environments only)
- `restart`, `scale`, `trigger` (`writes=True`) — `src/bcome/commands/builtin.py:811-817`; `src/bcome/session.py:194-195`.
- `k` / `helm` lines classed as changes, one-shot or in the shells (verb lists in section 3) — `src/bcome/toolshell.py:175-182`; `docs/decisions.md:108-110`.
- Plugin commands registered with `writes=True`, and wherever a plugin calls `ctx.confirm` — `src/bcome/plugins.py:136,259-261`.

What is not confirmed
- Anything in an environment that is not protected: `confirm_write` returns at once — `src/bcome/session.py:123-124`; `tests/test_session.py:436-439`.
- `shell` and `exec` (arbitrary commands inside containers), `tunnel`, `logs`, `decode` (prints secret values), `env`, `yaml`, `describe` — none is `writes=True` — `src/bcome/commands/builtin.py:765-798`. `k exec|cp|attach|port-forward|proxy` likewise — `src/bcome/toolshell.py:39`.
- Any kubectl or helm line carrying `--dry-run`, `--dry-run=client|server`, `-h` or `--help` — `src/bcome/toolshell.py:133-137`.
- The local side of a pipe (after `|`) is the user's own shell text and is not inspected — `src/bcome/toolshell.py:244-262`.
- Plugin commands that change things without `writes=True` or `ctx.confirm`: nothing in the framework detects a change made through `ctx.kubectl` — `src/bcome/plugins.py:265-267`.

How the confirmation is read (guide and decisions differ from observed behaviour)
- `guide/04-settings.md:41` says "Anything other than the environment name cancels, and so does running without a terminal (pipes, CI)"; `docs/decisions.md:110` says "With no terminal the answer is no, so scripted changes to a protected environment through `k` are refused".
- In the code the answer comes from `ask`, which the CLI sets to Python's `input` — `src/bcome/cli.py:113`; `src/bcome/session.py:129-134`. There is no terminal check in `confirm_write`.
- [probe B], real binary over an OS pipe with stand-in kubectl: `bcome prod/shop/deploy/api restart </dev/null` gave exit 1, "Not confirmed"; `echo prod | bcome prod/shop/deploy/api restart` gave exit 0 and the stand-in received `rollout restart deployment/api`; `echo yes | …` gave exit 1; `printf 'cd prod/shop/deploy/api\nrestart\nprod\n' | bcome` gave exit 0 and the restart ran. [probe A] showed the same for `k delete pod …`.
- So: with no input the change is refused; with piped input that supplies the name it is confirmed. The prompt text itself is written to stdout ([probe B]: it appeared in the captured stdout file).

Not present (checked by grep over `src/bcome/**/*.py`, 3 Dec 2026)
- Audit logging: no file is written other than the guide install and prompt history; `--debug` prints each kubectl/aws argv and exit code to stderr only — `src/bcome/cli.py:180-186`; `src/bcome/guide/__init__.py:39`; `src/bcome/shell.py:235-240`.
- Dry-run of bcome's own change commands: `restart`, `scale`, `trigger` have no such option — `src/bcome/commands/builtin.py:811-817`. `dry-run` occurs only as a kubectl/helm flag the user may type — `src/bcome/toolshell.py:133-137`.
- A permission pre-check: no `auth can-i` call; a Forbidden answer is turned into the hint "Your role lacks permission for this action on this cluster." — `src/bcome/k8s/kubectl.py:85-86`.
- Protection finer than a cluster (per namespace, per kind, per command), a read-only mode, a second-person approval, or a time-limited unlock: `protected` is a boolean on the cluster — `src/bcome/config.py:53,158-160`.

Credentials and secrets
- No token in argv or on disk: bcome's own kubeconfig (`~/.kube/bcome-eks`) uses the `aws eks get-token` exec plugin, and `~/.kube/config` is never touched — `docs/decisions.md:36-38`; `src/bcome/k8s/kubectl.py:291-307`.
- Plugins can pass secrets on stdin (`ctx.kubectl(input=…)`), which is never logged — `src/bcome/k8s/kubectl.py:217-220`; `docs/decisions.md:91-93`.
- History files are created 0600 because a typed line can hold a secret — `src/bcome/shell.py:235-240`.
- `decode`, `yaml` and `ls -o json` on a Secret print its values (decoded, or base64 as stored); only `managedFields` is stripped — `src/bcome/commands/builtin.py:97-99,435-455`.
- Nothing bcome builds goes through a system shell; the only `sh -c` is the user's text after `|` — `src/bcome/k8s/kubectl.py:107-131`; `guide/06-commands.md:156`.

Project rule that is not a tool feature
- "Agents work on dev only" (D20) is a rule for AI agents recorded in `.kiro/steering/project.md:19` and `docs/decisions.md:95-97`; no code enforces it.

### Inferences
- The typed-name confirmation is the same strength for a one-pod restart and for `k delete ns`: the mechanism has one level — from `src/bcome/session.py:122-134`.

### Gaps
- Whether the authors intend piped input to be able to confirm is not stated anywhere; the documents say it cannot, the code and both probes say it can.

## 9. Machine-readable output and scripting

### Takeaway
Every command runs non-interactively as `bcome [PATH] COMMAND …` or from lines piped on stdin, with output on stdout, diagnostics on stderr and meaningful exit codes. Structured output (`-o json|yaml`) exists on two commands only: `ls` and `decode`.

### Cited Findings
- `-o json|yaml`: `ls` and `decode` are the only commands with the `OUTPUT` parameter — `src/bcome/commands/builtin.py:43,755,771-773`. [probe A]: `events dev/shop -o json` gives `unrecognized arguments: -o`. Extending it to `events`, `env`, `view` is open — `docs/status.md:44`.
- Shapes of `ls -o json` ([probe A]; `src/bcome/commands/builtin.py:168-192`): root or collection: list of environment records; cluster: list of namespace names; namespace: `{kind segment: [names]}` for the kinds loaded so far, without `app`; `app`: `{app: [{kind, name}]}`; an app or a kind: list of full objects; a resource: the full object; a container: its spec. Full objects omit `managedFields`.
- `yaml` prints YAML only; `describe` prints kubectl's text; `decode -k KEY` prints one raw value — `src/bcome/commands/builtin.py:372-379,440-448`.
- Any kubectl or helm output format is available by pass-through: `bcome prod/store k get pods -o json` — `src/bcome/commands/builtin.py:799-810`.
- stdout carries command output; errors, warnings, hints and the spinner go to stderr — `src/bcome/session.py:61-68`; `src/bcome/cli.py:82,111-113`; `docs/decisions.md:112-114`. [probe B]: `bcome --debug ls prod/shop/deploy -o json | head` gave clean JSON on stdout and the `[bcome] $ …` lines on stderr.
- When stdout is not a terminal: colour is off, width is 240 columns, `logs` prints history and stops instead of following — `src/bcome/ui/theme.py:72-87`; `src/bcome/commands/builtin.py:568`.
- stdin: with no arguments and stdin not a terminal, bcome runs one command per line and exits with the last non-zero status seen — `src/bcome/cli.py:151-160`; `guide/01-setup.md:119-123`. `k` or `helm` with no arguments reads its lines the same way — `src/bcome/toolshell.py:201-206`.
- Exit codes: 0 success; 1 for any bcome error (including "Not confirmed") and configuration errors; 2 for bad global options or bad `guide` arguments; 130 on interrupt; for commands handed to kubectl or helm, that program's status (or the local pipeline's) — `src/bcome/cli.py:74-129,163-168`; `src/bcome/session.py:150-168,248`; `guide/06-commands.md:148`.
- Global options must come before the path or command (`bcome dev ls --debug` fails) — `src/bcome/cli.py:84-101`; `docs/status.md:44`.
- No completion script for the user's own shell — `docs/status.md:44`.
- `--debug` logs every kubectl and aws argv and exit code to stderr — `src/bcome/k8s/kubectl.py:310,327`; `src/bcome/cli.py:180-186`.
- Cost per call: about 0.5 to 1 s for each kubectl call (token from `aws eks get-token`), so each one-shot `bcome` invocation pays at least the context check plus one read — `docs/decisions.md:33`; [probe B] call log (each run: `config get-contexts`, then the bulk `get`).

### Inferences
- Because the confirmation prompt is written to stdout by `input` ([probe B]), a script that captures stdout of a confirmed change in a protected environment gets the prompt text mixed into it.

### Gaps
- None.

## 10. AWS integration

### Takeaway
For each environment bcome knows four AWS facts from `networks.yml` (EKS cluster name, region, 12-digit account id, optional CLI profile) and does three things with them: registers a kubeconfig context through `aws eks update-kubeconfig`, runs `aws sso login`, and lets plugins run the aws CLI with that region and profile. No built-in command reads any AWS resource.

### Cited Findings
- Fields: `cluster_name`, `region` (or `default_region` from settings), `account_id` (must be 12 digits), `profile` (optional) — `src/bcome/config.py:47-58,145-171`. Only the type `eks-k8s-cluster` is accepted for clusters — `src/bcome/config.py:139-143`.
- Registration, once per process and cluster when the context is missing from bcome's kubeconfig: `aws eks update-kubeconfig --name <cluster_name> --region <region> --kubeconfig <file> --alias bcome-<account_id>-<cluster_name> [--profile <profile>]` — `src/bcome/k8s/kubectl.py:291-307`.
- Tokens: kubectl obtains them through the `aws eks get-token` exec plugin that this writes; bcome never handles a token — `docs/decisions.md:36-38`; `guide/01-setup.md:88-97`.
- `login`: `aws sso login --profile <p>`, where `<p>` is found by following `source_profile` in the AWS config to the profile holding SSO settings; needs `profile` to be set — `src/bcome/k8s/kubectl.py:45-70,282-289`.
- Expired or missing credentials are recognised from kubectl/aws stderr and get the hint "Run 'login' (aws sso login --profile …)"; network failures get "Check your VPN or network" — `src/bcome/k8s/kubectl.py:34-42,73-87`. This applies to captured calls only — `docs/status.md:44`.
- `ctx.aws(args, parse=True)` for plugins: `<aws_bin> <args> [--output json] --region <region> [--profile <profile>]`, parsed JSON by default — `src/bcome/k8s/kubectl.py:222-227`; `src/bcome/plugins.py:276-284`. [probe A]: recorded call `['sts','get-caller-identity','--output','json']`.
- `ctx.cluster` exposes the entry to plugins — `src/bcome/plugins.py:218-223`.
- `account_id` is used for display (`ls /`, `ls / -o json`) and in the context alias only; no code compares it with the caller's actual AWS identity (grep for `account_id`, `get-caller-identity`, 3 Dec 2026) — `src/bcome/commands/builtin.py:190,205`; `src/bcome/k8s/kubectl.py:199`.
- `ClusterConfig.arn` is defined and not used anywhere else in `src/` (grep) — `src/bcome/config.py:56-58`.
- No boto3; every AWS call goes through the `aws` binary — `docs/decisions.md:28-34`; `pyproject.toml:10-15`.
- No built-in touches RDS, ECR, CloudWatch, load balancers, IAM or node groups: the built-in table has no such command — `src/bcome/commands/builtin.py:754-824`. The RDS command mentioned in the docs is a plugin in another project — `docs/status.md:39`; `docs/decisions.md:93`.
- GKE clusters are not supported — `docs/status.md:43`.

### Inferences
- None.

### Gaps
- None.

## 11. Configuration

### Takeaway
A project is a directory with `bcome/networks.yml` (required), one optional settings file, an optional views file and an optional plugins directory, all strictly validated at startup. Configuration is per project only; there is no per-user settings file, and presentation, kinds, health rules and command defaults are not configurable.

### Cited Findings
- Files: `bcome/networks.yml`; `bcome/bcome-eks.yml`, else `bcome/bcome.yml` (only one is read); `bcome/k8_hierarchy.yml`; `bcome/plugins/*.py` — `src/bcome/config.py:15-19,209-229`; `guide/02-project-layout.md:3-24`.
- Project root: `--root`, then `$BCOME_ROOT`, then the nearest parent containing `bcome/networks.yml` — `src/bcome/cli.py:132-140`; `src/bcome/config.py:97-104`.
- `networks.yml` collection keys: `type`, `description`. Cluster keys: `type`, `description`, `cluster_name`, `region`, `account_id`, `profile`, `protected`, `namespaces` — `src/bcome/config.py:24-28`.
- `namespaces:` is an allow-list of namespaces to show; without it every namespace the cluster returns is listed — `src/bcome/tree.py:131-136`; `guide/03-networks.md:53`.
- Settings keys: `kubeconfig` (default `~/.kube/bcome-eks`), `kubectl_bin`, `aws_bin`, `helm_bin`, `default_region`, `request_timeout` (default `15s`), `app_labels`, `protected` — `src/bcome/config.py:29-30,64-73,182-206`.
- Strict validation: unknown keys, wrong types and missing fields stop bcome with the file and key named — `src/bcome/config.py:125-180,187-204`; `docs/decisions.md:40-42`.
- Names: letters, digits, `-`, `_`, `.`; an environment may not be named like a command or `guide` — `src/bcome/config.py:21,126-127`; `src/bcome/cli.py:142-147`.
- A `kubernetes-subselect` type is rejected with a pointer to `namespaces:`; an `orchestration/` directory is ignored — `src/bcome/config.py:131-135`; `guide/02-project-layout.md:40-44`.
- The whole `bcome/` directory is meant to be committed; it holds no secrets — `guide/02-project-layout.md:34-36`.
- User-level paths the code uses: the kubeconfig, `~/.cache/bcome-eks/history` (and `kubectl-history`, `helm-history`), and `~/.aws/config` (read, for the SSO chain). Environment variables read: `BCOME_ROOT`, `AWS_CONFIG_FILE` — `src/bcome/config.py:66`; `src/bcome/shell.py:25,58-60`; `src/bcome/k8s/kubectl.py:51`; `src/bcome/cli.py:133` (grep for `Path.home`, `environ`, 3 Dec 2026).
- Not configurable, because no key exists for it (`src/bcome/config.py:24-30` are the complete key sets): colours and prompt (defined only in `src/bcome/ui/theme.py:9-70`), command aliases or macros, a default namespace, the built-in kind list, status and health rules, listing columns, the `logs` defaults (100 lines, 10 per pod, 20 pods: `src/bcome/commands/builtin.py:517,787`), the 90 s process timeout (`src/bcome/k8s/kubectl.py:32`), the 10 s tunnel wait (`src/bcome/portforward.py:11`).
- One error hint names the wrong file: a missing binary says "set kubectl_bin / aws_bin in bcome/bcome.yml" although `bcome-eks.yml` takes precedence — `src/bcome/k8s/kubectl.py:318-321` against `src/bcome/config.py:213-216`.

### Inferences
- None.

### Gaps
- None.

## 12. Known open work and decisions that bear on gaps

### Takeaway
The project's own status file already lists several absences as open or undecided (plugin capability check, `events --name`, all-pod logs on a workload, `-o json` beyond `ls`, multi-container `run`, context export, cross-environment comparison, an in-process client), and its decisions explain three structural choices that shape what the tool can do: everything goes through the kubectl and aws binaries, views only draw, and plugins are project-owned commands against a small public API.

### Cited Findings

State of the project
- Tests: 722 pass ([test run], matching `docs/status.md:8`); coverage reported there as 96.8% with an 85% gate — `docs/status.md:8`; `pyproject.toml:38`.
- Version `0.2.0.dev0`, never bumped — `docs/status.md:9`. No PyPI release; users install from GitHub or a clone — `docs/development.md:80-86`.
- The 2 December work is on this unmerged, unpushed branch — `docs/status.md:7`.
- Verified on a real (dev) cluster: `ls`, `tree`, `help`, `view`, `describe`, `cd` into a container, `logs` following a live pod, Tab completion, and plugin use (api listings, rds discovery, token, a psql session) — `docs/status.md:23-28`. Proven only with fakes: `shell`, `exec`, `tunnel`, `restart`, `scale`, `trigger`, anything on uat or prod, and everything from 2 December — `docs/status.md:30-32`.

Open work table (`docs/status.md:36-46`)

| Item | Note in the file | Line |
|---|---|---|
| Plugin capability check | A plugin needing a newer bcome fails with `Internal error: AttributeError`; wants a supported way to declare needs and fail at load time | 38 |
| pgpass for any database | A change in the main user's RDS plugin, not in the tool | 39 |
| `events --name` | Events for something that no longer exists | 40 |
| First run on dev | Everything from 2 December is unproven on a real cluster; lists what to try, including how 20 concurrent `aws eks get-token` calls behave | 41 |
| `logs` on a workload shows one pod | Decide whether workloads should show every pod | 42 |
| Not yet decided | See section 13 | 43 |
| From the UX review | `-o json` beyond `ls` (`events`, `env`, `view`); `events -w` means warnings where kubectl's means watch; global options only before the path; white keys vanish on a light terminal; no completion script for the user's shell; kubectl failures on the terminal get no hint | 44 |
| Phase 3 | In-process client for reads (removing the ~0.5–1 s token delay per call); `bcome ctx`; optional Textual full-screen browse mode; optional cross-environment comparisons | 45 |
| Release hygiene | Version bumps, changelog, tags | 46 |

Decisions that bear on what the tool can and cannot do (`docs/decisions.md`)
- D2 (16-18): one path per thing; views are only for drawing, never a mode.
- D3 (20-22): one command table for shell, CLI, help and completion, so both behave identically.
- D5 (28-34): kubectl and the aws CLI, no client libraries; cost about 0.5–1 s per kubectl call, mitigated by one bulk load per namespace and caching.
- D6 (36-38): no token in argv or on disk; own kubeconfig.
- D10 (52-54) and D22 (108-110): protected environments; kubectl changes confirmed by verb list.
- D11 (56-61): plugins are project-owned, scoped by selector, cannot shadow a built-in, and use the public API only.
- D13 (67-69): apps are the place "where service-level plugin commands naturally attach".
- D17 (83-85): `logs` follows only at a terminal and picks the app container.
- D21 (99-106) and D24 (116-122): the tool shells; scope stops at the namespace by decision; Helm chart and repository orchestration not built in ("Projects that want it can write a plugin").
- D25 (124-131): multi-pod `logs` is one kubectl process per pod, limit 20.
- D26 (133-137): the cache is dropped, not refreshed, after a change.
- The guide is tested against the code: every built-in command, setting, cluster field, retrieval type and `ctx` member must be documented, and the guide's "where" for each command must agree with `help` — `tests/test_guide.py:137-175`; `docs/decisions.md:71-73`.

Places where documents and code differ (all found in this reading)
- Confirmation without a terminal: documents say it always cancels; piped input carrying the name confirms (section 8).
- `events` on an app: listed as a place it applies; the call is the whole namespace's events (section 2).
- `tree` at a cluster: lists namespaces only, whatever `--depth`; the guide says "draw everything below a path" (`guide/06-commands.md:14`; section 2).
- `default_view`: accepted and marked in the list, never drawn by default (section 4).
- `go`: leaves are excluded, which the guide does not say (section 1).
- The missing-binary hint names `bcome/bcome.yml` (section 11).

### Inferences
- A user who installs with the documented `pipx install "git+ssh://…/bcome-k8s.git"` gets the default branch; since the 2 December work is recorded as unmerged (`docs/status.md:7`), such an install would lack `helm`, the Helm shell, multi-pod `logs`, `decode`, the stderr split and `--help` on every command. Not verified against the remote.

### Gaps
- Whether the branch has been pushed or merged since `docs/status.md` was written (2 December 2026) was not checked; no remote was contacted.

## 13. For reference only: capabilities recorded as not yet decided

### Takeaway
`docs/status.md` records five capabilities as still missing and undecided after 2 December 2026.

### Cited Findings
- "running a command in every container of a selection (`run` / `interactive`)" — `docs/status.md:43`.
- "`pathways` as a built-in" — `docs/status.md:43`.
- "context export (already planned as `bcome ctx`)" — `docs/status.md:43`; also `docs/status.md:45`.
- "GKE clusters" — `docs/status.md:43`.
- "Helm chart and repository orchestration from metadata" — `docs/status.md:43`; decision not to build it in — `docs/decisions.md:122`.
- Recorded elsewhere in the docs as deliberately left out, not as missing: label groups that injected a selector into kubectl lines by regular expression (`docs/decisions.md:103`); a fixed list of bcome commands passed through the kubectl shell (`tree`, `routes`), replaced by the backslash prefix (`docs/decisions.md:104`); the `orchestration/` directory and the `kubernetes-subselect` node type (`guide/02-project-layout.md:40-44`; `src/bcome/config.py:131-135`).

### Inferences
- None.

### Gaps
- This list is only what the repository's own documents say.
