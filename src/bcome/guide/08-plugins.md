# Plugins

Plugins add your own commands. A plugin is a Python file in `bcome/plugins/`; bcome loads every one at startup. Plugin commands get completion and `help`, and run everywhere built-in ones do: in the bcome shell, in one-off runs from your own shell (`bcome dev/store hello`), in the full-screen view `bcome ui`, and for agents through `bcome mcp` if you serve them.

**Plugins are code you run.** bcome imports every `bcome/plugins/*.py` of the project it finds when it starts, before you type anything, and that code runs with your permissions: your AWS credentials and SSO session, your kubeconfig, your files and your network. Only run bcome in project directories you trust, and review changes to plugins as you would any code that can act on your clusters. A checkout someone sent you, or a branch you are reviewing, can run its plugins the moment you start bcome inside it.

## The smallest plugin

```python
# bcome/plugins/hello.py
from bcome.plugins import command


@command("hello", "Say where you are", group="Examples")
def hello(ctx):
    ctx.success(f"Hello from {ctx.node.path} in {ctx.env}")
```

```text
dev store ❯ hello
✓ Hello from /dev/store in dev
```

## Loading rules

- Every `bcome/plugins/*.py` is imported at startup, in name order.
- Files starting with `_` are helpers: they are not loaded as plugins, but plugins can import them as `bcome_plugins._name`.
- A plugin that fails to import is reported as a warning and skipped; everything else still works.
- A plugin can't take the name of a built-in command (`ls`, `logs`, …). Two plugin commands can share a name if they apply to different places, which is how one `api` command per service works.
- Import only from `bcome.plugins` (and `bcome.errors` for errors). Everything else in bcome is internal and may change.
- Talk to the user only through `ctx`: print with `ctx.out`, `ctx.table`, `ctx.info` and the rest, and ask with `ctx.ask`, `ctx.value`, `ctx.confirm` or `ctx.lines`. They work wherever the command runs; in `bcome ui`, `print()` and `input()` would write over the screen.

## `@command`

```text
command(name, summary="", group="Plugins", *,
        env=None, namespace=None, kind=None, named=None, labels=None,
        params=None, writes=False, many="each", per="node", mcp=False, sensitive=False, ui="pane")
```

