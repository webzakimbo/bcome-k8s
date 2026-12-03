# SRE workflows on production Kubernetes: incident response and routine operations (as of December 2026)

Conventions used in these notes. Workflows carry IDs (IR-n for incident response, OP-n for routine operations) so they can be referenced. A source is one I opened unless it is marked "(search summary only)", which means I saw only a search-engine summary of it. Opened pages were read through a fetch tool that extracts and condenses page text, and Hacker News comments were read through the Algolia search API, so verbatim quotes should be spot-checked against the linked page before being published. Source age is flagged where it matters: the Google SRE book is 2016, the SRE workbook is 2018, the k8s.af stories run 2017 to 2023, the learnkube flowchart is May 2024. Vendor surveys (Komodor, Catchpoint, Spectro Cloud, Grafana) are marked as such. The GitLab runbook describes GKE, not EKS. Cited Findings contain only sourced statements; the step-by-step synthesis (questions answered, information carried between steps, where the workflow leaves the cluster) is in Inferences.

## 1. Incident response: first-fifteen-minutes triage sequences for the frequent failure modes

### Takeaway

Triage follows one bottom-up spine (pod status, describe and events, current and previous logs, owning controller and rollout history, Service and EndpointSlices, Ingress, node) and branches on pod state. Almost every branch is a chain of three to eight commands in which the operator hand-carries identifiers (namespace, hashed pod name, container name, label selector, revision number, node name, claim name, generated request names) from one output into the next command, and several branches end outside the cluster (image registry, EC2 and Auto Scaling, VPC subnets, load balancer, IAM, the Git or deploy repository).

### Cited Findings

**Common spine and time pressure**

