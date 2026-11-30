# Changelog

These are the public weekly release notes for EMH. The newest entries are public release notes for the current candidate. New work is collected under `Unreleased`; at the weekly cut, move completed entries into the next dated version heading. This history is preserved, and a release-note entry does not itself publish, install, or activate anything.

## 0.5.0 — 2026-11-30

### Added

- Added plain-English common questions to the owning skills (setup, updates and backups, models and providers, memory, chat apps and schedules, profiles, plugins, skills, and MCP), drawn from six months of community help threads and Hermes issues and checked against the installed Hermes. EMH checks them before starting a full diagnosis.
- Added read-only checks: memory provider readiness, built-in memory capacity, plugins turned off by an update, Hermes update availability, and stale queued scheduled-message records. Model-calling scheduled jobs are reported as evidence only.

### Changed

- Documented that `emh_check.py` reads files only but runs `hermes --version`, which may perform Hermes's own daily update lookup and refresh its update cache; `--no-hermes-exec` gives a strictly offline, no-write run.

## 0.4.2 — 2026-11-29

### Changed

- Shortened default check and nightly output to grouped plain-English findings while keeping EMH's voice; fail/critical results use a serious line.
- Added `--verbose` to restore the full check table; schema-versioned `--json` remains unchanged.
- Replaced the mandatory detailed chat layouts with a compact response template and on-request detail/support packet.

## 0.4.1 — 2026-11-29

### Fixed

- Require HTTP/error context for HTTP-status log signatures and strip timestamp prefixes before matching, fixing false positives introduced in 0.4.0.
- Exclude memory-prefetch timeouts from provider-timeout signatures; context-window limits require an actual exceedance, and normal MCP closures or tool-timeout configuration are not reported as incidents.
- Keep nightly output silent when only counts or evidence change without a finding-status transition.
- Preserve EMH-owned static check titles/labels and common filenames during host/profile redaction while continuing to redact dynamic evidence.
- Make the standalone nightly install include its break-glass sanitizer and signature registry dependencies.
- Add a safe, dry-run-capable installer that never creates cron jobs and prints the separate scheduling command.
- Classify HTTP 403 `from origin` as a low-severity website-fetch finding, not provider authorization; exclude origin 401/429 denials from provider signatures.
- Redact log sample strings before one JSON serialization and avoid re-redacting serialized evidence, preserving valid JSON for quoted, escaped, and Unicode log content.

## 0.4.0 — 2026-11-28

### Added

- Added seven `emh check` checks for profile configuration drift, skill links, gateway paths, cron health, MCP command resolution, auth-expiry metadata, and state database WAL size.
- Added the offline log-signature scanner and the `emh_nightly.py` change-summary wrapper.

### Changed

- Consolidated eighteen class-level skills into six focused entrypoints for interpreting `emh check` and `hermes doctor` evidence.

## Unreleased

### Convention

- Keep unreleased changes here until the weekly release-note cut; retain the full historical record below.

## 0.5.1 — 2026-11-30

### Added

- Promoted two redacted community diagnostics: bounded lean-compression stall triage in `emh-runtime`, and Windows installer `EBADENGINE` compatibility triage in `emh-release-intelligence`.

### Changed

- Aligned all six skill versions with the distribution version (`0.5.1`); skill versions now move with every release.
- Updated the README for 0.5: added the "Answers" role (common-questions guides) and noted it in the skill reference.
- Refreshed the infographic: new uniform artwork, corrected quote ("I am sworn to do no harm"), and a new "How EMH answers" row for common questions.
- Rewrote the README for first-time users and updated the infographic to show the check, watch, learn, and rescue flows.


## 0.3.1 — 2026-11-28

### Fixed

