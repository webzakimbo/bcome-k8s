# Setup

## Prerequisites

| Tool | Why | Check |
|---|---|---|
| Python 3.12+ | bcome is a Python application | `python3 --version` |
| [pipx](https://pipx.pypa.io) | installs bcome in its own environment | `pipx --version` |
| `kubectl` | every cluster call goes through it | `kubectl version --client` |
| AWS CLI v2 | EKS authentication and SSO login | `aws --version` |
| Helm 3 (optional) | only for the `helm` command, its shell and its pane in `ui` | `helm version` |
| iTerm2 (optional) | `ui`, the [full-screen view](11-full-screen.md), is made for it, on a Mac | — |
| AWS SSO profiles | one profile per account you want to reach | `aws configure list-profiles` |
| Network access | the cluster API endpoints are usually private: connect to the VPN | — |

bcome checks for `kubectl` and `aws` when it first needs them and tells you if either is missing. If they aren't on your `PATH`, set `kubectl_bin` / `aws_bin` in [settings](04-settings.md).

## Install bcome

From a release (recommended: pins the version, so every machine gets the same bcome), with its tag in place of `vX.Y.Z`:

```sh
pipx install "git+https://github.com/webzakimbo/bcome-k8s.git@vX.Y.Z"
```

Releases are tagged `vMAJOR.MINOR.PATCH`; the list, and what changed in each, is on the repository's [Releases page](https://github.com/webzakimbo/bcome-k8s/releases) and in its `CHANGELOG.md`. `bcome --version` shows which one you have. Projects whose plugins need a particular release can say so in their README and install with that tag.

The latest `main`, unreleased (over SSH, or with `https://github.com/` instead):

```sh
pipx install "git+ssh://git@github.com/webzakimbo/bcome-k8s.git"
```

From a local checkout (useful while developing bcome itself):

```sh
git clone git@github.com:webzakimbo/bcome-k8s.git
pipx install --force ./bcome-k8s
```

Upgrade by running the same install command with `--force`, with the new tag if you pin one. Then:

- add the [optional extras](#optional-extras) you use again, if `ui` or `bcome mcp` asks for its extra;
- refresh this guide with `bcome guide --force`;
- check your project's plugins load: start bcome in the project, and any plugin that doesn't load is named in a warning. The [plugin guide](08-plugins.md) describes what plugins can use, including how they [run in the full-screen view](08-plugins.md#in-the-full-screen-view).

### Optional extras

Two commands need packages the ordinary install leaves out. Add them to bcome's environment with `pipx inject`:

```sh
pipx inject bcome-eks "textual==8.2.8"   # ui: the full-screen view
pipx inject bcome-eks "mcp==2.3.0"       # bcome mcp: serving AI agents
```

Without its extra, each command says what to install.

The command is called `bcome`. If another command of that name is installed through pipx, installing this one with `--force` replaces it. To share a project directory with other tools that read it, see [Project layout](02-project-layout.md#sharing-a-project-with-other-tools).

### Working on bcome itself

```sh
cd bcome-k8s
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest          # all tests must pass; coverage must stay at or above 85%
.venv/bin/bcome --root /path/to/project
```

## Install this guide into a workspace

```sh
bcome guide                # writes docs/bcome/*.md under the current directory
bcome guide path/to/dir    # somewhere else
bcome guide --force        # overwrite existing files (after upgrading bcome)
```

`bcome guide` does not need a project: it works in any directory.

## Create a project

A project is any directory with a `bcome/networks.yml`. Start with one cluster:

```yaml
# bcome/networks.yml
dev:
  type: eks-k8s-cluster
  description: Development
  cluster_name: my-dev-eks-cluster
  region: eu-west-1
  account_id: "111122223333"
  profile: MyDevSSOProfile
```

See [networks.yml](03-networks.md) for every field.

## How bcome finds the project

In order:

1. `--root PATH`
2. the `BCOME_ROOT` environment variable
3. the current directory or the nearest parent that contains `bcome/networks.yml`

So you can run `bcome` from anywhere inside the project, or point at it from elsewhere:

```sh
export BCOME_ROOT=~/workspace/my-project
bcome ls
```

## Authentication

bcome never stores or passes tokens. The first time you open a cluster it runs:

```sh
aws eks update-kubeconfig --name <cluster_name> --region <region> \
  --kubeconfig ~/.kube/bcome-eks --alias bcome-<account_id>-<cluster_name> --profile <profile>
```

That writes a context whose user runs `aws eks get-token` whenever kubectl needs credentials. bcome keeps its own kubeconfig (default `~/.kube/bcome-eks`), so your `~/.kube/config` and current context are never changed.

When your SSO session expires you will see:

```text
✗ error: You must be logged in to the server (Unauthorized)
  → Your AWS session has expired. Run 'login' (aws sso login --profile MyDevSSOProfile).
```

Run `login` from anywhere inside that environment, or `aws sso login --profile …` in another terminal, then repeat the command.

If your environment profiles are chained roles (`role_arn` + `source_profile` in `~/.aws/config`), `login` and that hint follow the chain to the profile that holds the SSO settings, so one login covers every environment that chains from it.

## First run

```sh
bcome            # shell at the top
bcome dev        # shell inside the dev cluster
bcome dev ls     # one command, then exit
bcome --debug dev ls   # also print every kubectl/aws command and its exit code
```

Commands can also be piped in. bcome runs them one per line and exits with the status of the last failure:

```sh
printf 'cd dev/store\nls po\n' | bcome
```
