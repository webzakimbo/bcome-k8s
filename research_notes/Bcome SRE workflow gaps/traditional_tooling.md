# Traditional Kubernetes operator tooling: what it makes easy for an SRE and where it stops (as of 3 December 2026)

Reading conventions used throughout these notes:

- Versions and dates were checked on 2026-12-03 against GitHub release feeds, the krew-index manifests and the official docs. "Latest release" means the newest entry in the project's GitHub release feed on that day.
- "One step" means one command or one keypress sequence once the person already knows the names involved. "A few steps" means two to four commands with a name or revision copied between them. "Many steps" means more than that, with context assembled by hand.
- The "effort" and "what is left to the person" judgements are my reading of the cited command syntax. They are not statements made by the sources. Where a detail comes from prior knowledge and was not re-read in this session, it is marked "(recalled)".
- No features are proposed for bcome. Where a bcome built-in is mentioned, it is only to mark that an existing tool already does the same thing in one step.

## 1. kubectl itself (current release)

### Takeaway
kubectl v1.37 already covers almost every single-object operation in one command, including multi-pod logs (`--all-pods`, `-l`), ephemeral debug containers, rollback, event filtering, waiting on conditions and RBAC checks. It stops at anything that spans namespaces for logs, spans contexts, follows relationships between objects, groups objects into an "application", or protects a person from acting on the wrong cluster. It also leaves every name, label and revision number for the person to supply.

### Cited Findings

Release state
- The kubectl reference pages document v1.37; their last commit is "Update the kubectl reference for v1.37". — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- Kubernetes v1.37 was released on 26 August 2026. v1.38 is scheduled for 16 December 2026, so v1.37 is the current release at the time of writing. — [v1.37 release blog](https://kubernetes.io/blog/2026/08/26/kubernetes-v1-37-release/); [v1.38 sneak peek](https://kubernetes.io/blog/2026/11/23/kubernetes-v1-38-sneak-peek/)
- The v1.38 sneak peek says the `KUBECTL_PORT_FORWARD_WEBSOCKETS` opt-out variables are to be removed in v1.38, after which kubectl tries WebSockets first for port forwarding. This comes from a search summary of the page and is preview material. — [v1.38 sneak peek](https://kubernetes.io/blog/2026/11/23/kubernetes-v1-38-sneak-peek/)

Logs
- `kubectl logs deployment/nginx --all-pods=true` returns logs from all pods of a deployment. `--all-pods` is described as "Get logs from all pod(s). Sets prefix to true." — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- `kubectl logs -f -l app=nginx --all-containers=true` streams all containers of all pods matching a label. — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- With a selector, `--max-log-requests` defaults to 5 concurrent streams and `--tail` defaults to 10 lines (it is -1, all lines, without a selector). — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- Without `--all-pods`, a workload reference picks one pod: "Return snapshot logs from first container of a job named hello" (`kubectl logs job/hello`). — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- Other one-flag capabilities: `-p/--previous` (crashed container), `--since`, `--since-time`, `--timestamps`, `--prefix`, `--ignore-errors`, `--limit-bytes`. — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)
- The flag list of `kubectl logs` contains no `--all-namespaces` option; namespace and context are the inherited single-value `-n` and `--context`. — [kubectl logs reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/)

Debug
- `kubectl debug` does three things: adds an ephemeral container to a running pod, creates a modified copy of a pod (`--copy-to`, `--set-image`, `--share-processes`), or creates a pod in a node's host namespaces with the node filesystem at `/host` (`kubectl debug node/mynode -it --image=busybox`). — [kubectl debug reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_debug/)
- Ephemeral containers are "Stable since Kubernetes v1.25". They exist for cases where "`kubectl exec` is insufficient because a container has crashed or a container image doesn't include debugging utilities, such as with distroless images." — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Profiles: `--profile` takes `general`, `baseline`, `restricted`, `netadmin` or `sysadmin`. The v1.37 reference says "Defaults to "general"". — [kubectl debug reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_debug/); the task page still says "If you don't specify `--profile`, the `legacy` profile is used by default, but it is planned to be deprecated" — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/). The two pages conflict; the generated v1.37 reference is the more current one.
- Custom profiles (`--custom=file.yaml`, a partial container spec) are "Stable since Kubernetes v1.32". Limit: "Custom profile only supports the modification of the container spec, but modifications to `name`, `image`, `command`, `lifecycle` and `volumeDevices` fields of the container spec are not allowed. It does not support the modification of the Pod spec." — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- RBAC limit: the `pods/ephemeralcontainers` subresource is "intentionally not part of the default `admin` and `edit` user-facing ClusterRoles", and "Just being authorized to **patch** a Pod does not allow users to add ephemeral containers to that Pod." — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- `--target` "must be supported by the Container Runtime. When not supported, the Ephemeral Container may not be started, or it may be started with an isolated process namespace". — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Node debug pods are not privileged by default: "reading some process information may fail, and `chroot /host` may fail"; `--profile=sysadmin` is needed for a privileged pod. — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Cleanup is manual. The task page tells the reader to delete each debug copy and node debugger pod by name (for example `kubectl delete pod node-debugger-mynode-pdx84`). — [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)

Rollouts
- `kubectl rollout status deployment/abc` watches the latest rollout until done. — [rollout status](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_status/)
- `kubectl rollout history deployment/abc` lists revisions; `--revision=3` shows one revision's detail. — [rollout history](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_history/)
- `kubectl rollout undo deployment/abc` rolls back to the previous revision; `--to-revision=3` picks one; `--dry-run=server` previews. — [rollout undo](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_undo/)
- `kubectl rollout restart deployment/nginx` restarts one workload; `kubectl rollout restart deployment -n test-namespace` restarts every deployment in a namespace. — [rollout restart](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_restart/)

Observation
- `kubectl top pod POD_NAME --containers` and `kubectl top pod -l name=myLabel` show current CPU and memory. "Due to the metrics pipeline delay, they may be unavailable for a few minutes since pod creation." — [kubectl top pod](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_top/kubectl_top_pod/)
- `kubectl events --for pod/web-pod-13je7 --watch` lists and then follows events for one object; `--types=Warning` filters; `--all-namespaces` spans namespaces. — [kubectl events](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_events/)
- `kubectl get` supports `-A/--all-namespaces`, `--watch-only`, `--output-watch-events`, `--subresource status`, `--sort-by` and `--field-selector`. On field selectors: "The server only supports a limited number of field queries per type." — [kubectl get](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/)
- `kubectl wait` takes `--for=create`, `--for=delete`, `--for=condition=Ready` and `--for=jsonpath='{.status.phase}'=Running`, with `--timeout`. Waiting for "Ready OR failed" needs a shell `until` loop, which the reference itself shows. — [kubectl wait](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_wait/)
- `kubectl explain pods.spec.containers`, `--recursive` and `--recursive --max-depth=2` document any field from the server's OpenAPI schema. — [kubectl explain](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_explain/)

Change preview and access
- `kubectl diff -f FILENAME` compares live state with what would be applied. It needs a manifest file or stdin. Exit status 0 means no difference, 1 means differences. `KUBECTL_EXTERNAL_DIFF` selects the diff program. — [kubectl diff](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_diff/)
- `kubectl auth can-i create pods --all-namespaces`, `kubectl auth can-i get pods --subresource=log`, and `kubectl auth can-i list pods --as=system:serviceaccount:dev:foo -n prod` (requires impersonation rights) answer single permission questions. — [auth can-i](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_auth/kubectl_auth_can-i/)
- `kubectl auth whoami` shows the current user's attributes; the v1.37 synopsis still reads "Experimental: Check who you are and your attributes (groups, extra)." — [auth whoami](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_auth/kubectl_auth_whoami/)

Port-forward and copy
- `kubectl port-forward service/myservice 8443:https` or `deployment/mydeployment 5000 6000` works in one command, but "If there are multiple pods matching the criteria, a pod will be selected automatically. The forwarding session ends when the selected pod terminates, and a rerun of the command is needed to resume forwarding." — [kubectl port-forward](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_port-forward/)
- `kubectl cp <ns>/<pod>:/tmp/foo /tmp/bar` "Requires that the 'tar' binary is present in your container image. If 'tar' is not present, 'kubectl cp' will fail." — [kubectl cp](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_cp/)

