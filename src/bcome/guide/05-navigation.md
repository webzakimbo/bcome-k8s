# Navigation

## Paths

Everything in bcome has exactly one address, built like a file path:

```text
/prod/store/deploy/catalog-api/catalog-api-7d9f-x2k4/app
 │    │      │      │         │                   └ container
 │    │      │      │         └ a pod of that deployment
 │    │      │      └ a deployment
 │    │      └ the kind: deploy, po, svc, … or app
 │    └ a namespace
 └ an environment from networks.yml
```

| You type | Means |
|---|---|
| `cd store` | relative to where you are |
| `cd /prod/store` | from the top |
| `cd ..` | up one level |
| `cd -` | back to where you were before |
| `cd` or `cd /` | to the top |
| `store/deploy` | typing a path on its own (with no command) goes there |

Every command that takes `[PATH]` works on where you are by default, or on any path you give it: `logs po/catalog-api-7d9f-x2k4 -f` from the namespace, or `bcome logs /prod/store/po/catalog-api-7d9f-x2k4` from your own shell.

## Levels

| Level | `ls` shows |
|---|---|
| `/` | environments: cluster, account, region, protected |
| a collection | the environments in it |
| a cluster | namespaces with status and age |
| a namespace | `app`, `view` (with a views file) and each kind that has resources, with counts and health (`3 ok · 1 bad`) |
| `view` | the views of `k8_hierarchy.yml`; below each, its items. See [Views](07-views.md) |
| a kind (`deploy`) | its resources: name, status, age, and a kind-specific detail (image, ports, restarts, …) |
| a resource | its status, then its related resources (below) |
| a container | image, status, restarts, ports, number of environment variables |

## Kinds

Kinds use kubectl short names. The full name, singular and plural all work too: `po`, `pod`, `pods` and `Pod` go to the same place.

| Segment | Kind | Segment | Kind |
|---|---|---|---|
| `po` | Pod | `job` | Job |
| `deploy` | Deployment | `cj` | CronJob |
| `sts` | StatefulSet | `hpa` | HorizontalPodAutoscaler |
| `ds` | DaemonSet | `pvc` | PersistentVolumeClaim |
| `svc` | Service | `cm` | ConfigMap |
| `ing` | Ingress | `secret` | Secret |

All of these except secrets are loaded together in one call the first time you open a namespace. Secrets and custom resources are fetched only when you go to them. Any kind the cluster knows works: `cd kongplugin` or `ls meshtimeout`.

## Related resources

Below a resource are the things it controls or routes to, so you can keep going down:

| From | Below it |
|---|---|
| Deployment, StatefulSet, DaemonSet | the pods its selector matches |
| Service | the pods its selector matches |
| Pod | its containers (init containers too) |
| CronJob | the Jobs it created |
| Job | its pods |
| Ingress | the services it routes to |
| HorizontalPodAutoscaler | the workload it scales |

ConfigMaps, Secrets and PVCs have nothing below them. You can still `cd` to them, or to a container, to run commands there without giving a path: `cd po/catalog-api-7d9f-x2k4/app`, then `logs -f` or `shell`.

## Apps

`app` in a namespace groups resources by application, so one place shows everything about a service:

```text
prod store ❯ ls app
    APP          MEMBERS                           HEALTH
    catalog-api    3 po · 1 deploy · 1 svc · 1 hpa   3 ok
    payments     2 po · 1 sts · 1 svc · 1 ing      1 ok · 1 bad
prod store ❯ cd app/catalog-api
prod store app/catalog-api ❯ ls          # every member in one table
prod store app/catalog-api ❯ cd deploy/catalog-api
```

How membership is decided:

1. A resource whose labels (or pod template labels) contain one of `app_labels` belongs to the app named by that label's value. The first key that is present wins.
2. Deployments, StatefulSets, DaemonSets and Services without such a label join the app of the pods they select.
3. Ingresses join the app of a service they route to; autoscalers join the app of the workload they scale.

Change the label keys with `app_labels` in [settings](04-settings.md).

## Health

Statuses are coloured by health: green is fine, yellow is degraded (not all replicas ready, pending, restarting, or a rollout stuck past its progress deadline while the old replicas still serve, shown as `3/3 stalled`), red is broken (CrashLoopBackOff, image pull errors, failed jobs, no ready replicas, a deployment that can't create pods). Grey has no health to judge (completed pods, suspended CronJobs, services).

## Finding things: `go`

`go` jumps by part of a name:

```text
bcome ❯ go pro                 # → /prod
prod ❯ go order                # → /prod/store, or app/catalog-api once store is open
```

It searches environments, the namespaces of the cluster you are in, and the contents of the namespace you are in plus any namespace you have already opened. The only calls it may make are loading the current cluster's namespace list and the current namespace, if they aren't loaded yet. When names tie, an app wins over its deployment, which wins over a service, which wins over pods. If the match is still ambiguous you get a numbered list to choose from. Include a `/` to match against whole paths: `go svc/order`.

## Drawing what is below: `tree`

`tree` draws a place and what is below it, three levels deep unless you pass `--depth`. A namespace has many ways in (`app`, every kind, `view`), so `tree` draws one hierarchy for it rather than all of them: the project's `default_view`, or else its workloads with their pods and containers, cronjobs with their jobs, and anything nothing else owns. `tree --view NAME` uses another view for that drawing, for one namespace or, from a cluster or `/`, for every namespace. Every row is a path you can go to. From `/` or a cluster, `tree` goes down through every environment and namespace, loading them in parallel; `namespaces:` in `networks.yml` limits which namespaces an environment has.

## Working on several places at once

`workon PATHS...` selects places, in one namespace or across environments, and commands given no path then act on all of them: `describe` each in turn, `logs` of all their pods together, `restart` with production confirmed and run last. See [Working on a selection](06-commands.md#working-on-a-selection).

## The shell

- **Tab** completes commands, paths, view names, options, option values (`-c` offers the target's containers, `-o` its formats) and plugin arguments. Beside each choice the menu says what it is: a command's summary, a kind, a resource's status.
- **↑ / Ctrl-R** search history, kept in `~/.cache/bcome-eks/history`, a file only you can read.
- **The prompt** shows the environment (red ⚠ when protected), the path inside it, how many places are selected with `workon`, and ✗ when the last command failed: `prod ⚠ store/deploy [3 selected] ✗ ❯`.
- **The bottom bar** shows what kind of thing you are on.
- **Ctrl-C** clears the line or stops a running `logs -f`; **Ctrl-D** or `exit` leaves, closing any tunnels bcome holds (`tunnels` lists them).
- **`k`** opens a kubectl shell scoped to the cluster and namespace you are in, and **`helm`** a Helm shell. See [Commands](06-commands.md#the-kubectl-shell).
- **While bcome waits** for kubectl or aws, a spinner names the call (`dev · kubectl get namespaces`) and disappears when the answer arrives.

## Freshness

Data is cached from the moment it is first loaded. `reload` fetches it again for where you are (or for a path you give it). If what you were looking at no longer exists, bcome moves you to the nearest level that still does.

After a command of yours changes something (`restart`, `scale`, `trigger`, a kubectl or helm command that changes the cluster, a plugin command that writes), bcome forgets what it had cached for that namespace. Nothing is fetched at that moment; the next command that looks reads it fresh. Changes made by anyone else still need `reload`.
