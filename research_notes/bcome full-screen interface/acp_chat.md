# ACP and inline chat, 4 December 2026

Gathered on 4 December 2026 for the bcome full-screen interface report, from the Agent Client Protocol site, PyPI and the user's own `acp-chat-drop-in` repository. Check the sources before building: the protocol's schema was still releasing every few weeks.

## The protocol

- **Roles and transport:** the client (an editor or UI) launches the agent as a subprocess and talks newline-delimited JSON-RPC 2.0 over its stdin and stdout; stderr is for logs. Stdio is the only defined transport; HTTP is still a proposal. https://agentclientprotocol.com/protocol/transports
- **Version:** `protocolVersion` is the integer `1`. The latest schema release was `schema-v1.35.0`, 23 November 2026. https://agentclientprotocol.com/protocol/initialization
- **One prompt turn:** `initialize` (capabilities, `authMethods`), optionally `authenticate`, `session/new {cwd, mcpServers}`, then `session/prompt` with content blocks. The agent streams `session/update` notifications (message and thought chunks, `tool_call` and `tool_call_update` with status and kind, plan updates) and may call `session/request_permission`. The client may send `session/cancel`. The turn ends when the prompt's response carries a `stopReason`. https://agentclientprotocol.com/protocol/overview
- **Context:** `text` and `resource_link` blocks must be accepted by every agent. Embedded `resource` blocks need the agent's `promptCapabilities.embeddedContext`; the spec calls them the preferred form for mentions. https://agentclientprotocol.com/protocol/content
- **Permissions:** the agent offers options (`allow_once`, `allow_always`, `reject_once`, `reject_always`); the client answers with one, or `cancelled`. Remembering "always" is the agent's job. https://agentclientprotocol.com/protocol/tool-calls
- **The client's own tools:** a client passes MCP servers in `session/new`. Every agent must accept the stdio form `{name, command, args, env}`; HTTP and SSE only when the agent advertises them. A client may also offer `fs/*` and `terminal/*` methods, or decline them. https://agentclientprotocol.com/protocol/session-setup
- **Agents:** Gemini CLI, GitHub Copilot CLI, Kiro CLI, OpenCode and others speak it directly; Claude (`@agentclientprotocol/claude-agent-acp`) and Codex through adapters. https://agentclientprotocol.com/overview/agents

## Python

- `agent-client-protocol` on PyPI (import `acp`), from the protocol's own GitHub organisation: version 1.1.0 (26 November 2026), Apache-2.0, Python 3.10–3.15, core dependency pydantic only. asyncio-based, for clients and agents: subclass `Client`, `spawn_agent_process`, then `initialize`, `new_session`, `prompt`, `cancel`. https://pypi.org/project/agent-client-protocol/ and https://github.com/agentclientprotocol/python-sdk

## acp-chat-drop-in (the user's repository)

- A chat panel for web pages backed by any ACP agent: a `<acp-chat>` custom element, a WebSocket to a Flask blueprint, then JSON-RPC over stdio to one agent subprocess per connection. Package `acp-chat` 0.2.0, MIT, no core dependencies. https://github.com/webzakimbo/acp-chat-drop-in
- **Agent profiles** as data: Claude through its adapter, Kiro, Gemini, or any command; an environment variable overrides the launch command.
- **Context:** the host's context provider and the page's state are prepended to each prompt as a `<context>` text block.
- **Steering:** Markdown written into the agent's own instructions file in a separate workspace per context, with the project added as an extra directory; agent permissions (for Claude, a settings file) set there too.
- **Surfaces:** the app's own state and actions become MCP tools, passed to the agent in `session/new`.
- **UI:** streamed Markdown, a collapsible trace of thoughts, plan and tool calls, permission cards with exactly the agent's options, stop sends `session/cancel`.
- Its client is synchronous and threaded, built for a web server; it advertises no `fs` or `terminal`, so the agent uses only its own tools and the app's surfaces.

## What this means for bcome

- Use `agent-client-protocol`: asyncio fits Textual's loop, and pydantic alone suits an optional extra.
- Pass `bcome mcp` as a stdio MCP server in `session/new`. It is the one form every agent must accept, so the read-only tools of D36 become the agent's view of the estate with no extra protocol work.
- Decline `fs/*` and `terminal/*`, and restrict the agent's own tools in a dedicated workspace, as acp-chat does, so the agent stays inside bcome's read-only tools.
- Send where the user is with every prompt: an embedded resource when the agent supports it, a `<context>` text block otherwise.
- Agent profiles are data in `bcome-eks.yml`; credentials stay with the agent, never in argv.
- Agent text is untrusted: rendered as `rich.text.Text`, never markup. Always answer `cancelled` on stop or close, or the turn hangs.
