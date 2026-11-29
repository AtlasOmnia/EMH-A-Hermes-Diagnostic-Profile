# Extension domain notes

## Discovery, registration and active-session schema

Trace one boundary at a time: skill/plugin discovery → trust or enablement → runtime registration → requirement gate → toolset resolution → schema exposure → call formation → approval/denial → dispatch → handler/backend → result shaping. Discovery is not enablement; enablement is not registration; registration is not proof that the current model session received the schema. A stored skill or config change may require a fresh session before it is visible. Keep the effective profile and Hermes home fixed during comparisons; skills installed only in one profile are not automatically available in another.

A backend plugin and a Desktop plugin have separate manifests, loaders and execution paths. A Python plugin may register a tool while its Desktop UI remains unreachable; conversely, a visible UI does not prove the backend handler is active. Match the failure to the actual boundary and use synthetic input for an authorized reproduction.

## Tool-call execution and denial

A valid exposed schema is only the beginning of the call path. Preserve request formation, approval outcome, dispatch result, handler/backend response and result shaping as separate evidence. A denied call remains denied: do not invoke a shell command, alternate profile, direct handler, or different extension to bypass it. `tool_turns=0` means no tool execution is evidenced, not that the requested action succeeded. Truncated output is not the same as a failed handler; record only bounded result metadata and verify the requested effect separately.

Use a fresh session after an approved registration or toolset change. Never test by enabling an extension, granting trust, changing toolsets, or executing live code during diagnosis.

## Native command and consent boundaries

`hermes plugins doctor` is a real plugin-runtime check, but it executes configured plugin code; obtain exact approval before using it. The installed v0.23.5 help snapshot exposes the root forms `hermes hooks`, `hermes mcp` and `hermes skills`, but no dedicated hook-doctor, MCP-test, skill-audit or security-audit subcommands. Do not invent a subcommand; check current installed help and official documentation before describing a newer route. An already-allowlisted hook may still execute configured code, and an MCP connection can contact an external server. Any network approval is separate.

Native doctor checks some dependencies, tool/backend availability and plugin state. It does not prove a current session schema, a complete dispatch, or UI reachability. Prefer its output where it owns the check, then retain only the specific session/call-path gap that doctor does not cover.

## Safe escalation

Name the first failing boundary, installed version, effective profile, fresh-session state, expected/actual result and minimal synthetic evidence. Redact prompts, payloads, private paths, credentials and raw logs. Do not attach a dump or copy private message content into an issue.