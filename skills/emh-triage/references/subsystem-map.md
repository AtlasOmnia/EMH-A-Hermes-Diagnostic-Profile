# Subsystem map

Use this matrix as an EMH Recommendation for choosing the smallest read-only probe. Official command syntax and behavior remain subject to the installed version and the current official source index.

| Symptom | Safe evidence | Likely layer | Approval-gated change |
| --- | --- | --- | --- |
| CLI/TUI/Desktop starts, routes, renders, accepts input, or transports events differently | Version, help/status output, surface-specific reproduction with identity held constant | `emh-runtime`: CLI, TUI, JSON-RPC and Desktop layers | Edit only the approved surface after verified backup and rollback |
| Wrong profile or home appears active | Profile identity, effective-home summary, process context | `emh-runtime` | Change selection or environment only with approval |
| Memory is missing or stale | Built-in MEMORY/USER status, profile scope, session-start snapshot age, optional external-provider status | `emh-runtime` | Never reset/delete; approve provider or retention change |
| Kanban task is stuck | Queue/task state, dispatcher/gateway status, worker spawn/run/log summaries | `emh-runtime` | No reclaim, reassign, unblock, or complete without approval |
| Backend plugin is absent | `$HERMES_HOME/plugins` manifest, registration, enablement, import/runtime status | `emh-extensions` | No install/remove/enable/disable/reload without approval |
| Desktop plugin is absent | `$HERMES_HOME/desktop-plugins` inventory, Desktop settings, hot-reload/UI state | `emh-extensions` | No install/remove/enable/disable/reload without approval |
| Telegram/Discord gateway sends or receives nothing | Service/process status; adapter config/auth status; provider inference; session routing; delivery result | `emh-gateway` | Never restart, re-pair, or edit tokens automatically |
| Provider fails | Configured, reachable, authenticated, requested-model capability, context/runtime, fallback order and limits | `emh-runtime` | Never switch provider/model or request raw key automatically |
| Skill is ignored | Discovery/frontmatter/enablement and fresh-session state | `emh-runtime` for profile/session context; `emh-extensions` for schema/registration | No prune/delete/reset/enable/disable without approval |
| Tool is absent, denied, malformed, mis-dispatched, or truncated | Registration, requirement gate, toolset resolution, schema, approval, dispatch, handler/backend, result shape, fresh session | `emh-extensions` | No enable/disable/install/reload/invoke/backend change without approval |
| Update question, interruption, failure, or regression | `source_status.py --offline`, installed path/method/source summary, backup/rollback readiness, lock/process metadata, bounded stage evidence | `emh-release-intelligence` | Never fetch, update, restart, reset, checkout, restore, delete, or roll back automatically |
| Host/platform or execution-backend mismatch | Host OS/runtime and separate backend OS/cwd/path/permission/environment/network/process/persistence/artifact evidence | `emh-runtime`: macOS/Linux/native Windows/WSL and supported execution backends | Propose only the smallest approved environment/backend change |
| First working setup | One concrete task, one profile, one complete run | `emh-triage` | Add capabilities incrementally; no unattended integrations without approval |
| Windows/WSL choice or fresh installer dependency failure | OS, install method, exact failing stage, redacted error | `emh-triage` | Use the current OS-specific install path; do not repeat installs or delete environments by default |
| Docker still runs an old Hermes image after update | Image reference, container recreation, persistent-data mount and runtime version | `emh-release-intelligence` | Preserve data and require backup/approval before recreation |
| Cross-profile credentials, memory, tools or empty picker | Effective profile/home for the exact process, profile inventory and session origin | `emh-extensions` | No profile recreation, credential change, or reload without approval |
| Plugin missing after update | Offline update-disablement record, installed/enabled state and runtime stage | `emh-extensions` | Do not install or enable code as a diagnostic probe |
| Skill commands missing or MCP tools/auth mismatch | Skill inventory, MCP configuration, effective profile and fresh-session schema | `emh-extensions` | No install, trust change, reauthentication or live MCP test without approval |

## Interpretation boundaries

Separate queue state from dispatcher/gateway state and worker execution. Separate backend Python plugins from uncompiled JavaScript Desktop plugins; backend registration does not imply Desktop UI. Separate configured, reachable, authenticated, and model-available provider states. A stored session is not the same thing as an active context snapshot, and a discovered skill is not necessarily enabled in a fresh session. For tools, separate registration, availability, toolset scope, model-visible schema, call formation, denial/approval, dispatch, handler/backend execution, and result shaping. For environments, never infer execution-backend identity or artifact location from host evidence. For updates, preserve the first failed stage and keep release comparison read-only.

Case record labels in order: Complaint; Vitals; Differential diagnosis; Confirmed diagnosis; Treatment; Post-treatment verification; Discharge summary or escalation packet.

Evidence labels: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis.