Safety built into kubectl
- `kubectl delete pods --all --interactive` deletes "only when user confirms". It is opt-in per command. — [kubectl delete](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_delete/)
- kuberc (user preferences file, "Beta since Kubernetes v1.34") can make that the default: a `defaults` entry for `delete` with `interactive: "true"` means "`kubectl delete pod/test-pod` will default to prompting for confirmation", and `--interactive=false` bypasses it. — [kuberc](https://kubernetes.io/docs/reference/kubectl/kuberc/)
- kuberc also defines aliases (`name`, `command`, `options`, `prependArgs`, `appendArgs`). "Alias name must not collide with the built-in commands." The file "does **not** contain cluster details, usernames or passwords." — [kuberc](https://kubernetes.io/docs/reference/kubectl/kuberc/)

### Inferences
- Already one step in kubectl, given the names: logs for a pod or for all pods of a workload, shell and exec (`kubectl exec -it deploy/x -- sh`, recalled), port-forward, restart, scale (`kubectl scale`, recalled), rollback, event filtering, current usage, permission check.
- What stays awkward, derived from the syntax above:
  - Names and labels. Every command needs a pod name, workload name or label selector. kubectl has no notion of an "application" beyond whatever label convention a team has adopted, so the person must know that convention.
  - Cross-namespace. `get`, `events` and `top` accept `-A`; `logs`, `exec`, `port-forward` and `rollout` do not.
  - Cross-context. Each invocation targets one context (`--context`). Asking the same question of several clusters needs a loop or a plugin (section 2).
  - Relationships. `kubectl get` returns flat lists. Going from Deployment to ReplicaSet to Pod to Node, or from a ConfigMap to its consumers, means reading `describe` output or `ownerReferences` and copying names.
  - Selector logs are a snapshot of membership. The reference describes no discovery of pods created after the command starts, whereas stern states it explicitly (section 5). The 5-stream and 10-line defaults also surprise people on larger workloads.
  - Rollback is a few steps: `rollout history`, read the revision, `rollout undo --to-revision`. Revisions carry no description unless a change-cause annotation was set (recalled).
  - Safety. Nothing in kubectl ties behaviour to a context. kuberc defaults are global to the user, not per cluster, as far as the documented schema shows. There is no documented confirmation that requires typing the target's name.
  - `kubectl top` shows the present only. History is a hand-off to Prometheus or Grafana.
- Custom columns (`-o custom-columns=...`) and JSONPath (`-o jsonpath=...`) make any field printable in one command, but the expression must be written or remembered each time, and kubectl's JSONPath does not support regular expressions (recalled from the JSONPath reference). Teams usually wrap these in aliases or functions (section 9).

### Gaps
- I did not re-read the JSONPath, custom-columns, `kubectl scale`, `kubectl exec`, `kubectl top` (parent page: Metrics Server requirement) or `kubectl completion` pages in this session. Statements about them are marked recalled. The pages exist: [JSONPath](https://kubernetes.io/docs/reference/kubectl/jsonpath/), [quick reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/).
- I could not confirm in which release `kubectl logs --all-pods` first appeared. It is present in the v1.37 reference.
- The kuberc page was truncated before the "suggested defaults" and "disable kuberc" sections, so I could not confirm whether any per-context scoping exists. The visible schema shows none.
- The final v1.38 changelog is not published yet, so any v1.38 kubectl change is unverified.

## 2. kubectl plugins via krew

### Takeaway
Krew's index holds 435 plugin manifests and covers most "one awkward question" cases in a single command: object trees, RBAC reverse lookups, capacity, decoded secrets, node shells, multi-context fan-out. Each plugin is an independent binary with its own flags and release cadence, and several widely cited ones have not had a release in two to four years.

### Cited Findings

Index and distribution
- The krew-index `plugins` directory listed 435 manifest files on 2026-12-03 (counted through the GitHub API). — [krew-index plugins](https://github.com/kubernetes-sigs/krew-index/tree/master/plugins)
- Krew's latest release is v0.5.0 (2026-02-26). — [krew releases](https://github.com/kubernetes-sigs/krew/releases)
- "Kubectl plugins available via the Krew plugin index are not audited for security. You should install and run third-party plugins at your own risk, since they are arbitrary programs running on your machine." — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)

Plugin by plugin (description text and version are from each plugin's krew-index manifest; release dates and star counts from GitHub on 2026-12-03)

| Plugin (krew name) | What one command answers | Index version; upstream state | Source |
|---|---|---|---|
| `stern` | "Multi pod and container log tailing" | v1.35.0, released 2026-10-22; about 4.9k stars; active | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/stern.yaml), [repo](https://github.com/stern/stern) |
| `tail` (kail) | "Stream logs from multiple pods and containers using simple, dynamic source selection." | v0.17.4, released 2024-01-22; last push 2025-07 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/tail.yaml), [repo](https://github.com/boz/kail) |
| `tree` | "Show a tree of object hierarchies through ownerReferences" | v0.6.0, released 2026-03-24; about 3.5k stars | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/tree.yaml), [repo](https://github.com/ahmetb/kubectl-tree) |
| `lineage` | "Display all dependent resources or resource dependencies" | v0.5.0, released 2022-03-07; last push 2024-07 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/lineage.yaml), [repo](https://github.com/tohjustin/kube-lineage) |
| `get-all` (ketall) | "Like `kubectl get all` but **really** everything" | v1.4.3; now maintained under stackitcloud | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/get-all.yaml) |
| `neat` | "Remove clutter from Kubernetes manifests to make them more readable." | v2.0.4, released 2024-07-12 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/neat.yaml), [repo](https://github.com/itaysk/kubectl-neat) |
| `ctx`, `ns` | "Switch between contexts in your kubeconfig"; "Switch between Kubernetes namespaces" | v0.11.0, released 2026-03-27; about 20.2k stars | [ctx manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/ctx.yaml), [repo](https://github.com/ahmetb/kubectx) |
| `node-shell` | "Spawn a root shell on a node via kubectl" | v1.11.0, released 2024-11-25 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/node-shell.yaml), [repo](https://github.com/kvaps/kubectl-node-shell) |
| `view-secret` | "Decode Kubernetes secrets" | v0.17.0, released 2026-11-09 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/view-secret.yaml), [repo](https://github.com/elsesiy/kubectl-view-secret) |
| `resource-capacity` | "Provides an overview of resource requests, limits, and utilization" | v0.8.0, released 2024-02-21; about 2.7k stars | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/resource-capacity.yaml), [repo](https://github.com/robscott/kube-capacity) |
| `view-allocations` | "List allocations per resources, nodes, pods." | v3.2.0 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/view-allocations.yaml) |
| `ktop` | "A top tool to display workload metrics" | v0.8.0, released 2026-11-30 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/ktop.yaml), [repo](https://github.com/vladimirvivien/ktop) |
| `who-can` | Which subjects can perform a verb on a resource (reverse RBAC lookup) | v0.4.0, released 2022-02-15; last push 2024-07 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/who-can.yaml), [repo](https://github.com/aquasecurity/kubectl-who-can) |
| `access-matrix` (rakkess) | "Show an RBAC access matrix for server resources" | index v0.5.0; upstream v0.5.1 released 2022-11-18; last push 2023-04 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/access-matrix.yaml), [repo](https://github.com/corneliusweig/rakkess) |
| `rbac-tool`, `rolesum` | "Plugin to analyze RBAC permissions and generate policies"; "Summarize RBAC roles for subjects" | v1.20.0; v1.5.5 | [rbac-tool](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/rbac-tool.yaml), [rolesum](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/rolesum.yaml) |
| `images` | "Show container images used in the cluster." | v0.6.5, released 2026-03-19 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/images.yaml) |
| `outdated` | "Finds outdated container images running in a cluster" | v0.4.1, released 2021-04-09; stale | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/outdated.yaml), [repo](https://github.com/replicatedhq/outdated) |
| `df-pv` | "Show disk usage (like unix df) for persistent volumes" | v0.5.0, released 2026-08-13 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/df-pv.yaml) |
| `sniff` (ksniff) | "Start a remote packet capture on pods using tcpdump and wireshark" | v1.6.2, released 2022-02-14; last push 2024-08; stale | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/sniff.yaml), [repo](https://github.com/eldadru/ksniff) |
| `gadget` (Inspektor Gadget) | "Gadgets for debugging and introspecting apps" | v0.58.1, released 2026-11-26; active | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/gadget.yaml), [repo](https://github.com/inspektor-gadget/inspektor-gadget) |
| `foreach` | "Run kubectl commands against some/all contexts in parallel" | v0.3.0, released 2024-02-08; repo pushed 2026-11 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/foreach.yaml), [repo](https://github.com/ahmetb/kubectl-foreach) |
| `mc`, `allctx` | "Run kubectl commands against multiple clusters at once"; "Run commands on contexts in your kubeconfig" | v1.1.7; v1.3.0 | [mc](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/mc.yaml), [allctx](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/allctx.yaml) |
| `sick-pods`, `status`, `janitor` | "Find and debug Pods that are "Not Ready""; "Show status of Kubernetes resources at a glance."; "Lists objects in a problematic state" | v0.3.0; v0.7.29; v0.1.0 | [sick-pods](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/sick-pods.yaml), [status](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/status.yaml), [janitor](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/janitor.yaml) |
| `popeye` | "Scans your clusters for potential resource issues" | v0.22.1, released 2025-01-28 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/popeye.yaml), [repo](https://github.com/derailed/popeye) |
| `iexec`, `fuzzy` | "Interactive selection tool for `kubectl exec`"; "Fuzzy and partial string search for kubectl" | v1.19.14; v1.9.0 | [iexec](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/iexec.yaml), [fuzzy](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/fuzzy.yaml) |
| `history` | "List & diff revisions of workload resources" | v1.2.1 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/history.yaml) |
| `blame` | "Show who edited resource fields." | v0.1.1 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/blame.yaml) |
| `relay`, `multiforward` | "Drop-in "port-forward" replacement with UDP and hostname resolution."; "Port Forward to multiple Kubernetes Services" | v0.2.2; v0.0.5 | [relay](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/relay.yaml), [multiforward](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/multiforward.yaml) |
| `safe`, `prompt` | "Prompts before running edit commands"; "Prompts for user confirmation when executing commands in critical namespaces or clusters, i.e., production." | v0.0.5 (2026-07-02, 17 stars); v1.0.3-krew | [safe](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/safe.yaml), [prompt](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/prompt.yaml) |
| `ai` (kubectl-ai) | "AI-powered Kubernetes assistant" | v0.0.31, released 2026-03-27 | [manifest](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/ai.yaml) |
| Operator-specific: `cnpg`, `cert-manager`, `kyverno` | "Manage your CloudNativePG clusters"; "Manage cert-manager resources inside your cluster"; Kyverno CLI | v1.30.2; v2.1.0; v1.19.2 | [cnpg](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/cnpg.yaml), [cert-manager](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/cert-manager.yaml) |

