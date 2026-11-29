# Rescue and state-recovery domain notes

## Preserve first; separate control from target

Use the standalone `skills/emh-rescue-media/scripts/breakglass_collect.py` collector before relying on Hermes when the target cannot launch; it is stdlib-only and must run without Hermes imports. Capture a redacted baseline, record the installed version/platform and the affected target separately from the healthy operator profile, and keep the output private until reviewed. Verify the manifest and checksums before trusting copied media.

Treat `state.db` as sensitive. Native `hermes doctor` already covers supported database, schema, FTS and WAL checks/repairs; prefer that evidence for its scope instead of rebuilding it. A healthy operator profile does not establish the target profile is healthy; keep a separate healthy profile for recovery operations and the affected target distinct. Distinguish FTS-only damage from structural corruption: do not restore a whole database merely because search is broken, and do not run repair while another writer may hold the store.

## Snapshot and database recovery boundaries

Before a database repair, confirm no active writer, take a verified backup/snapshot, and use an exclusive guard so no concurrent process changes the target during inspection or replacement. Run a read-only SQLite integrity check (`integrity_check`) on the protected copy; preserve the distinction between an FTS-only issue and structural corruption. If integrity fails, stop and escalate rather than improvising SQL or copying a live database. Apply one narrow, approved repair at a time and verify the original symptom plus database integrity afterward.

An encrypted patient snapshot is optional and requires an explicit scope choice (full, profile-only, or configuration-only). Keep the passphrase-derived key off the USB; the key is not stored on the USB. Never stage credentials, sessions, memories or logs in plaintext. A rescue archive is not proof of recoverability until checksums and a scratch-machine restore/readback pass succeed.

Keep code rollback distinct from state restore. Rolling back a distribution or checkpoint does not reverse data written afterward, and restoring state does not roll back executable code. Compare against the redacted last-known-good baseline before proposing the narrowest repair; preserve a separate snapshot before any approved restore.

## Safe media handling and escalation

The rescue environment contains public distribution files, collector, offline instructions, a redacted baseline and checksums. The patient snapshot is a separate encrypted layer. Refresh media after supported release/runtime changes and test it on a disposable machine before an incident. Do not use a USB kit as a bootable operating-system rescue disk.

Treat collector output as private. Review and redact before sharing: remove credentials, private paths, profile names, raw logs and unneeded machine identifiers. Escalate with installed version, platform/backend, reproduction, expected/actual behavior, minimal redacted evidence, checksum/integrity result, snapshot scope/key status, the failed recovery stage and the residual question. Do not attach a database copy or unreviewed dump.