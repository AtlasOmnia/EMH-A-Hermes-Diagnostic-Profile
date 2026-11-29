# Runtime domain notes

## Provider, model, auth, vision and fallback

Keep four states separate: configured, reachable, authenticated, and capable of the requested model/task. The requested model capability must be evidenced for that request; a provider appearing in config or `hermes auth list` does not establish that a live credential works. Do not probe a provider unless the user authorized the network contact; do not print raw keys or copy `.env` contents into a report. A post-update authorization failure and a bursty-workload failure may share a timestamp but are separate hypotheses: compare the first failed request, provider response class, fallback order, timeout, concurrency, and installed version before assigning cause.

For images, distinguish the model's native image route from an auxiliary vision route/tool and from the tool-dispatch path. A working vision helper does not prove the selected model accepts image input. For long context, separate truncation/tail selection from summary/compression: a blank or stale snapshot can resemble model forgetting but is not proof of memory loss. Keep `tail_mode` and related configuration private unless the user asks for the exact setting; change it only through approval. Any rerun that contacts a paid provider can incur cost and transmit the supplied prompt/artifact.

## Memory, profiles, sessions and skill context

Separate durable facts/preferences from repeatable procedures; do not promote raw incident transcripts into memory. Built-in memory files, an external memory provider, a stored session, and the active context snapshot are different stores/stages. The startup snapshot can be stale while stored session data is intact; the active context can also omit a discovered or disabled skill. `memory.write_approval` is a write gate, not a cleanup operation: it does not remove existing memory or guarantee that an external provider has no copy. Report discovery, enablement and model-visible schema separately; verify a change in a fresh session only after approval.

Profiles do not inherit their private config/auth automatically. Identify the effective home/profile before comparing values; never copy secrets between profiles or enumerate every profile without explicit scope. Avoid whole-token profile-name disclosure in shared reports.

## Interface layers

Compare interfaces while holding identity, profile, provider/model and request constant:

- Classic CLI: argument parsing, subprocess and standard input/output.
- TUI: `prompt_toolkit`, terminal/TTY, keybindings, rendering and event transport.
- JSON-RPC/serve: request framing and client transport.
- Desktop: Node.js/Electron main process, preload/IPC bridge, React renderer and backend service. Desktop view reachability is distinct from a registered backend plugin or working terminal.

A discrepancy on one interface does not establish a shared provider/gateway fault. Collect bounded surface-specific errors; never send raw logs or private paths to external support. A login UI, device prompt or terminal input difference may be a permission/display issue rather than failed authentication.

## Host and execution backend

Record host OS/runtime separately from the actual execution backend. For CLI/local, Docker, SSH, Modal/Daytona, Vercel Sandbox or Singularity paths, establish backend OS, cwd, mapped paths, permissions, environment, network access, process identity and artifact persistence from backend evidence. Host evidence cannot establish the execution backend identity or output location. On WSL, preserve path mapping/drive boundaries; `C:\...`, `/mnt/...`, and the Linux home are not interchangeable. External-volume access can fail under macOS TCC even when the interactive shell can read it; check the gateway/service process identity and cwd without restarting it. A persisted file or artifact must be verified at its actual destination, not inferred from the host-side path.

## Delegation and Kanban lifecycle

Keep queued, claimed, dispatched, spawned, running, heartbeat, failed and completed distinct. Compare the durable task record with dispatcher/gateway evidence, worker spawn/run result, heartbeat and bounded logs. A queued task is not an executing worker; a `claimed` item may still lack a spawn; dispatch success does not prove work completed. `tool_turns=0` means no tool execution is evidenced, not that a desired action succeeded. Preserve task IDs as redacted stable references only when they are needed. Never reclaim, reassign, unblock, complete or rerun as a probe.

A long-polling dispatcher or paused scheduler can delay work without a task defect. Prefer the first stage with contradictory evidence; keep cross-profile, provider and gateway causes as competing hypotheses. A time correlation after update/deployment is correlation, not causation.

## Evidence and read-only interpretation

Use `hermes status --all`, `hermes auth list`, `hermes config check`, `hermes memory status`, `hermes profile list`, `hermes sessions stats`, `hermes kanban stats`, `hermes tools list --platform cli` and `hermes computer-use status` only for the fields those commands expose. These native summaries complement EMH's cross-profile report; they do not prove a live provider transaction, current session schema, full database integrity, or artifact persistence. Keep each result tied to version, profile, timestamp and local/backend scope. If the installed doctor already checks interpreter/platform, provider config/auth/connectivity, memory-provider state, or tool/backend availability, do not reproduce that check in EMH.
