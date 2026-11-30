# Release and community-evidence domain notes

## Installed-source comparison

Start offline with `python3 skills/emh-release-intelligence/scripts/source_status.py --offline` (EMH skips the release API; the `hermes --version` call it makes may still do Hermes's own daily update lookup and cache refresh). Separate the installed version, install method, source/commit state and current official release metadata. Fetch only the pinned official release metadata when the user agrees to network access; do not fetch an untagged source file. Upstream material must be labeled `upstream — not installed`. A newer release is not automatically a needed update, and a known fix is a `Known upstream fix` only when the evidence matches the installed version. Keep unsupported/missing results as unknown; do not guess.

## Update failure and recovery

Reconstruct the update transaction in order: preflight and source identity → lock/process ownership → backup → download/build or package checks → dependency/runtime compatibility → configuration migration → install/restart → same-symptom verification. Record the first failing stage and compare before/after versions, bounded logs and exit status. A timing overlap is correlation, not causation.

A backup archive is not a tested recovery point. Verify the archive contents, target and restore procedure before relying on it. Keep code rollback distinct from state restore: reverting installed code does not undo later database/config changes, and restoring state does not change the executable version. Check update-lock ownership before any retry; never delete another process's lock or restart/update as a probe. On Windows, check the selected Python/Node/runtime compatibility and exact package error (for example `EBADENGINE`) before changing versions. Do not guess at a fix or claim recovery until the original symptom is rechecked.

## Community reports and publishing

Community evidence is a lead, not official documentation or a fix. Use only bounded public evidence with source, time/version context and exact claim; stop on a rate-limit, refusal, login wall or anti-bot control. Do not use an account, OAuth token, cookie, posting, voting, moderation or a control bypass. Confirm a proposed fix in installed source or official, version-matched material before treating it as a diagnosis.

A confirmed case may produce a local redacted issue/PR draft only after diagnosis. Bind it to one exact repository, branch and head; create one route only. Push approval, issue or PR approval, merge approval and cleanup approval are separate. Use a body file for a reviewed draft rather than shell-embedded private evidence; perform remote readback of the target and resulting object after publishing. Report CI green only for the exact pushed head with all required checks passed. `NO_REQUIRED_CHECKS` is not a green CI result. A push or draft is not evidence of merge; never delete a branch or worktree without separate approval and exact target verification.

## Keep the user-facing result short

State the installed version, whether an official update/fix is version-matched, the first failing update stage (if any), and the safest next step. Keep detailed evidence, commands, provenance and residual uncertainty in technical details. Redact credentials, private paths, profile names, raw logs and local repository metadata before external sharing.