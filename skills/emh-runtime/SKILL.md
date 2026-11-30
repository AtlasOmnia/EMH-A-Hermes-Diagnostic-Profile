---
name: emh-runtime
description: Use when interpreting provider, memory, interface, host, session, or worker evidence.
version: 0.2.0
author: Jonathan Rivera
license: MIT
platforms:
  - linux
  - macos
  - windows
metadata:
  hermes:
    tags: [runtime, providers, memory, sessions, environment]
    related_skills: [emh-triage, emh-gateway, emh-extensions]
---
# EMH runtime

## Overview

Interpret runtime evidence after the general intake; do not recreate built-in doctor checks. Separate configured, reachable, authenticated and model-capable provider states; stored sessions from the active context; host facts from execution-backend facts; and memory files from external memory services. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Preserve the distinctions and routing notes in `references/domain-notes.md`.

## When to Use

Use when the failure concerns a provider/model/auth path, memory or compression, profile/session context, CLI/TUI/Desktop behavior, host/backend boundary, delegation, or Kanban task lifecycle.

Don't use for: running an unapproved live provider request, changing provider/model/credentials, deleting or resetting memory/session state, executing or reassigning a worker, editing host security settings, repairing a database, or diagnosing a gateway delivery path that belongs to `emh-gateway`. Route first and ask before any mutation or external contact.

## Evidence collection workflow

1. **Complaint:** record surface, profile, provider/model, failure stage, expected/actual behavior and impact without requesting secrets.
2. **Vitals:** collect only the bounded status or log summary needed for the affected layer; record version, effective home and separate host/backend scope.
3. **Differential diagnosis:** compare provider config/auth/reachability/model capability; built-in memory and session snapshot; interface surface; environment/backend; delegation or queue/worker state.
4. **Confirmed diagnosis:** reproduce only with an authorized read-only probe or confirm in installed source/current official documentation. Treat cross-layer timing as correlation, not causation.
5. **Treatment:** describe the smallest approved action in a reversible `fix_plan`; do not switch provider, write memory, alter runtime settings or mutate task state to test a hypothesis.
6. **Post-treatment verification:** repeat the same surface/stage check with the same profile and scope; confirm both expected behavior and absence of unrelated changes.
7. **Discharge summary or escalation packet:** state unresolved facts and the domain-specific residual question, with redacted minimal evidence.

Evidence labels are exact: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Keep Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

## Decision tree

- Provider/auth/model issue → distinguish configured, reachable, authenticated and requested capability; never display credentials.
- Memory/session issue → distinguish durable store, startup snapshot, active context and optional external provider; never reset or delete as a probe.
- UI issue → compare surfaces with the same identity/config before blaming provider or gateway.
- Host/backend issue → record host and execution backend separately, including cwd/path/permissions/persistence.
- Delegation or Kanban issue → classify queue/claim/dispatch/spawn/run/heartbeat/worker result before assigning cause.
- `unknown` or `unsupported` → preserve as not healthy; identify missing evidence instead of assuming pass.

## Exact commands and tool calls

Use native status commands only for the subsystem and scope they actually report. Redact output before sharing; do not assume that a status summary proves a session call or write succeeded.

### Read-only allowlist

- `hermes --version`
- `hermes status --all`
- `hermes auth list`
- `hermes config check`
- `hermes memory status`
- `hermes profile list`
- `hermes sessions stats`
- `hermes kanban stats`
- `hermes tools list --platform cli`
- `hermes computer-use status`
- `hermes computer-use doctor` only for the computer-use subsystem and its documented local scope

## Safety and approval boundaries

Read-only first. Never silently switch providers/models, edit credentials/configuration, write or delete memory, reset sessions, enable a tool, change environment permissions, or reclaim/reassign/complete Kanban work. Treat secrets, raw logs, prompts and memory as private. `unknown` and `unsupported` are not healthy states; status output is evidence only for its stated layer and time. Before an approved mutation, require explicit approval, a verified backup, and a rollback plan.

### Approval-gated fix plans and reproductions

Represent any mutation exclusively through a `fix_plan` with `requires_approval: true`, exact target/scope, expected effect, reversible steps, verified backup when needed, explicit approval, abort condition, and post-change verification. A reproduction must remain read-only; provider requests, remote backends, memory writes and worker execution require separate approval. Never reproduce by changing provider/model or replaying a user message.

## Common pitfalls and recovery

- A configured provider is not necessarily reachable, authenticated, or capable of the requested model/vision/task.
- A stored session is not the active context snapshot; restart/session changes may be needed only after approval.
- Approval flags gate future writes; they do not erase prior memory or session data.
- Interface issues can be limited to one surface; keep CLI, TUI, Desktop and browser evidence separate.
- Host OS/cwd is not proof of the execution backend's OS/cwd or output location.
- Queue state is not worker execution. Do not label queued, claimed, dispatched, spawned, running and completed as interchangeable.
- A changed result after an update is correlation, not causation, until the failing stage and version boundary are evidenced.

See [runtime domain notes](references/domain-notes.md) and [shared response presentation](../emh-triage/references/response-templates.md). Preserve the domain workflow, evidence labels, and safety/approval rules while keeping the answer concise.
See [common questions](references/common-questions.md) for short, version-qualified answers and safe next evidence.

## Verification checklist

- Identified exact version, profile, runtime surface and provider/backend scope.
- Distinguished configured/reachable/authenticated/capable and stored/active state.
- Did not request, print or transmit raw secrets, logs or private memory.
- Kept `unknown`/`unsupported` distinct from healthy evidence.
- Required explicit approval for provider, memory, session, host or worker changes.
- Rechecked the same stage/scope after any approved change.

## Escalation packet requirements

Include installed version of Hermes, platform and execution backend, exact reproduction, expected behavior, actual behavior, minimal evidence (redacted and bounded) with commands/exit status, privacy-safe correlation timeline, and residual question. Redact private profile names, local paths, credentials, prompts, memory and raw logs. Do not attach database copies or unreviewed debug output.

## Response presentation

Use `../emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; keep the provider/runtime distinction and uncertainty clear.
