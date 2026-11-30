---
name: emh-rescue-media
description: Use when preparing or using portable, preservation-first Hermes recovery media.
version: 0.5.0
author: Jonathan Rivera
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [rescue, backup, snapshot, recovery]
    related_skills: [emh-triage, emh-runtime, emh-release-intelligence]
---
# EMH rescue media

## Overview

Use rescue media to inspect or recover a Hermes installation that cannot start normally. Keep the public rescue environment separate from any encrypted patient snapshot. The stdlib-only collector at `skills/emh-rescue-media/scripts/breakglass_collect.py` runs without Hermes; media is portable, not a bootable operating-system disk. The current runtime and installed source outrank generic guidance; official docs are authoritative current documentation. Preserve the recovery-specific safeguards in `references/domain-notes.md`.

Use the shared [response presentation](../emh-triage/references/response-templates.md) for concise normal answers. Preserve the domain workflow, evidence labels, and safety/approval rules.

## When to Use

Use when preparing or refreshing recovery media, the Hermes host runs but Hermes will not launch, or a damaged installation needs a verified baseline comparison before recovery.

Don't use for: routine backup, a working installation's ordinary subsystem triage, applying an update, automatic database repair, restoring state before a baseline comparison, or booting a failed operating system. Use the narrowest appropriate domain reference, and stop if the host itself cannot run or if the snapshot key or backup cannot be verified.

## Evidence collection workflow

1. **Complaint:** record which host/profile is affected and what cannot start; do not copy secrets.
2. **Vitals:** collect a minimal redacted baseline, installed version, platform and execution scope.
3. **Differential diagnosis:** compare the target with a last-known-good baseline; keep FTS-only damage separate from structural corruption.
4. **Confirmed diagnosis:** confirm the first failing stage from evidence on a protected copy; do not guess from a failed search or stale backup.
5. **Treatment:** propose the narrowest reversible `fix_plan`; preserve a verified backup and a separate pre-change snapshot.
6. **Post-treatment verification:** verify checksums/integrity and repeat the original symptom check.
7. **Discharge summary or escalation packet:** report the result and residual risk with minimal redacted evidence.

Evidence labels: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Keep Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet in technical/support detail.

## Decision tree

- Host cannot run → media cannot boot the OS; stop and seek platform recovery.
- Hermes cannot run but the host is available → run the standalone collector first and keep its output private.
- Snapshot requested → obtain explicit scope and keep the passphrase-derived key off the USB; otherwise stage only the public rescue environment.
- Database issue → check writer/lock state, verify a backup and inspect a protected copy before choosing a repair.
- Media, checksum, integrity or key verification fails → stop; do not restore or improvise.

## Exact commands and tool calls

Run only the smallest relevant subset. Do not copy the Hermes home as a diagnosis step.

### Read-only allowlist

- `python3 skills/emh-rescue-media/scripts/breakglass_collect.py`
- `python3 skills/emh-rescue-media/scripts/breakglass_collect.py --out <staged-baseline.json>`
- `hermes --version`
- `hermes profile info emh`
- `hermes status --all`
- `shasum -a 256 <staged-file>` (macOS/Linux) or `certutil -hashfile <staged-file> SHA256` (Windows)

## Safety and approval boundaries

Read-only first. Never silently copy a full Hermes home, write patient data in plaintext, store a key on the USB, overwrite media, repair/restore live state, upload diagnostics, or publish evidence. Treat collector output as private; review and redact before sharing.

### Approval-gated fix plans and reproductions

Every mutation must use a `fix_plan` with `requires_approval: true`, exact target and scope, expected effect, reversible steps, verified backup, explicit approval, abort condition and post-change verification. Confirm no active writer before touching state. Keep code rollback distinct from state restore. External contact and sharing a reviewed packet require separate approval.

## Common pitfalls and recovery

- A checksum proves identity, not recoverability; test the media and backup readback on a disposable host.
- A key kept with the encrypted snapshot defeats the separation; keep it off-media.
- A healthy operator profile does not prove the target profile is healthy.
- Do not replace a whole database for an FTS-only problem or restore before checking a protected copy.
- Untested media, unverified backups and unreviewed collector output are not recovery evidence.

See [rescue and state-recovery notes](references/domain-notes.md) for the database, snapshot, integrity and escalation boundaries.

## Verification checklist

- [ ] Collector runs without Hermes and emits a redacted baseline.
- [ ] Media manifest and checksums verify; a scratch-machine readback was completed.
- [ ] Any patient snapshot has an explicit scope, is encrypted, and keeps its key off-media.
- [ ] No active writer was present before database inspection or repair.
- [ ] The original symptom and data integrity were rechecked after any approved change.

## Escalation packet requirements

Include installed version of Hermes (or unavailable), platform/backend, exact reproduction, expected behavior, actual behavior, minimal evidence (redacted and bounded), checksum/integrity result, snapshot/key status, first failed stage and residual question. Redact private paths, identifiers, credentials and raw logs; never attach an unreviewed database copy or collector output.

## Response presentation

Use `../emh-triage/references/response-templates.md` for the compact plain-Markdown format. Preserve the domain workflow, evidence labels, and safety/approval rules; state the first failed step and put risks inline.