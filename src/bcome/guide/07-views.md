# Views

A view is a named tree you define in `bcome/k8_hierarchy.yml`, for questions the built-in navigation doesn't answer directly: which pods sit behind each ingress path, which policies apply to each mesh service, which plugins each Kong consumer has.

Every view is a place in each namespace, under `view`. Its items are places too: resources you can run commands on, containers, and the abstract pieces between them (ports, rules, paths), so you can walk a view, select from it and act on what you find.

```text
prod store ❯ ls view                                  # the views, and which is the default
prod store ❯ tree view/paths                          # draw one
prod store ❯ cd view/paths/public/rule-1/path-1/catalog-api
prod store view/…/catalog-api ❯ logs                  # every pod behind that ingress path
prod store ❯ workon view/services/*/http/*            # the pods behind every service's http port
prod store [4 selected] ❯ describe
```

- **Resource items** (a service, a pod, a KongConsumer) are the objects themselves: `describe`, `yaml`, `logs`, `shell`, `restart` and the rest work on them as anywhere else.
- **Containers** below a pod are containers: `logs`, `shell` and `exec` work on them.
- **Abstract items** (a port, a rule, a path) have no object of their own. `ls` lists what is below them, `logs` follows every pod below them, and commands that need one object say they don't apply.
- **Names:** items are named after their object, or the `name` in their data. Items without a name are numbered by their label: `rule-1`, `path-2`.
- **`tree`** at a namespace draws the view named by `default_view`. Without one (or without a views file) it draws the namespace's workloads. `tree --view NAME` draws another view instead, for one namespace or, from a cluster or `/`, for each of them: `tree /prod --view certs`.
- **Freshness:** a view is built from the namespace's cached data, so it changes when the namespace is reloaded.

## A view file

```yaml
# bcome/k8_hierarchy.yml
default_view: paths      # what `tree` draws for a namespace

# Top-level mappings that aren't views are allowed: use them as YAML anchors.
pods_by_selector: &pods_by_selector
  resource: pod
  retrieval:
    type: by_selector

views:
  - name: paths
    description: Ingress → host → path → service → pods
    tree:
      - resource: ingress
      - abstract: rule
        decorators:
          - name: host
            json_path: host
        retrieval:
          type: json_path
          paths: [spec.rules]
      - abstract: path
        decorators:
          - name: path
            json_path: path
        retrieval:
          type: json_path
          paths: [http.paths]
      - resource: service
        retrieval:
          type: by_reference
          reference: backend.service.name
      - *pods_by_selector

  - name: jobs
    description: CronJobs → Jobs → pods
    tree:
      - resource: cronjob
      - resource: job
        retrieval:
          type: by_owner_reference
      - resource: pod
        retrieval:
          type: by_owner_reference
```

## How a tree is read

`tree` is a list. Each entry is one level, and each level's items are found from the item above it:

1. The **first** entry is a `resource:` with no `retrieval`: every resource of that kind in the namespace.
2. Every **later** entry needs a `retrieval:` that says how to find its items from the parent item.

## Entry fields

| Field | Meaning |
|---|---|
| `resource` | a Kubernetes kind (`pod`, `service`, `KongConsumer`, …; any spelling kubectl accepts). Also the label shown in the tree |
| `abstract` | instead of `resource`: a label for pieces of the parent object (ports, rules, paths). Only works with `json_path` |
| `resources` | with `resource`, a list of kinds to search together; `resource` is then only the label. Used with `by_reverse_reference` |
| `decorators` | list of `{name, json_path}`: values from the item shown next to it, e.g. `image: repo/app:1.2` |
| `retrieval` | how to find this level's items from the parent; see below |

Each entry has exactly one of `resource` or `abstract`.

## Retrieval types

| `type` | Required keys | Finds |
|---|---|---|
| `json_path` | `paths` | the values at these JSONPaths inside the parent, e.g. `spec.ports`. Optional `mergePaths` merges data in by position (container status into container spec), `cherryPick` copies parent values onto each item: `[{key: selector, path: spec.selector}]`. A `klass` key is accepted and ignored |
| `by_selector` | — | resources whose labels match the parent's `spec.selector` (or a cherry-picked `selector`) |
| `by_owner_reference` | — | resources whose `ownerReferences` name the parent |
| `by_reference` | `reference` | resources named by the values at a JSONPath in the parent. Every match counts: `$.spec.credentials[*]` finds each credential |
| `by_annotation_names` | `annotation` | resources named in a comma-separated annotation of the parent, e.g. `konghq.com/plugins` |
| `by_label` | `label`, `parent_path` | resources whose `label` equals the parent's value at `parent_path` |
| `by_reverse_reference` | `match_path`, `parent_path` | resources whose value at `match_path` equals the parent's value at `parent_path`: things that point at the parent |

A reverse-reference example, listing every mesh policy aimed at each service:

```yaml
# bcome/k8_hierarchy.yml
views:
  - name: mesh
    description: Mesh services and the policies that target them
    tree:
      - resource: MeshService
      - resource: policy
        resources: [MeshTimeout, MeshRetry, MeshCircuitBreaker]
        retrieval:
          type: by_reverse_reference
          match_path: $.spec.targetRef.name
          parent_path: $.metadata.name
```

## JSONPath

Paths use [jsonpath-ng](https://github.com/h2non/jsonpath-ng) syntax; a leading `$.` is optional. Quote keys with dots or slashes: `metadata.annotations.'cert-manager.io/certificate-name'`. Every path is checked when bcome starts, so a broken one is reported straight away.

## Validation

Unknown keys, missing required keys, an unknown `type`, a duplicate view name, or a `default_view` that doesn't exist all stop bcome at startup with the file, view and entry number. Custom resource kinds that the cluster doesn't have simply show nothing.
