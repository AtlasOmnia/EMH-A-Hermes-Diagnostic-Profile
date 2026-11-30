---
name: emh-release-intelligence
description: Use when comparing installed Hermes source or investigating release/update evidence.
version: 0.2.0
author: Jonathan Rivera
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [release, version, updates, recovery, evidence]
    related_skills: [emh-triage, emh-runtime, emh-rescue-media]
---
# EMH release intelligence

## Overview

Compare the installed Hermes version/source with official release evidence, or interpret an interrupted update. Start offline (EMH makes no network call; `hermes --version` may do Hermes's own daily update lookup); a newer version is not automatically a needed update. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Keep update execution, state restoration and publishing as separately approved actions; see `references/domain-notes.md` for update stages and bounded community evidence.

Use the shared [response presentation](../emh-triage/references/response-templates.md) for concise normal answers. Preserve the domain workflow, evidence labels, and safety/approval rules.

## When to Use

Use when an operator asks what is installed, whether official release evidence matches the installed version, whether an update caused a regression, or what failed during an update/recovery attempt.

Don't use for: fetching arbitrary source, applying an update, restarting Hermes, changing configuration, resetting/checking out/cleaning a repository, restoring a backup, publishing external content, or treating a community workaround as official. Gather evidence first; stop before network access, mutation, external sharing or uncertain recovery.

## Evidence collection workflow

1. **Complaint:** record the reported version/update symptom, expected and actual behavior, and target profile/source scope.
2. **Vitals:** begin with bounded offline source/version/Git evidence.
3. **Differential diagnosis:** compare version, install method, source state, update stage, lock/process ownership, runtime compatibility and backup status.
4. **Confirmed diagnosis:** require installed-source or official version-matched evidence; keep public community reports as leads.
5. **Treatment:** present the smallest reversible `fix_plan`; do not update or restore during diagnosis.
6. **Post-treatment verification:** repeat the same symptom check and verify the installed version/state.
7. **Discharge summary or escalation packet:** state whether a fix is confirmed, the first failing stage, residual risk and minimal redacted evidence.

Evidence labels: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Keep Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

## Decision tree

- Need current installed facts → run the offline source summary first.
- Need upstream context → ask before the bounded official metadata lookup; label fetched content as not installed.
- Update failed → identify the first failing stage and update-lock owner before considering recovery.
- Backup not verified or restore target unclear → stop; an archive is not a tested recovery point.
- Community report only → keep it as a hypothesis until official or installed-source evidence confirms it.

## Exact commands and tool calls

### Read-only allowlist

- `python3 skills/emh-release-intelligence/scripts/source_status.py --offline`
- `hermes --version`
- `hermes profile info emh`

The script's online latest-release lookup is optional and limited to official release metadata; obtain approval before network access. Never fetch arbitrary source or present upstream files as installed content.

## Safety and approval boundaries

Read-only first. Never silently fetch code, update, upgrade, restart, change configuration, alter Git state, restore data, publish, or share private evidence. Keep credentials, private paths, remotes and raw command output out of reports. Require a verified backup when recovery can alter data, and a rollback plan before a proposed update.

### Approval-gated fix plans and reproductions

Any mutation must be expressed only as a `fix_plan` with `requires_approval: true`, exact target/scope, expected effect, reversible steps, verified backup when needed, explicit approval, abort condition and post-change verification. External metadata lookup, provider contact and public posting each require separate approval.

## Common pitfalls and recovery

- Newer does not mean necessary, and a dirty Git tree does not prove causation.
- An update archive is not a tested recovery point; keep code rollback distinct from state restore.
- Do not retry while another process owns the update lock.
- Check exact runtime/package errors before proposing a version change; do not guess.
- A community workaround is not official documentation or a version-matched upstream fix.
- `NO_REQUIRED_CHECKS` is not green CI; verify the exact remote target and required jobs.

See [release and community-evidence notes](references/domain-notes.md) for update-stage, compatibility, publication and provenance details.
See [common questions](references/common-questions.md) for short version-qualified answers and safe next evidence.

## Verification checklist

- [ ] Installed version, source/install method and scope are identified.
- [ ] Official evidence is version-matched and labeled as upstream, not installed.
- [ ] Any update failure is tied to its first failing stage and lock/process state.
- [ ] Backup/restore readiness is verified before an approved recovery.
- [ ] No update, restart, repository mutation or external post occurred without separate approval.

## Escalation packet requirements

Include installed version, platform/backend, source/install method, reproduction, expected behavior, actual behavior, minimal evidence (redacted), first failing update stage and residual question. Redact credentials, private paths, remotes, raw logs and profile identifiers.

## Response presentation

Use `../emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; lead with the first failing stage and safest next step.