- The official procedure first decides whether the problem is in Pods, the controller or the Service, then starts with `kubectl describe pods ${POD_NAME}` ("Are they all Running? Have there been recent restarts?") and branches on Pending, Waiting, Terminating, crashing, or running-but-wrong — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
- The learnkube flowchart (May 2024) store debugging bottom-up: "start with the Pods and move up the stack with Service and Ingress". Step 1 `kubectl get pods` (Running and Ready?), step 2 `kubectl describe service` (Endpoints) plus `kubectl port-forward service/<service-name> 3000:80`, step 3 `kubectl describe ingress` (Backend column) plus a port-forward to the ingress controller pod. It states "Most of the time, the issue is in the Pod itself" and names four tools to be combined: `kubectl logs`, `kubectl describe pod`, `kubectl get pod`, `kubectl exec -ti <pod name> -- bash` — [learnkube: A visual guide on troubleshooting Kubernetes deployments](https://learnkube.com/troubleshooting-deployments)
- `kubectl describe pod` is the single densest view: per-container state (Waiting, Running, Terminated), Ready, Restart Count, the pod Ready condition, and Events with "From", "Reason" and "Message" — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Response-time expectation at Google is "5 minutes for user-facing or otherwise highly time-critical services"; a 99.99% target allows roughly 13 minutes of downtime per quarter (2016 source) — [Google SRE book: Being On-Call](https://sre.google/sre-book/being-on-call/)
- Komodor's 2025 vendor survey reports a median time-to-detect of nearly 40 minutes and median time-to-resolve of more than 50 minutes for high-impact outages, five engineers involved per incident on average, and only 20% of incidents resolved without escalation — [Cloud Native Now coverage of the Komodor 2025 Enterprise Kubernetes Report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)

**IR-1 CrashLoopBackOff**

- Runbook diagnosis order: (1) `kubectl -n $NAMESPACE get pod $POD`, (2) `kubectl -n $NAMESPACE describe pod $POD` for events, (3) `kubectl -n $NAMESPACE logs $POD -c $CONTAINER`, (4) review the pod template: priority, resource requests and limits, readiness and liveness probes (wrong port or command, timeouts too short) — [kubernetes-mixin runbook: KubePodCrashLooping](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- Further causes the runbook tells the operator to check: slow start under constrained CPU or memory, waiting on another service such as a database, misconfiguration that crashes on start, missing ConfigMaps, Secrets or volumes, read-only filesystem, wrong container user, missing capabilities — [kubernetes-mixin runbook: KubePodCrashLooping](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- Stated impact: service degradation, rolling upgrades cannot complete, and apps may skip required tasks such as data migrations — [kubernetes-mixin runbook: KubePodCrashLooping](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- The crash log of the previous container instance needs a separate flag: `kubectl logs --previous ${POD_NAME} -c ${CONTAINER_NAME}`; learnkube says to use it "if the container restarts too quickly" — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/); [learnkube](https://learnkube.com/troubleshooting-deployments)
- `kubectl exec` is unusable when the container has crashed or the image has no shell (the docs show `exec: "sh": executable file not found in $PATH`). The alternatives are an ephemeral container (`kubectl debug -it POD --image=busybox:1.28 --target=CONTAINER`) or a copy of the pod with the command overridden (`kubectl debug myapp -it --copy-to=myapp-debug --container=myapp -- sh`); `--container` must be given or kubectl adds a new container instead — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Adding an ephemeral container needs `update` on `pods/ephemeralcontainers`, which "is intentionally not part of the default admin and edit user-facing ClusterRoles"; ephemeral containers are also checked against Pod Security Standards, so `--profile=baseline` or `--profile=restricted` may be required — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Rolling back is the documented response when a Deployment "is not stable, such as crash looping" — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)

**IR-2 OOMKilled**

- The signal is spread over three views: `kubectl get pod` shows STATUS `OOMKilled` and a rising RESTARTS count; `kubectl get pod -o yaml` shows `lastState.terminated.reason: OOMKilled` with `exitCode: 137`; `kubectl describe pod` shows `Warning BackOff Back-off restarting failed container`; `kubectl describe nodes` shows `Warning OOMKilling Memory cgroup out of memory: Kill process ...` — [Kubernetes: Assign Memory Resources to Containers and Pods](https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/)
- The kubelet restarts an OOM-killed container "as with any other type of runtime failure", so the pod alternates between OOMKilled and Running — [Kubernetes: Assign Memory Resources](https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/)
- Node-level variant: pods without requests or limits led to SystemOOM on the node and pods being killed (Blue Matador, 2019); roughly 11 of the 59 public failure stories involve OOM kills or memory limits (older sources; tally is an approximate count made during this research from the listing's "involved" tags) — [k8s.af](https://k8s.af/)
- A March 2026 Komodor talk analysing "more than 1 million production Kubernetes failures" lists resource exhaustion (OOMKilled pods, memory leaks) as the first of six recurring categories; the abstract gives no shares — [SCALE 23x talk abstract](https://socallinuxexpo.org/scale/23x/presentations/why-your-kubernetes-cluster-will-fail-lessons-1-million-real-world)

**IR-3 ImagePullBackOff**

- Causes: wrong image name or tag, or a private registry without credentials; the fix for the latter is a Secret referenced by the Pods — [learnkube](https://learnkube.com/troubleshooting-deployments)
- Official checks for a Waiting pod: the image name is correct, the image has been pushed to the registry, and the image can be pulled manually (`docker pull <image>`), the last two being outside the cluster — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
- "Image pull errors" is one of the six listed causes of a Deployment that never completes — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)

**IR-4 Pods Pending or unschedulable**

- A Pending pod "cannot be scheduled onto a node"; the reason is in the scheduler messages of `kubectl describe pod`; the named causes are insufficient CPU or memory (delete pods, lower requests, or add nodes) and `hostPort` use — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
- Example event: `FailedScheduling No nodes are available that match all of the following predicates:: Insufficient memory (3)`; scheduling is by requests, not usage — [Kubernetes: Assign Memory Resources](https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/)
- learnkube's Pending branch checks, in order: the scheduler is running, cluster resources, ResourceQuota, a Pending PersistentVolumeClaim; quota errors are found with `kubectl get events --sort-by=.metadata.creationTimestamp` rather than on the pod — [learnkube](https://learnkube.com/troubleshooting-deployments)
- The node side is read from `kubectl describe node`: Taints, Conditions, Capacity and Allocatable (cpu, memory, pods), Non-terminated Pods with their requests and limits, Allocated resources — [Kubernetes: Debug Clusters](https://kubernetes.io/docs/tasks/debug/debug-cluster/)
- On EKS the cause can sit outside the cluster: managed node group error codes include `InsufficientFreeAddresses` (subnet has no free IPs for new nodes), `InstanceLimitExceeded`, `AsgInstanceLaunchFailures` and `NodeCreationFailure` — [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)
- IP exhaustion blocking scale-up has a public precedent (loveholidays, GKE, 2020, older) — [k8s.af](https://k8s.af/)

**IR-5 Failed or stuck rollout**

- A Deployment "may get stuck trying to deploy its newest ReplicaSet without ever completing" because of insufficient quota, readiness probe failures, image pull errors, insufficient permissions, limit ranges, or application runtime misconfiguration — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- Detection: `kubectl rollout status deployment/NAME` returns a non-zero exit code and `error: deployment "nginx" exceeded its progress deadline` once `.spec.progressDeadlineSeconds` passes; the Deployment gets condition `Progressing=False, reason: ProgressDeadlineExceeded` — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- "Kubernetes takes no action on a stalled Deployment other than to report a status condition"; the rollback decision is left to a person or a higher-level orchestrator — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- "What changed" is answered with `kubectl rollout history deployment/NAME` and then `--revision=N` per revision; the CHANGE-CAUSE column is only filled if someone or some tool sets the `kubernetes.io/change-cause` annotation, and the `--record` flag that used to fill it is deprecated — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- GitLab's on-call runbook compares revisions by running `kubectl -n gitlab rollout history deployment/<name> --revision <n>` for two revisions and diffing the output, and finds the change timestamp in the cloud audit log (filter `protoPayload.methodName="io.k8s.apps.v1.deployments.patch"`), which is outside the cluster (GKE) — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Rollback: `kubectl rollout undo deployment/NAME` or `--to-revision=N`; 10 old ReplicaSets are kept by default (`revisionHistoryLimit`), setting it to 0 removes the ability to roll back, and "You cannot rollback a paused Deployment until you resume it" — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- Komodor's 2025 vendor report attributes 79% of incidents to "recent system changes" — [Cloud Native Now coverage of the Komodor 2025 report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)
- The alert catalogue treats rollout problems per controller kind: Kube Deployment Replicas Mismatch, Kube Deployment Generation Mismatch, Kube StatefulSet Update Not RolledOut, Kube DaemonSet Rollout Stuck, Kube HPA Replicas Mismatch — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)

**IR-6 Readiness or liveness probe failures**

- A pod that is Running but not Ready has a failing readiness probe and receives no Service traffic; the evidence is in the Events section of `kubectl describe` — [learnkube](https://learnkube.com/troubleshooting-deployments)
- A failed liveness probe is one of the three named causes of CrashLoopBackOff — [learnkube](https://learnkube.com/troubleshooting-deployments)
- The Ready condition means the pod "should be in the load-balancing pools of matching Services"; with no readiness probe the container is assumed ready — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- The runbook's probe checks are wrong port or command and timeouts too short — [kubernetes-mixin runbook: KubePodCrashLooping](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- Probe-caused outages appear in public postmortems (NRE Labs 2018, ThredUP 2018; older) — [k8s.af](https://k8s.af/)

**IR-7 Node NotReady or resource pressure**

- Sequence in the official guide: `kubectl get nodes`, then `kubectl describe node NAME` (Taints such as `node.kubernetes.io/unreachable:NoExecute`, Lease RenewTime, Conditions MemoryPressure, DiskPressure, PIDPressure and Ready, which read `Unknown` with "Kubelet stopped posting node status" on a dead node, plus Allocated resources and Events), then `kubectl get node NAME -o yaml`; pods on the node are evicted after five minutes of NotReady — [Kubernetes: Debug Clusters](https://kubernetes.io/docs/tasks/debug/debug-cluster/)
- The runbook takes the node name from the alert's `node` label, runs `kubectl get node $NODE -o yaml`, and its mitigation is to fix what prevents replacement and then terminate the instance, which is a cloud-side action — [kubernetes-mixin runbook: KubeNodeNotReady](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubenodenotready/)
- Evacuation: `kubectl drain --ignore-daemonsets <node name>`; evictions respect PodDisruptionBudgets and "Any drains that would cause the number of healthy replicas to fall below the specified budget are blocked"; `kubectl uncordon <node name>` afterwards if the node stays — [Kubernetes: Safely Drain a Node](https://kubernetes.io/docs/tasks/administer-cluster/safely-drain-node/)
- GitLab's drain form is `kubectl drain --force --ignore-daemonsets --delete-emptydir-data --grace-period=10 "$node"`, pausing between nodes to confirm each — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Going onto the node: `kubectl debug node/mynode -it --image=ubuntu` mounts the node root at `/host` in host namespaces but is not privileged unless `--profile=sysadmin` is used, and leaves a `node-debugger-...` pod to delete; GitLab instead uses SSH through the cloud provider's tunnel and then `crictl ps`, `crictl exec`, `nsenter` — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/)
- EKS: a NotReady node "can occur for various reasons, such as the node lacking sufficient resources for CPU, memory, or available disk space"; diagnostics are collected on the node with `/etc/eks/log-collector-script/eks-log-collector.sh`; kubelet errors such as `Container runtime network not ready ... cni config uninitialized` and `Unable to register node ... Unauthorized` point to IAM access entries or the `aws-auth` ConfigMap — [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)
- NotReady nodes figure in roughly 12 of 59 public failure stories, including one where all pods of a service sat on a single failing host (Moonlight, 2019; older; approximate tally) — [k8s.af](https://k8s.af/)

**IR-8 DNS and service-to-service connectivity**

- DNS sequence: create a `dnsutils` pod, `kubectl exec -i -t dnsutils -- nslookup kubernetes.default`, `cat /etc/resolv.conf` in the pod (search path, nameserver, `options ndots:5`), `kubectl get pods --namespace=kube-system -l k8s-app=kube-dns`, `kubectl logs --namespace=kube-system -l k8s-app=kube-dns`, `kubectl get svc --namespace=kube-system`, `kubectl get endpointslice -l kubernetes.io/service-name=kube-dns --namespace=kube-system`, then edit the `coredns` ConfigMap to add the `log` plugin and re-read logs, then check the `system:coredns` ClusterRole, then retry with `<service-name>.<namespace>` — [Kubernetes: Debugging DNS Resolution](https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/)
- Service sequence, each step answering one question: start a throwaway shell (`kubectl run -it --rm --restart=Never busybox ... sh`); are the backend pods running (`kubectl get pods -l app=hostnames`, collect pod IPs with a go-template, `wget` each `IP:port`); does the Service exist (`kubectl get svc`); do NetworkPolicy ingress rules apply; does the name resolve (`nslookup hostnames`, `hostnames.default`, FQDN); does it work by ClusterIP; is it defined correctly (`kubectl get service hostnames -o json`: port, targetPort, named ports, protocol); does it have EndpointSlices (`kubectl get endpointslices -l kubernetes.io/service-name=hostnames`); are the pods working when hit directly; is kube-proxy working (on the node: `iptables-save | grep hostnames` or `ipvsadm -ln`) — [Kubernetes: Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/)
- The most common Service fault named is a selector that does not match pod labels (example: Service selects `app=hostnames`, Deployment labels `run=hostnames`), followed by a wrong `targetPort` — [Kubernetes: Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/); [learnkube](https://learnkube.com/troubleshooting-deployments)
- The walkthrough explicitly carries values forward: the label `app=hostnames`, three pod IPs, container port 9376, Service port 80, ClusterIP 10.0.1.175, and the cluster DNS IP — [Kubernetes: Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/)
- DNS, conntrack and `ndots:5` are the largest single category in public failure stories (about 16 of 59; older; approximate tally), for example Zalando's total DNS outage from CoreDNS OOM kills — [k8s.af](https://k8s.af/)
- In OpenAI's 11 December 2024 outage, "DNS caching made the issue far less visible until the rollouts had begun fleet-wide"; services failed over the following 20 minutes as cached records expired — [OpenAI incident write-up](https://status.openai.com/incidents/ctrsv3lwd797)

**IR-9 Ingress or load balancer errors**

- Sequence: `kubectl describe ingress my-ingress` and read the Backend column (empty or error means a wrong `service.name` or `service.port`); if populated, find the ingress controller pod (`kubectl get pods --all-namespaces`), read its ports (`kubectl describe pod <controller-pod> --namespace kube-system`), `kubectl port-forward <controller-pod> 3000:80 --namespace kube-system`; if it works through the port-forward "the problem is infrastructure" (how traffic reaches the cluster), otherwise the controller; for ingress-nginx use `kubectl ingress-nginx lint`, `backend`, `logs` — [learnkube](https://learnkube.com/troubleshooting-deployments)
- Ingress, load balancer and ELB issues are the second-largest category in public failure stories (about 14 of 59; older; approximate tally), including 502s during endpoint shutdown (Ravelin 2019) and a total ingress outage from draining nodes with `externalTrafficPolicy` (DevOps Hof 2019) — [k8s.af](https://k8s.af/)

**IR-10 Certificate expiry or failed issuance**

- cert-manager chain: `kubectl get certificate`, `kubectl describe certificate <name>` (Status and Events), take the CertificateRequest name from the event "Created new CertificateRequest resource" (for example `example-tls-bw5t9`), `kubectl describe certificaterequest <name>` (Issuer Ref, Ready condition), `kubectl describe issuer <name>` or `kubectl describe clusterissuer <name>`, and for ACME the Order named in the event "Created Order resource" (for example `example-tls-fqtfg-1165244518`), then the Challenge — [cert-manager: Troubleshooting](https://cert-manager.io/docs/troubleshooting/)
- Cluster-component certificates have their own alerts: Kube Client Certificate Expiration, Kubelet Client Certificate Expiration, Kubelet Server Certificate Expiration and the matching renewal-error alerts — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- Only one of 59 public failure stories lists certificate refresh as a factor (Oath/Yahoo 2018; older) — [k8s.af](https://k8s.af/)

**IR-11 Storage and volume attach failures**

- Pending can be caused by a Pending PersistentVolumeClaim; RunContainerError by a missing ConfigMap or Secret volume or a read-only volume mounted read-write; both are read from `kubectl describe pod` — [learnkube](https://learnkube.com/troubleshooting-deployments)
- (search summary only) An EBS volume attaches to one node at a time, so a pod rescheduled to another node fails with a Multi-Attach error; stale VolumeAttachment objects are left behind when a node is replaced or unreachable — [AWS re:Post: troubleshoot EBS volume mounts on EKS](https://repost.aws/knowledge-center/eks-troubleshoot-ebs-volume-mounts)
- (search summary only) The check sequence is `kubectl describe pod`, `kubectl get volumeattachment | grep <pv>`, `kubectl describe volumeattachment` — [Broadcom KB 384897](https://knowledge.broadcom.com/external/article/384897/volumeattachment-failed-to-pod-as-it-was.html)
- Volume filling up, resize path: read the PVC's `storageClassName` and check the StorageClass has `ALLOWVOLUMEEXPANSION true`; `kubectl -n <ns> edit pvc <pvc>` to raise `.spec.resources.requests.storage`; wait for the PVC status "Waiting for user to (re-)start a pod to finish file system resize of volume on node"; find and delete the pod that mounts the claim (the runbook's one-liner filters all pods by `.spec.volumes[].persistentVolumeClaim.claimName` with jq) — [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/)
- The same runbook lists non-resize paths that need the service owner or leave the cluster: delete old data, export to object storage, rebalance by adding replicas, migrate to a larger volume (steps marked "TODO"), purge — [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/)

**IR-12 Runaway Jobs and CronJobs**

- `concurrencyPolicy` defaults to `Allow`, so a slow job overlaps with its next run unless `Forbid` or `Replace` is set — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- Setting `.spec.suspend: true` stops future runs but "does not affect Jobs that the CronJob has already started"; editing a CronJob "does not update existing Jobs, even if those remain running" — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- "two Jobs might be created, or no Job might be created ... Therefore, the Jobs that you define should be idempotent"; after more than 100 missed schedules the controller records a `TooManyMissedTimes` warning ("too many missed start times. Set or decrease .spec.startingDeadlineSeconds or check clock skew") — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- Only 3 successful and 1 failed Job are kept by default, which bounds how far back job history can be inspected in the cluster — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- CronJobs or Jobs are a factor in about 7 of 59 public failure stories (Zalando, Datadog, Xing, Universe, Algolia, Civis Analytics; older; approximate tally) — [k8s.af](https://k8s.af/)

**IR-13 Config and secret mistakes**

- A misspelled or misnested key can be "silently ignored" (example `commnd` for `command`); the documented check is to dump the live object (`kubectl get pods/mypod -o yaml > mypod-on-apiserver.yaml`) and compare it by hand with the source manifest — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
- "ConfigMaps consumed as environment variables are not updated automatically and require a pod restart"; mounted ConfigMaps update after "kubelet sync period + cache propagation delay"; a `subPath` mount "will not receive ConfigMap updates" — [Kubernetes: ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)
- GitLab's emergency path edits one ConfigMap key with a wrapper that first writes a JSON backup, reverts with `kubectl apply -f <backup>`, and warns that deploy tooling overwrites the edit on the next deploy, so the permanent fix is a merge request in the workloads repository — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Public outages from a single config change: Pusher (ConfigMap change, 2019), Skyscanner (one templating line, 2019; templating mistake leading to namespace deletion, 2021) (older) — [k8s.af](https://k8s.af/)
- "Config and secret management" is one of the six recurring categories in Komodor's 2026 analysis of over a million failures — [SCALE 23x talk abstract](https://socallinuxexpo.org/scale/23x/presentations/why-your-kubernetes-cluster-will-fail-lessons-1-million-real-world)

**IR-14 Quota and limit problems**

- Insufficient quota and limit ranges are listed causes of a stalled Deployment; the pod is never created, so the evidence is in events (`kubectl get events --sort-by=.metadata.creationTimestamp`) — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/); [learnkube](https://learnkube.com/troubleshooting-deployments)
- Alerts in this family: Kube Quota Exceeded, Kube Quota Almost Full, Kube Quota Fully Used, Kube CPU Quota Overcommit, Kube Memory Quota Overcommit, CPU Throttling High, Kube HPA Maxed Out, Kubelet Too Many Pods — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- CPU limits and throttling causing latency appear in about 9 of 59 public failure stories (Buffer, Omio, Airbnb, Zalando; older; approximate tally) — [k8s.af](https://k8s.af/)

**IR-15 Objects stuck Terminating**

- A pod stuck Terminating typically has a finalizer and an admission webhook blocking removal; the operator must look for any `ValidatingWebhookConfiguration` or `MutatingWebhookConfiguration` targeting `UPDATE` on `pods`; the page gives no command for this — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)

**IR-16 Cannot reach or authenticate to the cluster during an incident**

- EKS errors `could not get token: AccessDenied`, `error: You must be logged in to the server (Unauthorized)` and `error: the server doesn't have a resource type "svc"` mean the IAM principal in use is not mapped (access entry or `aws-auth`) or kubectl is configured with a different principal — [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)
- A deleted cluster subnet makes `kubectl exec` and `kubectl logs` fail with `Error from server: error dialing backend: remote error: tls: internal error` — [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)
- OpenAI, December 2024: the fix "required us to remove the offending service" but "we needed to access the Kubernetes control plane – which we could not do due to the increased load"; recovery took scaling down clusters, blocking network access to admin APIs and scaling up API servers; a listed follow-up is break-glass access to the API server "in any circumstances" — [OpenAI incident write-up](https://status.openai.com/incidents/ctrsv3lwd797)

### Inferences

Synthesis of each workflow from the cited steps. "Carried" lists what the operator copies from one command's output into the next.

| ID | Questions being answered | Objects, in order | Carried between steps | Leaves the cluster at |
|---|---|---|---|---|
| IR-1 CrashLoop | One pod or all replicas? Since which rollout? App error, config or probe? | Pod list, Pod describe (events, last state), current logs, previous logs, pod template on the owner (probes, resources, env, mounts), referenced ConfigMaps and Secrets, rollout history, rollback | namespace, pod name, container name, owner name, revision number, names of referenced ConfigMaps and Secrets | Git or Helm values for the permanent fix |
| IR-2 OOMKilled | Container limit or node memory? Leak or undersized limit? Which replicas? | Pod list (status, restarts), Pod YAML last state, Pod describe, Node describe (events, allocated), owner's resources block, usage metrics | pod name, container name, node name, limit value | Metrics system; manifest repository |
| IR-3 ImagePull | Wrong tag, missing image, or credentials? Which node? | Pod describe events, image string on the owner, imagePullSecrets, the Secret, ServiceAccount | exact image reference, pull secret name, node name | Registry (does the tag exist), node IAM role on EKS |
| IR-4 Pending | No capacity, quota, taint or affinity, or volume? | Pod describe (FailedScheduling), events sorted by time, Node describe for candidates, ResourceQuota, PVC, autoscaler state | requested CPU and memory, node selector and tolerations, PVC name, node names | Auto Scaling group, subnet free IPs, EC2 limits |
| IR-5 Stuck rollout | What changed? Is the new ReplicaSet failing or just slow? Roll back or forward? | Rollout status, Deployment conditions, new ReplicaSet and its pods (then IR-1, 3, 4 or 6), rollout history, per-revision template, diff, undo | deployment name, new and previous revision numbers, new ReplicaSet hash, image tags | Audit log for who and when; CI or GitOps tool, which may re-apply the bad version |
| IR-6 Probes | Is the app slow, down, or is the probe wrong? Is traffic affected? | Pod describe events, probe definition on the owner, logs, in-pod request to the probe path, EndpointSlices | probe path, port and timings, pod IP | none usually |
| IR-7 Node | One node or a zone? What runs on it? Replace or repair? | Node list, Node describe, pods on that node, cordon, drain (PDBs may block), node shell or debug pod, uncordon or terminate | node name, instance ID, list of affected pods and their owners, debug pod name | EC2 instance and Auto Scaling group, node logs, VPC CNI |
| IR-8 DNS and service | Is it DNS, selector, port, policy or kube-proxy? Same or cross namespace? | Client pod (resolv.conf, nslookup), CoreDNS pods, logs, Service and EndpointSlices in kube-system, target Service, its selector, backend pods, EndpointSlices, NetworkPolicies, node proxy rules | service name and namespace, ClusterIP, selector labels, pod IPs, port and targetPort, DNS service IP | Node (iptables or IPVS), security groups |
| IR-9 Ingress | Routing rule, controller, or outside the cluster? | Ingress describe, backend Service (then IR-8), controller pod in another namespace, its ports and logs, port-forward test | host and path, service name and port, controller pod name and namespace | Load balancer, target group health, DNS record, WAF |
| IR-10 Certificates | Which certificate, when does it expire, why did renewal fail? | Certificate, CertificateRequest, Issuer or ClusterIssuer, Order, Challenge, target Secret, Ingress using it | generated names with random suffixes taken from event text, issuer name, secret name | ACME provider, DNS zone, ACM for load balancer certificates |
| IR-11 Storage | Bind, attach, mount or full? Which pod holds the volume? | Pod describe, PVC, PV, StorageClass, VolumeAttachment, CSI controller pods and logs, node | claim name, PV name, volume ID, node name, storage class name | EBS volume state, availability zone, KMS key |
| IR-12 Runaway jobs | How many are running? Still spawning? Safe to kill? | CronJob (schedule, policy, suspend), Jobs it owns, their pods and logs, suspend, delete running Jobs, verify | cronjob name, job names (timestamp suffix), pod names | Downstream systems the job writes to |
| IR-13 Config or secret | Which value is live in the container versus intended? Did pods pick it up? | Owner's env and mounts, ConfigMap and Secret contents, environment inside the running container, pod start time versus config change time, restart, verify | key names, object names, pod ages | Secret manager and external secret sync, Git |
| IR-14 Quota and limits | Is creation being rejected? Which quota? Throttled? | Deployment conditions, ReplicaSet events, ResourceQuota and LimitRange in the namespace, HPA status | namespace, quota name, requested versus used values | Manifest repository |

Further inferences:

- The workflows are not independent. A stuck rollout (IR-5) usually resolves into IR-1, IR-3, IR-4, IR-6 or IR-14 once the new ReplicaSet's pods are inspected, and an ingress error (IR-9) resolves into IR-8 and then IR-6 or IR-1. The practical unit of work is "one application seen through Deployment, ReplicaSets, Pods, Service, EndpointSlices, Ingress, HPA, ConfigMaps, Secrets and PVCs", which is exactly the set of objects the learnkube and Kubernetes guides walk in sequence.
- The first question in nearly every branch is scope (one pod, one node, one deployment, one namespace, the whole cluster) and the second is time (what changed, and when relative to the symptom). The cited tools answer scope with list views and answer time poorly: change-cause is empty unless set, events are short-lived (see section 4), and GitLab has to go to the audit log.
- Several branches require looking in a different namespace from the application's (kube-system for CoreDNS and kube-proxy, the ingress controller's namespace, cert-manager's namespace, CSI controller pods), so a namespace-scoped session has to be left and re-entered mid-triage.
- Evidence for the previous state is perishable: the previous container's log is only one generation deep (`--previous`), job history defaults to 3 successes and 1 failure, and old ReplicaSets are capped at 10.

### Gaps

- I found no source that times the individual steps of a triage, so "where the minutes go" inside the first fifteen minutes is not quantified beyond Komodor's median detect and resolve times.
- Standard steps that practitioners use but that I did not source in this research: `kubectl top` for live usage, listing ReplicaSets to compare old and new image tags, `kubectl get pods -o wide` to see node spread, `kubectl auth can-i`, decoding a TLS Secret and reading its expiry with openssl, `helm history`, `helm get values` and `helm rollback`. They are used in the Inferences table as generic "objects in order" but are unsourced.
- The Kubernetes "Debug Clusters" page was truncated before its log-location and failure-mode sections, and "Safely Drain a Node" before the stuck-eviction section (429 and 500 responses), so those details are not cited.
- ALB and NLB specific triage on EKS (AWS Load Balancer Controller, target group health) was not researched here; it belongs to the AWS cross-boundary researcher.
- The EBS Multi-Attach material rests on search summaries, not on pages I opened.

## 2. Routine operations: the recurring hands-on tasks

### Takeaway

Routine work is dominated by a small set of verbs (verify a deploy, roll back, restart, scale, run something inside a workload, change a config value and make pods pick it up, suspend or run a job, drain a node, hand over) where the mutating command is one line but is wrapped in a before-check and an after-check, and where the documented caveats (HPA disabled at zero replicas, env-based config not reloading, suspend not stopping running jobs, emergency edits overwritten by the next deploy) are what make the task a procedure rather than a command.

### Cited Findings

**OP-1 Deploy verification**

- `kubectl rollout status deployment/NAME` prints progress ("Waiting for rollout to finish: 2 out of 3 new replicas have been updated...") and exits 0 on success, non-zero after the progress deadline — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- A rollout that completes can still be wrong at the traffic level: the next checks are Service Endpoints and a port-forward test (`kubectl port-forward service/<service-name> 3000:80`) — [learnkube](https://learnkube.com/troubleshooting-deployments)

**OP-2 Rollback**

- `kubectl rollout history`, inspect `--revision=N`, `kubectl rollout undo [--to-revision=N]`; a `DeploymentRollback` event is recorded; history is bounded by `revisionHistoryLimit` (default 10) — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- GitLab's runbook gives no rollback command; the revert paths are the ConfigMap backup and the configuration repository, meaning rollback in a GitOps setup is a repository operation — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Practitioner note (2023): "helm rollback" is the recovery mechanism where Helm is the deploy tool, and "no one in my experience is writing plain yaml manifests and kubectl applying them in production contexts" — [Hacker News comment 35331525](https://news.ycombinator.com/item?id=35331525)
- 77% of organisations in Komodor's 2025 survey have adopted GitOps to some degree — [Cloud Native Now coverage of the Komodor 2025 report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)

**OP-3 Which version or image runs where**

- Per Deployment, the template of each revision (including image) is read with `kubectl rollout history deployment/NAME --revision=N`; GitLab diffs two such outputs by hand — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/)

**OP-4 Scaling**

- Emergency manual scaling: `kubectl -n gitlab scale deployments/<name> --replicas=0`, with the warning "Scaling to 0 disables HPA autoscaling for that workload until at least one replica exists again"; restore with `--replicas=1`; check `kubectl get hpa -n gitlab` — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- HPA-related alert conditions: Kube HPA Maxed Out, Kube HPA Replicas Mismatch — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)

**OP-5 Restarts**

- `kubectl -n gitlab rollout restart deployment/<name>` followed by `kubectl -n gitlab rollout status deployment/<name>`; used for feature flags that need a restart or to pick up a ConfigMap change — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Restarting the specific pod that holds a volume is done by deleting it, after finding it by claim name — [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/)

**OP-6 One-off jobs and admin tasks inside a workload**

- Run a command in an existing container: `kubectl exec ${POD_NAME} -c ${CONTAINER_NAME} -- ${CMD}`, or `kubectl exec -it POD -- sh`; `-c` is needed for multi-container pods — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Throwaway pod in the cluster: `kubectl run -it --rm --restart=Never busybox --image=registry.k8s.io/busybox:1.27.2 sh` — [Kubernetes: Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/)
- A copy of a workload pod with a different command or image, leaving the original untouched: `kubectl debug myapp -it --copy-to=myapp-debug --container=myapp -- sh`, `--set-image=*=ubuntu`, `--share-processes` — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- GitLab's caution for all of these: "Production containers can be servicing customer traffic", debugging can slow workloads and may expose restricted data, and any pod that was modified must be removed afterwards — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)

**OP-7 Secret and config rotation**

- Whether a change reaches running pods depends on how it is consumed: env vars need a pod restart, volume mounts update after a delay, `subPath` mounts never update; immutable ConfigMaps can only be deleted and recreated, and pods should then be recreated — [Kubernetes: ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)
- GitLab sequence for an emergency value change: get the key, edit (backup is written first), rollout restart, rollout status, then raise the permanent change in the repository because the next deploy overwrites the edit — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)

**OP-8 CronJob management**

- Operational levers and defaults: `.spec.suspend`, `concurrencyPolicy` (Allow, Forbid, Replace), `startingDeadlineSeconds`, `.spec.timeZone` (stable since v1.27; without it schedules follow the controller manager's local time zone), history limits 3 and 1 — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- Job alerts: Kube Job Failed, Kube Job Completion — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)

**OP-9 Capacity checks**

- Per node: Capacity, Allocatable, Non-terminated Pods with requests and limits, and Allocated resources from `kubectl describe node` — [Kubernetes: Debug Clusters](https://kubernetes.io/docs/tasks/debug/debug-cluster/)
- Cluster-level alert conditions: Kube CPU Overcommit, Kube Memory Overcommit, Kubelet Too Many Pods, Kube Persistent Volume Filling Up — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- Komodor 2025 (vendor): 82% of workloads overprovisioned versus 11% underprovisioned; more than 65% use under half their requested CPU or memory; 37% of teams need to rightsize half or more of their workloads — [Cloud Native Now coverage of the Komodor 2025 report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)
- Node pool and IP range changes at GitLab go through infrastructure-as-code review (`atlantis plan`, `atlantis apply`), not kubectl — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)

**OP-10 Cleaning up**

- Every debug technique in the official guide ends with an explicit delete (`kubectl delete pod ephemeral-demo`, `myapp-debug`, `node-debugger-mynode-pdx84`); the node debugger pod name is generated — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- On EKS, accumulated objects can exceed the etcd database size limit (`ETCD_DB_SIZE_EXCEEDED`), with the instruction to remove unnecessary Kubernetes objects — [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)

**OP-11 Node maintenance**

- Cordon, `kubectl drain --ignore-daemonsets`, do the work, `kubectl uncordon`; drain one node per command, though several can run in parallel and still respect PodDisruptionBudgets — [Kubernetes: Safely Drain a Node](https://kubernetes.io/docs/tasks/administer-cluster/safely-drain-node/)

**OP-12 On-call handover**

- Google's practice (2018 source): the outgoing engineer "sends a handoff email to the next engineer on-call" and "At the start of each shift, the on-call engineer reads the handoff from the previous shift"; "Teammates should follow up with each other when handoffs don't adhere to expectations" — [Google SRE workbook: On-Call](https://sre.google/workbook/on-call/)
- Playbooks "reduce stress, the mean time to repair (MTTR), and the risk of human error" but go stale as production changes and should be updated when a page fires; a playbook that is a fixed command list should be automated — [Google SRE workbook: On-Call](https://sre.google/workbook/on-call/)

**OP-13 Access for debugging**

- Shell access has three tiers with different permissions: `kubectl exec` (needs a shell in the image), ephemeral containers (separate RBAC subresource, absent from default roles), node-level access (`kubectl debug node/` or SSH plus `crictl`, `nsenter`) — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/)
- Port-forward is used as a test probe to a Service or to a specific pod (`kubectl port-forward service/<service-name> 3000:80`, `kubectl port-forward <controller-pod> 3000:80 --namespace kube-system`) — [learnkube](https://learnkube.com/troubleshooting-deployments)
- GitLab selects the cluster explicitly before any command with a wrapper (`glsh kube use-cluster <cluster>`) — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)

### Inferences

- Each routine task has the shape "read current state, change, watch convergence, confirm at the traffic or application level". The change is the shortest part; the reads before and after are where the operator re-types the same namespace, name and selector.
- Config and secret rotation is a three-object procedure (the ConfigMap or Secret, every workload that consumes it, and the pods' start times relative to the change) because Kubernetes does not record which workloads consume a given ConfigMap; the operator has to find consumers by reading pod templates. The ConfigMap documentation's update rules make "did the pods pick it up?" a per-consumer question.
- In GitOps or CI-driven estates, the cluster-side mutation (edit, scale, undo) is explicitly temporary and must be mirrored in a repository, so the routine procedure has a mandatory out-of-cluster step that the cluster tools do not remind the operator about.
- Handover content (what is in flight, what was changed by hand, which debug pods or scaled-down workloads are still out there) lives in email or chat per the Google practice; nothing in the cited Kubernetes tooling records manual interventions other than events and the audit log.

### Gaps

- I found no first-hand source for the common pattern of reaching a database or an internal admin API through the cluster (port-forward to a Service, or a throwaway client pod with credentials from a Secret). The building blocks are cited (port-forward, `kubectl run`, exec) but not the composite workflow or how often it is done.
- Triggering a CronJob by hand (`kubectl create job --from=cronjob/NAME`) is standard and documented in the kubectl reference, but I did not open that page in this research.
- No source was found for a fleet-wide "which image tag runs in which cluster and namespace" procedure; the cited material covers one Deployment at a time.
- Only the ConfigMap page was read; the Secret page was not, so Secret-specific update and rotation behaviour is not cited here.
- No public data on how often each routine task is performed per engineer per week.

## 3. Which workflows are multi-step and context-heavy, and which are single commands

### Takeaway

The mutating verbs (restart, scale, undo, suspend, cordon) and the basic reads (list, describe, logs, exec) are single commands; what is multi-step is everything that requires following references between objects of different kinds, crossing into a system namespace, comparing two points in time, or confirming an effect, and that covers most of incident triage plus rotation, rollback-with-verification, volume resize and node evacuation.

### Cited Findings

- Single commands in the cited sources: `kubectl rollout restart`, `kubectl rollout undo`, `kubectl scale --replicas=N`, `kubectl get hpa`, `kubectl drain`, `kubectl uncordon`, `kubectl logs`, `kubectl logs --previous`, `kubectl exec -it`, `kubectl describe` of any one object, `kubectl port-forward` — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/); [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Service debugging is about ten ordered questions across Pods, Service, NetworkPolicy, DNS, EndpointSlices and the node's proxy rules, with six values carried forward — [Kubernetes: Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/)
- DNS debugging is nine steps, five of them in `kube-system` rather than the application's namespace and one on a cluster-scoped ClusterRole; one of the `kube-system` steps is an edit to the cluster-wide `coredns` ConfigMap — [Kubernetes: Debugging DNS Resolution](https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/)
- Certificate debugging follows four to five kinds of object linked only by names that appear in event text — [cert-manager: Troubleshooting](https://cert-manager.io/docs/troubleshooting/)
- Volume resize is four steps over three kinds (StorageClass, PVC, Pod) with a wait condition in the middle, and the runbook needs nested shell substitution and jq to connect them — [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/)
- "What changed" requires two history commands plus a manual diff, and the timestamp comes from an audit log outside the cluster — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Ingress debugging crosses from the application's namespace to the controller's namespace and ends with a judgement about infrastructure outside the cluster — [learnkube](https://learnkube.com/troubleshooting-deployments)
- Practitioners keep a second view open to confirm effects: "I've got a k9s window open in another pane, making sure the command is having the intended effect" (2024) — [Hacker News comment 41614136](https://news.ycombinator.com/item?id=41614136)

### Inferences

| Workflow | Shape | Why it is context-heavy (or not) |
|---|---|---|
| List, describe, YAML, events, logs of one object | Single command | Name and namespace known |
| Shell or exec into a healthy container | Single command | Needs container name for multi-container pods |
| Restart, scale, undo, suspend, cordon | Single command plus a watch | The caveats, not the command, carry the risk |
| IR-1 CrashLoop, IR-2 OOM, IR-6 probes | 4 to 7 steps, same application | Pod, previous logs, owner template, referenced config, then history |
| IR-5 Stuck rollout, OP-1 and OP-2 verify and roll back | 5 to 8 steps, over time | Two revisions compared; effect verified at Service level; mirrored in Git |
| IR-8 DNS and service, IR-9 ingress | 8 to 10 steps, across namespaces | Client namespace, target namespace, kube-system, controller namespace, node |
| IR-10 certificates | 4 to 6 steps, across kinds | Generated names carried from events |
| IR-11 storage | 4 to 6 steps, across kinds and AWS | Claim to volume to attachment to node to EBS |
| IR-7 node, OP-11 maintenance | 5 to 8 steps, cluster-scoped then per workload | Node to its pods to their owners and PDBs, then EC2 |
| IR-12 runaway jobs | 4 to 5 steps | CronJob to Jobs to Pods; suspend then separate deletion |
| OP-7 rotation | 4 to 6 steps, across consumers | Config object to every consumer to pod ages |
| IR-4 Pending, IR-14 quota | 3 to 6 steps, pod then namespace then node then AWS | Evidence may be on the ReplicaSet or in events, not on a pod |
| OP-12 handover | Document, not commands | State of manual interventions is not recorded by the cluster |

- Three properties make a workflow context-heavy in the cited procedures: (a) same application through several kinds, (b) a hop to another namespace or to cluster scope, (c) a comparison over time. Workflows with all three (stuck rollout with traffic impact, DNS or ingress failures after a change) are the longest.
- In the single-command class, the scoping arguments (context, namespace, name, container) are the only real input, which is why wrong-target mistakes concentrate there (section 4).

### Gaps

- No measured data on step counts or durations; the step counts in the table are counted from the cited procedures, not observed.
- I did not research what k9s, stern, Lens or Helm already shorten in each workflow, so the "already just as easy in traditional tooling" filter still has to be applied to this list by the gap analysis.

## 4. Where errors and risk concentrate

### Takeaway

The best-evidenced risk is acting on the wrong cluster or namespace through ambient "current context" state, followed by a cluster of procedural traps where a correct command has a non-obvious side effect or leaves work half-done (HPA disabled, config not reloaded, running jobs not stopped, hand edits overwritten, debug pods left behind), and by decisions made on stale or already-expired information.

### Cited Findings

**Wrong cluster or namespace**

- First-hand reports (September 2024): "I accidentally deleted a production deployment the other day ... I forgot that I had my context set to one of my AWS clusters" — [Hacker News comment 41612103](https://news.ycombinator.com/item?id=41612103)
- "I got burned by this recently and came to the conclusion that the concept of a current context is evil. Now I always specify --context when running kubectl commands" — [Hacker News comment 41607984](https://news.ycombinator.com/item?id=41607984)
- "Have been burnt by this, I have to deal with close to 8 clusters and it is very easy to make a mistake" — [Hacker News comment 41608291](https://news.ycombinator.com/item?id=41608291)
- After fixing the cluster problem, the mistake moves down a level: "now i mess up the wrong namespace instead" — [Hacker News comment 41607578](https://news.ycombinator.com/item?id=41607578)
- Seven commenters in that one thread (including the tool's author) report having been "burned" by a command aimed at the wrong cluster, namespace or directory; the thread drew 73 points and 48 comments for a tool titled "Never run Kubernetes commands on the wrong cluster again" — [Hacker News thread: Kubesafe](https://news.ycombinator.com/item?id=41578274)
- Mitigations people actually use: always pass `--context` and keep no default context; one kubeconfig per shell via `KUBECONFIG`; direnv setting the context per directory; context in the shell prompt, coloured by cluster; never keeping production kubeconfigs on the laptop; giving production credentials to CI only — [Hacker News thread: Kubesafe](https://news.ycombinator.com/item?id=41578274)
- Stated weaknesses of those mitigations: "the prompt is printed once and so it can easily be showing stale information if you change the current context in another shell"; avoiding current context "just slowed me down"; re-authenticating per terminal "would have been too much of a pain"; with RBAC-based separation "you might accidentally switch to a higher-permission Role" — [Hacker News comment 41610495](https://news.ycombinator.com/item?id=41610495); [41610959](https://news.ycombinator.com/item?id=41610959); [41609120](https://news.ycombinator.com/item?id=41609120); [41583513](https://news.ycombinator.com/item?id=41583513)
- A 2025 commenter with "60+ clusters" forces `kubectl --context somecontext` on every command to stop tools from calling `kubectl config use-context` — [Hacker News comment 45428112](https://news.ycombinator.com/item?id=45428112)
- Scale of the exposure: Komodor 2025 (vendor) says most teams manage a little over 20 clusters, 37% run more than 100, and 48% have clusters in four or more environments — [Cloud Native Now coverage of the Komodor 2025 report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)
- (search summary only; blog-level sources) `kubectl config use-context` "changes the current context globally, which affects every terminal window"; one write-up frames the postmortem pattern as "The command was correct for the intended environment; the environment was wrong" — [OneUptime blog, February 2026](https://oneuptime.com/blog/post/2026-02-09-kubectx-kubens-context-switching/view); [grokdevops wiki: wrong terminal tab](https://grokdatum.github.io/grokdevops-wiki/library/patterns/human-error-amplifier/wrong-terminal-tab)
- Published wrong-target or blast-radius incidents: Spotify deleted its clusters through Terraform with a global state file (2019); Skyscanner's templating mistake deleted namespaces through GitOps (2021) (older) — [k8s.af](https://k8s.af/)

**Correct command, unintended effect**

- "Scaling to 0 disables HPA autoscaling for that workload until at least one replica exists again" — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- A hand-edited ConfigMap is silently overwritten by the next deploy — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- Env-based config does not reload without a restart, and `subPath` mounts never update, so a rotation can appear done while pods run old values — [Kubernetes: ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)
- Suspending a CronJob leaves already-started Jobs running; editing it does not change running Jobs — [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- A paused Deployment cannot be rolled back until resumed; `revisionHistoryLimit: 0` removes rollback entirely — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- A drain blocks when a PodDisruptionBudget would be violated, and by default waits for unhealthy pods to become healthy — [Kubernetes: Safely Drain a Node](https://kubernetes.io/docs/tasks/administer-cluster/safely-drain-node/)
- `kubectl debug ... -- sh` without `--container` adds a new container instead of overriding the crashing one — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Misspelled manifest keys are silently ignored — [Kubernetes: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)

**Stale or expired information**

- (search summary only, both sources) Events are kept for one hour by default (kube-apiserver `--event-ttl`), so the evidence for an incident that started earlier is gone from `describe` output; AKS documents the same one-hour availability — [Platform9 KB: Kubernetes event disappears after 60 mins](https://platform9.com/kb/kubernetes/kubernetes-event-disappears-after-60mins); [Microsoft Learn: AKS events](https://learn.microsoft.com/azure/aks/events)
- Only the immediately previous container instance's log is available through `--previous` — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Health information can mislead: DNS caching hid a control-plane failure for about 20 minutes at OpenAI; EKS cluster health "can take 3 hours to detect issues or detect that an issue is resolved" — [OpenAI incident write-up](https://status.openai.com/incidents/ctrsv3lwd797); [AWS: Troubleshoot Amazon EKS clusters and nodes](https://docs.aws.amazon.com/eks/latest/userguide/troubleshooting.html)
- Pages that "fixed themselves" get explained away as transient and recur — [Google SRE workbook: On-Call](https://sre.google/workbook/on-call/)

**Copy-pasted names and forgotten steps**

- Procedures depend on generated identifiers: CertificateRequest and Order names with random suffixes read out of event text, generated node-debugger pod names, pod names found through jq filters on claim names — [cert-manager: Troubleshooting](https://cert-manager.io/docs/troubleshooting/); [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/); [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/)
- Cleanup is a separate, manual last step in every debug procedure, and GitLab has to state "Remove any pod you modified" as a rule — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/)
- Runbook quality is uneven even in the reference set: the PV runbook has "TODO" for two mitigation paths and no diagnosis commands; the NodeNotReady runbook has one command — [kubernetes-mixin runbook: KubePersistentVolumeFillingUp](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepersistentvolumefillingup/); [KubeNodeNotReady](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubenodenotready/)
- Under stress, on-call engineers fall back on heuristics: stress hormones "can impair cognitive functions and cause suboptimal decision making" and "Heuristics are very tempting behaviors when one is on-call" (2016 source) — [Google SRE book: Being On-Call](https://sre.google/sre-book/being-on-call/)

**Access itself as a risk**

- Debug access is production access: "Production containers can be servicing customer traffic", debugging can slow workloads and expose restricted data — [GitLab runbooks: Kubernetes operations](https://runbooks.gitlab.com/kube/k8s-operations/)
- The most privileged debug paths (`--profile=sysadmin`, node shells in host namespaces) are one flag away from the least privileged — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Losing access is also a failure mode: OpenAI could not reach the control plane to remove the offending change — [OpenAI incident write-up](https://status.openai.com/incidents/ctrsv3lwd797)

### Inferences

- The wrong-target problem has two layers that practitioners treat separately: cluster (context) and namespace. Tools and habits that fix the first leave the second, as the "wrong namespace instead" comment shows. A third layer, the right namespace but the wrong object among similarly named ones (hashed pod names, per-environment copies of the same deployment), is implied by the reliance on copy-pasted generated names but I found no first-hand report of it.
- Practitioners' own mitigations all work by making the target explicit and visible at the moment of action (per-shell config, mandatory `--context`, coloured prompt) and their complaints are about friction and staleness of that indicator. A dedicated wrapper tool (Kubesafe) exists as a community answer and attracted both interest and the objection that scripting or RBAC could do the same.
- The "correct command, unintended effect" items are all cases where the caveat lives in documentation or a team runbook rather than at the point of action, and each needs a follow-up step that is easy to forget (restore replicas to at least 1, raise the merge request, restart consumers, delete running jobs, resume before undo, delete debug pods).
- Risk during incidents is compounded by team size and escalation: with five engineers per incident on average and 80% of incidents escalated (Komodor), several people act on the same objects from different terminals, each with its own ambient context.

### Gaps

- No quantitative data on how often wrong-context or wrong-namespace mistakes cause incidents; the evidence is anecdotal (one forum thread, blogs) plus a few published postmortems.
- Reddit (r/kubernetes, r/sre, r/devops) could not be accessed by search or fetch in this research, so practitioner evidence is skewed towards Hacker News.
- The blog-level sources on context mistakes include vendor marketing (for example hoop.dev) that I did not use; the two cited are search summaries, not pages I read.
- I did not verify the one-hour event TTL against the kube-apiserver reference page directly; it is cited from Platform9 and a search summary of Microsoft's documentation.

## 5. Evidence on frequency and toil

### Takeaway

Survey evidence consistently puts operational toil at about a third of reliability engineers' time, says troubleshooting takes the majority of cluster-management time, and attributes about four in five incidents to recent changes; but there is no public, quantitative ranking of which Kubernetes failure modes are most frequent, only category lists from a vendor's incident corpus, the set of conditions the standard alert rules cover, and a 2017 to 2023 collection of public postmortems that skews towards infrastructure failures.

### Cited Findings

- Google defines toil as manual, repetitive, automatable, tactical, without enduring value, and scaling linearly with service growth; the target is under 50% of each SRE's time; Google's quarterly surveys showed about 33% on average with individuals ranging from 0% to 80%; top sources were interrupts, then on-call response, then releases and pushes (2016 source) — [Google SRE book: Eliminating Toil](https://sre.google/sre-book/eliminating-toil/)
- Google's on-call load targets: at most 2 incidents per 12-hour shift, about 6 hours per incident including postmortem, on-call no more than 25% of time (2016 and 2018 sources) — [Google SRE book: Being On-Call](https://sre.google/sre-book/being-on-call/); [Google SRE workbook: On-Call](https://sre.google/workbook/on-call/)
- The SRE Report 2026 (Catchpoint, now part of LogicMonitor; vendor survey fielded July to August 2025 with 400+ respondents per the search summary) reports median toil of 34%. The blog states this is up from 20% the year before and that 2025 was the first rise in five years; 49% say AI decreased toil, 35% no change, 16% say it increased; "AI does not remove toil automatically; it redistributes it" — [Catchpoint blog: SRE Report 2026](https://catchpoint.com/blog/sre-report-2026-ai-optimism-and-the-economics-of-effort)
- Komodor 2025 Enterprise Kubernetes Report (vendor; released September 2025): more than 60% of time spent managing clusters goes to troubleshooting; teams spend "34 workdays per year resolving issues"; 79% of incidents stem from recent system changes; 38% of organisations have a high-impact outage at least weekly; median annual downtime 177 hours — [Cloud Native Now coverage](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/); primary report (not accessible to me): [Komodor PDF](https://komodor.com/wp-content/uploads/2025/09/Komodor-2025-Enterprise-Kubernetes-Report.pdf)
- Komodor's March 2026 conference talk claims an analysis of "more than 1 million production Kubernetes failures across thousands of clusters" and groups them into six categories: resource exhaustion, image and deployment issues, config and secret management, cascading failures, storage and persistence, and app versus infrastructure debugging; the abstract says the "vast majority of incidents fall into predictable, preventable categories" and gives no shares — [SCALE 23x talk abstract](https://socallinuxexpo.org/scale/23x/presentations/why-your-kubernetes-cluster-will-fail-lessons-1-million-real-world)
- The kubernetes-mixin runbook site lists 47 Kubernetes alert conditions (my count of its sidebar); the workload-facing ones are pod crash looping, pod not ready, container waiting, deployment, StatefulSet and DaemonSet rollout mismatches, HPA maxed out or mismatched, job failed or not completed, quota, CPU and memory overcommit, CPU throttling, PV errors and filling up, node not ready, unreachable or flapping, and certificate expiry — [kubernetes-mixin runbooks index](https://runbooks.prometheus-operator.dev/runbooks/kubernetes/kubepodcrashlooping/)
- k8s.af lists 59 public failure stories from 2017 to 2023. Approximate tallies from the "involved" tags (made during this research, overlapping, not published figures): DNS, conntrack or ndots about 16; ingress or load balancer about 14; control plane (etcd, API server) about 13; NotReady nodes about 12; OOM or memory limits about 11; CPU limits or throttling about 9; human error, config or templating about 8; CronJobs about 7; CNI or IP exhaustion about 5; webhooks 2; certificates 1 — [k8s.af](https://k8s.af/)
- learnkube's qualitative ordering: "Most of the time, the issue is in the Pod itself" — [learnkube](https://learnkube.com/troubleshooting-deployments)
- (search summary only) Adoption context: 82% of container users run Kubernetes in production (CNCF survey fielded September 2025, 628 respondents, released January 2026) — [CNCF announcement](https://www.cncf.io/announcements/2026/01/20/kubernetes-established-as-the-de-facto-operating-system-for-ai-as-production-use-hits-82-in-2025-cncf-annual-cloud-native-survey/)
- (search summary only, both years) Grafana Labs' observability surveys (vendor): in 2025 (1,255 responses) complexity was the top concern and alert fatigue the top obstacle to faster incident response; in 2026 (1,363 responses) 38% cite complexity and overhead as the biggest concern and 30% name alert fatigue as the top obstacle — [Grafana press release, March 2025](https://grafana.com/about/press/2025/03/25/grafana-labs-unveils-2025-observability-survey-findings-and-open-source-updates-at-kubecon-europe/); [Grafana press release, March 2026](https://grafana.com/press/2026/03/18/grafana-labs-4th-annual-observability-survey-reveals-a-field-at-a-crossroads-ai-economics-complexity-and-the-enduring-power-of-open-source/)
- Spectro Cloud's 2025 State of Production Kubernetes (vendor; 455 respondents, May 2025) centres on AI growth and cost pressure; I found no hands-on workflow data in the coverage (search summary only) — [Spectro Cloud press release](https://www.spectrocloud.com/news/2025-state-of-production-kubernetes-report)

### Inferences

- Combining Komodor's "79% from recent changes" with the Deployment documentation's list of rollout failure causes, the most frequent incident entry point is plausibly "something was just deployed or reconfigured and pods of the new revision are not healthy", which makes IR-5 with its sub-branches (IR-1, IR-3, IR-4, IR-6, IR-13, IR-14) the highest-frequency triage path and "what changed, and when" the highest-value question.
- The public postmortem corpus and the vendor incident corpus disagree on emphasis for an understandable reason: postmortems get published for severe, novel, infrastructure-level outages (DNS, ingress, control plane, nodes), while the day-to-day volume that Komodor's categories and the alert catalogue reflect is application-level (resources, images, config). An on-call operator sees many of the second kind and occasionally one of the first.
- Routine operational requests (restart this, scale that, run this task, what version is live) are by Google's definition the "interrupts" that were the top source of toil; no 2024 to 2026 source breaks toil down that finely for Kubernetes teams.
- Certificate expiry is rare in the public corpus (1 of 59) but has five dedicated alert conditions in the kubernetes-mixin list (client, kubelet client and kubelet server expiration, plus two renewal-error alerts), consistent with a low-frequency, high-impact, calendar-driven failure.

### Gaps

- No source gives the share of incidents or alerts by failure type (CrashLoopBackOff versus OOMKilled versus ImagePullBackOff and so on). The Komodor talk's breakdown may exist in slides or video that I did not see.
- The Catchpoint year-on-year comparison (34% up from 20%) is as reported on the vendor blog; I could not open the 2025 and 2026 PDFs to check the baseline, and the report's definition of toil is not stated on the blog. Treat the size of the jump with caution.
- The Komodor figures come through secondary coverage; the blog post returned HTTP 403 and the PDF was not read, so sample size and method are unknown to me.
- I did not find 2024 to 2026 data from Datadog's container reports relevant to operator workflows, and did not open the CNCF, Spectro Cloud or Grafana reports themselves.
- No KubeCon or SREcon talk was reviewed directly; the Airbnb, Datadog and Zalando talks are represented only by their k8s.af entries (2018 to 2020).
- k8s.af has no entries after 2023, so the tallies describe an older generation of clusters (kops, kube2iam, Docker runtime).

## 6. What SREs say is missing or painful in day-to-day cluster work (2024 to 2026)

### Takeaway

The recurring complaints are about context, not commands: ambient cluster and namespace state that is easy to get wrong, the lack of an easy answer to "what changed", evidence that expires or is scattered across object kinds and tools, systems that look healthy object-by-object while failing end to end, and the amount of expertise needed, which shows up as escalation; AI assistance is reported as helping some and shifting toil for others.

### Cited Findings

- Ambient context is the most concrete first-hand complaint: "the concept of a current context is evil" (2024); people with 8 to 60+ clusters describe explicit targeting as necessary and existing workarounds as home-made (shell functions, direnv, aliases) — [Hacker News thread: Kubesafe](https://news.ycombinator.com/item?id=41578274); [Hacker News comment 45428112](https://news.ycombinator.com/item?id=45428112)
- The author of a guard-rail tool built it because "I was tired of tinkering with shell aliases and scripts" (2024) — [Hacker News comment 41583435](https://news.ycombinator.com/item?id=41583435)
- A commenter questions why readability aids are not built in: "I have no idea why something like kubecolor isn't built in to kubectl itself" (2024) — [Hacker News comment 41613899](https://news.ycombinator.com/item?id=41613899)
- (search summary only; I could not open the thread) An r/devops thread from spring 2025 on debugging pain points is summarised as: "The biggest pain point I have seen a lot are those frustrating scenarios where 'everything looks healthy' but your system isn't working" — [r/devops thread via mirror](https://lr.in.psf.lt/r/devops/comments/1k7y9zi/what_are_your_pain_points_in_debugging_kubernetes)
- "What changed" is not recorded by default: the change-cause column depends on an annotation, the flag that used to populate it is deprecated, and an SRE team's documented method is diffing two history outputs and searching the audit log — [Kubernetes: Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/); [GitLab runbooks](https://runbooks.gitlab.com/kube/k8s-operations/)
- Expertise and escalation: only 20% of incidents are resolved without escalation and five engineers are involved on average (Komodor 2025, vendor) — [Cloud Native Now coverage of the Komodor 2025 report](https://cloudnativenow.com/editorial-calendar/best-of-2025/report-details-raft-of-kubernetes-management-challenges-2/)
- (search summary only) Komodor's press release names Kubernetes expertise gaps as slowing troubleshooting; its CTO is quoted: "Organizations have made Kubernetes their standard, but our report shows the real challenge is operational, not architectural" — [Business Wire: Komodor 2025 Enterprise Kubernetes Report](https://www.businesswire.com/news/home/20250917424603/en)
- Debugging minimal images is still awkward: `exec` fails without a shell, ephemeral containers need a permission that default roles lack, `--target` depends on the container runtime, and ephemeral containers cannot be removed from a pod — [Kubernetes: Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- Explaining incidents is getting harder even when resolution is quick: "Incidents take longer to explain, even when they are resolved quickly" (SRE Report 2026, vendor) — [Catchpoint blog: SRE Report 2026](https://catchpoint.com/blog/sre-report-2026-ai-optimism-and-the-economics-of-effort)
- AI assistance is uneven: 49% say it reduced toil, 16% say it increased it, and individual contributors are more likely than managers to report no change or an increase — [Catchpoint blog: SRE Report 2026](https://catchpoint.com/blog/sre-report-2026-ai-optimism-and-the-economics-of-effort)
- Tool and signal overload: complexity and overhead is the top observability concern and alert fatigue the top obstacle to faster incident response in 2025 and 2026 (Grafana, vendor; search summary only) — [Grafana press release, March 2026](https://grafana.com/press/2026/03/18/grafana-labs-4th-annual-observability-survey-reveals-a-field-at-a-crossroads-ai-economics-complexity-and-the-enduring-power-of-open-source/)
- Guaranteed access under duress is an acknowledged gap at large operators: OpenAI's follow-ups after December 2024 include break-glass access to the API server and decoupling the data plane from the control plane — [OpenAI incident write-up](https://status.openai.com/incidents/ctrsv3lwd797)
- (search summary only; vendor blogs) Recurring vendor-reported complaints: on-call engineers get paged and go to kubectl only to find the issue has "fixed itself"; logs show only what is running now — [Resolve AI blog](https://resolve.ai/blog/kubernetes-troubleshooting-in-resolve-ai); [Cloud Native Now: Top 5 frustrations with debugging Kubernetes](https://cloudnativenow.com/features/top-5-frustrations-with-debugging-kubernetes/)

### Inferences

- The complaints map onto the workflow structure found in sections 1 to 3: the painful parts are the joins (between kinds, namespaces, clusters, points in time, and between the cluster and Git or the cloud account), not the individual reads and writes that kubectl and terminal UIs already make short.
- Teams fill the joins with private glue: wrapper commands (GitLab's `glsh kube use-cluster` and `glsh kube configmap`), shell functions and direnv, jq one-liners inside runbooks. That glue is organisation-specific, undocumented outside the team, and is where runbook steps get encoded or forgotten.
- "Everything looks healthy but it isn't working" follows from health being reported per object: pods Ready, Deployment complete, Service present, yet a selector, port, policy, DNS or dependency fault in between. The official Service procedure is essentially a manual end-to-end check that no single object's status provides.
- The demand for explicit, visible, hard-to-get-wrong targeting is strong enough that people accept friction for it, but they abandon mitigations that add a step to every command or that can show stale state.

### Gaps

- Direct practitioner evidence for 2025 and 2026 is thin in this research: Reddit was inaccessible, Hacker News search returned little beyond the Kubesafe thread, and several pain statements come from vendor blogs or search summaries that I could not verify.
- I found no practitioner survey that asks operators to rank day-to-day kubectl or console pain points; the one known community poll (Robusta on Reddit, about 2022) was surfaced only through a third-party article and is older than the requested window.
- Nothing here measures how satisfied operators are with k9s, stern, Lens or Helm for these workflows, so I cannot say which pains those tools have already removed.
- The official Kubernetes blog post "7 Common Kubernetes Pitfalls" (October 2025) could not be read past its header, so it is not used.
