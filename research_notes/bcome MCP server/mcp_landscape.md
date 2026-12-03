# MCP landscape, 3 December 2026

Gathered by web research on 3 December 2026 for [the MCP server report](../../reports/bcome%20MCP%20server.md). Each point names its source. The spec, the Python SDK and the clients all changed a lot between July and November 2026, so check anything here against the source before building on it.

## The specification

- **Current version: 2026-07-28** (previous: 2025-11-25). https://modelcontextprotocol.io/specification/versioning
- **Stateless protocol** (changelog, SEP-2575):
  - There is no `initialize` handshake and no session id.
  - Every request carries the protocol version and client capabilities in `_meta`, and servers must implement `server/discover`.
  - `tools/list` must not vary per connection and should come back in a stable order.
  - State that spans calls is passed as explicit handles in tool arguments.
  - https://modelcontextprotocol.io/specification/2026-07-28/changelog.md
- **Servers no longer send requests to the client** (SEP-2322):
  - Elicitation, sampling and roots are carried by "multi round-trip requests". The server answers `resultType: "input_required"` with `inputRequests` and an opaque `requestState`, and the client retries the call with `inputResponses`.
  - Sampling, roots and logging are deprecated (logging goes to stderr on stdio).
  - Tasks moved out of the core spec into an extension (beta).
- **Transports:**
  - stdio: newline-delimited JSON-RPC on the subprocess's stdin and stdout. Stdout must carry nothing else.
  - Streamable HTTP.
  - Authorization (OAuth 2.1) applies to HTTP only. For stdio, "implementations … SHOULD NOT follow this specification, and instead retrieve credentials from the environment".
  - https://modelcontextprotocol.io/specification/2026-07-28/basic/transports.md and …/basic/authorization.md
- **Elicitation:**
  - Flat forms (string, number, boolean, enum), answered with accept, decline or cancel.
  - Clients must show which server is asking. Servers must not ask for secrets in form mode.
  - https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation.md
- **Tool annotations** (`readOnlyHint` false, `destructiveHint` true, `idempotentHint` false, `openWorldHint` true by default):
  - They are hints. "Clients should never make tool use decisions based on ToolAnnotations received from untrusted servers."
  - https://modelcontextprotocol.io/specification/2026-07-28/schema.md
- **Structured output:**
  - With an `outputSchema`, `structuredContent` must conform, and the JSON should also be sent as text.
  - Tool failures are results with `isError: true`, so the model can correct itself.
  - https://modelcontextprotocol.io/specification/2026-07-28/server/tools.md
- **Human in the loop:** "there SHOULD always be a human in the loop with the ability to deny tool invocations". Servers must validate inputs, apply access controls and "sanitize tool outputs". (Same tools page.)

## The Python SDK

- **`mcp`:**
  - 2.3.0 (2 October 2026). 2.0.0 shipped with the 2026-07-28 spec, and 1.x is in maintenance.
  - Serves both protocol eras from one server.
  - https://pypi.org/pypi/mcp/json, https://py.sdk.modelcontextprotocol.io/whats-new/index.md
- **Dependencies, all required:**
  - anyio, pydantic ≥ 2.12, httpx2, jsonschema, mcp-types, opentelemetry-api, pyjwt[crypto], python-multipart, sse-starlette, starlette, uvicorn, typing-extensions, typing-inspection.
  - There is no stdio-only install. https://py.sdk.modelcontextprotocol.io/migration/index.md
- **High-level API:**
  - `MCPServer` (formerly FastMCP) builds schemas from type hints.
  - The docs show no way to pass a JSON Schema by hand, and I couldn't confirm that tools can be added at runtime.
- **Low-level API:**
  - `Server(name, on_list_tools=…, on_call_tool=…)` takes hand-written `Tool(input_schema=…, output_schema=…)`, so the tool set can be built from data.
  - Arguments are not validated against the schema. An exception in a handler becomes a generic protocol error, so return `CallToolResult(is_error=True)` instead.
  - The docs recommend this API for schemas "generated from a database".
  - https://py.sdk.modelcontextprotocol.io/advanced/low-level-server/index.md
- **Elicitation:**
  - Done through `Resolve(fn)` → `Elicit(...)` resolvers, which work on both protocol eras. Their `delete_folder` confirmation example is the same shape as a protected change.
  - A client without elicitation gets a protocol error, not a decline.
  - https://py.sdk.modelcontextprotocol.io/handlers/elicitation/index.md
- **`fastmcp`** (a separate project) is at 4.2.x and pulls in even more than `mcp`. https://pypi.org/pypi/fastmcp/json

## Kubernetes MCP servers

