# Platform tooling patterns: how organisations layer domain-specific operational tooling on Kubernetes (as of December 2026)

Evidence grading used throughout: **[fetched]** means I read the page itself; **[snippet]** means the claim comes from a search-result summary of that page and was not opened, so treat wording and numbers as less certain. Vendor marketing is labelled as such. Nothing here is about bcome itself.

## 1. What do teams actually build? Recurring categories of domain-specific operations

### Takeaway
The same dozen categories recur across published accounts, and almost every one is a thin, opinionated wrapper around four primitives: exec into a workload, run a one-off job cloned from a workload, call an internal HTTP/RPC endpoint, or query a datastore. What differs between organisations is not the primitive but the surrounding controls (who may run it, who approves it, where it is logged). Public evidence is strong for consoles, one-off jobs, feature flags, diagnostics and break-glass; it is thin for cache flushes, post-deploy smoke tests and "what version is where".

### Cited Findings

**Calling a service's admin or internal API**
- Monzo's 2022 deploy post shows its CLI issuing an RPC to `service.service-tiers` to fetch config for `service.stooge`; engineers "rarely need to interact with [Kubernetes] directly" [fetched] — [Monzo, May 2022](https://monzo.com/blog/2022/05/16/how-we-deploy-to-production-over-100-times-a-day)
- At QCon London 2026, Monzo (Suhail Patel) described an internal CLI covering interacting with microservices in production, managing service configuration and scheduling operations, used by engineers and non-engineers instead of notebooks or Postman scripts, with a multi-party authorisation step ("a second pair of eyes") for sensitive operations; the platform has over 3,000 microservices [fetched] — [InfoQ, 17 Mar 2026](https://www.infoq.com/news/2026/03/shipping-monzo/)
- GitHub's Actions on-call team exposes `.actions check plan <URL>` (analyses a customer's Actions run, including in private repos, by running parallel queries against Kusto logs, without the engineer needing direct access) and `.actions kusto annotation "<error text>"` (returns a link to a prebuilt query to gauge blast radius) [fetched] — [GitHub Blog, 1 Dec 2021, updated Jul 2024](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/)