- Resolve Hermes `.cmd` and `.bat` launchers and invoke the resolved path with explicit `cmd.exe` quoting in `emh check` and the break-glass collector.
- Force Hermes subprocesses to use UTF-8 I/O via `PYTHONIOENCODING` and `PYTHONUTF8`, preventing Unicode profile tables from crashing on Windows code pages.
- Make the break-glass collector tolerate empty subprocess output.
- Report only Hermes-home filesystem usage numbers in break-glass disk info; redact file URIs and paths containing spaces.
- Read Git index modes for public-safety file-mode checks and accept CRLF line endings in frontmatter checks.

### CI

- Pin the Python 3.9 Linux leg to `ubuntu-24.04` because `ubuntu-latest` no longer supplies Python 3.9; all six OS × Python legs are green.

## 0.3.0 — Unreleased (slice 1)

### Added

- Added `emh_check.py`, a stdlib-only, offline-by-default checker with schema-versioned findings, bounded runtime capability discovery, explicit profile targeting, and redacted evidence.
- Added cross-platform CI for Ubuntu, macOS, and Windows on Python 3.9 and 3.12.

### Changed

- `emh-triage` now runs `emh_check.py --json` first, treats unsupported/unknown results as unknown, and offers only approval-gated fixes present in `fix_plan`.
- Advanced the distribution version to `0.3.0`; native mode remains an explicit opt-in that may make network calls and a transient write.

## 0.2.17 — 2026-11-28

### Fixed

- Security/privacy hotfix: sanitize break-glass collector fields, redact hostnames and IP addresses, emit profile counts only (no profile names or hashes), replace private home paths, redact secret-looking tokens, and cap subprocess output.
- Security/privacy hotfix: scan Git-tracked files and non-ignored untracked files only, so ignored local artifacts cannot fail the public-safety inventory while new candidate files remain checked.

## 0.2.16 — 2026-11-23

### Changed

- Promoted one redacted community diagnostic — Computer Use driver contract-version mismatch triage in `emh-tool-runtime-diagnostics` (status and doctor first, approval-gated driver upgrade) — and advanced the distribution to `0.2.16`.
- Refreshed release intelligence to the verified Hermes Agent v0.23.3 latest-release baseline (installed reference 0.23.3).

### Fixed

- Fixed issue #8 for Hermes v0.23.1: explicitly scope cron operations to the default profile, detect channels from the `Platforms:` line of default-profile status, use positional schedule/prompt arguments for cron creation, and disclose that per-job toolset restrictions are unavailable (the default-profile prompts must be self-contained and must not attach EMH skills).

## 0.2.15 — 2026-11-16

### Changed

- Promoted three redacted community diagnostics — terminal chat versus dashboard/Desktop launch modes in `emh-interface-diagnostics`, runtime-enforced subagent caps in `emh-tool-runtime-diagnostics`, and backup-to-import host migration in `emh-update-recovery` — and advanced the distribution to `0.2.15`.
- Refreshed release intelligence to the verified Hermes Agent v0.23.1 latest-release baseline (installed reference 0.23.1).

### Fixed

- Addressed issue #5: fetch upstream content only from pinned, version-checked release tags or a full commit SHA; treat unconfigured retention pruning as informational; disclose the optional default-profile cron schedules, billed calls, and read surfaces before consent; use `hermes gateway status` for channel detection.

## 0.2.14 — 2026-10-26

### Added

- Added `emh-github-publishing` (0.2.0), an instruction-only, approval-gated workflow for redacted GitHub issue and pull-request candidates.
- Added `emh-state-db-diagnostics` (0.2.0), a read-only-first workflow for state.db schema, FTS, WAL, and session-persistence incidents with approval-gated repair and offline recovery orchestration.

### Changed

