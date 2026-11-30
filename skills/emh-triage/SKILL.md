---
name: emh-triage
description: Use when interpreting EMH check output or routing a Hermes failure to safe next evidence.
version: 0.5.0
author: Jonathan Rivera
license: MIT
platforms:
  - linux
  - macos
  - windows
metadata:
  hermes:
    tags: [triage, diagnostics, evidence, safety]
    related_skills: [emh-runtime, emh-gateway, emh-extensions, emh-rescue-media, emh-release-intelligence]
---
# EMH triage

## Overview

Use EMH as an evidence interpreter and router, not a second diagnostic engine. Start with bounded `emh check` JSON, interpret statuses and `fix_plan`, then choose the narrowest domain reference or native Hermes check. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Keep the cross-profile report and EMH's redaction/evidence contract distinct from single-home human-readable native doctor output.

## When to Use

Use for an unknown, mixed, or cross-profile Hermes failure; to explain `emh check` findings; to distinguish evidence from hypotheses; or to choose the safest native command or domain skill.

**Setup / orientation:** when the operator starts with `setup`, follow the orientation steps in [the gateway domain notes](../emh-gateway/references/domain-notes.md) ("Profile-scoped cron, delivery and orientation"): explain the optional nightly check and repo update-check, ask consent per integration, and never register crons unprompted.

Don't use for: changing configuration, installing/updating/removing anything, restarting services, sending messages, testing external endpoints, invoking live provider checks, publishing GitHub content, repairing databases, or accessing unrelated profile data. Route those requests to a specific approval-gated plan and stop before mutation or external contact.

## Evidence collection workflow

1. **Complaint:** record the symptom, requested scope, expected behavior, impact, selected profile/home and installed version without collecting secrets.
2. **Vitals:** start with the local bounded report `python3 skills/emh-triage/scripts/emh_check.py --json`. Use `--no-hermes-exec` when Hermes subprocesses are not authorized; use `--all-profiles` only when the operator explicitly scopes the request to all profiles.
3. **Differential diagnosis:** interpret `pass`, `warn`, `fail`, `unsupported`, and `unknown` separately. `unsupported` and `unknown` are never healthy. Respect evidence provenance and distinguish a missing check from a clean check.
4. **Confirmed diagnosis:** claim confirmation only after reproduction or corroboration in installed source/current official documentation. Native `hermes doctor` is human-readable, checks one `HERMES_HOME` at a time, and does not replace EMH's cross-profile JSON/status contract. Its ordinary run may perform connectivity checks and create/remove a transient file; explain this before asking to run it.
5. **Treatment:** route doctor-owned failures to `hermes doctor --fix` only when that Hermes version supports the finding, after reading the plan and receiving exact consent. For other boundaries, use the smallest reversible `fix_plan`; never rebuild doctor checks or a generic repair engine in EMH.
6. **Post-treatment verification:** after an approved action, repeat the same bounded check against the same target and compare the status, scope, and expected effect. A successful command is not proof of recovery.
7. **Discharge summary or escalation packet:** report only redacted, bounded evidence; identify unresolved hypotheses, residual risk, and the exact next question.

Evidence labels are exact: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Preserve the case labels Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

### Cross-profile checks and log signatures

When the operator explicitly requests all profiles, run `python3 skills/emh-triage/scripts/emh_check.py --all-profiles --json`. This adds checks for profile configuration drift, skill links, gateway paths on external or macOS privacy-protected folders (TCC-protected locations), cron job health, MCP command resolution, authentication-expiry metadata, and state database WAL size. The checker itself reads files only, but it runs `hermes --version`, which may perform Hermes's own daily update lookup (network) and refresh its update cache under the Hermes home; its help probes may also update Hermes's install lock. Use `--no-hermes-exec` to skip those subprocesses, and report skipped or inconclusive results as `unknown`, never as healthy.

For log signatures, run `python3 skills/emh-triage/scripts/emh_logscan.py --all-profiles --json`. It scans bounded log tails offline and returns redacted findings, not raw log lines. `unsupported` and `unknown` mean the result could not be confirmed. Make changes only through a finding's existing `fix_plan`, with explicit approval; do not invent a repair.

### Optional script-only nightly summary

`emh_nightly.py` reports only new, worsened, or resolved `warn`/`fail` findings. It stays silent when checks are healthy or unchanged. It is the only EMH component that writes, and its only write is the snapshot under `--state-dir` (default: `<HERMES_HOME>/emh/state`).

For a no-agent schedule, place `emh_nightly.py`, `emh_check.py`, `emh_logscan.py`, and `emh_redact.py` in `<HERMES_HOME>/scripts/`, and `log_signatures.json` in `<HERMES_HOME>/signatures/log_signatures.json`. Keep these files on the internal disk on macOS, not an external volume, because the gateway may not be able to read external volumes. After checking `hermes cron create --help`, create the job with:

