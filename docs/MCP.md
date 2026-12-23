# AgentSave over MCP / serve mode — decision note (not in 1.0)

Why: the buyer is an agent runtime (Claude Code, Codex, Hermes, a Game NPC server). They already
speak MCP stdio or a small HTTP JSON. The library is done; the wedge is "one tool call to save /
recall with a pinned ID".

Shape if built (stdlib only, ~150–200 lines, `agentsave.mcp` extra script `agentsave-mcp`):
- stdio JSON-RPC 2.0; `initialize`, `tools/list`, `tools/call`, `resources/read` optional.
- Tools: `save(file, doc)` -> id; `recall(file, topic, source?, as_of?, evidence?, expected?)`;
  `handoff(file, topic, expected, budget?, source?, with_context?)`; `verify(file, expected?)`;
  `fork(parent, file, patch, expected?)`.
- State: file paths only, no server-side store; `expected` ID returned by `save` is the handshake.
  Errors map to tool `isError` with the same text as CLI exit 2.
- Sandbox: one allowed root dir from `--root`; refuse paths outside; never follow final symlinks
  (same rule as reads).
- Tests: JSON-RPC smoke over pipes + the same 10 CLI cases; gate step `mcp.smoke` once built.

Stop conditions: build only after 1.0.0 is out; it must not add a runtime dep, must not change
format bytes, and must pass `ops/commercial_gate.py` unchanged. Pricing hook: free CLI/library,
paid = bundle with host adapters (MCP + Timeline HTML + guarded recovery recipes).
