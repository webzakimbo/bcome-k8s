# bcome as an MCP server

bcome can serve AI agents over the Model Context Protocol through a `bcome mcp` command speaking stdio, shipped as an optional extra (`bcome-eks[mcp]`) on the official SDK's low-level API.

**What it serves.** The server is shaped around two questions people ask of their clusters, not around the command table:

1. **"I want to know something specific":** `find`, `get` and `query`.
2. **"Something is wrong. What?":** `status`, then `explain`.

These five tools also become CLI commands. All of them rest on one foundation bcome doesn't have yet: a data layer that produces nodes, objects and health findings (with reasons) as plain data, which the CLI renders and the server returns as structured content. Plugin commands join as an opt-in, and plugins can add health checks of their own (`@check`) so that `status` knows what each team knows.

**Limits:**
- Every call names an explicit path.
- Read-only.
- Only the environments a project lists in `bcome-eks.yml`.
- No free-form kubectl.

**Why bother, when an agent with a shell can already run `bcome PATH COMMAND`:**
1. **Limits bcome enforces.** Hints and client settings can't do this: the spec says annotations are untrusted, and no Kubernetes MCP server found confirms changes on its own side.
2. **Answers shaped for the question.** A short list of problems with paths to drill into, and one query across environments instead of one call per object.
3. **A team's own vocabulary.** Its environments, apps, views and plugin checks, which no general Kubernetes server knows.

**The main risk** is the one behind two CVEs in another Kubernetes MCP server: text an agent reads from the cluster (logs, events, annotations) steering it into a harmful call. bcome already avoids the injection half (argv lists, typed parameters, no token in argv). It avoids the other half by offering no free-form kubectl tool and by keeping writes and sensitive reads off.

**Limits of this report:**
- bcome was read at `5e25f7a` (0.3.1) without contacting a cluster.
- The MCP facts come from web research on 3 December 2026, summarised with sources in [research_notes/bcome MCP server/mcp_landscape.md](../research_notes/bcome%20MCP%20server/mcp_landscape.md). The spec and SDK changed a lot in 2026, so check those sources before building.

## What "plugging in" can mean

There are two directions:

- **bcome as a server** (recommended): agents (Claude Code, VS Code, Cursor, Kiro and others) call bcome as tools.
- **bcome as a client:** bcome, or its plugins, call other MCP servers. A plugin can already call any Python library or HTTP API through `ctx`, and the deprecations in the 2026-07-28 spec (sampling, roots) take away most of what a client role would add. Not worth building now; a plugin that needs it can import an MCP client itself.

The rest of this report is about the server.

## Why not just the shell, or an existing server

**An agent with a shell can already use bcome.** `bcome dev/shop/deploy/checkout describe` works from Claude Code today, and the protected-environment prompt still holds: the agent can't type the name unless it pipes it in, which D29 deliberately allows. A server adds:

- **Limits bcome enforces.** It can refuse writes and refuse environments, whatever the agent sends. A shell gives the agent the whole CLI, plus whatever it can pipe in.
- **Clients without a shell.** Desktop chat clients, and agents that are sandboxed away from the user's AWS credentials, can only reach bcome this way.
- **Data and fewer calls.** The CLI draws tables for people. An agent wants data, and wants one call that answers the question rather than ten that each show one object.

**The existing Kubernetes servers work at the level of kubectl:** generic `resources_*`, a free-form `call_kubectl`, or typed pod and event tools. None knows a team's environments as `networks.yml` names them (account, region, profile), its apps grouped by label, its views, its protected environments, or its plugins. bcome's server would serve the team's own vocabulary, and the same limits as the CLI. That is its reason to exist, rather than one more general Kubernetes server.

## What the server is for

Mirroring the command table would give agents 24 tools drawn for people: `ls` and `tree` return pictures, `describe` returns kubectl's text, and a question about ten objects takes ten calls. Instead the server is built around two questions, with a few tools each.

### 1. "I want to know something specific"

Examples:
- What image is checkout running in prod?
- Which pods restarted today?
- Is `FEATURE_X` set on the payments deployment in every environment?

| Tool | Does | Built on |
|---|---|---|
| `find(text)` | names → paths, with type and status | `go`'s search (`search.py`), without the jump, and across served environments |
| `get(path, fields?)` | one object as data, optionally only some fields (JSONPath) | the objects `yaml` and `env` already read |
| `query(pattern, fields)` | one row per match, across many paths | `workon` patterns (`selection.resolve_many`) and JSONPath (jsonpath-ng is already a dependency) |

`query` is the strong one. `query("/*/shop/deploy/checkout", ".spec.template.spec.containers[*].image")` answers "same version everywhere?" in one call, across environments. That reaches the cross-environment gap from the earlier research through a general mechanism, not a special compare command. Agents write patterns and JSONPath well when the tool description explains the path grammar (kinds by short name, `app/NAME`, `view/NAME`). Results are rows of `path` plus the chosen fields, and a pattern branch that can't be read is reported per branch, as `resolve_many` already does.

### 2. "Something is wrong. What?"

This needs a summary that only shows problems, then a way in:

- **`status(path)`** rolls health up the tree (environment → namespace → app → resource) and returns only what isn't OK. Each finding has:
  - a path;
  - a severity (warn, bad);
  - a reason (CrashLoopBackOff, a failed job, a pending pod, a rollout not progressing, repeated warning events);
  - when it started, where known.

  On a healthy estate the result is short; on a broken one it is a ranked list. The summary comes first and every finding names the path to look at next, which keeps output small; clients cut long results (Claude Code warns above 10k tokens).
- **`explain(path)`** goes deep on one thing:
  - its status and conditions;
  - recent events;
  - rollout state (revisions, ready versus desired, the progress condition);
  - the last log lines of failing containers;
  - related objects, from `relations.py` (owner, selected pods, backends, autoscaler).

  It is everything a person would run four or five commands to gather.

What this needs that bcome doesn't have yet:

- **Reasons as data.** `Resource.status` returns a `Status(text, health)` per kind (`k8s/model.py`). The text is a display string; findings need a reason code and a since-time beside it.
- **Stalled rollouts:** they currently read as healthy (an open item). `status` would repeat that mistake at scale.
- **Recency:** what changed recently (new revisions, restarts, events in the last N minutes). Failures usually follow a change, so `status` should say what changed near a problem.
- **Coverage:** health exists only for the built-in kinds, so custom resources are invisible. Their `status.conditions` (`Ready`, `Synced`) follow a common pattern that gives a reasonable default.

### Plugin health checks: `@check`

Teams know signals bcome can't: a service's own health endpoint, a queue backlog, a certificate close to expiry, a migration job that must have run. A plugin `@check` would feed them into `status`. It is selector-scoped like `@command`, gets a `Ctx`, and returns findings in the same shape as built-in ones. This is the extension point the definition of done (D30) asks for, and what makes the overview a team's own rather than generic. The rules plugin commands follow (scoped, failures reported and skipped, testable with `bcome.testing`) apply to checks too.

### The foundation: data first, drawing second

Today each command computes and draws in one go. All five tools need the same thing underneath: functions that return nodes, objects and findings as plain data. From that one layer:

- the CLI renders tables and trees as it does now;
- `-o json` works everywhere (the open UX item);
- the server returns `structuredContent` with an `outputSchema`.

Building this first means the agent and the person get the same answers.

### What else is served