- Not in the index under the names checked: `argo-rollouts`, `kubesafe`, `ktx`, `neat-diff`, `rollout-history` (each returned 404 for `plugins/<name>.yaml`). — [krew-index plugins](https://github.com/kubernetes-sigs/krew-index/tree/master/plugins)

### Inferences
- For the questions kubectl leaves awkward in section 1, a plugin gives a one-command answer for each: relationships (`tree`, `lineage`), "everything in a namespace" (`get-all`), cross-context fan-out (`foreach`, `mc`, `allctx`), reverse RBAC (`who-can`, `access-matrix`), decoded secrets (`view-secret`), node shell (`node-shell`), unhealthy pods (`sick-pods`, `status`).
- The cost is on the person and the team: each plugin has to be installed on every workstation, has its own flag conventions, and prints text that is not connected to the next command. The output of `tree` does not become the input of `logs`; names are still copied.
- `tree` follows `ownerReferences` only, per its own description. Relationships expressed by label selectors or references (Service to Pods, Pod to ConfigMap, Ingress to Service) are outside that description.
- Maintenance risk is real for the RBAC and capture plugins: `who-can` (last release 2022), `access-matrix` (2022), `lineage` (2022), `sniff` (2022) and `outdated` (2021) still install from the index but have had no release for years.
- Operator-specific plugins (`cnpg`, `cert-manager`) show the established pattern for domain tooling in this ecosystem: one compiled CLI per operator, written and released by that operator's maintainers.

### Gaps
- The krew website's plugin table renders with JavaScript and could not be read, so download counts and star rankings from krew itself are missing. Star counts above are from GitHub.
- I did not read each plugin's README or issue tracker for stated limitations; the table relies on manifest descriptions and release dates.
- The `who-can` and `deprecations` manifests use multi-line descriptions that my extraction did not capture; the `who-can` wording above is my summary.

## 3. k9s (current release)

### Takeaway
k9s v0.51.0 turns most single-object operations into one keypress on a selected row and adds relationship and health views (XRay, Pulses, Popeye), read-only mode and per-context configuration. Its extension model is a YAML binding from a key to an external command, with environment variables for the selected row and, since v0.51.0, up to five typed input prompts. A plugin cannot hold logic, add a resource type, or be scoped below "resource kind within a context".

### Cited Findings

Release state
- Latest release is v0.51.0. The releases page shows 6 June 2026; the release feed timestamp is 2026-06-09. The repository has about 35.2k stars and was pushed on 2026-12-01. — [k9s releases](https://github.com/derailed/k9s/releases); [k9s repo](https://github.com/derailed/k9s)
- v0.51.0 added plugin input fields, made plugins with inputs default to confirm, added a PVC-resize plugin and a custom resource jump, fixed XRay to respect read-only mode, and raised the default client QPS from 5 to 50. — [k9s releases](https://github.com/derailed/k9s/releases)
- v0.50.18 (11 January 2026) added copying multiple selected resource names, Flux reconcile and Argo Workflows plugins, HPA scaling, starting without a valid context, and sorting on all columns. v0.50.16 (October 2025) added `w` to "warp" to all resources of the selected type in the selected resource's namespace. — [k9s releases](https://github.com/derailed/k9s/releases)

Navigation and filtering (all from the README)
- `:pod`, `:pod ns-x`, `:pod /fred` (filtered), `:pod app=fred,env=dev` (by label), `:pod @ctx1` (in another context; this switches the current context), `:ctx`, `:ns`, `-` for the previous command, `[` and `]` for history. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Filters: `/filter` (regex), `/! filter` (inverse), `/-l label-selector`, `/-f filter` (fuzzy). — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- `shift-j` jumps to the owner of the selected resource; `u` shows "UsedBy" for ServiceAccounts, PVCs, Secrets and ConfigMaps; `ctrl-z` toggles a faults-only display. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)

Views for triage
- `:xray RESOURCE [NAMESPACE]` launches the XRay view; "RESOURCE can be one of po, svc, dp, rs, sts, ds". `:pulses` launches the Pulses view. `:popeye` launches the Popeye view. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Popeye is "a Kubernetes cluster sanitizer"; its `spinach.yml` config can differ per cluster and context. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)

Actions on the selected row
- `l` logs, `p` previous logs, `d` describe, `y` YAML, `e` edit, `s` shell into a container, `a` attach, `shift-f` port-forward, `f` show port-forwards, `c` copy name, `n` copy namespace, `ctrl-d` delete with a TAB-and-ENTER confirm, `ctrl-k` kill with no confirmation. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- `r` restarts Deployments, DaemonSets and StatefulSets, and drains when on a node; `u` cordons or uncordons a node; `ctrl-l` rolls back from the ReplicaSet view; `z` shows a Deployment's ReplicaSets; `t` triggers a CronJob. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Port-forward annotations: `k9scli.io/auto-port-forwards` skips the dialog and `k9scli.io/port-forwards` preselects it, in the form `container-name::[local-port:]container-port`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Benchmarks run against port-forwards or services, with defaults of concurrency 1, 200 requests, GET on `/`, and a per-context `benchmarks.yaml`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Node shell is behind a feature gate (`featureGates: nodeShell: true` per cluster or context); k9s then launches a shell pod on the node (default image BusyBox). — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Log view settings: `tail` default 100 lines, `buffer` default 1000, `sinceSeconds`, `textWrap`, `showTime`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)

Safety and multi-context
- `k9s --readonly` or `readOnly: true` (global or per context) disables cluster-modifying commands. Edit is unavailable and plugins marked `dangerous` are disabled. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Per-context directory `$XDG_DATA_HOME/k9s/clusters/clusterX/contextY/` can hold `config.yaml` (including `readOnly`, `skin`, `logo`, favourite namespaces, feature gates), `hotkeys.yaml`, `plugins.yaml`, `benchmarks.yaml` and `spinach.yml`. Skins can therefore differ per context. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- One context is active at a time: `:pod @ctx1` "switches your current context". — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)