| Argument | Meaning |
|---|---|
| `name` | what you type. Any word without spaces |
| `summary` | one line for `help`; defaults to the first line of the function's docstring |
| `group` | heading in `help` |
| `env` | glob on the environment path: `"prod"`, `"emea/*"` |
| `namespace` | glob on the namespace name. When set, the command is only available inside that namespace |
| `kind` | where it applies: a kind (`"svc"`, `"deploy"`, `"Service"`, any kubectl spelling) or one of `"cluster"`, `"namespace"`, `"app"`, `"apps"`, `"kind"`, `"container"`, `"views"`, `"view"`. A tuple allows several |
| `named` | glob on the name of the node it runs on, e.g. the service name |
| `labels` | a dict the resource's labels must contain |
| `params` | the command's arguments; see below. Default: any number of `key=value` words |
| `writes` | `True` if it changes things: bcome then asks for confirmation in protected environments before calling you |
| `many` | what the command does with a [`workon` selection](06-commands.md#working-on-a-selection) when run with no path: `"each"` (the default: bcome calls you once per selected target, with `ctx.node` set to it), `"together"` (bcome calls you once, and `ctx.targets` holds every target), `"one"` (refused while a selection is set) or `"ignore"` (run where the user is) |
| `per` | the level each selected target is taken at: `"node"` (default), `"namespace"` or `"cluster"`, each once. A command that queries a whole namespace or environment sets this so it isn't run twice for two things in the same place |
| `mcp` | `True` serves the command to AI agents through [`bcome mcp`](10-agents.md#your-own-commands), as a tool of the same name. Only for commands that only read: `writes=True` with `mcp=True` doesn't load. An agent can't answer questions or use a terminal: `ctx.ask`, `ctx.value` prompts, `ctx.lines` and `ctx.attach` stop the command with a message when an agent runs it, so serve commands that print their answer |
| `sensitive` | with `mcp=True`: served only when the project's `mcp: sensitive` is true. Set it when the output holds secrets or text from inside the cluster (log lines, messages) |
| `ui` | how `bcome ui` runs it: `"pane"` (default), `"panel"` or `"terminal"`, or a function of the arguments that returns one. See [In `bcome ui`](#in-bcome-ui) |

`help` lists a plugin command only where these match, under its `group`, and `help NAME` says where that is (for example `where: a svc, in namespace store`).

Plugin commands are never available at the top level (`/`) or in a collection: they always run inside a cluster. With no selectors, a command is available everywhere inside every cluster.

## Arguments

By default a command takes `key=value` words, available as `ctx.values`. Anything without `=` is in `ctx.positionals`. Values you don't pass can be asked for with `ctx.value`:

```python
# bcome/plugins/store.py
from bcome.plugins import command


@command("order", "Fetch one order", group="Orders",
         namespace="store", kind=("svc", "app"), named="catalog-api")
def order(ctx):
    """Fetch an order by id through a tunnel to the catalog-api service."""
    item_id = ctx.value("itemId", prompt="Item id", required=True)
    include = ctx.value("include", default="summary", choices=("summary", "full"))
    with ctx.port_forward("service/catalog-api", 8080) as port:
        ctx.show(ctx.http(port, "GET", f"/store/{item_id}", query={"view": include}))
```

```text
prod store svc/catalog-api ❯ order itemId=SKU123
prod store svc/catalog-api ❯ order                 # asks for "Item id", then "include (summary|full) [summary]"
```

For positional arguments, flags or Tab completion of values, pass `params` with `Param` objects. Keep `VALUES` at the end if you also want `key=value` words:

```python
# bcome/plugins/flags.py
from bcome.plugins import VALUES, Param, command

FLAGS = ["checkout-v2", "new-search", "seat-map"]


def complete_flags(session, node):
    return FLAGS


@command("flag", "Show a feature flag", group="Examples", namespace="store",
         params=(Param("flag", "Flag name", positional=True, completes=complete_flags),
                 Param("verbose", "Show everything", flag=True, short="-v"),
                 VALUES))
def flag(ctx):
    name = ctx.args["flag"]
    data = ctx.get_json(["get", "configmap", "feature-flags"]).get("data") or {}
    ctx.info(f"{name} = {data.get(name, '(unset)')}")
    if ctx.args["verbose"]:
        ctx.out(ctx.kubectl(["get", "configmap", "feature-flags", "-o", "yaml"]))
```

`Param` fields: `name`, `help`, `positional`, `optional`, `rest` (collects every remaining word), `flag`, `type` (e.g. `int`), `default`, `choices`, `short` (e.g. `"-v"`), and `completes`, a function that supplies Tab completions. It is called as `completes(session, node)`, or as `completes(session, node, words)` if it takes a third argument, where `words` are the positional words already typed (so a second argument's completions can depend on the first). Parsed values are in `ctx.args` by name.

## `ctx` reference

**Where it runs**

| | |
|---|---|
| `ctx.node` | the node the command runs on: where you are, the path you passed, or one selected target |
| `ctx.targets` | every node the command acts on: all the selected targets for a `many="together"` command, otherwise `[ctx.node]` |
| `ctx.env` | environment path, e.g. `"prod"` or `"emea/prod"` |
| `ctx.namespace` | namespace name, or `None` above namespaces |
| `ctx.resource` | the Kubernetes object (`.name`, `.namespace`, `.labels`, `.annotations`, `.spec`, `.raw`) when on a resource or container; otherwise `None` |
| `ctx.protected` | whether the environment is protected |
| `ctx.cluster` | this environment's `networks.yml` entry: `.name`, `.cluster_name`, `.region`, `.account_id`, `.profile`, `.protected` |
| `ctx.args`, `ctx.values`, `ctx.positionals` | parsed arguments, `key=value` words, other words |
| `ctx.backend` | the cluster connection, used by the helpers below |
| `ctx.session` | the running session; normally you won't need it |

**Input**

| | |
|---|---|
| `ctx.value(name, prompt=None, required=False, default=None, choices=())` | the `name=…` argument if given, otherwise asks. Blank answers give `default` (or `None`); `required` asks again |
| `ctx.ask(prompt)` | ask a free-form question. Ctrl-C/Ctrl-D cancels the command cleanly |
| `ctx.lines(prompt="> ")` | the lines the user types, one at a time, for a console-style command: `for line in ctx.lines("sql> "):`. Blank lines are skipped; it ends on `\q`, `exit`, `quit` or Ctrl-D. From the prompt in the shell; from the panel's prompt in the full-screen view with `ui="panel"` |
| `ctx.confirm(action)` | in a protected environment, ask for its name; anything else cancels the command. Does nothing elsewhere. In the shell and in one-off runs the answer is read from standard input, so a script can pipe it in; in `bcome ui` it is typed into a dialog. A command that must only be run by a person can check `sys.stdin.isatty()` and raise `UsageError` first: it is false when input is piped in, and true at a terminal and in `bcome ui`, where a person is typing. Agents never get to answer: `bcome mcp` stops any command that asks |

**Cluster**

| | |
|---|---|
| `ctx.kubectl(args, namespace=None, input=None)` | run kubectl and return its output; defaults to the current namespace. `input` is sent on kubectl's stdin and never logged: use it for secrets instead of putting them in arguments |
| `ctx.get_json(args, namespace=None)` | the same with `-o json`, parsed |
| `ctx.attach(args, namespace=None)` | run kubectl on the terminal until it exits (`exec -it`, `logs -f`, `run -it`) and return its exit code. Ctrl-C goes to kubectl, not to bcome. In `bcome ui` it needs `ui="terminal"` for the actions that use it, and for agents it is refused: in both cases the check happens when `ctx.attach` is called, after the command's earlier steps have run (see [In `bcome ui`](#in-bcome-ui)) |
| `ctx.aws(args, parse=True)` | run the aws CLI with this environment's `profile` and `region` from `networks.yml`. Returns parsed JSON (adds `--output json`), or the trimmed text with `parse=False`. Expired sessions get the same `login` hint as kubectl |
| `ctx.service(name=None)` | a Service in this namespace; without a name, the service (or app) you are on |
| `ctx.finding(text, health="warn", reason="", since=None)` | a problem for `status` to report, from a [`@check`](#check): `text` as shown, `health` `"warn"` or `"bad"`, `reason` a short CamelCase code (default: the check's name), `since` a `datetime` or a Kubernetes timestamp. Its path is where the check ran |
| `ctx.port_forward(target, remote_port, local_port=None)` | `with` block that opens `kubectl port-forward`, yields the local port, and always closes the tunnel. `target` is `"service/x"`, `"pod/x"` or `"deployment/x"`. While the block runs the tunnel is listed by `tunnels` as held by `plugin NAME`, and its port can't be taken by another tunnel; a `local_port` bcome already holds raises a `UsageError`. Without `local_port`, a free port is picked |
| `ctx.http(port, method, path, query=None, headers=None, body=None, timeout=60.0)` | an HTTP request to `localhost:port`. A dict or list `body` is sent as JSON. Returns a response with `.status`, `.reason`, `.headers`, `.text`, `.json()` and `.elapsed_ms`; a failed connection is status 0, never an exception |

**Output**

| | |
|---|---|
| `ctx.out(*renderables)` | print text or Rich renderables |
| `ctx.info(msg)`, `ctx.success(msg)`, `ctx.warning(msg)` | styled one-line messages. Warnings go to stderr, so they never end up in output that is piped somewhere |
| `ctx.table(headers, rows)` | a table in bcome's style |
| `ctx.show(response)` | an HTTP response: coloured status, time, and highlighted JSON |
| `ctx.repeat(fn, label="Request")` | call `fn` under a "Request N" divider, then offer to run it again: Enter repeats, `q`, Ctrl-C or Ctrl-D stops |

Text from clusters and HTTP responses is always shown as-is, never interpreted as formatting.

## A console in a panel

Some commands are conversations: a SQL console on a namespace's database, a cache client, an admin API you query again and again. Write them with `ctx.lines`:

```python
from bcome.plugins import command


@command("sql", "Query this namespace's database", namespace="*", ui="panel")
def sql(ctx):
    client = ctx.service("postgres-client")  # the Service in front of a pod that has psql
    ctx.info(f"{ctx.env}/{ctx.namespace}: one query per line, \\q to end")
    for line in ctx.lines("sql> "):
        ctx.out(ctx.kubectl(["exec", f"svc/{client.name}", "--", "psql", "-c", line]))
```

In the shell, `sql` prints its banner and reads queries from the prompt until `\q`. With `ui="panel"`, `bcome ui` gives it a panel of its own (see below). The same code serves both.

## In `bcome ui`

Every plugin command also runs in `bcome ui`, the [full-screen view](11-full-screen.md), at the place the page shows. `ui` on `@command` says how:

| The command… | `ui` | In `bcome ui` |
|---|---|---|
| prints a result, asks with `ctx.ask`, `ctx.value` or `ctx.confirm` | `"pane"` (the default) | output in the output pane, questions in a dialog |
| reads line after line with `ctx.lines` (a console) | `"panel"` | a full-height panel beside a narrowed list, with its own prompt. Between lines the page is free: move, run commands, follow logs. `\q` in its prompt, or `x`, ends the command |
| uses `ctx.attach`, or starts a program that reads the keyboard itself | `"terminal"` | the view steps aside and gives it the terminal; `enter` comes back afterwards |

**The check happens at the call.** `bcome ui` decides how to run a command before it starts, from `ui`. Inside the output pane, `ctx.attach` stops the command with a message naming the fix, but only when it is called: whatever the command did before has already happened (confirmations, aws calls, pods started, files written). Declare `ui` so the work is never done for nothing.

**Commands whose actions differ.** `ui` covers the whole command unless you give a function. It receives the parsed arguments (what `ctx.args` holds) and returns the surface for that run:

```python
from bcome.plugins import Param, command


def surface(args):
    return "terminal" if args["action"] in ("psql", "cli") else "pane"


@command("db", "Check, describe or open the database", namespace="store",
         params=(Param("action", positional=True, choices=("check", "describe", "psql", "cli")),), ui=surface)
def db(ctx):
    ...
```

`db check` and `db describe` then print in the pane, and `db psql` gets the terminal. The other choices: split the attaching actions into their own command, or accept `ui="terminal"` for all of them (the printing actions then also take the terminal, and need `enter` to come back).

Test how `bcome ui` runs your commands with `s.ui_surface(line)` and `s.run_in_ui(line)` (see [Testing plugins](#testing-plugins)).

## Errors

Raise errors from `bcome.errors` to show a clean message and stop the command:

```python
from bcome.errors import NotFoundError, UsageError

raise UsageError("itemId must be 6 characters", hint="e.g. order itemId=SKU123")
```

The user sees `✗ itemId must be 6 characters` and `→ e.g. order itemId=SKU123`. Any other exception is caught and shown as an internal error; run `bcome --debug` to see its traceback.

## Changing things safely

Either register the command with `writes=True` (bcome confirms before calling you), or call `ctx.confirm` yourself once you know exactly what will happen:

```python
# bcome/plugins/maintenance.py
from bcome.plugins import command


@command("drain-jobs", "Delete finished Jobs", group="Maintenance", kind="namespace")
def drain_jobs(ctx):
    jobs = ctx.get_json(["get", "jobs"])["items"]
    done = [j["metadata"]["name"] for j in jobs if (j.get("status") or {}).get("succeeded")]
    if not done:
        ctx.info("Nothing to delete.")
        return
    ctx.table(["JOB"], [[name] for name in done])
    ctx.confirm(f"Delete {len(done)} jobs in {ctx.namespace}")
    ctx.out(ctx.kubectl(["delete", "job", *done]))
```

## Working on a selection

Plugin commands follow a `workon` selection like the built-ins: with the default `many="each"` your function is called once for each selected target, and bcome prints a heading for each, skips targets your selectors don't match, sums up failures, and confirms protected environments once before any call if the command `writes`. Write the command for one node and it works on many.

Set `many="together"` when the targets belong in one result, such as a table comparing environments:

```python
# bcome/plugins/versions.py
from bcome.plugins import command


@command("versions", "Image of each selected workload", kind=("deploy", "sts"), many="together")
def versions(ctx):
    rows = []
    for node in ctx.targets:
        containers = node.resource.spec["template"]["spec"]["containers"]
        rows.append([node.path, ", ".join(c["image"] for c in containers)])
    ctx.table(["WORKLOAD", "IMAGE"], rows)
```

`workon /*/shop/deploy/checkout`, then `versions`, shows checkout's image in every environment. With no selection, `ctx.targets` is just the node the command runs on, so the same code works there too.

## `@check`

`status` reports what bcome can see: crashing pods, stalled rollouts, failed jobs. A team knows more: a queue that mustn't back up, a certificate about to expire, a migration that must have run. A `@check` adds those to `status`, ranked with bcome's own findings:

```python
# bcome/plugins/queues.py
from bcome.plugins import check


@check("queue-backlog", kind="app", named="orders")
def queue_backlog(ctx):
    """The orders queue shouldn't back up."""
    depth = int(ctx.kubectl(["exec", "deploy/orders", "--", "queue-depth"]).strip() or 0)
    if depth > 1000:
        return [ctx.finding(f"{depth} messages queued", health="bad" if depth > 10000 else "warn",
                            reason="QueueBacklog")]
    return []
```

- **Where it runs:** the same selector as `@command` (`env`, `namespace`, `kind`, `named`, `labels`). Without `kind` a check runs once per namespace; `kind="app"` on apps; resource kinds (`"svc"`, `"deploy"`, …) on those resources. It runs only within what `status` looks at: `status prod` runs it everywhere in prod, `status prod/store/app/orders` only on that app.
- **What it returns:** a list of `ctx.finding(...)`, empty when all is well.
- **When it fails:** an exception, or something that isn't a finding, is reported by `status` as `Check NAME failed at PATH: …` and the rest carry on.
- **Its findings** carry `source: "check NAME"` in `status -o json`, and the project's `status: ignore:` applies to their reasons too. `status` names the checks it ran.
- **Names** are unique within a project; a second check with the same name doesn't load.

## Sharing code between plugins

```python
# bcome/plugins/_shared.py
import uuid


def request_headers():
    """Headers every internal API call should carry; fresh ids per request."""
    return {"Accept": "application/json", "x-request-id": str(uuid.uuid4())}
```

```python
# bcome/plugins/status.py
from bcome.plugins import command
from bcome_plugins._shared import request_headers


@command("health", "Call the service's /health", group="Examples", kind=("svc", "app"))
def health(ctx):
    service = ctx.service()
    port = service.spec["ports"][0]["port"]
    with ctx.port_forward(f"service/{service.name}", port) as local:
        ctx.repeat(lambda: ctx.show(ctx.http(local, "GET", "/health", headers=request_headers())))
```

## Generating commands from data

A plugin is ordinary Python, so it can register commands in a loop. This is how an endpoint catalogue becomes one `api` command per service, each with its own completions:

```python
# bcome/plugins/catalogue.py
from bcome.plugins import VALUES, Param, command

CATALOGUE = {
    "catalog-api": {"get_item": "/store/{id}", "list_orders": "/store"},
    "payment-api": {"get_payment": "/payments/{id}"},
}


def register(service, endpoints):
    @command("call", f"Call {service} ({len(endpoints)} endpoints)", group="API",
             kind=("svc", "app"), named=service,
             params=(Param("endpoint", positional=True, optional=True,
                           completes=lambda session, node: sorted(endpoints)), VALUES))
    def call(ctx):
        name = ctx.args["endpoint"]
        if name is None:
            ctx.table(["ENDPOINT", "PATH"], sorted(endpoints.items()))
            return
        ctx.info(f"would call {endpoints[name]} on {service}")


for _service, _endpoints in CATALOGUE.items():
    register(_service, _endpoints)
```

## Testing plugins

Test plugins in the project they belong to, with `bcome.testing`. It runs a real bcome session over your project's own `bcome/` directory (its `networks.yml`, settings and plugins) against an in-memory cluster, so tests need no VPN, AWS or kubectl.

```python
# tests/test_hello.py
from pathlib import Path

from bcome.testing import PluginSession, deployment

PROJECT = Path(__file__).resolve().parents[1]


def test_hello_says_where_it_runs():
    s = PluginSession(PROJECT, {"store": [deployment("catalog-api", "store")]})
    assert s.load_errors == []
    assert "Hello from /dev/store in dev" in s.run_at("/dev/store", "hello")
```

Run it with any Python environment that has bcome and pytest installed, e.g. a checkout of bcome: `/path/to/bcome-k8s/.venv/bin/python -m pytest tests`.

| Helper | Use |
|---|---|
| `PluginSession(project_root, namespaces, answers=(), crd_kinds=())` | a session over your project. `namespaces` is `{namespace: [objects]}`, the same for every cluster in `networks.yml`. `answers` are typed into prompts in order, `ctx.lines` included; when they run out, the prompt is cancelled (and `ctx.lines` ends) |
| `s.workon(*patterns)` | set a selection, as `workon` does; lines run afterwards without a path act on it |
| `s.run(line)`, `s.run_at(path, line)` | run a line as if typed (after `cd path`), returning everything it printed |
| `s.ui_surface(line)` | where `bcome ui` would run the line here: `"pane"`, `"panel"`, `"terminal"`, `"logs"`, `"kubectl"` or `"helm"`. Checks your `ui` declarations, functions included |
| `s.run_in_ui(line)` | run the line here as `bcome ui` would and return what it printed: in the output pane or a panel, with questions and `ctx.lines` answered from `answers` and `ctx.attach` refused, or on the terminal for a `"terminal"` command. A command that attaches without declaring it prints the fix: test with `assert "needs the terminal" not in s.run_in_ui("db psql")` |
| `s.cwd`, `s.prompts`, `s.load_errors` | where the session is, every prompt shown, and plugin load errors |
| `s.backend` | the fake cluster: `.interactive_calls`, `.text_calls` and `.text_inputs` record kubectl calls and their stdin, `.piped_calls` the kubectl shell lines that use a pipe, `.helm_calls` helm commands, `.stream_calls` the `logs` of several pods (set `.stream_lines["pod/x"] = [...]` to give them output), and `.captured_calls` the kubectl and helm calls `s.run_in_ui` runs into a pane, as (tool, args, namespace, pipeline) (`.captured_lines` is their output); `.aws_calls` records aws calls. Set `.text_result` and `.exit_code` to control kubectl results (and `.pipe_exit_code` for the local side of a pipe), and `.aws_results["rds describe-db-clusters"] = {...}` (a dict, string, or function of the arguments) to answer aws calls by their first two words |
| `s.run("status PATH -o json")` | what `status` reports, your checks included, as data: test a `@check` against objects you put in `namespaces` |
| `with s.tunnels(port) as opened:` | every `ctx.port_forward` yields `port` instead of running kubectl, so `ctx.http` reaches a test HTTP server you start on that port. `opened` collects `(target, remote_port, namespace)` |
| `item(kind, name, namespace, **fields)`, `service(…)`, `deployment(…)`, `pod(…)` | build Kubernetes objects for `namespaces` |

To check HTTP calls, start `http.server.HTTPServer(("127.0.0.1", 0), Handler)` in a thread, pass its port to `s.tunnels(...)`, and assert on what your handler recorded.

Also:

- Keep logic that doesn't need bcome in plain functions (in a `_helper.py`) and test those directly.
- Run `bcome --debug` to see every kubectl and aws call your command makes on a real cluster.
- `bcome dev/store mycommand key=value` runs a command once from your shell, which is easy to script.
