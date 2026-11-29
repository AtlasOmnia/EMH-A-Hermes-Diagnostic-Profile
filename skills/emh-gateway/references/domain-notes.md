# Gateway and scheduled-work domain notes

## First-divergent-stage routing

Trace only as far as the evidence requires, in this order: schedule tick → job dispatch → gateway process/adapter → ingress → authentication → provider inference → profile/session routing → response generation → outbound API → recipient acknowledgement. Keep scheduler execution, message ingress and recipient delivery separate. A clean `hermes cron doctor` result does not prove an adapter's live network connection; a successful scheduler tick does not prove the gateway accepted the handoff; an outbound API acceptance does not prove recipient receipt. A `last delivery unverified` finding must remain unverified. Never replay or resend a real message to prove delivery.

Native `hermes cron doctor` already checks job run failures, delivery errors/unverified deliveries, late/missed/overdue jobs, script health, workdir existence, timezone and grace settings. Prefer its output for those checks; EMH adds cross-profile interpretation and service-vs-shell context rather than reproducing the checks.

## Service context, TCC and storage

Capture the gateway's actual effective home/profile, process identity, executable/runtime, cwd, environment and file/volume mapping as bounded metadata. The interactive shell and gateway may have different macOS TCC permissions, mount points and cwd. A shell can read an external worktree; that does not prove gateway can read it. A command such as `getcwd: operation not permitted` is a context clue, not an instruction to move the repository or restart the service. Preserve the original path and target identity in any approval plan. Do not reveal a real username, hostname or profile name in shared evidence.

## Profile-scoped cron, delivery and orientation

Cron is profile-scoped. Delivery channels live in the owning profile; a profile does not inherit the default profile's bot token or enabled platform. Use the `Platforms:` line in `hermes --profile default status` to detect configured messaging channels; `hermes --profile default gateway status` is only a gateway service/process check and does not list messaging channels. Register notification-bearing jobs in the default profile only when the operator selected its channel. A `deliver: local` job writes output under the owning profile's cron output directory and produces no proactive notification.

A bare cron command targets whatever `HERMES_HOME` the session runs in; inside an EMH session, `HERMES_HOME` is the EMH profile. `hermes --profile default` explicitly targets the default store. The EMH skills are installed only in the EMH profile, so each prompt must be self-contained; do not attach EMH skills with `--skill`.

For a read-only inventory of default-profile jobs, use `hermes --profile default cron list`; for scheduler state, use `hermes --profile default cron status`. Creating or removing jobs changes profile state and requires exact consent; never make these changes during intake. The native command surface supports profile-scoped `hermes --profile default cron create` and `hermes --profile default cron remove <job-id>`; show the full target and prompt before requesting approval, and verify the exact job afterward.

When the operator chooses the established schedules, the positional create forms are `hermes --profile default cron create --name emh-nightly-self-check --deliver <channel|local> "0 3 * * *" "<self-contained canonical prompt>"` and `hermes --profile default cron create --name emh-repo-update-check --deliver <channel|local> "0 4 * * 1" "<self-contained canonical prompt>"`. Verify current installed help before use. The prompt should use bounded `emh check --json` evidence, direct no repairs, and contain every instruction needed by that run; it must not depend on prior chat or an attached EMH skill.

Each prompt must be self-contained because each run starts with a fresh request and cannot rely on prior conversation. Hermes provides no per-job toolset restriction; the read-only guarantee rests on the self-contained prompt, not a restricted toolset. Scheduled runs may incur provider cost and send the prompt plus requested local content to the configured provider. Before any opt-in, explain frequency, the exact paths/metadata read, provider transmission, cost uncertainty, delivery mode and stop/retention behavior. Obtain separate consent for each job/integration; do not run a schedule merely to test it.

If the operator chooses the established examples, the nightly check is 03:00 (`0 3 * * *`) and the weekly source check is Monday at 04:00 (`0 4 * * 1`); these are examples, not defaults to register silently. Respect timezone/DST and verify which profile owns the scheduler before interpreting the wall-clock time.

A recurring health run should consume bounded EMH `emh check --json` findings instead of cloning native checks. Native connectivity/live probes remain separate and require separate consent. Never direct the prompt to read raw memory/log contents, upload dumps, modify state, prune data, or contact a real recipient without explicit authorization.

## Platform/adapter correlations

For Telegram, Discord, WhatsApp, Slack, and similar adapters, distinguish configured token/app identity, gateway service state, webhook/polling ingress, allowlist/pairing, provider reply and outbound send. Do not show a token or repeat a pairing code. A denied message may be allowlist policy, a platform callback or a service identity issue; do not assume that a channel configuration edit repairs a process/CWD problem. Channel changes and test messages each need exact consent.

If the gateway references a backend tool/plugin, route registration and actual call-path questions to `emh-extensions`. If provider inference fails, route provider/model evidence to `emh-runtime`; keep a delivery-stage finding separate from model auth.