- Refreshed release intelligence to the verified Hermes Agent v0.21.0 / `v2026.8.31` baseline and corrected its supported `hermes --version` probe.
- Corrected the public repository name and canonical source URLs to `AtlasOmnia/EMH-A-Hermes-Diagnostic-Profile`; historical release-note prose retains the former locator where it describes prior repository state.
- Refined the community-review release slice guidance for update recovery, provider vision routing, and memory write-approval controls.
- Promoted four redacted diagnostics — `emh-environment-diagnostics`, `emh-provider-diagnostics`, `emh-tool-runtime-diagnostics`, and `emh-update-recovery` — and advanced the distribution to `0.2.10`.
- Advanced the distribution to `0.2.13` with eighteen class-level EMH skills and granular ownership of the named `emh-*` directories.
- Unified the EMH skin banner lettering to the single `#2BDDF4` accent color (previously a six-step gradient).
- Refreshed release intelligence to the verified Hermes Agent v0.22.5 latest-release baseline (installed reference 0.22.2+19).
- Promoted two redacted provider diagnostics into `emh-provider-diagnostics`: post-update authorization failure triage and bursty-workload provider failure triage; advanced the distribution to `0.2.14`.

## 0.2.9 — 2026-08-14

### Changed

- Made the concise response order canonical across EMH: **What I found**, **What it means**, **Safest next step**, **Permission needed: Yes/No**, then **Technical details**.
- Kept the seven-stage clinical case structure as internal/support detail, while keeping safety, evidence, redaction, and approval rules primary.
- Added an obvious public Start here path and consistent safe-read-only, ask-before-change guidance to the README and user guide.

## 0.2.8 candidate — 2026-08-09

### Changed

- Renamed the GitHub repository's visible name from `emh` to `EMH`; canonical clone, upstream-probe, and public-safety URLs now use `AtlasOmnia/EMH`.
- Preserved the lowercase Hermes machine identifier (`name: emh`) and all `emh-*` skill IDs for install and discovery compatibility.

## 0.2.7 candidate — 2026-08-09

### Added

- Added `emh-reddit-json` (0.2.0), a read-only public Reddit JSON workflow modeled on Donna's proven reading path: bounded listing/search/thread/comment/rules endpoints, `old.reddit.com` and browser fallback guidance, JSON-shape handling, evidence labels, redaction, and explicit exclusion of OAuth, cookies, posting, voting, moderation, and anti-bot bypasses.
- Public-safety URL validation now admits only the bounded public JSON endpoint families used by `emh-reddit-json`, with a restricted query-key allowlist.

### Changed

- Distribution inventory advanced to sixteen class-level skills (fourteen at 0.2.0, two untouched at 0.1.0); manifest and README updated to `0.2.7`.

## 0.2.6 candidate — 2026-08-08

### Added

- `emh-triage` gained the **upstream knowledge fallback**: when local evidence runs out, a read-only probe (`scripts/upstream_check.py`, stdlib-only) compares the installed distribution version against the published GitHub repo and can fetch the relevant subsystem files as labeled **upstream vX — not installed** context (Hypothesis-class). The fallback never installs, updates, git-fetches, or writes; applying an update stays a separate approved action.
- Public-safety gate now allows the distribution's own `raw.githubusercontent.com/AtlasOmnia/EMH` family.

### Changed

- Distribution version advanced to `0.2.6`; no skill contract changed.

## 0.2.5 candidate — 2026-08-08

### Changed

- `emh-orientation` now explains the full update model during `setup`: what updates (distribution-owned files only, never operator state), how EMH detects updates (weekly read-only version comparison + CHANGELOG delta), how updates are applied (`hermes profile update emh` — always an explicit operator action, never self-updating), and the remote-availability gate for the check.
- Distribution version advanced to `0.2.5`; no skill contract changed.

## 0.2.4 candidate — 2026-08-08

### History note

- 2026-08-08: repository history rewritten for publication readiness — all commits re-authored as `AtlasOmnia <110573478+AtlasOmnia@users.noreply.github.com>`; the v0.1 planning doc's private path was scrubbed to a placeholder. SHA references in earlier entries refer to the pre-rewrite history.

### Changed

- `emh-orientation` now explains rescue media as a third optional offering (not a cron): consent is recorded and the build hands off to `emh-rescue-media`; decision tree, workflow, verification, and consent-status fields updated.
- User guide (`docs/user-guide.md`) gained a plain-language Rescue media section; README purpose line covers rescue media.
- Distribution version advanced to `0.2.4`; no skill contract changed.