**Database, console and cache access through the cluster**
- GOV.UK (EKS) documents `k exec -it deploy/content-store -- rails c` for a Rails console and `k exec -it deploy/frontend -- bash` for a shell as the standard path; cheatsheet updated 19 Mar 2026 [snippet] — [GOV.UK developer docs](https://docs.publishing.service.gov.uk/kubernetes/cheatsheet.html)
- A GOV.UK engineer's community repo wraps those into `eks-console` and `eks-rake` shell scripts taking environment (integration, staging, production) and app name; not official [snippet] — [govuk-eks-helpers](https://github.com/ollietreend/govuk-eks-helpers)
- GoCardless built "consoles": a user submits a `Console` object against a `ConsoleTemplate`, a controller creates a Job and Pod, then creates the Role and RoleBinding allowing only the owning user to exec into that pod; a `ConsoleAuthorisation` object records third-party approvals that must be present before the console starts. Stated purpose: avoid granting `pods/exec` on production workloads. CLI `theatre-consoles` can "create, list, attach to and authorise consoles" [fetched README + snippet of package docs] — [gocardless/theatre](https://github.com/gocardless/theatre), [console package docs](https://pkg.go.dev/github.com/gocardless/theatre/pkg/workloads/console)
- GitLab.com gives Rails console access through Teleport: `tsh login --proxy=production.teleport.gitlab.net`, `tsh request create --roles=<Role> --reason="<issue URL>"`, wait for approval in `#teleport-requests`, `tsh login --request-id=<id>`, `tsh ssh rails-ro@console-ro-01-sv-gprd`. Separate roles exist for prod read-only, prod read-write and a `...-rake` role; access expires after 12 hours [fetched] — [GitLab runbooks](https://runbooks.gitlab.com/teleport/Connect_to_Rails_Console_via_Teleport/)
- GitHub's `.actions check sql <service> <server>` runs an anomaly analysis on CPU, memory and worker percentage against history (IQR outliers), then suggests mitigations and links to queries; engineers get results "without needing extra resources or database access" [fetched] — [GitHub Blog, 2021](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/)

**Queue and topic inspection or replay**
- CrowdStrike recommends organisations "develop a command-line tool to automate common actions with dead letters" (view, redrive) so any on-call engineer can handle them without specialist knowledge [snippet] — [CrowdStrike engineering, 2021](https://www.crowdstrike.com/en-us/blog/three-best-practices-to-effectively-manage-failed-messages/)
- Notion reported that "the only way to interact with the dead-letter queue was through the AWS CLI with direct S3 access" and that debugging meant "having the right credentials", which motivated purpose-built tooling [snippet] — [Notion tech blog](https://www.notion.com/blog/building-observability-into-notions-dead-letter-queue)
- Unity ships a DLQ CLI with exactly four verbs: list events, fetch one by ID, replay, discard [snippet] — [Unity docs](https://docs.unity.com/en-us/triggers/tutorials/manage-dlq/cli.md)
- The native AWS option is limited: SQS DLQ redrive works "only for standard queues and does not support filtering and modifying messages while reprocessing them" [snippet] — [AWS News Blog, 2023](https://aws.amazon.com/blogs/aws/a-new-set-of-apis-for-amazon-sqs-dead-letter-queue-redrive/)

**Feature-flag and config toggles, including tenant-level targeting**
- GitLab.com toggles flags via ChatOps: `/chatops gitlab run feature set some_feature true`, percentage rollout `... set some_feature 25 --actors`, and tenant-scoped forms `--project=gitlab-org/gitlab`, `--group=gitlab-org`, `--user=myusername`, `--namespace=...`, `--organization=my-org`, `--feature-group=gitlab_team_members`; plus `feature get`, `feature delete`, `feature --help` [fetched] — [GitLab docs](https://docs.gitlab.com/development/feature_flags/controls/)
- Guard rails on that command: production changes must be run in Slack `#production`; the command fails if there are active severity 1 or 2 incidents or in-progress change issues and lists the blockers; unauthorised users get "Whoops! This action is not allowed. This incident will be reported." [fetched] — [GitLab docs](https://docs.gitlab.com/development/feature_flags/controls/)
- Every change is logged as an issue in `gl-infra/feature-flag-log` (user, time, environment, flag), noted on the flag's rollout issue, and posted as a Grafana annotation [fetched] — [GitLab docs](https://docs.gitlab.com/development/feature_flags/controls/)

**Data fixes and one-off jobs**
- GOV.UK's legacy route is `kubectl exec deploy/publishing-api -- rake ...`, with `kubectl cp` to push a local CSV into the pod first; page last updated 27 Jun 2024 and self-flagged as possibly out of date [snippet] — [GOV.UK developer docs](https://docs.publishing.service.gov.uk/manual/running-rake-tasks.html)
- GOV.UK's governed route (page updated 25 Nov 2026): `govuk-cli jobrequest create <deployment_or_pod_name> -- <command> <args...>` creates a `JobRequest` custom resource; a colleague runs `govuk-cli jobrequest review` and approves or rejects with a comment; on approval "Kubernetes will launch a new Job which copies the configuration of the deployment or pod you specified". "You cannot review your own JobRequests." Requests are immutable by design, restricted to the `apps` and `licensify` namespaces, auto-deleted after 30 days, and annotated with requester and reviewer AWS role ARNs. Jobs needing a CSV upload are not supported and still require the older process and the `fulladmin` role [fetched] — [GOV.UK developer docs](https://docs.publishing.service.gov.uk/kubernetes/job-requests/user-guide/)
- Shopify's `maintenance_tasks` Rails engine provides a web UI to start, pause and throttle collection-based data migrations; it is for one-off work (recurring work should use a scheduler); Shopify had to extend it to coordinate tasks across shards for the core monolith [snippet] — [Shopify/maintenance_tasks](https://github.com/Shopify/maintenance_tasks), [Rails at Scale, Jan 2023](https://railsatscale.com/2023-01-04-how-we-scaled-maintenance-tasks-to-shopify-s-core-monolith/)
- Close runs MongoDB upgrades as a parameterised Argo `WorkflowTemplate` wrapping an Ansible playbook to reduce manual steps [snippet] — [Close engineering](https://making.close.com/posts/upgrading-mongodb-using-argo-workflows/)

**Traffic shifting and canary control**
- Monzo rolled out automated rollbacks with Argo Rollouts across 2,100+ services deploying 100+ times a day, started from its command-line tool [snippet] — [Monzo, Nov 2022](https://monzo.com/blog/2022/11/02/argo-rollouts-at-scale)
- Argo Rollouts ships its day-two verbs as a kubectl plugin; `kubectl argo rollouts get` renders a live tree of a rollout (`-w` to watch) and `promote` and `retry` are named as routine operations [fetched] — [Argo Rollouts docs](https://argo-rollouts.readthedocs.io/en/stable/features/kubectl-plugin/)
- Zalando's StackSet controller exists to manage "application life cycle and traffic switching" between stacks at ingress level [snippet] — [stackset-controller](https://github.com/zalando-incubator/stackset-controller)

**Service-specific diagnostics bundles**
- Airbnb built `kubectl diagnose` and `kubectl podevents` plugins (wrapped by `k diagnose`) to automate collecting information on unready containers, related pod events and container logs [fetched] — [InfoQ, 8 Mar 2019](https://www.infoq.com/news/2019/03/airbnb-kubernetes-workflow)
- Replicated's Troubleshoot provides `kubectl support-bundle` and `kubectl preflight` as krew plugins driven by YAML specs made of collectors, redactors and analyzers (for example `deploymentStatus`, `textAnalyze`), so application owners define what to collect and what counts as a failure [snippet] — [replicatedhq/troubleshoot](https://github.com/replicatedhq/troubleshoot), [Replicated docs](https://docs.replicated.com/vendor/preflight-support-bundle-about)
- Robusta offers Python actions (`python_profiler`, `python_memory`, `python_debugger`) that attach to a running pod without restart, triggerable manually or from a Prometheus alert [snippet] — [Robusta docs](https://docs.robusta.dev/master/playbook-reference/triggers/manual-triggers.html)

**Deploy-time checks and guard rails**
- Monzo's pipeline blocks deploying to production a version never deployed to staging, records what happened and when, and the CLI warns about unapplied database migrations or undeployed commits from another branch [fetched] — [Monzo, May 2022](https://monzo.com/blog/2022/05/16/how-we-deploy-to-production-over-100-times-a-day)
- Lyft's Clutch encodes a runbook rule as code: block scaling a cluster down by more than 50% at once [fetched] — [Clutch announcement, 22 Jul 2020](https://clutch.sh/blog/2020/07/22/announcing-clutch/)

**Break-glass access** (detail in section 7)
- Monzo keeps backup "break glass" systems with minimal dependencies; any use triggers "very loud alerts, and will immediately page security on-call engineers" [fetched] — [Monzo, 30 Mar 2022](https://monzo.com/blog/2022/03/31/how-we-secure-monzos-banking-platform)

### Inferences
- The most-documented operations (console, rake or one-off job, flag toggle, DLQ replay, diagnostics) are all scoped to one application or one workload, and the target is addressed by app or deployment name rather than pod name. Tools resolve "the app" to a deployment, a container (GOV.UK defaults to container `app`, namespace `apps`) and an environment.
- "Copy the configuration of a running deployment into a one-off Job or pod" appears independently at GoCardless (consoles) and GOV.UK (JobRequests). It is the preferred alternative to `kubectl exec` into a serving pod wherever audit or isolation matters.
- File transfer into the workload is a recurring unsolved edge: GOV.UK's governed path explicitly cannot handle the CSV-upload case, forcing a fallback to the most privileged role.
- Read-only diagnostics that return links to dashboards or prebuilt queries (GitHub) are valued as much as mutating commands.

### Gaps
- Cache flushes: I found no first-party engineering write-up describing a cache-flush command; it appears only in generic "build an internal CLI" tutorials.
- Synthetic checks and smoke tests after deploy as an operator-invoked command: no first-party source found. Evidence is limited to deploy tools waiting on rollout status (Airbnb `k deploy`, krane) and preflight specs (Troubleshoot).
- "What version is where": no first-party source describing a dedicated command. Monzo's pipeline "records what happened and when"; Airbnb versions generated config and publishes to stable and beta channels ([InfoQ 2019](https://www.infoq.com/news/2019/03/airbnb-kubernetes-workflow)); neither describes the query surface.
- Tenant or customer-level operations beyond flag targeting and GitHub's per-run analysis: not found in public sources.

## 2. Published internal operational CLIs and kubectl wrappers: what each added and why

### Takeaway
Wrappers are built for three reasons, in roughly this order of frequency: to hide Kubernetes behind application-level nouns, to solve login and cluster selection, and to put controls (approval, audit, guard rails) around dangerous verbs. Several named companies (Stripe, Uber, Pinterest, Datadog, Skyscanner) have published nothing I could find about an operator-facing CLI, and the best public evidence comes from organisations with open handbooks (GitLab, GOV.UK, Wikimedia).

### Cited Findings

| Organisation / tool | What it adds over kubectl | Why built | Status and date |
|---|---|---|---|
| Airbnb `k` + `kube-gen` | `k generate`, `k build`, `k deploy` (creates namespaces, applies, waits for status), `k diagnose`; "opinionated wrapper for kubectl" that filters verbose output; custom `kubectl diagnose` and `kubectl podevents` plugins | 1,000+ engineers, 250+ critical services, ~500 deploys a day; abstract Kubernetes so teams keep ownership; common language between developers and infrastructure | Internal, not public. Described 2018 to 2019; current state unknown — [InfoQ, Mar 2019](https://www.infoq.com/news/2019/03/airbnb-kubernetes-workflow) [fetched] |
| Shopify `krane` | Ships changes to a namespace and verifies the outcome; "kubectl is a fantastic tool; krane uses it under the hood" | Developer-centric deploys; 2,000+ invocations per business day in 2019 | Open source, maintained by Shopify's Production Platform group — [Shopify/krane](https://github.com/Shopify/krane) [snippet], [KubeCon NA 2019 slides](https://raw.githack.com/mm-k8s-ug/kubecon-slides/master/slides/2019-kubecon-na/Krane%20A%20Developer-Centric%20Deploy%20Tool%20-%20Daniel%20Turner%20&%20Katrina%20Verey,%20Shopify%20-%20Krane.pdf) [snippet] |
| Zalando `zkubectl` (`zalando-kubectl`) | Drop-in kubectl replacement in Python: downloads the matching kubectl binary, writes `~/.kube/config` with an OAuth bearer token from `zign`, resolves cluster aliases through a Cluster Registry HTTP API (`zkubectl login playground`), passes everything else through; usable as a kubectl plugin | Authentication and cluster discovery across many clusters | Active: v1.36.3.441 released 2 Dec 2026, distributed with `pip install`; Python 3.11+ — [PyPI](https://pypi.org/project/zalando-kubectl/) [fetched] |
| Monzo internal CLI | Deploy with one command, RPC calls to services, config management, scheduling operations, second-approver flow | "A simple and opinionated user experience, over configurability"; less friction encourages smaller, safer changes | Active as of QCon London 2026 — [Monzo 2022](https://monzo.com/blog/2022/05/16/how-we-deploy-to-production-over-100-times-a-day), [InfoQ 2026](https://www.infoq.com/news/2026/03/shipping-monzo/) [fetched] |
| Lyft Clutch | Web UI and API with workflows, OIDC SSO, resource-level RBAC, automatic audit with sinks such as a Slackbot, coded guard rails, resolvers mapping internal names like `${application_name}-${environment}` to resources | On-call engineers "spending too long reading through runbooks and navigating complex tooling"; "Significant outages have occurred as the result of a user missing a warning in a runbook" | **Abandoned as open source**: GitHub repo archived 13 Feb 2026 — [announcement, Jul 2020](https://clutch.sh/blog/2020/07/22/announcing-clutch/) [fetched], [lyft/clutch](https://github.com/lyft/clutch) [snippet] |
| GoCardless `theatre` | CRDs and `theatre-consoles` CLI for approved, temporary consoles; `DirectoryRoleBinding` (RoleBindings from Google groups); Vault secret injection webhook | "doing the right thing is easy; it is difficult to make mistakes" | Open source; one listing shows last push Nov 2024, so possibly slowing — [gocardless/theatre](https://github.com/gocardless/theatre) [fetched README; activity date is snippet] |
| GOV.UK `govuk-cli` | `jobrequest create / review / logs` on top of kubectl and `gds-cli` AWS credentials | Peer-reviewed one-off commands instead of the `fulladmin` role | Active; docs updated 25 Nov 2026 — [GOV.UK docs](https://docs.publishing.service.gov.uk/kubernetes/job-requests/user-guide/) [fetched] |
| GitHub Hubot ChatOps | `.actions check ...`, deploy, mitigations, VM recycling, database upgrades from Slack | Playbooks too long to follow in an incident; "living incident playbook" | Described 2021, updated 2024 — [GitHub Blog](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/) [fetched] |
| GitLab ChatOps + Teleport | `/chatops gitlab run feature ...`; `tsh request create` for consoles | Audited, reduced standing access to production | Active — [docs](https://docs.gitlab.com/development/feature_flags/controls/), [runbooks](https://runbooks.gitlab.com/teleport/Connect_to_Rails_Console_via_Teleport/) [fetched] |
| Wikimedia Spicerack "cookbooks" | Python framework and `cookbook` runner for SRE automation: per-cookbook arg parser, dry-run flag, automatic locking, logging to the Server Admin Log, rollback hook, tree listing and interactive menu | Shared, reviewed automation for production infrastructure (hosts more than Kubernetes) | Active — [Wikitech](https://wikitech.wikimedia.org/wiki/Spicerack/Cookbooks), [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html) [fetched] |
| Adyen `kubectl-rexec` | Exec plugin that routes through an aggregated APIService proxy so commands and TTY keystrokes are audit-logged per user; a validating webhook blocks native `pods/exec` | "In our industry, it is imperative to have audit logs of such events"; TTY sessions over SPDY or WebSocket are not visible to Kubernetes audit logs | Published 17 Jan 2025 — [Adyen](https://www.adyen.com/knowledge-hub/kubectl-rexec-a-plugin-for-auditing-exec-commands) [fetched] |
| Spotify Backstage Kubernetes plugin | Service-centric view of workloads across clusters for service owners | Service owners should not need cluster-centric tools | Announced Jan 2021 — [Backstage blog](https://backstage.io/blog/2021/01/12/new-backstage-feature-kubernetes-for-service-owners) [snippet] |

- Conference slides for Airbnb additionally show `k ssh` and `k logs` taking `ENV` and `POD` arguments and `k status ENV=staging` printing the kubectl command it will run [snippet, not confirmed in the fetched article] — [Cebula, Airbnb slides](https://events19.linuxfoundation.org/wp-content/uploads/2017/12/Services-for-All-How-To-Empower-Engineers-with-Kubernetes-Melanie-Cebula-Airbnb.pdf)
- A 2017 Zalando cheat sheet shows `zkubectl login CLUSTER_ALIAS`, cluster listing, and ordinary verbs run through the wrapper (`zkubectl get deploy`, `zkubectl logs`) [snippet] — [kubernetes-on-aws cheat sheet](https://kubernetes-on-aws.readthedocs.io/en/update-docs/_downloads/kubernetes-cheat-sheet.pdf)

### Inferences
- Tools that survived a decade (zkubectl, krane, Monzo's CLI, Spicerack) share three traits: a named owning platform team, a narrow opinionated scope, and distribution through a normal package channel with frequent releases (zkubectl's version string implies several hundred builds).
- The wrapper pattern most often keeps kubectl pass-through intact (zkubectl, Airbnb `k`, krane) rather than replacing it. Users are not asked to give up the underlying tool.
- Printing the underlying kubectl command (Airbnb `k status`, k9s `confirm`) is a recurring trust-building feature: the wrapper teaches rather than hides.
- Clutch is a cautionary data point: the richest open-source "operational workflow framework" for this problem was archived in 2026 despite strong plumbing (auth, audit, resolvers). The sources do not say why.

### Gaps
- Monzo's CLI is widely referred to as "shipper" in community discussion, but neither the 2022 blog post nor the 2026 InfoQ report I fetched names it. Treat the name as unverified.
- Zalando's emergency or privileged access commands (often described as `zkubectl cluster-access request` and `approve`) and a traffic-switch subcommand: I could not verify these from any source I could open. The public repo URL returned 404 and PyPI documents only `login`.
- Stripe, Uber, Pinterest, Datadog and Skyscanner: two targeted searches returned no first-party description of an operator-facing Kubernetes CLI. This is absence of public evidence, not evidence of absence.
- Shopify's internal console or production-shell tooling: nothing public found beyond krane and maintenance_tasks.

## 3. Extension mechanisms and their limits for domain-specific operations

### Takeaway
Every lightweight mechanism (kubectl plugins, k9s plugins, shell, just, Task) gives you a command launcher and little else; every heavyweight mechanism (Backstage, Rundeck, Argo, portals) gives you governance but moves the operator out of the terminal and adds a platform to run. The middle ground, a typed framework that hands a command its context and controls, is what organisations build themselves (Spicerack, Monzo CLI, Clutch) because nothing off the shelf supplies it.

### Cited Findings

**kubectl plugins and krew**
- A plugin is "a standalone executable file, whose name begins with `kubectl-`" on `PATH`; "All args and flags are passed as-is to the executable"; "kubectl plugins must parse and validate all of the arguments passed to them" [fetched] — [Kubernetes docs](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- "The plugin mechanism does *not* create any custom, plugin-specific values or environment variables for a plugin process"; the older current-namespace variable "no longer happens" [fetched] — [Kubernetes docs](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- "It is currently not possible to create plugins that overwrite existing `kubectl` commands or extend commands other than `create`" [fetched] — [Kubernetes docs](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- Discovery is `kubectl plugin list`, which searches `PATH` and warns on name overlaps; krew index plugins "are not audited for security" [fetched] — [Kubernetes docs](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)
- Private distribution is supported: `kubectl krew index add <name> <git-url>` then `kubectl krew install <index>/<plugin>`; private artifacts need `.netrc` and `--enable-netrc`, and GitHub release artifacts on private repos do not support that auth method [snippet] — [krew custom indexes](https://krew.sigs.k8s.io/docs/developer-guide/custom-indexes), [krew private plugins](https://krew.sigs.k8s.io/docs/user-guide/private-plugins/)

**k9s plugins and hotkeys**
- Fields: `shortCut`, `override`, `confirm` ("lets you see the command that is going to be executed and gives you an option to confirm or prevent execution"), `dangerous` ("enables disabling the plugin when read-only mode is set"), `description`, `scopes` (resource views the plugin appears in, or `all`), `command`, `background`, `args`, `overwriteOutput`, `inputs` [fetched] — [k9s README](https://github.com/derailed/k9s)
- Context passed as environment variables: `$NAMESPACE`, `$NAME`, `$CONTAINER`, `$POD`, `$CLUSTER`, `$CONTEXT`, `$USER`, `$GROUPS`, `$KUBECONFIG`, `$FILTER`, `$RESOURCE_GROUP/VERSION/NAME`, and `$COL-<COLUMN>` for any visible column [fetched] — [k9s plugin docs](https://k9scli.io/topics/plugins)
- Inputs: "A maximum of 5 inputs per plugin is allowed"; types are `string`, `number`, `bool`, `dropdown`; referenced as `$INPUT_<NAME>` [fetched] — [k9s README](https://github.com/derailed/k9s)
- Per-cluster and per-context plugin files are supported (`$XDG_DATA_HOME/k9s/clusters/clusterX/contextY/plugins.yaml`); ad-hoc plugin directories since v0.40.9 [fetched] — [k9s plugin docs](https://k9scli.io/topics/plugins)
- Status: "NOTE: This is an experimental feature! Options and layout may change in future K9s releases" [fetched] — [k9s README](https://github.com/derailed/k9s)
- An open request (#3275) asks for richer plugin options such as select with autocompletion, multiselect and remembered defaults [snippet] — [k9s issue 3275](https://github.com/derailed/k9s/issues/3275)

**Shell functions, Makefiles, just, Task**
- Google's own account of where automation starts: "An SRE has a failover script in his or her home directory", later generalised into a shared script [fetched] — [Google SRE book, ch. 7](https://sre.google/sre-book/automation-at-google/)
- `just` recipe attributes: `[confirm]` (1.17.0) and `[confirm(PROMPT)]` (1.23.0) "Require confirmation prior to executing recipe"; `[group(NAME)]` and `[doc(DOC)]` (1.27.0); `[private]`; `[script(COMMAND)]`; `[arg(ARG, help=..., long=..., short=...)]` (1.46.0) and min/max arity (1.56.0); `[parallel]` dependencies (1.42.0) [fetched] — [just manual](https://just.systems/man/en/attributes.html)
- Task covers "enforcing requirements with `preconditions` and asking for confirmation", "requiring inputs, restricting allowed values and asking for missing values", "previewing commands", cleanup with `defer`, and loading Taskfiles over HTTP or Git with checksums (listed under Experiments) [fetched index page only] — [Task guide](https://taskfile.dev/docs/guide)

**Python or Go internal CLIs**
- Zalando (Python, pip), GOV.UK (`govuk-cli`), Monzo and Wikimedia (Python Spicerack) all chose a real programming language plus a framework over shell; sources in section 2.

**Backstage and developer portals**
- The Backstage Kubernetes client API exposes pod log retrieval and a delete-pod method; the permission framework can restrict `/clusters`, `/services/:serviceId`, `/resources` and `/proxy` endpoints [snippet] — [KubernetesProxyApi reference](https://backstage.io/api/stable/interfaces/_backstage_plugin-kubernetes-react.index.KubernetesProxyApi.html), [Kubernetes permissions docs](https://backstage.io/docs/next/features/kubernetes/permissions)
- Pod deletion in the UI is reported as off by default and enabled with a `kubernetes.frontend.podDelete.enabled` setting plus RBAC `delete` on pods [snippet; exact doc page not confirmed] — [Backstage Kubernetes plugin guide (Plural, vendor)](https://www.plural.sh/blog/backstage-kubernetes-plugin-guide/)
- A practitioner account: Backstage templates "do a solid job at day-1" but restarting or scaling a misbehaving service, promoting config or redeploying without a code change falls outside; the author used Port for day-2 [snippet; personal blog, non-authoritative] — [Golden Paths, Day-2 Operations](https://theblog-by6.pages.dev/golden-paths-day2-operations)
- Maintenance hazard: a scaffolder action built for a different Backstage version crashed the backend (Backstage 1.45) [snippet] — [Red Hat Developer Hub bug RHDHBUGS-2497](https://issues.redhat.com/browse/RHDHBUGS-2497)
- Port documents day-2 self-service actions (restart deployment, change replica count, ArgoCD rollback) dispatched to GitHub Actions, with manual approval, TTL and audit [snippet; vendor docs] — [Port: manage Kubernetes deployments](https://docs.port.io/guides/all/manage-your-kubernetes-deployment/), [Port approval workflows](https://www.docs.port.io/solutions/resource-self-service/setup-approval-workflows)

**Runbook automation platforms**
- Rundeck / PagerDuty Runbook Automation 5.8 added a Kubernetes plugin suite with dynamic cluster discovery for EKS, AKS and GKE, cloud-provider authentication and in-cluster execution from the Runner without Python; the open-source Community plugins are separate and require Python [snippet] — [Rundeck 5.8.0 release notes](https://docs.rundeck.com/docs/history/5_x/version-5.8.0.html), [Rundeck Kubernetes plugins overview](https://docs.rundeck.com/docs/manual/plugins/kubernetes-plugins-overview.html)
- StackStorm's most recent confirmed release is v3.9.0 on 10 Oct 2025 (drops Python 3.6, adds 3.10 and 3.11); the previous was v3.8.1 in Dec 2023, a 22-month gap [snippet] — [newreleases.io](https://newreleases.io/project/github/StackStorm/st2/release/v3.9.0), [StackStorm blog](https://stackstorm.com/2023/12/v3-8-1-released/)
- Shoreline: reported acquired by NVIDIA in June 2024 for about $100M; neither company confirmed at the time [snippet] — [SiliconANGLE, 19 Jun 2024](https://siliconangle.com/2024/06/19/nvidia-reportedly-acquires-incident-automation-startup-shoreline-100m/)
- **Airplane.dev (abandoned)**: acquired by Airtable, announced Jan 2024, service shut down 1 Mar 2024; users were pointed to Windmill and Retool, "neither a drop-in replacement"; a migration guide says no code export was provided [snippet; second claim is from a consultancy blog] — [The end of Airplane.dev](https://yolken.net/blog/end-of-airplanedev), [UI Bakery](https://uibakery.io/best-airplane-alternative)
- Windmill is open source and self-hostable, and claims many Airplane concepts map 1:1 [snippet; vendor claim] — [Windmill docs](https://windmill.dev/docs/compared_to/peers)
- Robusta: custom actions are Python functions; `@on_manual_trigger` playbooks can be run from the Robusta CLI with a resource name, namespace and kind, or over an in-cluster HTTP endpoint (external calls need a relay and signing key) [snippet] — [Robusta manual triggers](https://docs.robusta.dev/master/playbook-reference/triggers/manual-triggers.html)

**ChatOps**
- GitHub moved off a single shared deploy channel because, as the team grew, one room became hard to follow; it replaced it with one ChatOps command plus a UI overview [snippet] — [GitHub Blog, Jan 2021](https://github.blog/2021-01-25-improving-how-we-deploy-github/)
- Teleport's own docs flag a ChatOps security trade-off: reviews submitted through Slack "are bound to a Slack identity rather than the reviewer's Teleport identity, and bypass Teleport authentication", so "a compromised Slack account can approve requests" [snippet] — [Teleport Slack native reviews](https://goteleport.com/docs/identity-governance/access-requests/plugins/slack-review/)

**Executable runbooks and notebooks**
- Runme makes Markdown runnable (shell, Python, Ruby, JS and others via shebang); accepted as a CNCF Sandbox project on 21 Jan 2025 [snippet] — [runmedev/runme](https://github.com/runmedev/runme), [CNCF project page](https://presentations.cncf.io/projects/runme-notebooks/)
- Atuin Desktop ("Runbooks that Run") is in open beta under Apache 2.0 with terminal, script, database, HTTP, SSH, Kubernetes and Prometheus blocks, synced through Atuin Hub; v0.2.0 (24 Nov 2025) added an execution engine that runs runbooks "from any terminal, even if Atuin Desktop isn't installed" [snippet] — [Atuin blog](https://blog.atuin.sh/atuin-desktop-open-source/), [new execution engine](https://blog.atuin.sh/introducing-the-new-runbook-execution-engine/)
- Braintree's Runbook Ruby DSL offers `ask`, `confirm`, `notice`, `command`, `assert`, `wait`, noop mode, auto mode, resume from the failed step, and tmux layouts [fetched; release recency not shown on page] — [braintree/runbook](https://github.com/braintree/runbook)

**Argo Workflows for operational tasks**
- `WorkflowTemplate` and `ClusterWorkflowTemplate` are used as a reusable library of platform tasks; Argo Events can trigger from webhooks or schedules; cited downsides are operational overhead and the need to set parallelism limits [snippet; mixed-quality sources] — [Close engineering](https://making.close.com/posts/upgrading-mongodb-using-argo-workflows/), [Codefresh on WorkflowTemplates](https://codefresh.io/learn/argo-workflowtemplates)

### Inferences
- kubectl plugins provide naming and nothing else: no context, no argument parsing, no confirmation, no audit, no scoping to resource kinds, no testing support. Each plugin reimplements all of it.
- k9s plugins are the closest off-the-shelf analogue to "a command that only appears where it applies" (via `scopes` and per-context files) and they do receive context. Their ceiling is that a plugin is a single shell command line: at most five inputs, no validation beyond type, no conditional logic, no return value, no composition, no tests, no audit, and an interface the maintainers still label experimental. Scoping is by resource kind and context, not by namespace, name or label.
- just and Task supply confirmation, argument help, grouping and listing cheaply, but know nothing about clusters, namespaces or workloads; environment and credential selection must be hand-rolled in every recipe.
- Portals and runbook platforms solve approval and audit but require a server, a second identity model and, for Backstage, TypeScript plugin development tied to the portal's release cadence.
- Hosted "scripts as internal tools" products carry vendor-survival risk: Airplane shut down with weeks of notice and Shoreline was absorbed. Self-hostable or in-repo code avoided that failure mode.

### Gaps
- AWS Systems Manager Automation runbooks, Kestra, and StrongDM were named in the brief but I did not obtain usable primary sources on their use for Kubernetes day-two operations within the call budget.
- Shoreline's product status after the NVIDIA acquisition (sunset or retained) was not confirmed by any source found.
- Fiberplane and unSkript status: searches returned nothing; unverified.
- Jupyter-based runbooks (for example Netflix-style notebook operations): no source obtained.

## 4. The plumbing every such tool needs, and how hard it is to get right

### Takeaway
Published tools converge on the same plumbing list, and the items that take real engineering are not the obvious ones (argument parsing, tables) but identity-bound audit, approval by a second person, locking and concurrency, dry-run that is honest, and distribution that keeps every laptop current. The best public specification of the full set is Wikimedia's Spicerack plus the clig.dev guidelines.

### Cited Findings

**Knowing the current cluster, namespace and service**
- kubectl gives plugins no context at all (section 3); k9s injects it as environment variables; Clutch uses extensible "resolvers" to map internal naming such as `${application_name}-${environment}` to concrete resources [fetched] — [Clutch announcement](https://clutch.sh/blog/2020/07/22/announcing-clutch/)
- Zalando resolves cluster aliases through a Cluster Registry HTTP API so users type a name, not an API server URL [fetched] — [PyPI zalando-kubectl](https://pypi.org/project/zalando-kubectl/)
- GOV.UK bakes in defaults (`--container` defaults to `app`, `--namespace` to `apps`) [fetched] — [GOV.UK JobRequests](https://docs.publishing.service.gov.uk/kubernetes/job-requests/user-guide/)

**Credentials per environment**
- zkubectl writes kubeconfig with a short-lived OAuth token; GOV.UK requires `gds aws govuk-<account>-developer -s` before `govuk-cli`; GitLab requires `tsh login` and a request ID per elevated session (sources in sections 1 and 2).
- Notion's DLQ story shows the failure mode: the operation was possible only for people "having the right credentials" for raw AWS CLI and S3 [snippet] — [Notion](https://www.notion.com/blog/building-observability-into-notions-dead-letter-queue)
- GitHub's ChatOps explicitly removes the need to provision per-engineer database access for diagnostics [fetched] — [GitHub Blog](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/)

**Argument prompting and validation**
- clig.dev: "Always provide a way of passing input with flags or arguments"; "Only use prompts or interactive elements if `stdin` is an interactive terminal"; "If `--no-input` is passed, don't prompt or do anything interactive" [fetched] — [clig.dev](https://clig.dev/)
- Spicerack requires each cookbook to implement `argument_parser`; k9s caps prompts at five typed inputs; just added per-argument help and long/short options only in 1.46 (sources in sections 2 and 3).
- Google SRE workbook: automation must handle "input defensively, including input from upstream systems" [fetched] — [SRE workbook, Eliminating Toil](https://sre.google/workbook/eliminating-toil/)
- The canonical input-validation disaster: a Google decommissioning workflow where "the empty set was used as a special value, interpreted to mean 'everything'" sent nearly all CDN machines to disk erase; fixes were sanity checks, rate limiting and idempotency [fetched] — [SRE book, ch. 7](https://sre.google/sre-book/automation-at-google/)

**Confirmation and guard rails for production**
- clig.dev's three levels: mild (optional confirm), moderate ("You usually want to prompt"), severe ("make it hard to confirm by accident", for example typing the resource name, with a scriptable `--confirm` alternative) [fetched] — [clig.dev](https://clig.dev/)
- State-aware guards, not just prompts: GitLab blocks flag changes during severity 1 or 2 incidents and in-progress changes; Monzo blocks production deploys of versions not seen in staging; Clutch blocks scale-downs over 50% (sources in section 1).
- Second-person approval: Monzo ("a second pair of eyes"), GOV.UK ("You cannot review your own JobRequests... running the command alone is not enough so you cannot approve it accidentally"), GoCardless `ConsoleAuthorisation`, GitLab manager approval (sources in section 1).
- SRE workbook: "when automation wields admin-level powers, defensive software is crucial"; "Automation should default to human operators if it runs into an unsafe condition"; "even read operations, naively implemented, can spike device load and trigger outages"; automation should not rely on experienced operators catching errors [fetched] — [SRE workbook](https://sre.google/workbook/eliminating-toil/)

**Dry-run**
- clig.dev: offer `-n` / `--dry-run`: "Do not run the command, but describe the changes that would occur" [fetched] — [clig.dev](https://clig.dev/)
- Spicerack implements it globally: `cookbook -d` "will not `!log` and will not execute any RW operation in the infrastructure", and the framework exposes `dry_run` to cookbook code [fetched] — [Wikitech](https://wikitech.wikimedia.org/wiki/Spicerack/Cookbooks), [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html)

**Audit logging of who ran what where**
- Spicerack: each cookbook supplies `runtime_description`, "a string that will be used to log the cookbook action to SAL"; log lines carry `user@host`; opting out needs `--no-sal-logging` ("Use with CAUTION!") [fetched] — [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html), [Wikitech](https://wikitech.wikimedia.org/wiki/Spicerack/Cookbooks)
- GitLab logs each flag change as an issue plus a Grafana annotation; GOV.UK stores requester and reviewer AWS role ARNs as annotations on the Kubernetes objects; Clutch audits automatically with pluggable sinks (sources above).
- Adyen needed a custom aggregated API server and webhook just to audit `kubectl exec` content, because TTY sessions are opaque to Kubernetes audit logs [fetched] — [Adyen, Jan 2025](https://www.adyen.com/knowledge-hub/kubectl-rexec-a-plugin-for-auditing-exec-commands)
- Log retention bites one-off jobs: GOV.UK notes Kubernetes "cleans up Jobs after they have run", so the external log platform "may be the only source of logs later" [fetched] — [GOV.UK JobRequests](https://docs.publishing.service.gov.uk/kubernetes/job-requests/user-guide/)

**Output for humans and for machines**
- clig.dev: "Humans come first, machines second"; "Display output as formatted JSON if `--json` is passed"; `--plain` for grep-able tabular output; "Changing output for humans is usually OK" provided scripts use the stable formats [fetched] — [clig.dev](https://clig.dev/)
- Airbnb's `k` deliberately "filters out some kubectl's verbose output" [fetched] — [InfoQ 2019](https://www.infoq.com/news/2019/03/airbnb-kubernetes-workflow)
- 2026 development: Monzo argues that "good CLI interfaces also reduce token consumption when LLMs invoke tooling" and "Even for LLMs, calling out to deterministic tools leads to a much more reliable result" [fetched] — [InfoQ, Mar 2026](https://www.infoq.com/news/2026/03/shipping-monzo/)

**Composition**
- Spicerack lets one cookbook call another with `run_cookbook()`; "all logs will go to the parent cookbook log files" [fetched] — [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html)
- kubectl plugins compose only by filename nesting (`kubectl-foo-bar-baz`) [fetched] — [Kubernetes docs](https://kubernetes.io/docs/tasks/extend-kubectl/kubectl-plugins/)

**Concurrency, long-running and scheduled work**
- Spicerack "acquires an automatic lock for each run" keyed by cookbook name, retries for half an hour, lists current lock holders, supports `max_concurrency`, `lock_ttl` and per-target `lock_args`, and offers `--no-locks` for emergencies [fetched] — [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html)
- Shopify's maintenance tasks need pause, resume, throttle with back-off, lifecycle callbacks, and a force-pause for stuck runs (v2.7.0) [snippet] — [Shopify/maintenance_tasks](https://github.com/Shopify/maintenance_tasks)
- Port handles long-running or approval-gated actions asynchronously through run logs [snippet; vendor] — [Port docs](https://docs.port.io/create-self-service-experiences/)

**Error handling and recovery**
- Spicerack runs an optional `rollback` if `run` raises or returns non-zero, and reserves exit codes 90 to 99 for the framework [fetched] — [Spicerack docs](https://doc.wikimedia.org/spicerack/master/introduction.html)
- clig.dev: "Catch errors and rewrite them for humans"; "Make it recoverable... hit `<up>` and `<enter>` and it should pick up from where it left off"; "operations should be idempotent where possible" [fetched] — [clig.dev](https://clig.dev/)
- Braintree Runbook saves state at each step so a failed run resumes at the previous step [fetched] — [braintree/runbook](https://github.com/braintree/runbook)

**Discoverability and help**
- Lyft: engineers are on call only every four to six weeks, so tool familiarity fades; common alerts needed up to six information sources [fetched] — [Clutch announcement](https://clutch.sh/blog/2020/07/22/announcing-clutch/)
- Spicerack: `cookbook -l` prints a tree, `-lv` adds one-line descriptions, plus an interactive menu; GitHub: `.actions check help` lists subcommands and `.actions search <terms>` finds docs and playbooks; k9s prints the plugin description beside its shortcut in the menu for matching views (sources above).
- clig.dev: "Lead with examples"; "Suggest commands the user should run" [fetched] — [clig.dev](https://clig.dev/)

**Distribution and versioning**
- Observed channels: PyPI (zkubectl), Puppet-deployed checkout updated on merge (Spicerack cookbooks; "CI merges it... updates on the cumin hosts at the next Puppet run"), single binary containing frontend and backend (Clutch), krew custom index (kubectl plugins) (sources above).
- clig.dev: "If possible, distribute as a single binary"; interfaces should not change "without a lengthy and well-documented deprecation process"; avoid "time bombs" that depend on external servers [fetched] — [clig.dev](https://clig.dev/)
- Extension-host version skew is a real hazard (Backstage action built for another version crashing the backend; k9s plugin schema marked subject to change) (section 3).

**Testing without a cluster**
- Spicerack: unit tests via `tox -e py3N-unit`, and a `test-cookbook` script that checks out an unmerged change and runs cookbooks from that checkout (with `-d` dry-run available); CI enforces that each cookbook declares an owning team [fetched] — [Wikitech](https://wikitech.wikimedia.org/wiki/Spicerack/Cookbooks)

### Inferences
- Ranked by how often public tools had to build custom infrastructure for it: (1) content-level audit of interactive sessions, (2) peer approval bound to real identity, (3) locking and concurrency control, (4) state-aware guard rails that consult incident or change status, (5) distribution. Argument parsing and table output are solved by any CLI library.
- Dry-run is only trustworthy when the framework owns the side-effecting helpers. Spicerack can promise "no RW operation" because cookbooks act through framework libraries; a framework whose commands shell out freely cannot make the same promise.
- Audit works when it is a side effect of running the command through the framework (Spicerack, GitLab ChatOps, Clutch) and when opting out is itself a conspicuous flag.
- Ownership metadata on each command, enforced in CI (Wikimedia), is a cheap mechanism directly aimed at the bus-factor problem.
- Machine-readable output has gained a second consumer in 2026: AI agents invoking operational CLIs. Monzo treats the CLI as the deterministic tool layer for LLMs.

### Gaps
- Testing strategy for internal operational CLIs is almost undocumented publicly. Apart from Spicerack, no source described unit-testing commands against a fake cluster or recorded API. I cannot say how common it is.
- No source quantified the engineering cost of building this plumbing (person-months), only that platform teams own it.
- Multi-target fan-out (running one command across several services or environments) was not described in any first-party source beyond Argo loop patterns in lower-quality posts.

## 5. What makes internal tooling rot or get abandoned, and what makes it stick

### Takeaway
Rot is consistently attributed to automation living apart from the system it operates, running rarely, and having no named owner. Tools stick when they are owned as a product by a platform team, are the default path rather than a mandate, run often enough to stay honest, and stay thin. Quantitative claims about abandonment rates circulate but I could not trace any to a reliable primary source.

### Cited Findings
- Google: automation maintained separately from the core system "suffers from 'bit rot,' i.e., not changing when the underlying systems change"; rarely run automation is fragile because its feedback cycle is long [fetched] — [SRE book, ch. 7](https://sre.google/sre-book/automation-at-google/)
- Google's maturity path: no automation; externally maintained system-specific automation; externally maintained generic automation; internally maintained system-specific automation; systems that need no automation [fetched] — [SRE book, ch. 7](https://sre.google/sre-book/automation-at-google/)
- Google: "A platform also *centralizes mistakes*": a bug fixed in the code stays fixed for every run; and "once you have encapsulated some task in automation, anyone can execute the task" [fetched] — [SRE book, ch. 7](https://sre.google/sre-book/automation-at-google/)
- SRE workbook case-study lessons: "Repair automation is not fire and forget" (needs ongoing ownership and training of new engineers on legacy systems); "Make sure automation doesn't create new toil"; get a failure budget for new automation [fetched] — [SRE workbook](https://sre.google/workbook/eliminating-toil/)
- Fig (2021 to 2022 era post): "They do create a CLI tool, no one 'owns' it, and it falls apart. You build the tool and release it, but you underestimate how much maintenance work is involved." [snippet; fig.io no longer resolves in DNS as of Dec 2026, so the post could not be re-read] — [Fig blog](https://fig.io/blog/post/the-problem-with-building-internal-cli-tools)
- Vercel (vendor post): upkeep "often requires tribal knowledge from a developer or ops expert, meaning ownership wanes"; tools break when upstream systems change [snippet] — [Vercel blog](https://vercel.com/blog/stopping-the-slow-death-of-internal-tools)
- Familiarity decay: Lyft engineers on call every four to six weeks forget tools between rotations [fetched] — [Clutch announcement](https://clutch.sh/blog/2020/07/22/announcing-clutch/)
- Platform dependency risk: Airplane.dev shut down 1 Mar 2024 after acquisition; Lyft archived Clutch on 13 Feb 2026 [snippet] — [The end of Airplane.dev](https://yolken.net/blog/end-of-airplanedev), [lyft/clutch](https://github.com/lyft/clutch)
- What sticks, per Monzo: favour "a simple and opinionated user experience, over configurability"; make the tooling pleasant so engineers choose it [fetched] — [Monzo 2022](https://monzo.com/blog/2022/05/16/how-we-deploy-to-production-over-100-times-a-day)
- CNCF Platforms white paper (v1.0): platforms should be treated as a product, be self-service, reduce cognitive load, be "composable and enable product teams to use only parts of its offerings", and be delivered "with proper documentation"; platforms "pushed through top-down mandates tend to meet resistance"; build the thinnest viable layer; measure with active users and retention, satisfaction surveys, and DORA metrics [fetched] — [CNCF TAG App Delivery](https://tag-app-delivery.cncf.io/whitepapers/platforms/)
- DORA 2024: internal platforms associated with roughly 8% higher individual productivity and 6% at team level, but "Throughput and change stability saw decreases of 8% and 14%, respectively, which was a surprising result"; some coverage ties the drop to teams required to use the platform exclusively; teams that listened to developer feedback recovered [snippet; primary report not opened, check comparison groups before quoting] — [Google Cloud blog](https://cloud.google.com/blog/products/devops-sre/announcing-the-2024-dora-report), [The New Stack](https://thenewstack.io/dora-2024-ai-and-platform-engineering-fall-short/), [TechTarget](https://www.techtarget.com/searchITOperations/news/366615375/Google-DORA-issues-platform-engineering-caveats)
- Puppet/Perforce 2026 State of DevOps: Platform Engineering Edition (820 practitioners): 73% of mature platform organisations call platform maturity a critical or significant factor in AI success versus 44% of less mature ones [snippet; vendor survey] — [Perforce press release](https://www.perforce.com/press-releases/state-of-platform-engineering-2026), [Puppet report](https://www.puppet.com/resources/2026-state-of-platform-engineering)
- GitHub: codified commands let "subject matter experts codify their debugging practices into reusable commands, and on-call engineers can improve them over time" [fetched] — [GitHub Blog](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/)

### Inferences
- Tooling that lives in the same repository and review flow as the service or platform it operates (Google's "internally maintained system-specific automation", Wikimedia's Gerrit-reviewed cookbooks) rots less than tooling in a separate team's scripts directory.
- Frequency of use is the main anti-rot force. Commands used only in rare incidents are the ones most likely to be broken when needed; Monzo's regular testing of break-glass paths is the same principle applied deliberately.
- Being optional and composable matters for adoption: wrappers that keep kubectl pass-through let users adopt incrementally, consistent with the CNCF guidance and the DORA finding about exclusive-use mandates.
- Low authoring cost is a stickiness factor as well as a risk: Clutch claimed frontend features in "under an hour", and do-nothing scripts (section 6) exist precisely to lower activation energy. Low cost without ownership metadata produces many orphaned commands.

### Gaps
- Abandonment-rate figures ("20 to 30% within a year"; "abandoned or rewritten within 12 to 24 months", attributed second-hand to Retool's State of Internal Tools) surfaced in search results without a traceable primary source. I am not reporting them as findings.
- No source explains why Lyft archived Clutch.
- No Kubernetes-specific study of operational-tooling lifecycle (deprecation windows, ownership models for CLIs) was found.
- Team Topologies primary material was not fetched; the "thinnest viable platform" idea is cited only via the CNCF paper.

## 6. Runbooks: turning written procedures into executable steps

### Takeaway
Practitioners do not ask for full automation first. They ask for a path from prose to code that can stop halfway: steps that prompt a human, steps that run, checks between them, the ability to resume, and a link from the alert to the right entry point. The dominant idea since 2019 is gradual automation ("do-nothing scripting"); the 2025 to 2026 product wave (Atuin Desktop, Runme) packages the same idea as runnable documents.

### Cited Findings
- Dan Slimmon: "A do-nothing script is a script that encodes the instructions of a slog, encapsulating each step in a function"; it "doesn't actually *do* any of the steps"; "It feeds the user a step at a time and waits for them to complete each step manually"; "It lowers the activation energy for automating tasks, which allows the team to eliminate toil over time." Steps share a context object (for example a value pasted by the operator in step 4 is used in step 5) [fetched] — [Slimmon, 15 Jul 2019](https://blog.danslimmon.com/2019/07/15/do-nothing-scripting-the-key-to-gradual-automation/)
- Google SRE workbook endorses the same shape: "consider a partially automated approach as an interim step toward full automation", which "allows you to incrementally move toward full automation" [fetched] — [SRE workbook](https://sre.google/workbook/eliminating-toil/)
- Braintree's Runbook DSL, built on that idea, mixes human steps (`ask`, `confirm`, `notice`, `wait`) with machine steps (`command`, `assert`, `capture`), supports noop preview, auto mode, starting at any step and resuming after failure, and can render the same runbook to Markdown [fetched] — [braintree/runbook](https://github.com/braintree/runbook)
- Why prose runbooks fail under pressure: GitHub says playbooks are long with many logical steps, "following the playbook can be challenging", engineers know documentation exists but cannot find it fast, and commands become "a sort of living incident playbook" [fetched] — [GitHub Blog](https://github.blog/engineering/infrastructure/using-chatops-to-help-actions-on-call-engineers/)
- Lyft: "Significant outages have occurred as the result of a user missing a warning in a runbook"; the fix was to code runbook rules into the tool rather than rely on training [fetched] — [Clutch announcement](https://clutch.sh/blog/2020/07/22/announcing-clutch/)
- Two automation classes are distinguished by practitioners: human-in-the-loop ("a series of scripts that a user runs, and it requires their judgment") versus end-to-end [snippet; vendor] — [Shoreline blog](https://shoreline.io/blog/what-is-runbook-automation)
- Alert-to-runbook linking is by convention, not mechanism: `runbook_url` is a standard annotation alongside `summary` and `description`, surfaced in notifications through templates; Prometheus does not enforce it and there is no native "run this" field [snippet] — [Grafana alerting docs](https://grafana.com/docs/grafana/latest/alerting/fundamentals/annotation-label/)
- PagerDuty Automation Actions attach Rundeck jobs to incidents so "responders will be able to run this action on incidents", passing the incident ID as an argument and posting diagnostics to the incident timeline; a Kubernetes-logs diagnostic is a documented example; argument-name mismatches between action and job are a common failure [snippet] — [PagerDuty docs](https://support.pagerduty.com/docs/automation-actions), [Rundeck automated diagnostics: Kubernetes logs](https://docs.rundeck.com/docs/learning/solutions/automated-diagnostics/examples/auto-incident-kubernetes-logs.html)
- Robusta triggers the same Python actions either automatically from a Prometheus alert or manually by an operator [snippet] — [Robusta docs](https://docs.robusta.dev/master/playbook-reference/triggers/manual-triggers.html)
- Runnable-document tools: Runme (Markdown cells, CNCF Sandbox since Jan 2025) and Atuin Desktop (blocks for terminal, scripts, databases, HTTP, Kubernetes, Prometheus; headless execution since Nov 2025). A forum critic argued Org-mode already covers much of this and that scripting should take priority over dashboards [snippet] — [runmedev/runme](https://github.com/runmedev/runme), [Atuin blog](https://blog.atuin.sh/atuin-desktop-runbooks-that-run/)

### Inferences
- What practitioners want, synthesised from the sources: (a) one entry point per procedure, discoverable from the alert; (b) steps that can be manual today and automated later without restructuring; (c) checks or assertions between steps; (d) shared state passed between steps; (e) resume after a failed step; (f) a preview mode; (g) visibility of what was run to the rest of the incident channel; (h) the same artefact readable as documentation.
- The alert-to-command link is the weakest joint. `runbook_url` points to a page; getting from that page to a parameterised command for the affected service and environment is manual everywhere except PagerDuty-plus-Rundeck and Robusta, which need a server-side platform.
- Diagnostic (read-only) steps are automated first and most safely; GitHub's examples are almost entirely diagnostics that end in suggested mitigations rather than automatic ones.

### Gaps
- No controlled evidence on MTTR impact of executable versus prose runbooks was obtained. The "50%" figure in an incident.io title is vendor marketing and was not examined.
- Adoption data for Runme and Atuin Desktop among SRE teams: none found.
- Jupyter-based operational runbooks: not researched to source.

## 7. Access patterns for domain operations, 2024 to 2026, and what auditors require

### Takeaway
The direction is uniform: no standing production access, time-boxed elevation requested from the CLI with a reason linked to a ticket, approval by someone else, and an audit trail that captures what was done rather than only that a session existed. The hard technical problem is interactive sessions: Kubernetes audit logs do not see inside `exec`, so organisations either proxy and record (Teleport, Adyen's rexec) or avoid interactive exec by turning operations into reviewable one-shot commands (GOV.UK, GoCardless, Monzo).

### Cited Findings
- Monzo: "Direct infrastructure access is limited to exceptional situations only"; "We prefer technically enforceable policies over paper-driven processes"; where access is granted it goes through Teleport as an auditing proxy with full session playback, because metadata-level logs (who, which server, when) are not enough for production shells; controls "work in a 'fail-closed' manner" [fetched] — [Monzo, 30 Mar 2022](https://monzo.com/blog/2022/03/31/how-we-secure-monzos-banking-platform)
- Monzo break-glass: backup systems with minimal dependencies, tested regularly by engineers; any use will "trigger very loud alerts, and will immediately page security on-call engineers", requires multi-party authorisation where necessary, and keeps the same audit scope and user identification [fetched] — [Monzo, 2022](https://monzo.com/blog/2022/03/31/how-we-secure-monzos-banking-platform)
- GitLab: request reason "must include a permanent link to a GitLab issue or similar record"; requests without it are rejected; access lasts 12 hours; read-write production console needs change-management review and typically cannot be approved by engineering managers alone; non-production read-only is granted by default with no request [fetched] — [GitLab runbooks](https://runbooks.gitlab.com/teleport/Connect_to_Rails_Console_via_Teleport/)
- GitLab also maintains a break-glass entitlement needing no approver, "intended to be used during an incident response when there is low team member availability" [snippet] — [GitLab runbooks: breakglass](https://runbooks.gitlab.com/cells/breakglass/)
- GitLab policy: Teleport provides "audited access to terminal and CLI tools such as Database Access and the Rails Console" [snippet] — [GitLab handbook](https://handbook.gitlab.com/handbook/engineering/gitlab-com/policies/teleport/)
- Teleport: resource access requests let a user request a specific Kubernetes namespace (covering its resources and nothing in other namespaces); roles can scope by kind, namespace and name pattern; "Just-in-time Access Requests are a feature of Teleport Enterprise"; approval workflows integrate with Slack, PagerDuty and Jira [snippet] — [Teleport resource requests](https://goteleport.com/docs/ver/17.x/identity-governance/access-requests/resource-requests/), [Teleport Kubernetes page (marketing)](https://goteleport.com/teleport/kubernetes/)
- Teleport 19 added requesting specific principals in JIT requests, but only for SSH nodes and AWS accounts, with other resource types promised later [snippet] — [Teleport changelog](https://goteleport.com/docs/changelog/)
- Adyen: Kubernetes audit logs record that an exec happened but not what was typed in a TTY (SPDY before v1.30, WebSocket from v1.30); rexec records command parameters for non-TTY exec and every keystroke for TTY sessions, tied to user identity, and blocks the native path with a webhook (`failurePolicy: Fail`) [fetched] — [Adyen, 17 Jan 2025](https://www.adyen.com/knowledge-hub/kubectl-rexec-a-plugin-for-auditing-exec-commands)
- AWS Systems Manager just-in-time node access launched 29 Apr 2025: approval policies evaluated in order (deny, auto-approve, manual), command logging, RDP recording to S3; sessions are not terminated automatically so maximum duration and idle timeouts must be set; it targets nodes, not Kubernetes workloads [snippet] — [AWS What's New](https://aws.amazon.com/about-aws/whats-new/2025/04/aws-systems-manager-just-in-time-node-access), [AWS docs](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-just-in-time-node-access.html)
- AWS TEAM (Temporary Elevated Access Management) is an open-source request, approve and auto-revoke workflow on IAM Identity Center; deleting the assignment does not immediately end already-issued role sessions [snippet] — [AWS Security Blog](https://aws.amazon.com/blogs/security/temporary-elevated-access-management-with-iam-identity-center)
- EKS: access entries (Cluster Access Management API) are recommended over the deprecated `aws-auth` ConfigMap, and allow cluster access to be restored through the EKS API when federated identity fails [snippet] — [EKS best practices](https://docs.aws.amazon.com/eks/latest/best-practices/cluster-access-management.html), [AWS Containers blog](https://aws.amazon.com/blogs/containers/break-glass-access-for-amazon-eks-when-federated-identity-fails/)
- Command-level rather than session-level control: GOV.UK JobRequests (immutable request, mandatory second reviewer, 30-day retention of request and review objects), GoCardless consoles (per-user exec only on a dedicated pod), Monzo's second approver (sources in section 1).
- PCI DSS v4.0 Requirement 10.2 requires audit logs that support detecting anomalies and forensic analysis; 10.2.1.1 covers individual user access to cardholder data and 10.2.1.2 covers "all actions taken by any individual with administrative access"; sub-requirements were renumbered in v4.0 and v4.0.1, so check numbering before citing [snippet; assessor training material, not the standard itself] — [KirkpatrickPrice](https://audit.kirkpatrickprice.com/videos/pci-v4-0-10-2-1-audit-logs-are-enabled-and-active), [ManageEngine summary](https://www.manageengine.com/log-management/compliance/pci-dss-requirement-10.html)
- Monzo's log-integrity control: audit pipelines use append-only permissions [fetched] — [Monzo, 2022](https://monzo.com/blog/2022/03/31/how-we-secure-monzos-banking-platform)

### Inferences
- What security and audit functions ask of operational tooling, as evidenced by the controls these organisations built: individual identity on every action (no shared accounts); a recorded reason linked to a ticket or incident; separation of duties (requester cannot approve); time-bound elevation; content-level record of privileged actions; tamper-resistant log storage outside the operator's control; a break-glass path that is louder, not quieter, than the normal path; fail-closed behaviour.
- A purpose-built command with named parameters is inherently more auditable than a shell session: "who ran `replay-dlq --queue X --env prod` with which arguments" satisfies an "all actions by administrators" requirement far more cheaply than keystroke capture. This is the stated or implied motivation behind GOV.UK, GoCardless and Monzo's designs.
- Client-side audit logging from a CLI on an engineer's laptop is not sufficient on its own for these requirements, because the operator controls the client. Every example above enforces or records server-side (Teleport proxy, Kubernetes custom resources, aggregated API server, ChatOps bot, CloudTrail).
- Tiering by environment and by read versus write is standard: GitLab grants non-production read-only with no request and gates production read-write behind change management.
- Access tooling increasingly lives in the same CLI flow as the operation (`tsh request create`, `govuk-cli jobrequest review`), so approval latency is part of the on-call experience.

### Gaps
- StrongDM: no primary source obtained.
- SOC 2 and ISO 27001 specific expectations for production access tooling: the one search returned only PCI material. The auditor requirements above are therefore evidenced for PCI DSS and by practitioner controls, not for SOC 2 criteria directly.
- Whether Teleport's Kubernetes session recording captures `kubectl exec` content in the same way as SSH, and whether resource requests extend to individual pods and exec verbs in current versions, was not confirmed from official docs; the changelog suggests Kubernetes lags SSH for some JIT features.
- No official AWS guidance was found on routing EKS access-entry grants through TEAM approvals; that integration appears to be left to the customer.
- Most vendor material in this area (hoop.dev, Twingate, Rafay, Infisical posts) is marketing and was excluded as evidence.
