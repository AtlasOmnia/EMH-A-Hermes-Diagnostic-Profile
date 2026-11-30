---
name: emh-gateway
description: Use when interpreting gateway, adapter, profile-scoped cron, or message-delivery evidence.
version: 0.5.0
author: Jonathan Rivera
license: MIT
platforms:
  - linux
  - macos
  - windows
metadata:
  hermes:
    tags: [gateway, messaging, cron, delivery, profiles]
    related_skills: [emh-triage, emh-runtime, emh-extensions]
---
# EMH gateway

## Overview

Interpret gateway/adapter stage evidence and separate scheduling, ingress, provider inference, session routing, and outbound delivery. Do not recreate the checks owned by Hermes doctor or cron doctor. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Preserve only the first divergent stage and the evidence gap that matters next.

## When to Use

Use when a gateway or messaging platform will not start, receive, route, reply, deliver, or run profile-scoped scheduled work; when service identity, TCC, cwd, external volume or channel ownership may differ from the shell.

Don't use for: sending/replaying a real message, restarting/re-pairing a gateway, editing tokens, changing profile/channel config, creating/removing cron jobs, contacting a provider/recipient, or performing a live adapter test without a separately approved exact target. Route provider/model questions to `emh-runtime` and extension registration questions to `emh-extensions`.

## Evidence collection workflow

1. **Complaint:** record affected profile, adapter/channel, time window, expected/actual delivery, and whether the issue affects one or all stages.
2. **Vitals:** collect bounded gateway, scheduler and recent delivery status; identify the owning profile, service identity, home, cwd, host and relevant external-volume scope.
3. **Differential diagnosis:** trace scheduler → dispatch → gateway → ingress/adapter → auth → provider inference → session route → response → outbound API → recipient acknowledgement.
4. **Confirmed diagnosis:** confirm the first failed stage from installed-source/native checks or one authorized synthetic reproduction. A queued job or accepted API call is not proof of delivery.
5. **Treatment:** offer only the smallest reversible `fix_plan`; do not restart, re-pair, resend or change tokens/config as a probe.
6. **Post-treatment verification:** verify the same scheduled run/message stage and recipient receipt without replaying user content.
7. **Discharge summary or escalation packet:** report the failing stage, owning profile, evidence gap and residual delivery risk with private channel/recipient data removed.

Evidence labels are exact: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Keep Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

## Decision tree

- Scheduler did not fire or job evidence is stale → inspect the owning profile's scheduler/job state and use `hermes cron doctor` for native scheduling checks.
- Job ran but no gateway dispatch → compare job run, scheduler/gateway identity, active home and cwd.
- Ingress is absent → separate platform webhook/polling, credentials and service/network path; do not re-pair without approval.
- Provider response is absent → route provider/model evidence to `emh-runtime`.
- Reply exists but delivery is unverified → distinguish outbound API acceptance from recipient acknowledgement; never replay as a probe.
- `deliver: local` → output is local to the owning profile; it creates no proactive notification.
- `unknown` or `unsupported` → treat as not healthy and preserve the specific gap.

## Exact commands and tool calls

Use native scheduler/gateway summaries to interpret, not as permission to mutate. A `last delivery unverified` result remains unverified until a safe receipt exists.

### Read-only allowlist

- `hermes gateway status`
- `hermes cron status`
- `hermes cron doctor`
- `hermes --profile default cron list`
- `hermes --profile default cron status`
- `hermes status --all`

## Safety and approval boundaries

Read-only first. Never silently send/replay a real message, restart/re-pair a gateway, alter credentials, modify a schedule, or access additional profile data. Cron and delivery are profile-scoped: tokens/platforms belong to the owning profile, and profiles do not inherit the default profile's channel credentials. Ask before any live provider/platform test. Keep recipient identity, message bodies, private URLs and raw logs out of reports. Before an approved change, require explicit approval, a verified backup, and a rollback plan.

### Approval-gated fix plans and reproductions

Any change must be an existing `fix_plan` with `requires_approval: true`, exact profile/target, expected effect, reversible steps, verified backup when needed, explicit approval, abort condition and post-change verification. A harmless synthetic probe must not contact a real recipient or replay user content. A gateway restart, token edit, schedule create/remove or external message requires separate exact consent.

## Common pitfalls and recovery

- A successful scheduler tick or outbound API acceptance does not prove recipient acknowledgement.
- `last delivery unverified` must not be paraphrased as delivered.
- `deliver: local` means local output and no proactive notification.
- Cron is profile-scoped; a job cannot use another profile's bot tokens or enabled platforms.
- A shell's access to an external volume does not prove the gateway can read it. TCC can block the service process.
- `getcwd: operation not permitted` can indicate a service process cannot enter the mounted worktree; do not fix it by moving files or restarting without approval.
- Cron prompts must be self-contained. Hermes has no per-job toolset restriction; do not invent one in a security promise.
- Keep scheduler/adapter diagnosis separate from a provider-model issue and a plugin/tool registration issue.

See [gateway domain notes](references/domain-notes.md) and [shared response presentation](../emh-triage/references/response-templates.md). Preserve the domain workflow, evidence labels, and safety/approval rules while keeping the answer concise.
See [common questions](references/common-questions.md) for first-stage evidence guidance and safe next steps.

## Verification checklist

- Identified owning profile, service identity, time window and first divergent stage.
- Distinguished schedule/run, gateway handoff, outbound acceptance and recipient acknowledgement.
- Accounted for TCC, cwd and external-volume boundaries without treating shell access as service access.
- Kept `unknown`/`unsupported` as not healthy.
- Did not send, replay, restart, re-pair, edit credentials or mutate cron without separate approval.
- Verified any approved change against the same profile and stage.

## Escalation packet requirements

Include installed version of Hermes, platform/service identity, profile scope, bounded reproduction, expected behavior, actual behavior, minimal evidence and command/exit status, first failed stage and residual question. Redact private channel/recipient identifiers, message content, credentials, local paths and raw logs.

## Response presentation

Use `../emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; keep delivery certainty explicit and put live-message risks inline.