## 0.2.3 candidate — 2026-08-08

### Added

- Added `emh-rescue-media` (0.2.0), the USB rescue-media skill: redacted machine baseline, stdlib-only break-glass collector (`scripts/breakglass_collect.py`, no Hermes imports — runs when Hermes cannot), two-layer media (plaintext rescue environment vs encrypted patient snapshot with an off-media passphrase-derived key), scope-chosen snapshots, mandatory refresh-and-test hygiene, and the collector-first narrowest-repair deploy sequence. Portable media only — a bootable OS rescue disk remains explicitly out of scope.
- Distribution inventory advanced to fifteen class-level skills (thirteen at 0.2.0, two untouched at 0.1.0); manifest and README updated to `0.2.3`.

### Changed

- Distribution version advanced to `0.2.3`; no existing skill contract changed.

## 0.2.2 candidate — 2026-08-08

### Added

- Added `emh-orientation` (0.2.0), the first-run consent flow: triggered by starting a session with `setup`, it inventories the operator's setup state read-only (default cron store, delivery channels, source remote), explains the optional nightly health cron and repo update-check, asks for consent per integration, and registers chosen crons on the operator's default profile where delivery channels live. The update-check is read-only and never applies updates.
- SOUL.md now directs a `setup` session to run `emh-orientation` before anything else; README install guidance mentions the `setup` trigger.
- Distribution inventory advanced to fourteen class-level skills (twelve at 0.2.0, two untouched at 0.1.0); manifest and README updated to `0.2.2`.

### Changed

- Distribution version advanced to `0.2.2`; no existing skill contract changed.

## 0.2.1 candidate — 2026-08-08

### Added

- Added `emh-nightly-self-check` (0.2.0), the portable contract behind the canonical daily 03:00 read-only Hermes health sweep: core health, session lifecycle, retention, memory, storage, and cron-fleet checks with the `All clear.` / `ATTENTION NEEDED` output contract, read-only allowlist, and cron registration guidance.
- Distribution inventory advanced to thirteen class-level skills (eleven at 0.2.0, two untouched at 0.1.0); manifest and README updated to `0.2.1`.

### Changed

- Distribution version advanced to `0.2.1`; no v0.2 skill contract changed.

## 0.2.0 candidate — 2026-08-07

### Baseline

- Froze the campaign at commit `8fa0c3e3d8d34ff2a593c38bd150f978268ad69f`, tree `114aa648b7a5042f56f1f3fc87307a44aff3ba15`.
- Re-ran the unmodified suite: `127 passed`.
- Confirmed `main`, clean tracked/untracked state, one worktree, no Git locks, no remotes, no tags, and no competing repository writer.

### Added

- Added a portable responsibility coverage matrix and explicit overlap/handoff rules.
- Added four justified class-level diagnostic umbrellas:
  - `emh-interface-diagnostics`
  - `emh-tool-runtime-diagnostics`
  - `emh-environment-diagnostics`
  - `emh-update-recovery`
- Added exact twelve-skill inventory/version assertions, trigger and counter-trigger checks, command allowlists, domain classification checks, escalation-packet requirements, isolated test-home enforcement, and a fail-closed network guard.
- Added a distribution-owned `emh` skin for coordinated CLI, TUI, and Desktop presentation with 43 explicit colors and original diagnostic branding.

### Changed

- Advanced the distribution to `0.2.0` while retaining `0.1.0` for untouched v0.1 skills and assigning `0.2.0` to the four new capability classes.
- Expanded the README, subsystem map, and official source index for the new interfaces, tool-runtime, environment, and update-recovery routes.
- Changed the canonical opening to “Please state the nature of your Hermes emergency.” and added restrained, scope-aware holographic quips.
- Tightened the script-mode gate from owner-executable to exact mode `755`.

### TDD and candidate gates