- **Plugin commands, by opt-in:** a plugin marks a command for agents (`@command(..., mcp=True)`), and only commands without `writes` qualify while the server is read-only. A team's `api` listing, for instance, becomes a tool. Off by default, because a plugin written for a person may prompt, attach a terminal or print secrets.
- **Not served:** the rest of the built-in commands. Their information is reachable through the five tools. Navigation (`cd`, `workon`, `go`'s jump) is session state the stateless protocol doesn't carry. Shells, tunnels and `k`/`helm` need a terminal or are free-form (D36).

## How it fits the code

The seams already exist.

### One tool list for all connections

The 2026-07-28 spec is stateless: `tools/list` must not vary per connection, and state across calls travels in arguments. So:

- every tool takes explicit absolute paths or patterns;
- there is no `cwd` and no selection;
- the server's descriptions name the served environments.

### Running a call

Each call runs in a fresh `Session` over a shared tree:

- The five tools call the data layer directly.
- An opted-in plugin command runs through `Session.run_argv` with `cwd` set to the given path, the way `cli.py` runs `bcome PATH COMMAND`. Its arguments are turned back into argv for `CommandTable.parse`, so the server never parses arguments its own way:

  | `Param` | JSON Schema |
  |---|---|
  | `type=int` | `integer` |
  | `choices` | `enum` |
  | `flag` | `boolean` |
  | `rest` | `array` of `string` |
  | default `VALUES` (`key=value`…) | `object` of strings |

- One plugin name can have several registrations (D11). Its tool's description lists each registration's `where`, and dispatch picks the registration for the path (`table.get(name, node)`), as it does today.

### Output and errors

- The five tools return `structuredContent` with the JSON also sent as text, as the spec advises.
- Plugin commands return what they print, captured by recording consoles: no colour, 240 columns, as when piped.
- A `BcomeError` becomes `isError: true` with its message and hint, which is D8 for agents.

### Things that touch the terminal

stdio reserves the process's stdout for JSON-RPC. `run_interactive` (`restart`, `scale`, `trigger`, `shell`, `exec`, `tunnel`, `k`/`helm`) and `ctx.attach` hand stdout to kubectl, and `Session.ask` (`ctx.ask`, `ctx.value`, `ctx.repeat`, `confirm_write`) reads stdin. The five tools use neither. For opted-in plugin commands:
- `ask` raises a `UsageError` telling the agent to pass the value as an argument;
- `attach` is refused.

Elicitation, the protocol's way to ask the user, waits for writes.

### Threads and cancellation

The SDK is async (anyio); bcome blocks on subprocesses.
- **Threads:** calls run in worker threads over a shared tree. The `NamespaceStore` cache is already thread-safe for completion's thread, and a fresh `Session` per call keeps `cwd`, `targets` and `_confirmed` apart.
- **Spinner:** off.
- **Cancellation:** a cancelled call should kill its kubectl.

## Safety

The spec, every client checked and every Kubernetes server checked agree that annotations and client approval are not a security boundary. bcome's server enforces its own limits, and says so in `help mcp` and the guide.

- **Read-only.** Only reads are served. Annotations are set (`readOnlyHint`) but not relied on.
- **Environments the project names.** Only environments listed under a new `mcp:` key in `bcome-eks.yml` are served, and none when the key is absent. A setting only bcome knows goes in `bcome-eks.yml` (D12). This also gives D20 ("agents work on dev only") a mechanism, not just a rule in steering files. Example, with neutral names:

  ```yaml
  # bcome/bcome-eks.yml
  mcp:
    environments: [dev]      # all others are refused, and absent from descriptions
    sensitive: false         # log lines, environment values, Secret values
  ```

  A command-line option can only narrow these, never widen them. Then a client config checked into a repository can't grant more than the project's settings.
- **Sensitive data behind its own switch,** off by default. This copies AWS's EKS server, which gates logs, events and Secrets separately from writes.
  - With it off, `explain` leaves out log lines, and `get`/`query` mask Secret data and container environment values.
  - Secret values put credentials into the model's context, which the client or provider may log.
  - Log lines and event messages are where instructions get planted, which is the "lethal trifecta" (private data, untrusted content, a way out).
  - Event *reasons* stay; they are short codes such as `BackOff`.
- **Protected environments are never changed through the server.**
- **Unchanged rules carry over:** argv lists only (the first CVE was shell strings), no token in argv or output (D6), `BcomeError` only (D8).

## Dependencies

D5 keeps bcome's dependencies to four. The official `mcp` 2.x SDK requires pydantic, anyio, starlette, uvicorn, httpx2, jsonschema, opentelemetry and more, and has no stdio-only install.

| Option | For | Against |
|---|---|---|
| **Optional extra `bcome-eks[mcp]`, low-level `Server` API** (decided, D36) | handles both protocol eras, `server/discover`, the elicitation round trip and future revisions; hand-written schemas are what the low-level API is for; the core install is unchanged | heavy when installed; `bcome mcp` without it must say how to install it (a `BcomeError` with a hint) |
| Hand-written stdio JSON-RPC | no dependencies | two protocol eras now (2025-11-25 with `initialize`, 2026-07-28 stateless), multi-round-trip elicitation, and every future revision to follow by hand |
| `fastmcp` | convenient | even more dependencies, and schemas built from Python signatures |

The import happens only inside `bcome mcp`, so normal startup doesn't pay for it.

## How projects extend it

Per the definition of done (D30):

- **Settings:** `mcp:` in `bcome-eks.yml`.
- **Checks:** `@check` adds findings to `status`.
- **Commands:** `@command(..., mcp=True)` serves a read-only plugin command, and `sensitive=True` puts it behind the sensitive switch.
- **Views:** already work, since `view/NAME/...` are paths and so reach `find`, `get` and `query`.
- **Testing:** `bcome.testing` gains a way to call the tools and checks against `FakeBackend`, so projects can see what an agent would see.
- **Later:** MCP prompts from a project's `bcome/` (procedures such as "triage an app"), tied to the research's "procedure" gap.

## Suggested order

Each step is useful in the CLI on its own, before any MCP.

1. **The data layer:** nodes, objects and findings as data, with health reasons and since-times. Fix stalled rollouts while there. `-o json` follows on the existing commands.
2. **`status` and `explain` as CLI commands,** with `@check` for plugins.
3. **`find`, `get` and `query` as CLI commands.**
4. **`bcome mcp`:**
   - serves the five commands, plus plugin commands marked `mcp=True`;
   - `mcp:` settings, a guide page and `help mcp`;
   - tests with `FakeBackend` and the SDK's in-memory client;
   - tried on dev with Claude Code through `.mcp.json`.
5. **Later, if wanted:** writes on unprotected environments (stdout captured when there is no terminal, elicitation for anything that asks), then recency and custom-resource coverage in `status`.

The decisions are recorded as D36 (3 December 2026): an optional extra, read-only, environments allow-listed in `bcome-eks.yml`, no `k`/`helm` passthrough, and a server shaped around these tools rather than the command table.

## Open questions

- **What counts as a problem.** Thresholds such as how many restarts, how old a pending pod, and which event reasons matter differ between teams. Built-in defaults plus settings under `mcp:`, or under a `status:` key of their own, since the CLI uses them too?
- **Cost of `status` from `/`.** It reads every served namespace, as `tree /` does (parallel, `TREE_WORKERS`). Is it fast enough on a large estate, and should it stop at a depth by default?
- **Cache lifetime.** A long-running server keeps namespace caches, and an agent may read data minutes old. Options are a time limit, or dropping the cache per call, which costs a token call each time (D5).
- **Expired SSO sessions** mid-conversation. The error and hint reach the agent, but only the user can log in. Worth checking how clients show this.
- **Several environments.** All served environments share one tool list, so a project with different plugins per environment gets the union.