```bash
hermes cron create "0 3 * * *" --name emh-nightly --script emh_nightly.py --no-agent --deliver local
```

This runs the script directly without a model call. In this scheduled form, it uses `<HERMES_HOME>/emh/state`; use `--state-dir` when running the script directly to choose another snapshot folder.

## Decision tree

- If the complaint matches a common question, open the owning skill's references/common-questions.md first.
- If all requested checks are supported and pass, say only that those checks passed; do not imply the whole profile or fleet is healthy.
- If `warn` or `fail` appears, identify the owner: native doctor, native sibling command, EMH cross-profile/evidence interpretation, or a domain-specific edge.
- If `unsupported` or `unknown` appears, name the exact gap and either select a supported check or stop for missing scope; never convert it into pass.
- If a finding is doctor-owned, explain the native finding and offer the supported doctor repair with explicit consent; do not duplicate its implementation.
- Route to `emh-runtime`, `emh-gateway`, `emh-extensions`, `emh-rescue-media`, or `emh-release-intelligence` only for the corresponding interpretation gap.

## Exact commands and tool calls

Only present commands that the installed version and current scope support. Default to the local report. Native mode is a separately approved diagnostic because it may contact providers or create a transient file. Never run `--fix` or `--live` as part of ordinary triage.

### Read-only allowlist

- `python3 skills/emh-triage/scripts/emh_check.py --json`
- `python3 skills/emh-triage/scripts/emh_check.py --all-profiles --json` — only when the operator explicitly scopes the request to all profiles
- `python3 skills/emh-triage/scripts/emh_check.py --no-hermes-exec --json`
- `python3 skills/emh-triage/scripts/emh_logscan.py --all-profiles --json` — bounded offline log-signature scan
- `hermes --version`
- `hermes status --all`
- `hermes doctor` only after disclosing its connectivity and transient-file behavior and obtaining consent
- `hermes cron doctor` for native scheduled-job findings, after explaining its profile scope
- `hermes plugins doctor <plugin-path>` only when the operator authorizes loading that plugin; it is not a passive check

## Safety and approval boundaries

Read-only first. Never silently change state, update/restart Hermes, contact external services, run a plugin or hook, send a message, publish, or expand profile scope. Treat native doctor output as evidence for the checked home only; it is not a fleet proof. Every approved repair needs a verified backup when necessary and an explicit rollback plan. Do not expose unredacted identifiers, raw logs, private paths, tokens, or profile names. A checker's exit code is not a guarantee that every component is healthy.

### Approval-gated fix plans and reproductions

Every proposed mutation must be expressed only through the existing finding's `fix_plan` with `requires_approval: true`, an exact target/scope, expected effect, reversible steps, verified backup when needed, explicit approval, abort condition, and post-change verification. Do not invent or execute a repair if no supported `fix_plan` exists. For a doctor-owned repair, prefer the corresponding `hermes doctor --fix` plan only after checking version support and getting explicit, just-in-time consent. Reproduction may use read-only checks only; any external contact or executable extension is separately gated.

## Common pitfalls and recovery

- A `pass` means that one named check passed, not that the selected profile, another profile, an active session, or message delivery is healthy.
- `unknown` and `unsupported` are not positive evidence. Preserve their provenance and cause.
- `hermes doctor` is single-home and human-readable, not an EMH JSON/fleet substitute. It can make network calls and briefly create a file.
- Native doctor repairs do not justify duplicating its check or writing a second repair routine.
- Never use native `--live`, restart, profile deletion, or provider fallback as a probe.
- Keep the report bounded; redact before sharing or storing any escalation packet.

See [the shared response presentation](references/response-templates.md), [domain notes](references/domain-notes.md), [evidence policy](references/evidence-and-source-policy.md), and [safety and redaction](references/safety-and-redaction.md). Preserve the domain workflow, evidence labels, and safety/approval rules when applying that presentation reference.

## Verification checklist

- Checked report scope, version, and provenance before interpreting it.
- Kept `unsupported`/`unknown` distinct from healthy states.
- Named the next evidence step and its side effects.
- Did not run `--native`, `--fix`, `--live`, external contact, or publication without the required consent.
- Verified any approved change using the same target and check.
- Removed raw logs, private identifiers, secrets, and unneeded profile names from notes.

## Escalation packet requirements

Include installed version of Hermes, platform/execution scope, reproduction and commands with exit status, expected behavior, actual behavior, minimal evidence with provenance, the exact remaining gap, and residual question. Redact private identifiers and paths; do not attach raw logs, credentials, or unreviewed `hermes dump` output. External contact or sending data requires separate exact approval.

## Response presentation

Use `skills/emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; keep unknown findings explicitly unconfirmed and offer details on request.