Extension points
- Plugins: a YAML entry with `shortCut` ("Valid values are [a-z], Shift-[A-Z], Ctrl-[A-Z]"), `override`, `confirm` ("lets you see the command that is going to be executed and gives you an option to confirm or prevent execution"), `dangerous`, `description`, `scopes` ("a collection of resources names/short-names for the views associated with the plugin. You can specify `all`"), `command`, `background`, `args`, `overwriteOutput` and `inputs`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Plugin inputs: "A maximum of 5 inputs per plugin is allowed." Types are `string`, `number`, `bool` and `dropdown`; values reach the command as `$INPUT_<NAME>`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Plugin environment variables: `$RESOURCE_GROUP`, `$RESOURCE_VERSION`, `$RESOURCE_NAME`, `$NAMESPACE`, `$NAME`, `$CONTAINER`, `$FILTER`, `$KUBECONFIG`, `$CLUSTER`, `$CONTEXT`, `$USER`, `$GROUPS`, `$POD`, and `$COL-<RESOURCE_COLUMN_NAME>` for any column of the selected row. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Plugin locations: `$XDG_CONFIG_HOME/k9s/plugins.yaml`, plus the directories `$XDG_CONFIG_HOME/k9s/plugins`, `$XDG_DATA_HOME/k9s/plugins`, `$XDG_DATA_DIRS/k9s/plugins`, plus "cluster/context specific plugins ... by adding clusterA/contextB/plugins.yaml file". — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- The README labels plugins an experimental feature whose options and layout may change (as summarised from the page). — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Community plugins shipped in the repository (57 entries on 2026-12-03) include `debug-container`, `pvc-debug-container`, `pvc-resize`, `log-stern`, `log-jq`, `log-loki`, `helm-values`, `helm-diff`, `argocd`, `argo-rollouts`, `flux`, `karpenter`, `eks-node-viewer`, `keda-toggle`, `cloudnative-pg`, `external-secrets`, `remove-finalizers`, `watch-events`, `trace-dns`, `get-all`, `node-root-shell` and `ai-incident-investigation`. — [k9s plugins directory](https://github.com/derailed/k9s/tree/master/plugins)
- Hotkeys: `hotkeys.yaml` (global or per context) binds a key to a k9s command-mode command, with `shortCut`, `description`, `command`, `override`, `keepHistory`; the README example binds Shift-2 to `xray deploy`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Aliases: `aliases.yaml` maps a short name to `group/version/resource`; since v0.30.0 an alias can be a whole command, for example `fred: pod fred app=blee`. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Custom views: `views.yaml` keyed by GVR, optionally by namespace (`v1/pods@fred`, regex `v1/pods@kube*`), with column syntax `COLUMN_NAME<:json_parse_expression><|column_attributes>` (expressions from v0.40.0). Errors appear only in the logs. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Skins: YAML files under `$XDG_DATA_HOME/k9s/skins`, selectable globally, by `K9S_SKIN`, or per context. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- Plugin regressions have happened between releases: "0.40.8 breaks plugins loading" (#3202) was fixed in v0.40.10, and conflicting plugin shortcuts (#2929) were fixed in v0.32.6. — [k9s compare v0.40.9...v0.40.10](https://github.com/derailed/k9s/compare/v0.40.9...v0.40.10); [issue #2929](https://github.com/derailed/k9s/issues/2929)

### Inferences
- Already one step in k9s once the row is selected: listing with health colouring and a faults toggle, logs, previous logs, shell, port-forward, restart, rollback, cordon, drain, delete, describe, owner jump, used-by, and a resource tree through XRay. Scale is also a one-key action in workload views (recalled; v0.50.18 adds HPA scaling). This overlaps directly with bcome's built-in listing, logs, shell, port-forward, restart and scale.
- Answers to the specific questions about k9s plugins, derived from the documented schema:
  - Prompt for arguments: yes since v0.51.0 (June 2026), limited to five inputs of four types. Before that only a yes/no `confirm` existed. Teams on older k9s versions do not have inputs.
  - Share logic: no mechanism. A plugin is one `command` plus `args`. Anything longer is an inline `bash -c` string or a call to a script or binary that must be installed separately on each workstation.
  - Be tested: no test harness or validation command is documented; the feature is labelled experimental.
  - Per-environment configuration: yes, through per-cluster/context `plugins.yaml` and the `$CLUSTER`/`$CONTEXT` variables, and through `dangerous` plus per-context `readOnly`.
  - Scope: by resource kind (`scopes`) and by context file. The schema has no field for namespace, object name or label, so a plugin that should only apply to one service has to test `$NAMESPACE` or `$NAME` inside its own script.
  - New resource types: no. Plugins attach to existing resource views. Custom views change columns of existing kinds. Nothing in the schema creates a new view, a virtual resource or a grouping such as "application".
  - Output: a foreground plugin takes over the terminal and returns; a background plugin shows only a status message. There is no documented way for a plugin to render a table or tree inside k9s.
- k9s works on one context at a time. A cross-cluster question means switching context or running several instances.
- The typical cost of k9s for the person is navigation, not typing: pick context, pick namespace, pick kind, filter, select. Filters and the `:kind namespace /filter` form shorten this but do not persist as a path that can be pasted to a colleague.

### Gaps
- I did not find an open issue in the k9s tracker asking for multi-step or workflow plugins, and found no official guidance on sharing plugins in a team. A vendor blog says platform teams keep shared plugin files in a central git repository that engineers pull — [hoop.dev](https://hoop.dev/blog/k9s-plugins/). This is a vendor blog, not project documentation.
- The exact keys for scale and for decoding a secret were not in the extracted README text; they are recalled.
- I did not verify the content of the `ai-incident-investigation` plugin, only that the file exists.
- The README gives two different keys for starting a benchmark (`b` in the key table summary, `ctrl-b` in the benchmarks section). I did not resolve which is current.

## 4. Desktop and web tools (Lens and forks, Headlamp, Kubernetes Dashboard, Octant)

### Takeaway
Headlamp is now the Kubernetes project's own UI and the only one of these with an actively developed, documented plugin API; Kubernetes Dashboard and Octant are archived, OpenLens is abandoned, Lens is a closed commercial product and Freelens is the live open fork. All of them are graphical. Their extension models are TypeScript/React plugins that add UI, which is a different job from scripting an operation at a terminal.

### Cited Findings

Kubernetes Dashboard
- The repository now lives at `kubernetes-retired/dashboard`, is archived, was last pushed on 2026-01-21, and its last release is kubernetes-dashboard-7.14.0 (2025-10-30). — [kubernetes-retired/dashboard](https://github.com/kubernetes-retired/dashboard)
- The Kubernetes blog published "From Kubernetes Dashboard to Headlamp: Understanding the Transition" on 1 June 2026 and a step-by-step migration guide on 13 July 2026. The maintainers' announcement cited a lack of active contributors and pointed to Headlamp. — [Kubernetes blog, 2026-06-01](https://kubernetes.io/blog/2026/06/01/dashboard-to-headlamp/); [Kubernetes blog, 2026-07-13](https://kubernetes.io/blog/2026/07/13/kubernetes-dashboard-to-headlamp/); [SIG UI announcement](https://groups.google.com/g/kubernetes-sig-ui/c/vpYIRDMysek)

Octant
- `vmware-archive/octant` is archived; last release v0.25.1 (2022-02-24); last push 2023-01. — [vmware-archive/octant](https://github.com/vmware-archive/octant)

Headlamp
- Headlamp lives under `kubernetes-sigs`, has about 7.7k stars, and its latest application release is 0.46.0 (2026-10-15), after 0.45.0 (2026-08-20) and 0.44.0 (2026-07-29). — [Headlamp releases](https://github.com/kubernetes-sigs/headlamp/releases)
- Purpose of plugins: "The plugin system allows vendors and developers to add functionality without maintaining a fork of the project." — [Headlamp plugins overview](https://headlamp.dev/docs/latest/development/plugins/)
- Plugin API surface (TypeScript/React, using `@kinvolk/headlamp-plugin`): `registerSidebarEntry`, `registerRoute`, `registerAppBarAction`, `registerDetailsViewSection`, `registerDetailsViewHeaderAction`, `registerDetailsViewSectionsProcessor`, `registerResourceTableColumnsProcessor`, `registerResourceRelationProvider` (custom relations in the Resource Map), `registerProjectGrouping`, `registerProjectDetailsTab`, `registerProjectApiResource`, `registerPluginSettings`, `registerAppTheme`, `registerUIPanel`, `registerHeadlampEventCallback`, `registerClusterChooser`. — [Headlamp plugin functionality](https://headlamp.dev/docs/latest/development/plugins/functionality/)
- Build and ship: `npm install`, `npm run build`, `npm run package`; `npx @kinvolk/headlamp-plugin extract ./my-plugins /headlamp/plugins`. Desktop plugins go in `$HOME/.config/Headlamp/plugins`; the server reads `-plugins-dir` (`/headlamp/plugins` in-cluster); in-cluster installs use an init container that copies plugins from a plugin image into a shared volume. — [Headlamp building and shipping](https://headlamp.dev/docs/latest/development/plugins/building/)
- Trust: "By default, only official plugins in the Plugin Catalog are allowed." It is "extremely important that you only run plugins that you trust, as plugins run in the same JavaScript context as the main application." The Plugin Catalog is a desktop feature. — [Headlamp building and shipping](https://headlamp.dev/docs/latest/development/plugins/building/)
- Local commands: a `runCommand(command, args, options, permissionSecrets?, desktopApiSend?, desktopApiReceive?, capability?)` function exists in the plugin registry API, and the docs have a "Desktop Command Capabilities" page about "product-owned command grants for verified plugins". — [runCommand API](https://headlamp.dev/docs/latest/development/api/plugin/registry/functions/runCommand/); [command capabilities](https://headlamp.dev/docs/latest/development/plugins/command-capabilities)
- An older copy of the API reference typed the command parameter as `"minikube" | "az" | "scriptjs"`. — [runCommand, older docs mirror](https://headlamp.netlify.app/docs/latest/development/api/plugin/registry/functions/runCommand)
- Headlamp 0.45.0 release notes describe security updates that "protect desktop APIs, verify external plugin archives, and close command-consent and dependency vulnerabilities" (as summarised by a release mirror). — [Headlamp v0.45.0](https://newreleases.io/project/github/kubernetes-sigs/headlamp/release/v0.45.0)
- In Microsoft's AKS desktop, Headlamp plugins operate "with the same identity, kubeconfig context, and Kubernetes role-based access control (RBAC) permissions available to the signed-in user". — [Microsoft Learn](https://learn.microsoft.com/azure/aks/aks-desktop-headlamp-plugins)

Lens and forks
- The open-source `lensapp/lens` repository has had no release since v2024.1.300751 (2024-01-31) and no push since 2025-02, while the product continues: Mirantis announced Lens 2026.3 on 17 March 2026. — [lensapp/lens](https://github.com/lensapp/lens/releases); [Mirantis blog](https://www.mirantis.com/blog/major-updates-to-lens-kubernetes-ide-release-2026-3/)
- Lens 2026.3: "Lens Prism now goes beyond read-only insights, as it can run shell commands directly on your local machine" (in Agent mode, as the user running Lens); "Lens Kubernetes (K8s) IDE now has its own MCP Server that can be used by any AI assistant"; "All premium features from Lens are available across Plus, Pro, and Enterprise subscriptions"; new Personal subscribers get a free 30-day trial. — [Mirantis blog](https://www.mirantis.com/blog/major-updates-to-lens-kubernetes-ide-release-2026-3/)
- Lens extensions are installed from its Extensions page and "may be provided by different sources including third-party vendors and Lens community members". — [Lens extensions docs](https://docs.k8slens.dev/extensions/lens-extensions)
- OpenLens: last release v6.5.2-366 (2023-06-30); last push 2024-05. — [OpenLens releases](https://github.com/MuhammedKalkan/OpenLens/releases)
- Freelens: latest release v2.1.0 (2026-11-21); about 5.9k stars; pushed 2026-12-03. Its extension documentation targets Freelens 2.0.0 and later, and community extensions (Flux, Argo Rollouts, Velero) are published as npm packages. — [Freelens releases](https://github.com/freelensapp/freelens/releases); [Freelens example extension](https://github.com/freelensapp/freelens-example-extension)

Others named by practitioners
- An April 2025 r/kubernetes thread on favourite tools named k9s most often, with kubectx/kubens, stern, Headlamp and the commercial desktop client Aptakube (for multi-cluster work) also mentioned. — [r/kubernetes thread](https://www.reddit.com/r/kubernetes/comments/1jtstot/)
- kdash, a Rust terminal dashboard, is active: v2.1.2 on 2026-11-30, about 2.6k stars. — [kdash](https://github.com/kdash-rs/kdash)

### Inferences
- What these add for triage over a terminal: a persistent visual overview, resource maps (Headlamp's Resource Map with pluggable relations), metrics charts where Prometheus is wired in, and multi-cluster lists. They do not shorten a keyboard-driven workflow, and in-cluster web deployments cannot run local commands at all.
- Headlamp plugin limits relevant to domain tooling: a plugin is a React bundle, so writing one requires front-end skills; it acts through the Kubernetes API with the user's RBAC; running a local binary is a desktop-only path gated by capability grants; in-cluster distribution requires rebuilding a plugin image and redeploying Headlamp.
- Lens's open-source line has ended in practice. Anyone standardising on "Lens" in 2026 is choosing between a paid closed product and the Freelens fork, and extensions written for one are not guaranteed to load in the other.

### Gaps
- Lens pricing: secondary sources disagree (figures of $9.99, $19.90 and $30 per user per month appear), and I did not verify against the vendor's pricing page. — [Lens pricing page](https://lenshq.io/pricing/lens-k8s-ide)
- I did not confirm the current list of commands a Headlamp desktop plugin may run, or the exact consent flow, because the command-capabilities page was not read in full.
- Headlamp plugin testing commands (the scaffold's test, lint and Storybook scripts) were not on the pages I read; I recall they exist but could not cite them.
- I found no 2026 r/kubernetes "daily tools" thread; the practitioner evidence is from April 2025.

## 5. Log and debugging helpers

### Takeaway
Multi-pod log tailing is solved in one command by stern (and now largely by kubectl itself), and distroless or network debugging is solved by `kubectl debug` with a tools image such as netshoot. Deeper inspection (packet capture, syscall tracing, API traffic) needs a cluster-side component and elevated privileges, and several older helpers are stale.

### Cited Findings
- stern: latest v1.35.0 (2026-10-22), about 4.9k stars. "The query is a regular expression or a Kubernetes resource in the form `<resource>/<name>` ... If a pod is deleted it gets removed from tail and if a new pod is added it automatically gets tailed." Example: `stern deployment/nginx`. — [stern README](https://github.com/stern/stern)
- kail: latest v0.17.4 (2024-01-22), last push 2025-07, about 2.1k stars; installable as krew `tail`. — [kail](https://github.com/boz/kail)
- kubetail (the bash script by johanhaleby): latest 1.6.22 (2025-11-14), about 3.5k stars. A different project with the same name, `kubetail-org/kubetail` (a log dashboard with CLI and desktop builds), released desktop v0.1.0-rc.1 on 2026-11-26. — [johanhaleby/kubetail](https://github.com/johanhaleby/kubetail); [kubetail-org/kubetail](https://github.com/kubetail-org/kubetail)
- `kubectl debug`: ephemeral container, pod copy and node modes, profiles and custom profiles, as detailed in section 1. — [kubectl debug reference](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_debug/)
- netshoot: a network troubleshooting container image; latest tag v0.17 (2026-11-23), about 11.1k stars. — [netshoot](https://github.com/nicolaka/netshoot)
- Kubeshark: latest v53.6.0 (2026-10-21), about 12.2k stars. — [kubeshark](https://github.com/kubeshark/kubeshark)
- Inspektor Gadget: latest v0.58.1 (2026-11-26), about 3.0k stars; krew plugin `gadget`, "Gadgets for debugging and introspecting apps". — [inspektor-gadget](https://github.com/inspektor-gadget/inspektor-gadget)
- ksniff: last release v1.6.2 (2022-02-14), last push 2024-08. — [ksniff](https://github.com/eldadru/ksniff)
- k9s ships community plugins that hand the selected row to these tools: `log-stern`, `log-jq`, `log-loki`, `debug-container`, `trace-dns`. — [k9s plugins directory](https://github.com/derailed/k9s/tree/master/plugins)
- A 2023-era practitioner comment warned that the original stern project was outdated and pointed to the maintained fork (now `stern/stern`). — [r/kubernetes thread](https://www.reddit.com/r/kubernetes/comments/1jtstot/)

### Inferences
- "Logs for a whole application" is one command in stern (`stern deployment/x` or `stern -l app=x`, with `-A` for all namespaces and `--context` for another cluster, recalled) and now one command in kubectl (`kubectl logs -f deploy/x --all-pods`). The remaining work for the person is knowing the workload name or the label that defines the application, and stern still targets a single context per run.
- stern's stated advantage over `kubectl logs -l` is membership tracking: new pods are picked up and deleted pods dropped. During a rollout this matters.
- Debugging a distroless container is one command but a long one: pod name, target container name, image and profile must all be supplied (`kubectl debug -it POD --image=nicolaka/netshoot --target=CONTAINER --profile=netadmin`). k9s's `debug-container` plugin reduces that to a keypress on the selected container.
- Terminal log tools show live and recent container output only. Searching history is a hand-off to Loki, CloudWatch or a similar store; k9s's `log-loki` plugin is an example of that hand-off.

### Gaps
- I did not extract stern's full flag table (my pattern missed the README's table format), so flags other than the query form are recalled.
- I did not read the Kubeshark or Inspektor Gadget docs for their current install model and privilege requirements; the statement that they need a cluster-side component is from prior knowledge.
- kail's selector flags were not re-read.

## 6. Helm, Argo CD and Flux command lines

### Takeaway
Release state, history, diff and rollback are each one or two commands in Helm and Argo CD when the application is managed by that tool, and the release or Application name acts as the "everything for this app" handle that plain kubectl lacks. Flux has status, diff, trace and reconcile commands but no rollback command.

### Cited Findings

Helm
- Latest release is Helm v4.3.2 (2026-11-16); the documentation site shows version 4.3.1. — [Helm releases](https://github.com/helm/helm/releases); [helm rollback](https://helm.sh/docs/helm/helm_rollback/)
- `helm rollback`: "The first argument of the rollback command is the name of a release, and the second is a revision (version) number. If this argument is omitted or set to 0, it will roll back to the previous release." — [helm rollback](https://helm.sh/docs/helm/helm_rollback/)
- `helm history`: "History prints historical revisions for a given release. A default maximum of 256 revisions will be returned." — [helm history](https://helm.sh/docs/helm/helm_history/)
- `helm status` shows last deployment time, namespace, state ("unknown, deployed, uninstalled, superseded, failed, uninstalling, pending-install, pending-upgrade or pending-rollback") and revision. — [helm status](https://helm.sh/docs/helm/helm_status/)
- `helm get values` exists as a documented command. — [helm get values](https://helm.sh/docs/helm/helm_get_values/)
- Diff is a plugin, not core: helm-diff, latest v3.15.15 (2026-09-26), about 3.5k stars. — [helm-diff](https://github.com/databus23/helm-diff)

Argo CD
- Latest release is v3.6.4 (2026-12-02). — [Argo CD releases](https://github.com/argoproj/argo-cd/releases)
- `argocd app` subcommands include `get` ("Get application details"), `diff` ("Perform a diff against the target and live state."), `history` ("Show application deployment history"), `rollback` ("Rollback application to a previous deployed version by History ID"), `sync`, `wait` ("Wait for an application to reach a synced and healthy state"), `logs` ("Get logs of application pods"), `resources` ("List resources of application"), `manifests`, `events`, `actions` ("Manage Resource actions"), `terminate-op`, `delete-resource`, `patch-resource` and `confirm-deletion`. — [argocd app](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app/)

Flux
- Latest release is v2.10.1 (2026-11-20); the CLI reference corresponds to v2.10. — [Flux releases](https://github.com/fluxcd/flux2/releases); [flux CLI reference](https://fluxcd.io/flux/cmd/)
- Commands listed: `flux get`, `flux events`, `flux logs`, `flux trace`, `flux tree` (`artifact`, `kustomization`), `flux stats`, `flux diff` (`artifact`, `kustomization`), `flux build`, `flux reconcile`, `flux suspend`, `flux resume`, `flux debug` (`helmrelease`, `kustomization`), `flux check`, `flux export`, `flux migrate`, and `flux plugin` (`install`, `list`, `search`, `uninstall`, `update`). No `flux rollback` command appears. — [flux CLI reference](https://fluxcd.io/flux/cmd/)
- k9s community plugins wrap these CLIs for the selected row: `helm-values`, `helm-diff`, `helm-default-values`, `argocd`, `argo-rollouts`, `flux`. — [k9s plugins directory](https://github.com/derailed/k9s/tree/master/plugins)

### Inferences
- Where a service is a Helm release or an Argo CD Application, "what belongs to this app, is it healthy, what changed, roll it back" is already answered by one tool with one name: `argocd app get APP`, `argocd app resources APP`, `argocd app logs APP`, `argocd app diff APP`, `argocd app history APP`, `argocd app rollback APP ID`. This is the strongest existing equivalent of an application-scoped path.
- The person still has to know which of the three systems owns the workload, the release or Application name (which may differ from the workload name), and the namespace. Helm commands need `-n`; Argo CD needs a logged-in `argocd` session against the right server; Flux needs the Kustomization or HelmRelease name.
- Rollback is two steps everywhere (list history, then roll back to a revision). Under GitOps a manual rollback also fights the controller unless auto-sync is suspended first, and with Flux the documented route is suspending and reverting in git, since no rollback command exists.
- The CLIs are separate from kubectl and from each other: a triage that starts with pods in k9s and ends with `helm history` involves re-typing the namespace and release name in another tool unless a k9s plugin bridges them.

### Gaps
- I did not read the Helm 4 release notes, so behavioural differences between Helm 3 and 4 for `rollback`, `status` or plugins are not covered.
- I did not confirm what the new `flux plugin` subcommand can host; only its subcommand names were visible.
- Argo Rollouts' kubectl plugin was not found in the krew index under `argo-rollouts`; its distribution channel was not checked.

## 7. Context and safety helpers

### Takeaway
Avoiding the wrong cluster is handled by convention and by a stack of small opt-in tools: a prompt that shows the context, per-shell context isolation (kubie), a wrapper that asks for confirmation on protected contexts (kubesafe), k9s read-only mode and skins per context, and RBAC as the only enforced control. Each is easy to set up alone; none is on by default, and the client-side ones are per person rather than per team.

### Cited Findings
- kubectx and kubens: v0.11.0 (2026-03-27), about 20.2k stars; switch context and namespace by name. They change the shared kubeconfig's current context. — [kubectx](https://github.com/ahmetb/kubectx)
- kubie: v0.28.0 (2026-05-25); the repository moved to `kubie-org/kubie`, about 2.7k stars. It "offers context switching, namespace switching and prompt modification in a way that makes each shell independent from others." — [kubie](https://github.com/kubie-org/kubie)
- kubie across clusters: "`kubie exec <wildcard> <namespace> <cmd> <args>...` execute a command in all the contexts matched by the wildcard", with `-e` to fail early; the config example is `kubie exec 'dev-* pre-* staging-1 prod-2' kube-system -- kubectl get po`. `kubie lint` checks kubeconfig files. — [kubie](https://github.com/kubie-org/kubie)
- kube-ps1: v1.0.0 (2026-05-14), about 3.8k stars; shows context and namespace in the prompt, toggled with `kubeon` and `kubeoff`. Display can be customised with user-supplied `KUBE_PS1_CLUSTER_FUNCTION` and `KUBE_PS1_NAMESPACE_FUNCTION` ("No default, must be user supplied"). — [kube-ps1](https://github.com/jonmosco/kube-ps1)
- kubecolor: v0.9.0 (2026-11-22), about 1.5k stars; "a wrapper that colorizes your `kubectl` command output and does nothing else." — [kubecolor](https://github.com/kubecolor/kubecolor)
- kubesafe: v0.5.1 (2026-08-25), 346 stars. "By allowing you to mark specific contexts as "safe" and define a list of protected commands, kubesafe makes sure you never accidentally run a dangerous command on the wrong cluster." It "can wraps any CLI that targets a Kubernetes cluster" and is used as `alias kubectl='kubesafe kubectl'`; "If you attempt to run a protected command in a safe context, kubesafe will prompt you for confirmation before proceeding." — [kubesafe](https://github.com/Telemaco019/kubesafe)
- kubectl-safe (rumstead): v0.0.5 (2026-07-02), 17 stars; "A kubectl plugin to prevent shooting yourself in the foot with edit commands"; krew `safe`. — [kubectl-safe](https://github.com/rumstead/kubectl-safe)
- krew `prompt`: "Prompts for user confirmation when executing commands in critical namespaces or clusters, i.e., production." — [krew-index prompt](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/prompt.yaml)
- safe-kubectl (zsh plugin): warns which context is active after a configurable idle period, default 300 seconds (`KUBECTL_SAFE_TIME`), with an exclusion list (`KUBECTL_SAFE_CLUSTERS`). — [safe-kubectl](https://github.com/benjefferies/safe-kubectl)
- kubectl native: `--interactive` on delete, and kuberc defaults to make it the default (beta since v1.34). — [kubectl delete](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_delete/); [kuberc](https://kubernetes.io/docs/reference/kubectl/kuberc/)
- k9s: `readOnly` per context, `--readonly`, per-context skin and logo, `dangerous` plugins disabled in read-only mode, delete requires TAB and ENTER, `ctrl-k` kills with no confirmation. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)
- RBAC checks: `kubectl auth can-i` with `--as` impersonation. — [auth can-i](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_auth/kubectl_auth_can-i/)
- Practitioner advice in 2026 guides is to show context and namespace in the prompt and to check `kubectl config current-context` before apply or delete. — [OneUptime guide, 2026-02-09](https://oneuptime.com/blog/post/2026-02-09-kubectx-kubens-context-switching/view); [Plural guide](https://www.plural.sh/blog/kubectl-list-contexts-guide/)
- kubeswitch: 0.9.3 (2025-02-21), about 1.2k stars. — [kubeswitch](https://github.com/danielfoehrKn/kubeswitch)

### Inferences
- The common production pattern is layered: visibility (kube-ps1 or kubie prompt, k9s skin), isolation (kubie sub-shell so that a context switch in one terminal does not change another), friction (kubesafe or `--interactive` defaults), and enforcement (read-only RBAC by default with a separate elevated role or impersonation).
- Limits of the client-side layers:
  - They are opt-in per workstation. A colleague without the alias or prompt has no protection, and nothing reports who has it configured.
  - They are bypassable by calling the unwrapped binary, and each covers only the tools it wraps. kubesafe covers what is aliased; k9s read-only covers only k9s.
  - "Production" is defined separately in each tool: a list of contexts in kubesafe, a per-context `config.yaml` in k9s, a prompt function in kube-ps1. There is no shared definition.
  - The documented confirmations are yes/no prompts or a dialog. None of the pages read describes a confirmation that requires typing the name of the target or environment.
- kubectx changes global state, which is the classic cause of "ran it in the wrong terminal"; kubie exists specifically to remove that.

### Gaps
- I did not verify the exact wording or form of kubesafe's confirmation prompt, nor whether any of these tools can require typed confirmation; the statement above is limited to the documentation read.
- kubecolor's README mentions context in lines I could not read in full, so I cannot say whether it can colour output by context.
- I found no survey data on how many teams use any guard tool; star counts (kubesafe 346, kubectl-safe 17) suggest low adoption compared with kubectx (20.2k) and kube-ps1 (3.8k).
- EKS-specific access paths (`aws eks update-kubeconfig`, access entries, IAM role assumption per environment) were not researched.

## 8. AI assistants for kubectl

### Takeaway
In late 2026 the usable open-source options are K8sGPT (scan and explain what is broken) and HolmesGPT (investigate why an alert fired, read-only by design); kubectl-ai translates natural language into kubectl workflows but has had no release since March 2026. They help with diagnosis and command recall. None of the sources shows them encoding a team's own service-specific procedures.

### Cited Findings
- kubectl-ai: the repository moved from GoogleCloudPlatform to `gke-labs/kubectl-ai`, has about 7.6k stars and was pushed on 2026-12-02, but its latest release is v0.0.31 (2026-03-27), which is also the krew `ai` version. — [gke-labs/kubectl-ai](https://github.com/gke-labs/kubectl-ai); [krew-index ai](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/ai.yaml)
- K8sGPT: latest v0.4.41 (2026-10-21), about 8.4k stars. — [k8sgpt](https://github.com/k8sgpt-ai/k8sgpt)
- HolmesGPT: latest 0.49.0 (2026-11-30), about 4.0k stars, under its own GitHub organisation. — [HolmesGPT](https://github.com/HolmesGPT/holmesgpt)
- HolmesGPT is described by CNCF as agentic troubleshooting for cloud-native systems; a 2026 comparison quotes the project: "By design, HolmesGPT has read-only access and respects RBAC permissions." — [CNCF blog, 2026-01-07](https://www.cncf.io/blog/2026/01/07/holmesgpt-agentic-troubleshooting-built-for-the-cloud-native-era/); [HolmesGPT vs K8sGPT, dev.to](https://dev.to/siddharth_singh_409bd5267/holmesgpt-vs-k8sgpt-a-2026-head-to-head-comparison-for-sre-teams-2aco)
- One comparison frames the split as: "K8sGPT scans clusters and explains problems, while kubectl-ai turns natural-language intent into Kubernetes command workflows." — [aicoolies comparison](https://aicoolies.com/comparisons/k8sgpt-vs-kubectl-ai)
- AWS documents K8sGPT with Amazon Bedrock (`k8sgpt analyze --explain --backend amazonbedrock`) and publishes guidance for an EKS troubleshooting assistant that runs allowlisted, read-only kubectl commands through a read-only service account. — [AWS ML blog](https://aws.amazon.com/blogs/machine-learning/use-k8sgpt-and-amazon-bedrock-for-simplified-kubernetes-cluster-maintenance); [AWS Architecture blog](https://aws.amazon.com/blogs/architecture/architecting-conversational-observability-for-cloud-applications); [AWS guidance](https://docs.aws.amazon.com/solutions/troubleshooting-amazon-eks-using-agentic-ai-workflow-on-aws/)
- Lens Prism (commercial) can run shell commands locally in Agent mode, and Lens exposes an MCP server for other assistants. — [Mirantis blog](https://www.mirantis.com/blog/major-updates-to-lens-kubernetes-ide-release-2026-3/)
- k9s ships a community plugin file named `ai-incident-investigation.yaml`. — [k9s plugins directory](https://github.com/derailed/k9s/tree/master/plugins)

### Inferences
- For triage today these tools shorten two things: getting from "something is red" to a plain-language explanation (K8sGPT, HolmesGPT), and recalling the right kubectl syntax (kubectl-ai, general coding assistants with shell access).
- They sit on top of the same primitives as sections 1 to 7, so they inherit the same context problem: the model has to be told, or has to discover, which cluster, namespace and workload make up the service in question.
- The vendors' own guidance (AWS, HolmesGPT) keeps assistants read-only against production. Changing actions remain with the person and the tools above.

### Gaps
- I found no reliable 2026 source on Amazon Q in the EKS console or Gemini Cloud Assist for GKE; vendor copilots other than Lens Prism are unverified here.
- A secondary comparison in my search results advised against building a process on kubectl-ai because releases stopped in March 2026, but I could not pin the exact page, so only the release dates are cited.
- Most AI comparison sources are secondary blogs with conflicting version numbers (K8sGPT was variously reported as v0.4.33, v0.4.35 and v0.4.41); the versions above are from the GitHub release feeds.
- I did not verify kagent beyond a search summary that calls it a CNCF Sandbox framework for building in-cluster agents.

## 9. Extension mechanisms compared: kubectl plugins, k9s plugins, shell aliases and functions, Headlamp plugins

### Takeaway
Each mechanism is good at one thing: kubectl plugins at distributing a real program, k9s plugins at binding a key to a command on the selected row, aliases at shortening a command, Headlamp plugins at adding UI. None provides, in one place, a shared library of team operations that knows the environment, namespace and service it applies to, carries its own guard rails, and can be tested and versioned as a unit; teams assemble that from a script repository plus conventions.

### Cited Findings

kubectl plugins
- A plugin is any executable named `kubectl-*` on `PATH`; `kubectl-foo-bar-baz` serves `kubectl foo bar baz`. `kubectl plugin list` shows what is installed and warns about overlaps. — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- "It is currently not possible to create plugins that overwrite existing `kubectl` commands or extend commands other than `create`." Naming a plugin `kubectl-attach-vm` "will cause that plugin to be ignored." — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- "The plugin mechanism does _not_ create any custom, plugin-specific values or environment variables for a plugin process." "All args and flags are passed as-is to the executable." "kubectl plugins must parse and validate all of the arguments passed to them." — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- For Go, the cli-runtime libraries "provide helpers for parsing or updating a user's kubeconfig file, for making REST-style requests to the API server, or to bind flags associated with configuration and printing." — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- Distribution: Krew ("a single packaging format for all target platforms"), native package managers ("you also have the burden of updating your kubectl plugin's distribution package across multiple platforms for each release"), or source ("someone who wants to use that plugin must fetch the code, set up a build environment (if it needs compiling), and deploy the plugin"). — [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- Krew documents custom plugin indexes, which is the route for a private team index. — [Krew custom indexes](https://krew.sigs.k8s.io/docs/user-guide/custom-indexes/)

k9s plugins
- Schema, variables, inputs, locations and the experimental label are as cited in section 3. — [k9s README](https://github.com/derailed/k9s/blob/master/README.md)

Shell aliases and functions, and kuberc
- kuberc is the official alias and defaults mechanism (beta since v1.34): aliases cannot collide with built-ins, and the file carries no cluster details. — [kuberc](https://kubernetes.io/docs/reference/kubectl/kuberc/)

Headlamp plugins
- TypeScript/React bundles using the registry API; installed by directory, Plugin Catalog (desktop) or init container (in-cluster); run "in the same JavaScript context as the main application"; only official catalog plugins are allowed by default. — [Headlamp building and shipping](https://headlamp.dev/docs/latest/development/plugins/building/); [Headlamp plugin functionality](https://headlamp.dev/docs/latest/development/plugins/functionality/)

### Inferences

Comparison by the questions asked (derived from the cited documentation; cells marked "none documented" mean I found nothing in the pages read)

| Question | kubectl plugin | k9s plugin | Shell alias or function, kuberc | Headlamp plugin |
|---|---|---|---|---|
| What it is | Any executable on `PATH` | YAML binding of a key to an external command | Text in a dotfile or kuberc | React/TypeScript bundle |
| Shared in a team | Krew public index, private custom index, package manager, or git | Copy YAML into each person's config directories; git repo by convention | Dotfiles repo by convention | Plugin directory, catalog, or plugin image for in-cluster |
| Versioned | Yes, as a released binary with a manifest version | Only as files in git; no version field in the schema | Only as files in git | Yes, npm package version |
| Tested | As any program in its language; no kubectl-provided harness | None documented | None | Standard front-end tooling (not verified here) |
| Gets cluster and namespace context | Must parse `--context`, `-n` and kubeconfig itself; cli-runtime helps in Go only | `$CONTEXT`, `$CLUSTER`, `$NAMESPACE`, `$NAME`, `$CONTAINER`, column values | Only what the function reads from kubeconfig or arguments | From the UI's current cluster and route |
| Scoping to an environment, namespace, kind, name or label | None; always available, must self-check | Kind (`scopes`) and context (per-context file); nothing finer | None | Wherever its registered UI elements appear |
| Prompts for arguments | Whatever the program implements | Up to five typed inputs since v0.51.0; `confirm` | Shell `read` | Any UI form |
| Safety hooks | None inherent | `confirm`, `dangerous` with read-only mode | kuberc `delete --interactive` default | User's RBAC; desktop command grants |
| Discovery by users | `kubectl plugin list`, `kubectl krew search` | Listed in the k9s key menu for the matching view | `alias`, reading the dotfile | Visible in the UI |
| Can add a new resource type or grouping | No (it is a separate command) | No | No | Yes in the UI (routes, sidebar entries, project groupings) |
| Can override built-in behaviour | No, except new `create` subcommands | Yes, `override: true` on a shortcut | Shell alias can shadow `kubectl` itself | Processors can alter views |

Where these fall short for multi-step, service-specific operations (for example "fail over this database", "replay this queue", "run the migration for service X in staging"):
- The step sequence has no natural home. In a kubectl plugin it becomes a compiled or scripted program per operation, with its own flag parsing. In k9s it becomes an inline `bash -c` string or a pointer to a script installed elsewhere. In an alias it does not fit at all.
- Service knowledge is repeated. Which namespace, which label selects the app, which container holds the tool, which environment is production: every script encodes these again, because none of the mechanisms supplies a shared model of environment and application.
- Guard rails are per mechanism. A script called from k9s gets `confirm` and `dangerous`; the same script called from a shell gets neither, unless it is also wrapped by kubesafe.
- Sharing logic between operations is left to the language of the script. Neither k9s nor kuberc has includes or functions.
- Discovery is split. Operations for a service may live partly in a Makefile, partly in k9s plugins, partly in a wiki runbook. Only k9s shows available actions next to the object they apply to, and only by kind.
- The established answer for operator-level domain tooling is a dedicated CLI per product distributed through Krew (`kubectl cnpg`, `kubectl cert-manager`). That works for software with a maintainer team behind it and is heavy for one team's internal services.
- These tools act on Kubernetes API objects. Resources outside the API (for example managed cloud databases) are reachable only through separate CLIs unless they are represented as custom resources.

### Gaps
- I found no source that measures how teams actually share k9s plugins or shell functions; the "git repo by convention" statements rest on one vendor blog and common practice.
- Krew custom indexes were confirmed to be documented but the page was not read; mechanics (`kubectl krew index add`) are recalled.
- kubectl plugin shell completion and Headlamp plugin test tooling were not verified.
- I did not research internal developer platforms or runbook automation products (Backstage, Rundeck, Port and similar), which some teams use for exactly this multi-step layer; they were outside the terminal-tool scope given.

## 10. Summary table: SRE task, best existing tool and command, effort, what remains hard

### Takeaway
For single-object operations the existing tools are already at one step, so easier access to logs, shell, port-forward, restart, scale or rollback is not by itself a gap. What remains hard clusters in four places: knowing what constitutes "the application", carrying context from one tool to the next, consistent protection across tools, and a home for team-specific multi-step operations.

### Cited Findings

| SRE task | Best existing tool and command | Effort | What remains for the person | Source |
|---|---|---|---|---|
| See what is unhealthy in a namespace | k9s `:pod NAMESPACE` with status colouring and `ctrl-z` faults toggle; `:pulses`; krew `sick-pods`, `status` | One step | Choosing the context and namespace first | [k9s README](https://github.com/derailed/k9s/blob/master/README.md); [sick-pods](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/sick-pods.yaml) |
| See what is unhealthy across a cluster | `kubectl get pods -A` with a field selector; k9s `:pod` in all namespaces; `:popeye` | One step | Field selectors are limited per type; reading a long list | [kubectl get](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/); [k9s README](https://github.com/derailed/k9s/blob/master/README.md) |
| Everything belonging to one application | `argocd app resources APP` or `argocd app get APP` if Argo-managed; `helm status REL` if Helm-managed; k9s `:xray deploy NS`; `kubectl tree deploy X`; `kubectl get-all -n NS` | One step if a release or Application exists; otherwise a few steps | Knowing which system owns it and its name there; label conventions; `tree` follows owner references only | [argocd app](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app/); [helm status](https://helm.sh/docs/helm/helm_status/); [tree](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/tree.yaml) |
| Tail logs of one pod | `kubectl logs -f POD [-c C]`; k9s `l` | One step | Pod name (copy or tab-complete) | [kubectl logs](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/) |
| Tail logs of a whole workload or app | `stern deployment/X` or `stern -l app=X`; `kubectl logs -f deploy/X --all-pods`; `argocd app logs APP` | One step | Workload name or label; kubectl defaults of 5 streams and 10 lines with selectors; one context per run | [stern](https://github.com/stern/stern); [kubectl logs](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/); [argocd app](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app/) |
| Logs of a crashed container | `kubectl logs -p -c C POD`; k9s `p` | One step | Pod and container name | [kubectl logs](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_logs/) |
| Shell into a container | k9s `s`; `kubectl exec -it`; krew `iexec` | One step | Container choice in multi-container pods | [k9s README](https://github.com/derailed/k9s/blob/master/README.md); [iexec](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/iexec.yaml) |
| Debug a distroless or crashed container | `kubectl debug -it POD --image=IMG --target=C --profile=P`; k9s `debug-container` plugin | One long command, or one key in k9s | Image, target and profile choice; RBAC on `pods/ephemeralcontainers`; ephemeral containers stay until the pod goes; copies must be deleted by hand | [kubectl debug](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_debug/); [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/) |
| Port-forward to a service | `kubectl port-forward service/X 8443:https`; k9s `shift-f`, with annotations to skip the dialog | One step | Port names; the session ends when the chosen pod terminates and must be rerun | [kubectl port-forward](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_port-forward/); [k9s README](https://github.com/derailed/k9s/blob/master/README.md) |
| Restart a workload | `kubectl rollout restart deployment/X` then `kubectl rollout status`; k9s `r` | One step | Under GitOps, nothing else; watching completion is a second command | [rollout restart](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_restart/) |
| Scale a workload | `kubectl scale`; k9s scale action | One step | Under GitOps or HPA the change may be reverted by the controller | [k9s releases](https://github.com/derailed/k9s/releases) |
| Roll back | `kubectl rollout history` then `rollout undo --to-revision=N`; `helm history` then `helm rollback REL N`; `argocd app history` then `argocd app rollback APP ID`; k9s `ctrl-l` on a ReplicaSet | A few steps | Identifying the right revision; knowing which system owns the release; no Flux rollback command | [rollout undo](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_rollout/kubectl_rollout_undo/); [helm rollback](https://helm.sh/docs/helm/helm_rollback/); [argocd app](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app/); [flux CLI](https://fluxcd.io/flux/cmd/) |
| Why is this pod failing | `kubectl describe pod`, `kubectl events --for pod/X --watch`, `kubectl logs -p`; k9s `d`, `p`; `k8sgpt analyze --explain` | A few steps | Correlating events, previous logs and node state by hand | [kubectl events](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_events/); [k8sgpt](https://github.com/k8sgpt-ai/k8sgpt) |
| Current CPU and memory | `kubectl top pod --containers`; `kubectl ktop`; `kubectl resource-capacity`; k9s pod columns and `:pulses` | One step | Present values only; history hands off to Prometheus or Grafana | [kubectl top pod](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_top/kubectl_top_pod/); [resource-capacity](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/resource-capacity.yaml) |
| Disk usage of volumes | `kubectl df-pv` | One step | None beyond installing the plugin | [df-pv](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/df-pv.yaml) |
| Cordon, drain, node shell | k9s `u` and `r` on a node; `kubectl node-shell NODE`; `kubectl debug node/NODE -it --image=IMG --profile=sysadmin`; k9s node shell feature gate | One step | Node debug pods are unprivileged by default and must be deleted afterwards | [k9s README](https://github.com/derailed/k9s/blob/master/README.md); [node-shell](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/node-shell.yaml); [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/) |
| Decode a secret | `kubectl view-secret NAME [KEY]` | One step | Secret name | [view-secret](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/view-secret.yaml) |
| Who can do X; what can I do | `kubectl auth can-i`, `kubectl auth whoami`, `kubectl who-can`, `kubectl access-matrix` | One step | `who-can` and `access-matrix` are unreleased since 2022 | [auth can-i](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_auth/kubectl_auth_can-i/); [who-can](https://github.com/aquasecurity/kubectl-who-can) |
| Switch cluster or namespace | `kubectx`, `kubens`; `kubie ctx`, `kubie ns`; k9s `:ctx`, `:ns` | One step | kubectx changes global state for all terminals; kubie isolates per shell | [kubectx](https://github.com/ahmetb/kubectx); [kubie](https://github.com/kubie-org/kubie) |
| Same question across clusters | `kubie exec 'prod-*' NS -- kubectl get po`; `kubectl foreach`; `kubectl mc` | One step | Output is concatenated text per context; no combined view; k9s is single-context | [kubie](https://github.com/kubie-org/kubie); [foreach](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/foreach.yaml) |
| Know which cluster I am on | kube-ps1 prompt; kubie prompt; k9s skin per context | Zero steps after setup | Setup is per person; colouring production needs a user-written function | [kube-ps1](https://github.com/jonmosco/kube-ps1); [k9s README](https://github.com/derailed/k9s/blob/master/README.md) |
| Confirmation before changes in production | kubesafe wrapper alias; kuberc default `delete --interactive`; krew `prompt`; k9s `readOnly` per context | One-time setup, then automatic | Opt-in and bypassable; each tool has its own list of protected contexts; yes/no confirmation | [kubesafe](https://github.com/Telemaco019/kubesafe); [kuberc](https://kubernetes.io/docs/reference/kubectl/kuberc/); [k9s README](https://github.com/derailed/k9s/blob/master/README.md) |
| Preview a change | `kubectl diff -f FILE`, `--dry-run=server`; `helm diff upgrade` (plugin); `argocd app diff APP`; `flux diff kustomization` | One step | Having the manifest or chart values at hand; helm diff is a separate install | [kubectl diff](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_diff/); [helm-diff](https://github.com/databus23/helm-diff); [flux CLI](https://fluxcd.io/flux/cmd/) |
| Wait for a condition | `kubectl wait --for=...`; `kubectl rollout status`; `argocd app wait` | One step | "Ready or failed" needs a shell loop | [kubectl wait](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_wait/) |
| Copy a file out of a container | `kubectl cp NS/POD:/path /local` | One step | Requires `tar` in the image | [kubectl cp](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_cp/) |
| Network capture or tracing | `kubectl debug` with netshoot and `--profile=netadmin`; `kubectl gadget`; Kubeshark | A few steps | Privileges and a cluster-side component; ksniff is stale | [netshoot](https://github.com/nicolaka/netshoot); [inspektor-gadget](https://github.com/inspektor-gadget/inspektor-gadget); [ksniff](https://github.com/eldadru/ksniff) |
| Release state and what changed | `helm status`, `helm history`, `helm get values`; `argocd app get`, `argocd app history`; `flux get`, `flux events`, `flux trace` | One step each | Three separate CLIs with their own names and logins; re-typing namespace and release | [helm history](https://helm.sh/docs/helm/helm_history/); [argocd app](https://argo-cd.readthedocs.io/en/stable/user-guide/commands/argocd_app/); [flux CLI](https://fluxcd.io/flux/cmd/) |
| Explain an error in plain language | `k8sgpt analyze --explain`; HolmesGPT | One step | Model access and trust; read-only by design | [k8sgpt](https://github.com/k8sgpt-ai/k8sgpt); [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) |
| Team-specific multi-step operation on one service | A script or Makefile, optionally bound to a k9s key or shipped as a kubectl plugin; operator CLIs such as `kubectl cnpg` where one exists | Many steps with manual context, unless the team has written and distributed tooling | Where the script lives, how it learns environment and namespace, how it is guarded, how colleagues find it | [Extend kubectl with plugins](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/); [k9s README](https://github.com/derailed/k9s/blob/master/README.md); [cnpg](https://github.com/kubernetes-sigs/krew-index/blob/master/plugins/cnpg.yaml) |

### Inferences
- Tasks where traditional tooling is already at one step, so that an "easier surface" alone does not constitute a gap: health listing, single-pod and whole-workload logs, shell, exec, port-forward, restart, scale, describe, events, current usage, context and namespace switching, decoded secrets, cordon and drain, kubectl and Helm commands in the current namespace (kubie or kubens already set the namespace for any tool).
- Tasks that remain a few steps or more because of context the person assembles:
  - Identifying the full set of objects for one application when it is not an Argo CD Application or a Helm release.
  - Moving between tools during one investigation (k9s to stern to helm to argocd), re-entering context, namespace and name each time, unless k9s plugins bridge them.
  - Rollback, because of the revision lookup and the question of which system owns the release.
  - Root-cause triage across events, previous logs, node state and recent deploys.
  - Any question spanning several clusters where a merged answer is wanted, not concatenated output.
- Properties no single existing tool combines, according to the documentation read: a shared definition of protected environments applied to every action; operations scoped to a specific namespace, object name or label; and a tested, versioned, discoverable library of team operations with cluster context supplied to it.
- The strongest counter-evidence to a "gap" claim is k9s plus its plugin directory plus kubie: together they give one-key actions, per-context read-only and skins, typed inputs since June 2026, and bridges to stern, Helm, Argo CD and Flux. Any claimed gap should be tested against that combination specifically.

### Gaps
- Effort ratings are my assessment from documented syntax, not measured timings, and assume shell completion is installed.
- The table does not cover observability back ends, CI/CD pipelines or internal developer portals, which were out of scope and where some of the "many steps" items are solved in practice.
- EKS-specific tooling (eksctl, `aws eks` access entries, eks-node-viewer beyond its k9s plugin file) was not researched.
