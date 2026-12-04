# Agents

bcome can serve AI agents (Claude Code, other MCP clients) the same answers it gives you, through the Model Context Protocol: `bcome mcp`. An agent gets five tools, shaped around two questions:

| Question | Tools |
|---|---|
| "I want to know something specific" | `find` (a name to paths), `get` (one object, or some fields), `query` (one row per match of a pattern, across environments) |
| "Something is wrong: what?" | `status` (only what isn't OK, worst first), then `explain` (everything about one thing) |

They are the commands of the same names, returning data. Your plugins' [`@check`](08-plugins.md#check) findings are part of `status`.

## What an agent can and can't do

bcome enforces these itself; they don't depend on the agent or its client behaving:

- **Read only.** No tool changes anything, and there is no way to run kubectl or Helm through bcome.
- **Only the environments you list.** Nothing is served until `bcome-eks.yml` lists environments under `mcp:`. Others don't exist for the server: it never contacts them.
- **No sensitive data unless you allow it.** By default Secret values, container environment values, kubectl's `last-applied-configuration` annotation (which can hold both), log lines and event messages are hidden (`<hidden: mcp sensitive is off>`). References such as `secretKeyRef` stay. Log lines and event messages are text from inside the cluster, which is where instructions meant to steer an agent get planted.
- **No prompts.** A tool never asks a question; anything that would is refused with a hint.
- **Fresh answers.** Every call reads the cluster again.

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
