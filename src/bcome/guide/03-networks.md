# networks.yml

`bcome/networks.yml` lists your environments. Each top-level key becomes a path at the root of bcome: `dev:` is `/dev`.

## A typical file

```yaml
# bcome/networks.yml
dev:
  type: eks-k8s-cluster
  description: Development
  cluster_name: my-dev-eks-cluster
  region: eu-west-1
  account_id: "111122223333"
  profile: MyDevSSOProfile

uat:
  type: eks-k8s-cluster
  description: User acceptance
  cluster_name: my-uat-eks-cluster
  region: eu-west-1
  account_id: "444455556666"
  profile: MyUatSSOProfile

prod:
  type: eks-k8s-cluster
  description: Production
  cluster_name: my-prod-eks-cluster
  region: eu-west-1
  account_id: "777788889999"
  profile: MyProdSSOProfile
  protected: true
```

## Node types

| `type` | What it is | Children |
|---|---|---|
| `eks-k8s-cluster` | one EKS cluster | its namespaces |
| `collection` | a folder for grouping clusters | the clusters and collections below it |

## Cluster fields

| Field | Required | Meaning |
|---|---|---|
| `type` | yes | `eks-k8s-cluster` |
| `cluster_name` | yes | the EKS cluster name as it appears in AWS |
| `region` | yes, unless `default_region` is set in [settings](04-settings.md) | AWS region, e.g. `eu-west-1` |
| `account_id` | yes | 12-digit AWS account id. Quoting is optional; bcome reads it as text either way |
| `profile` | no | AWS CLI profile for this account, used for `aws eks …` calls and by `login` |
| `description` | no | shown in `ls` at the root |
| `protected` | no | `true` makes changes in this cluster ask you to type its name first. Default `false` |
| `namespaces` | no | only show these namespaces, e.g. `[store, payments]`. Without it bcome lists every namespace the cluster returns |

Other tools that read `networks.yml` may not understand `protected` and `namespaces`. If you share the project with one, use the `protected:` list in [settings](04-settings.md) instead.

## Collections

Group clusters by putting them under a collection with a `parent:child` key. The collection must be declared above its children:

```yaml
# bcome/networks.yml
emea:
  type: collection
  description: European clusters

emea:prod:
  type: eks-k8s-cluster
  cluster_name: emea-prod-eks
  region: eu-west-1
  account_id: "111122223333"
  profile: EmeaProd
  namespaces: [store, payments]

apac:
  type: collection

apac:prod:
  type: eks-k8s-cluster
  cluster_name: apac-prod-eks
  region: ap-southeast-2
  account_id: "444455556666"
  profile: ApacProd
```

This gives `/emea/prod` and `/apac/prod`. Collections only have `type` and `description`.

## Naming rules

- Names use letters, digits, `-`, `_` and `.`, and start with a letter or digit.
- A name can't be the same as a bcome command (`ls`, `go`, `logs`, `guide`, …), because `bcome ls` must mean the command. bcome tells you at startup if one clashes.
- The name you choose is the path segment and the name you type to confirm a protected change.

## Errors you may see

| Message | Fix |
|---|---|
| `'prod' is missing required field(s): region` | add `region:`, or set `default_region` in settings |
| `account_id '1234' must be a 12-digit AWS account id` | copy the full id from the AWS console |
| `'prod' has unknown key 'regoin'` | fix the typo; the message lists the allowed keys |
| `'emea:prod': parent 'emea' is not defined above it` | declare the collection first |
| `type 'kubernetes-subselect' is not supported` | use `type: eks-k8s-cluster` with `namespaces:` |
| `'ls' is also a command name` | rename the environment |
