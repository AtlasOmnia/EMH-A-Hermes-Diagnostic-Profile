# Common questions — Hermes Agent v0.23.5

These short answers were checked against installed Hermes Agent v0.23.5. A community report is a lead, not proof that its cause or workaround applies to your install. EMH Recommendations are guidance, not official Hermes behavior.

### How do I protect my custom setup if an update stalls?
Short answer: `hermes update --backup` forces a quick snapshot and a full Hermes-home archive, then runs the update; `hermes backup -o <protected-path>` makes a separate archive without starting an update. Neither archive proves that restoration will work. [Confirmed in installed source]
Check: hermes.update_available | `hermes update --plan` | read-only plan
Next step: Save the failing stage and protect a backup before any approved update or restore; test restoration only on a separate target. Need your OK? Yes

### Why does my Docker install still show the old Hermes version?
Short answer: Pulling a newer image does not replace a container that is already running; compare the image intended for the deployment with the version inside the running container. A successful image pull alone does not prove that the service was recreated. EMH Recommendation: verify the running image before restarting. [Hypothesis]
Check: hermes.update_available | `hermes update --plan` | read-only plan for this installed runtime
Next step: Verify the running container and its configured image without deleting volumes; get the service owner's approval before replacement or restart. Need your OK? Yes

### How do I back up and move Hermes to a new machine?
Short answer: `hermes backup -o <protected-path>` archives the Hermes home; `hermes profile export <profile>` and `hermes profile import --name <new-name> <archive>` move one profile. Profile exports exclude stored credential files, while a full-home archive can contain sensitive state. [Confirmed in installed source]
Check: profiles.inventory | `hermes profile list` | local profile inventory
Next step: Choose whole-home or single-profile scope, store the archive with access controls, and verify it opens; import only to the chosen named-profile target. Need your OK? Yes

### How should I handle a Windows installer `EBADENGINE` failure?
Short answer: `EBADENGINE` is a runtime compatibility signal, not a reason to uninstall Hermes or delete its state. Record the actual Node and npm versions, compare them with the current installer's supported ranges, and prefer its managed compatible runtime; a historical npm workaround is not universal. [Confirmed in installed source]
Check: hermes.executable | none (advice) | installer log and runtime versions
Next step: Close Desktop, preserve settings, and rerun only after the installer reports a supported Node/npm combination; if it still fails, keep the exact package error for a redacted escalation. Need your OK? No