| Server | Tools | Safety | Clusters, credentials |
|---|---|---|---|
| containers/kubernetes-mcp-server (Go) | generic `resources_*` plus typed pods, events, nodes and helm tools, in toolsets | `read_only` ("best-effort guardrail"), `disable_destructive`, `denied_resources` (e.g. Secret). It says RBAC is the real control | every kubeconfig context; tools gain a `context` argument |
| awslabs EKS MCP server (Python) and AWS's hosted preview | typed: `manage_k8s_resource`, `apply_yaml`, `get_pod_logs`, `get_k8s_events`, CloudWatch | **read-only by default**; `--allow-write`; **`--allow-sensitive-data-access`**, a separate gate for logs, events and Secrets | AWS credentials; the hosted one uses IAM actions and CloudTrail |
| Azure aks-mcp | by default `call_kubectl` with a free-form argument string, plus `call_az` and `call_helm` | `--access-level` readonly / readwrite / admin, `--allow-namespaces`. Says these are "not a security boundary" | local stdio, one trusted user |
| kubectl-ai `--mcp-server` | `kubectl` and `bash` | HTTP mode unauthenticated by default | kubeconfig |
| Flux Operator MCP | typed Flux tools | `--read-only`, **`--mask-secrets` on by default**, `--kube-as` impersonation, annotations on every tool | context switching off in-cluster |

Sources: https://github.com/containers/kubernetes-mcp-server, https://pypi.org/project/awslabs.eks-mcp-server/, https://docs.aws.amazon.com/eks/latest/userguide/eks-mcp-introduction.md, https://raw.githubusercontent.com/Azure/aks-mcp/HEAD/README.md, https://cdn.jsdelivr.net/gh/googlecloudplatform/kubectl-ai@main/README.md, https://fluxoperator.dev/docs/mcp/config.md.

None of them confirms destructive actions on the server side; all leave it to the client.

## Security

- **CVE-2025-53355** (`mcp-server-kubernetes`, npm):
  - Tool inputs were joined into shell strings.
  - Instructions planted in pod logs led an agent to call `kubectl_scale` with a crafted namespace, which ran commands.
  - Fixed by switching to argv arrays.
  - https://osv.dev/vulnerability/GHSA-gjv4-ghm7-q58q
- **CVE-2026-47250** (same server, June 2026):
  - A generic kubectl tool passed flags through.
  - A planted log line steered the agent into adding `--server=<attacker>` and `--insecure-skip-tls-verify`, sending the user's bearer token to the attacker.
  - https://advisories.gitlab.com/npm/mcp-server-kubernetes/CVE-2026-47250/
- **OWASP MCP Top 10** (beta): token exposure, tool poisoning, command injection, prompt injection through content, over-sharing of context. https://owasp.org/www-project-mcp-top-10/
- **The "lethal trifecta":** private data, untrusted content (logs, annotations, events) and a way to send data out together make an agent exploitable; remove one of the three. https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/
- **The spec's security page:**
  - Local servers should use stdio, so only the client can reach them.
  - Clients doing one-click installs must show the exact command.
  - https://modelcontextprotocol.io/specification/2026-07-28/basic/security_best_practices.md

## Clients

- **Claude Code:**
  - Project servers go in `.mcp.json` at the repository root, with `${VAR}` expansion, and need the user's approval to load.
  - Supports elicitation, resources (as `@` mentions), prompts (as slash commands) and `list_changed`.
  - `readOnlyHint` allows parallel calls and retries, but is not documented as skipping approval.
  - `_meta["anthropic/requiresUserInteraction"]: true` forces a permission prompt on every call, even in auto mode, and the call is denied when nobody is there to answer.
  - Large results are truncated or saved to a file (a warning above 10k tokens).
  - https://code.claude.com/docs/en/mcp
- **VS Code / Copilot:**
  - Uses `.mcp.json` at the workspace root and `~/.copilot/mcp-config.json`, with an optional sandbox for stdio servers on macOS and Linux.
  - Supports elicitation ("input requests").
  - No evidence that annotations change approval.
  - https://code.visualstudio.com/docs/copilot/chat/mcp-servers
- **Cursor:**
  - Configured in `.cursor/mcp.json`. Supports tools, prompts, resources and elicitation, with approval by default.
  - Reported renamed on 30 November 2026; secondary source only.
- **Kiro:** `.kiro/settings/mcp.json` per workspace, with `autoApprove` and `disabledTools`. Elicitation support not verified. https://kiro.dev/docs/mcp/configuration/
- **Claude Desktop:** `claude_desktop_config.json` or a `.mcpb` bundle. Elicitation support not verified.

## Not verified

- Whether the `mcp` 2.x Python floor is 3.10 or 3.11 (PyPI and the README disagree; either is fine for 3.12).
- Runtime `add_tool` in `MCPServer` v2.
- The tools exposed by k8sgpt and the Argo CD MCP server.
- Elicitation support in Claude Desktop and Kiro.
