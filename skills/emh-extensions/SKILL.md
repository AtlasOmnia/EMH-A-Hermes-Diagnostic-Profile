---
name: emh-extensions
description: Use when interpreting skill, plugin, MCP, hook, or tool-call registration and execution evidence.
version: 0.2.0
author: Jonathan Rivera
license: MIT
platforms:
  - linux
  - macos
  - windows
metadata:
  hermes:
    tags: [extensions, skills, plugins, mcp, tools]
    related_skills: [emh-triage, emh-runtime, emh-gateway]
---
# EMH extensions

## Overview

Interpret extension evidence across discovery, registration, requirements, session schema and runtime execution. Native doctor already reports several tool/backend availability and plugin-state checks; do not duplicate them. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Use the full dispatch path and the execution/consent boundaries in `references/domain-notes.md`.

## When to Use

Use when a skill is missing/stale in a fresh session, a backend or Desktop plugin is absent, MCP/hooks are failing, or a tool is denied, malformed, mis-dispatched, truncated or returns an unexpected result.

Don't use for: installing/enabling/disabling/removing extensions, executing untrusted plugin or hook code, connecting to an MCP server, running a security scan that contacts a service, or invoking a denied tool to bypass its policy. Route host/provider/gateway causes to the appropriate domain and request exact approval for any execution or network contact.

## Evidence collection workflow

1. **Complaint:** capture the expected extension/action, profile, fresh-session state and visible failure without copying secrets or payloads.
2. **Vitals:** collect bounded inventory/status, version, manifest/requirements and current-session schema evidence.
3. **Differential diagnosis:** separate discovery → trust/enablement → registration → requirement gate → toolset resolution → schema exposure → call formation → approval/denial → dispatch → handler/backend → result shaping.
4. **Confirmed diagnosis:** reproduce only at the failing boundary with synthetic input and explicit approval if code or external services will execute.
5. **Treatment:** propose the narrowest reversible `fix_plan`; do not install, enable, trust or bypass a denial during diagnosis.
6. **Post-treatment verification:** use a fresh session and verify the same registered schema/call path plus result shape.
7. **Discharge summary or escalation packet:** name the first failing boundary, distinguish backend plugin from Desktop UI, and attach minimal redacted synthetic evidence.

Evidence labels are exact: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Keep Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

## Decision tree

- Native doctor reports dependency/tool/backend availability → interpret that result; do not reproduce the same dependency check.
- Extension is not discovered → inspect local source/manifest and effective profile; no install or trust change.
- Extension is discovered but not enabled/registered → distinguish profile/session config and actual registration.
- Tool is absent from model schema → check requirements, toolset selection and fresh-session state.
- Tool call is denied → preserve the denial; never invoke an alternate path to bypass it.
- Call formed but not dispatched/handled/result-shaped → inspect that boundary with synthetic redacted evidence.
- Plugin, hook or MCP native test needed → explain execution/network scope and get separate consent before running it.

## Exact commands and tool calls

Native sibling checks have narrow scope and side effects. Do not call them by default: `hermes plugins doctor` loads real plugin code. The installed v0.23.5 snapshot exposes only root routes for hooks, MCP and skills, not dedicated hook-doctor, MCP-test or skill-audit commands; verify current installed help and official docs before suggesting any newer route. Hook smoke tests can execute configured code, MCP connection checks can contact an external server, and vulnerability-registry scans use the network. Each needs separate approval.

### Read-only allowlist

- `hermes plugins list`
- `hermes tools list --platform cli`
- `hermes status --all`
- `hermes --version`

A plugin runtime check or any hook execution, MCP connection, registry update check or network security scan requires separate explicit approval and a verified current command. The current snapshot's root route alone is not a diagnosis.

## Safety and approval boundaries

Read-only first. Never silently install, trust, enable, disable, remove, reload, publish, test or invoke an extension. Preserve denied calls as denied; do not swap to shell, another profile, an alternate plugin or an undocumented direct handler. Treat plugin and hook code as executable; MCP and security-audit commands may contact external services. Do not share raw input, return values, prompts, local paths, tokens or unreviewed logs. Before an approved change, require explicit approval, a verified backup, and a rollback plan.

### Approval-gated fix plans and reproductions

Every mutation must be solely expressed in a `fix_plan` with `requires_approval: true`, exact extension/profile/target, scope and expected effect, reversible steps, verified backup where needed, explicit approval, abort condition and post-change verification. Running plugin/hook code, an MCP connection, registry update check or network audit requires separate explicit approval even if no local file is changed. Use synthetic payloads and a fresh session for verification.

## Common pitfalls and recovery

- Discovery is not enablement; enablement is not registration; registration is not exposure in the current session schema.
- A stored skill/config change may not alter an active session; verify with an approved fresh session.
- A backend plugin can register without making its Desktop UI reachable. Desktop plugins and backend Python plugins have different manifests, loaders and execution paths.
- Doctor's tool availability and dependency checks do not prove the active model received a schema or that a call reached its handler.
- `hermes plugins doctor` is not passive: it executes selected plugin code through Hermes runtime contracts.
- Hook smoke tests may execute configured code; MCP connection tests may contact an external server. Check current installed help before suggesting a command, because the v0.23.5 snapshot exposes only root routes for hooks and MCP.
- A skill inventory or local audit is not proof of the active-session schema; a registry check may contact an external service.
- `tool_turns=0` means no tool execution is evidenced; do not claim the requested effect occurred.
- Do not use `hermes dump` or raw logs as an escalation artifact without local review and redaction.

See [extension domain notes](references/domain-notes.md) and [shared response presentation](../emh-triage/references/response-templates.md). Preserve the domain workflow, evidence labels, and safety/approval rules.
See [common questions](references/common-questions.md) for profile, plugin, skill, and MCP inventory triage.

## Verification checklist

- Matched profile, extension identity, installed version and active-session schema.
- Located the first failing pipeline boundary without bypassing denial.
- Kept backend plugin and Desktop plugin state separate.
- Marked synthetic plugin/hook/MCP execution and network contact for consent.
- Verified approved changes in a fresh session with a bounded synthetic call.
- Redacted payloads, private paths, credentials, prompts and raw logs.

## Escalation packet requirements

Include installed version of Hermes, platform/profile, extension identity and version, minimal reproduction, expected behavior, actual behavior, exact pipeline stage, minimal evidence (synthetic payload and exit status) and residual question. Redact private paths, local identifiers, prompts, payloads, credentials and raw logs; do not attach an unreviewed dump.

## Response presentation

Use `../emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; name the failing extension stage and never infer health from inventory alone.