- RED/GREEN slices covered missing inventory/frontmatter, complete workflow/safety/escalation content, semantic command/domain routing, isolated-home/network enforcement, release-surface reconciliation, canonical voice, and skin distribution.
- Final exact-archive suite at product candidate `a100f50d702c9c173a5bbb3eb4e7778698a6f058`: `153 passed`.
- Every repository script compiles with the Hermes Python runtime and remains mode `755`.
- `git diff --check` and the direct repository public-safety scanner pass with zero findings.
- Tests run with an isolated Hermes home and deny unexpected Python socket/URL transports.
- Exact-archive disposable install, update, and delete passed at `c39d1929590c97cea43b03af5abffc99931dd8e5`; the installed profile discovered the skin, preserved its SHA-256 `f8e9f1ac6ede1151b3b6a7c37d8c52d2f206d9473a3034a79f575ef2b830841e`, restored a tampered skin during update, preserved user configuration, and did not activate the skin or touch the live Hermes home.

### Local commits

- `fcb2638b098a1afe2bb7d0ecf3612987f2d616c5` — `docs: add v0.2 skill coverage matrix`
- `009212d534e1e238fbdbef1120c06292447f33a9` — `feat: add v0.2 diagnostic umbrellas`
- `1da2b651addf4a7d83fd92be6885f2959741318f` — `feat: add EMH skin and canonical voice`
- `c39d1929590c97cea43b03af5abffc99931dd8e5` — `docs: record v0.2 skin acceptance`
- `b9ee7cacc7a644f3638966a1b51494885261421f` — `docs: record disposable skin update acceptance`
- `a100f50d702c9c173a5bbb3eb4e7778698a6f058` — `docs: add EMH concept artwork`

### README concept artwork candidate

- Added the supplied sanitized EMH concept artwork at `docs/assets/emh-concept-art.png` with an exact audited SHA-256 contract, repository inventory coverage, and a centered fan-inspired/unofficial/unaffiliated caption; the existing legal disclaimer remains unchanged.
- TDD evidence: initial focused RED `4 failed, 4 passed, 38 deselected`; initial focused GREEN `8 passed, 38 deselected`; controller repair RED `2 failed, 46 deselected`; repair GREEN `8 passed, 40 deselected` without the external staging file; final full suite `153 passed`; direct public-safety test `48 passed`; and `git diff --check` passed. Direct `scan_bytes` remains strictly fail-closed, while only repository inventory scanning recognizes the exact audited media contract.

### Final local acceptance — 2026-08-08

- Independent specification review: **PASS**, with no HIGH or MEDIUM blockers and no candidate drift.
- Independent quality/security review: **CLEARED**, with no HIGH or MEDIUM blockers; every changed path was reviewed and all four new product skills earned **A (100/100)** under the `skill-auditor` rubric.
- Controller gates: focused v0.2/isolation tests `10 passed`, full suite `153 passed`, direct public-safety scan `0 findings`, every repository script compiled, script modes remained exactly `755`, `git diff --check` passed, and the scoped live-static fingerprint was identical before and after the final suite.
- Exact-archive disposable acceptance at `a100f50d702c9c173a5bbb3eb4e7778698a6f058`: install/update/delete passed; all 12 skills and the skin were discoverable; 21 distribution-owned files were byte-verified; tampered owned files were restored; user config, environment, memory, and session probes were preserved; all nine real `collect_vitals` probes succeeded; output passed the private-identifier scan; and the live-static fingerprint was identical before and after.
- Added exactly one separate FRIDAY-local `emh-orchestration` router outside this repository; it earned **A (93/100)** and a fresh default-profile session discovered and loaded it without installing EMH or mutating live configuration.

### Current acceptance state

EMH v0.2 is accepted as a clean local distribution candidate. Product implementation, independent reviews, controller gates, exact-archive disposable lifecycle acceptance, and the separate FRIDAY-local routing layer are complete. No remote, push, tag, publication, live EMH installation, or skin activation occurred.
