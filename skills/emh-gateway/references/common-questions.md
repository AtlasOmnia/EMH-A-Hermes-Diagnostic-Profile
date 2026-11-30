# Common questions — gateway and scheduled work

These answers are grounded in Hermes Agent v0.23.5 help and source. Community reports are not proof of a cause or fix; keep the first unverified stage explicit.

### Why does my Telegram gateway stay at “Connecting” or stop receiving messages?
Short answer: Two processes polling the same bot token can conflict; installed Hermes warns that a second poller can cause conflicts. That is a plausible cause, not proof that another process owns this token. [Confirmed in installed source]
Check: none | `hermes gateway status` | local service status, not a host-wide poller inventory
Next step: Identify every host or service that may own the bot token before stopping anything; redact the token and chat details. Need your OK? Yes

### Why does a Telegram reply show in Desktop but not in Telegram?
Short answer: A reply visible in Desktop proves session output exists, not that Telegram accepted the outbound message or that the recipient received it. Treat send and receipt as separate stages; never resend a real message just to test delivery. [Confirmed in installed source]
Check: none | `hermes logs gateway` | local gateway evidence, not recipient receipt
Next step: Compare the sanitized run and delivery result with the recipient-side status; do not replay user content. Need your OK? No

### Why does my Discord bot ignore mentions?
Short answer: A connected gateway does not prove that Discord delivered a particular message to the bot or that its mention policy accepts that kind of mention. The community report does not establish which server, channel, or permission setting caused it. EMH Recommendation: check the exact bot permissions and mention configuration before changing them. [Hypothesis]
Check: none | `hermes gateway status` | local process status, not Discord ingress or permissions
Next step: Review the affected server and channel settings first; do not post a public test message or widen permissions without approval. Need your OK? Yes

### Why does a scheduled job fail when the same command works interactively?
Short answer: A scheduled run may use a different profile, working directory, interpreter, environment, or delivery target from an interactive command. `hermes cron doctor` checks common scheduler/job health; it does not prove that every task-specific dependency or credential is available. [Confirmed in installed source]
Check: cron.job_health | `hermes cron doctor` | native scheduled-job health checks
Next step: Compare the owning profile, working directory, interpreter, required environment, and delivery target without replaying a real notification. Need your OK? No

### Why does my completed cron job still say “record still queued”?
Short answer: A queued delivery record means the recorded delivery state is unresolved; it does not prove that the recipient never received the message. Delivery may have arrived even while the record remains queued, so a retry could duplicate it. [Confirmed in installed source]
Check: cron.job_health | `hermes cron list` | job state; a queued record is not recipient confirmation
Next step: Inspect the same run's delivery evidence and confirm the recipient outcome before considering any resend. Need your OK? Yes

### How can Hermes monitor things proactively without spamming me?
Short answer: Community suggestions favor one narrowly scoped schedule that reports meaningful changes rather than repeating unchanged status; that advice is not a guaranteed Hermes behavior. EMH Recommendation: start with a read-only task, a modest cadence, and a clear stop condition. [Hypothesis]
Check: none | `hermes cron list` | existing scheduled jobs only
Next step: Choose the task and delivery behavior before creating a schedule; unattended provider calls or notifications need separate approval. Need your OK? Yes

### How can I see or pause background jobs that are using resources?
Short answer: `hermes cron list` shows scheduled jobs; `hermes cron pause <job_id>` pauses one scheduled job. `hermes pause` is a global emergency stop for new cron/kanban dispatch and new gateway turns, including interactive turns; it does not stop work already running. [Confirmed in installed source]
Check: cron.job_health | `hermes cron list` | scheduled jobs only, not every live process
Next step: Confirm the exact job ID before a job-specific pause; use the global pause only when its wider effect is intended. Need your OK? Yes

### Why can't Desktop reach my remote gateway?
Short answer: A healthy gateway process on the server does not establish that Desktop can reach its endpoint or authenticate to it. Check service state and the network/authentication path separately; do not expose a public listener as a connectivity test. [Confirmed in installed source]
Check: none | `hermes gateway status` | status on the gateway host, not remote reachability
Next step: Verify the intended host, network route, and authentication boundary; approve any listener or firewall change separately. Need your OK? Yes

### How can I reach the Hermes UI over Tailscale safely?
Short answer: Tailnet reachability is not the same as application authentication or a private bind address. Keep access limited to the intended trusted network and retain authentication; exact setup depends on the host and deployment. EMH Recommendation: verify both boundaries before opening remote access. [Hypothesis]
Check: none | `hermes gateway status` | gateway status does not verify UI access controls
Next step: Confirm the interface, firewall, and user-authentication scope before changing network settings; do not open a public port to troubleshoot. Need your OK? Yes

### Why does voice stop after one turn or send audio my chat app cannot play?
Short answer: Audio capture, speech generation, format conversion, and platform delivery are separate stages; a one-turn capture failure and an unplayable reply need not share a cause. Community reports do not establish one general repair or release fix. [Hypothesis]
Check: none | `hermes logs` | local log evidence; redact private text and audio metadata
Next step: Record whether capture, generation, conversion, or send failed and share only a sanitized error; do not upload private audio as a probe. Need your OK? No
