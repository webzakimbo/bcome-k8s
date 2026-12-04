# Settings

Settings are optional. bcome reads `bcome/bcome-eks.yml` if it exists; otherwise `bcome/bcome.yml`; otherwise it uses the defaults below. Only one file is read, never both.

Use `bcome-eks.yml` when the project is shared with another tool that reads `bcome.yml` and rejects keys it doesn't know.

## Example

```yaml
# bcome/bcome-eks.yml
kubeconfig: ~/.kube/bcome-eks
request_timeout: 20s
default_region: eu-west-1
protected: [prod]
app_labels: [app.kubernetes.io/name, app]
tunnel_ports:
  "*/store/svc/catalog-api": 18080    # the same local port in every environment
  prod/store/deploy/orders: 19000     # its pods get 19000, 19001, …
```

## Keys

| Key | Default | Meaning |
|---|---|---|
| `kubeconfig` | `~/.kube/bcome-eks` | kubeconfig file bcome writes its contexts to. `~` is expanded. Your `~/.kube/config` is never touched |
| `kubectl_bin` | `kubectl` | kubectl binary name or full path |
| `aws_bin` | `aws` | AWS CLI binary name or full path |
| `helm_bin` | `helm` | Helm binary name or full path. Only needed for the `helm` command |
| `default_region` | none | region for clusters in `networks.yml` that don't set `region` |
| `request_timeout` | `15s` | kubectl `--request-timeout` for reads. Interactive commands (`logs -f`, `shell`, `tunnel`) have no timeout |
| `protected` | `[]` | cluster names (or `parent:child` keys) to treat as `protected: true`. Each must exist in `networks.yml` |
| `app_labels` | `[app.kubernetes.io/name, app, k8s-app]` | label keys that group resources into apps, in order of preference. See [Navigation](05-navigation.md#apps) |
| `tunnel_ports` | none | the local port `tunnel` uses at a place, when you don't give `PORTS`: path patterns from the top, as `workon` takes them (`*` matches within one segment), to port numbers. The first pattern that matches wins. For a workload or an app, its first pod gets the port and the rest count up from it. Ports you type always win |

`protected` and `app_labels` are lists of strings, and `tunnel_ports` maps paths to numbers; the rest are strings.

## Protected environments

In a protected environment, every command that changes something asks first:

```text
'restart' on /prod/store/deploy/catalog-api in PROTECTED environment 'prod'. Type 'prod' to continue:
```

Anything other than the environment name cancels. The answer is read from standard input whether or not that is a terminal, so a script or pipeline can confirm on purpose (`echo prod | bcome prod/store/deploy/catalog-api restart`); with no input, or any other input, nothing is changed. bcome doesn't refuse merely because no one is at a terminal: a plugin command that must only ever be run by a person can check that itself and stop. This applies to the built-in `restart`, `scale` and `trigger`, to kubectl and helm commands that can change the cluster (through `k`, `helm` and their shells; see [Commands](06-commands.md#the-kubectl-shell)), and to plugins that call `ctx.confirm` or are registered with `writes=True` (see [Plugins](08-plugins.md)).

The prompt shows protected environments in red with ⚠: `prod ⚠ store ❯`.
