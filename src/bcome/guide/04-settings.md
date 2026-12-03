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

All values except `protected` and `app_labels` are strings; those two are lists of strings.

## Protected environments

In a protected environment, every command that changes something asks first:

```text
'restart' on /prod/store/deploy/catalog-api in PROTECTED environment 'prod'. Type 'prod' to continue:
```

Anything other than the environment name cancels. The answer is read from standard input whether or not that is a terminal, so a script or pipeline can confirm on purpose (`echo prod | bcome prod/store/deploy/catalog-api restart`); with no input, or any other input, nothing is changed. bcome doesn't refuse merely because no one is at a terminal: a plugin command that must only ever be run by a person can check that itself and stop. This applies to the built-in `restart`, `scale` and `trigger`, to kubectl and helm commands that can change the cluster (through `k`, `helm` and their shells; see [Commands](06-commands.md#the-kubectl-shell)), and to plugins that call `ctx.confirm` or are registered with `writes=True` (see [Plugins](08-plugins.md)).

The prompt shows protected environments in red with ⚠: `prod ⚠ store ❯`.
