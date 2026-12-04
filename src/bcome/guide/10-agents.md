# Agents

bcome can serve AI agents (Claude Code, other MCP clients) the same answers it gives you, through the Model Context Protocol: `bcome mcp`. An agent gets five tools, shaped around two questions:

| Question | Tools |
|---|---|
| "I want to know something specific" | `find` (a name to paths), `get` (one object, or some fields), `query` (one row per match of a pattern, across environments) |
| "Something is wrong: what?" | `status` (only what isn't OK, worst first), then `explain` (everything about one thing, or the worst problems at a place) |

They are the commands of the same names, returning data. Your plugins' [`@check`](08-plugins.md#check) findings are part of `status`.

## Running it

`bcome mcp` needs the MCP SDK, an optional extra so the ordinary install stays small:

```sh
pipx inject bcome-eks "mcp==2.3.0"
```

The agent's client starts `bcome mcp` itself and talks to it over stdin and stdout. For Claude Code, put this in a `.mcp.json` at the root of the repository you work in (or add it with `claude mcp add`):

```json
{
  "mcpServers": {
    "bcome": {"command": "bcome", "args": ["--root", "/path/to/your/project", "mcp"]}
  }
}
```

`bcome mcp --only dev` serves fewer environments than the project lists; it can't serve more. The server uses your AWS credentials, as bcome always does: log in first (`bcome dev login`). An agent can't log in for you: when the session expires, its calls fail with the usual hint and you log in again.

## Without an MCP client

An agent that can run shell commands but has no MCP client can use the same tools, with the same limits, through `bcome mcp` itself. It needs no MCP SDK:

```sh
bcome mcp tools                                   # the tools and their arguments, as JSON
bcome mcp instructions                            # how to use them
bcome mcp call status '{"path": "/dev"}'          # call one; the answer is JSON on stdout
echo '{"term": "checkout"}' | bcome mcp call find # or the arguments on stdin
```

The exit status is 0 for an answer, 1 when the tool reports a problem (its message is on stderr), and 2 for a usage problem. `--only ENV` narrows what is served, as for `bcome mcp`.

## What an agent can and can't do

bcome enforces these itself; they don't depend on the agent or its client behaving:

- **Read only.** No tool changes anything, and there is no way to run kubectl or Helm through bcome.
- **Only the environments you list.** Nothing is served until `bcome-eks.yml` lists environments under `mcp:`. Others don't exist for the server: it never contacts them.
- **No sensitive data unless you allow it.** By default Secret values, container environment values, kubectl's `last-applied-configuration` annotation (which can hold both), log lines and event messages are hidden (`<hidden: mcp sensitive is off>`). References such as `secretKeyRef` stay. Log lines and event messages are text from inside the cluster, which is where instructions meant to steer an agent get planted.
- **No prompts.** A tool never asks a question; anything that would is refused with a hint.
- **Fresh answers.** Every call reads the cluster again.

## Your own commands

A plugin command can be a tool too: mark it `mcp=True` (see [Plugins](08-plugins.md#command)). The agent gives a `path` and the command's own arguments by name; bcome runs it there as you would and returns what it printed. Only commands that only read can be served. A command that asks a question, or hands the terminal to kubectl (`ctx.attach`), fails with a hint when an agent runs it, so serve commands that print their answer. Mark one `sensitive=True` if its output holds secrets or text from inside the cluster.

```python
# bcome/plugins/routes.py
from bcome.plugins import command


@command("routes", "List a service's routes", kind="svc", mcp=True)
def routes(ctx):
    ctx.out(f"GET /{ctx.node.segment}")
```

## Settings

```yaml
# bcome/bcome-eks.yml
mcp:
  environments: [dev]    # the environments served; nothing is served without this
  sensitive: false       # log lines, event messages, env values, Secret values
```

| Key | Default | Meaning |
|---|---|---|
| `environments` | none | cluster names (or `parent:child` keys) from `networks.yml` to serve. Each must exist |
| `sensitive` | `false` | `true` lets agents see log lines, event messages, environment values and Secret values |
