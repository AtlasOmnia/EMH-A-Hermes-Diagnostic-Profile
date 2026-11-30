# Common questions — extensions

Use the installed profile and active-session evidence, not file presence alone. The local inventories below do not prove that a fresh agent session received a tool schema or that a backend call succeeded.

### Why does one Hermes profile seem to use another profile's credentials, memory, or tools?
Short answer: Profiles have separate homes and configuration, but a visible model/tool or similar response does not prove either a leak or isolation. Compare the effective profile and the specific credential, memory store, or session path before deciding what is shared. [Confirmed in installed source]
Check: profiles.inventory | `hermes profile list` | profile inventory, not a data-isolation test
Next step: Record redacted profile names and the exact resource that appears shared; do not copy credentials or memory between profiles. Need your OK? No

### Why is the profile picker empty after restart?
Short answer: The CLI and an app can use different Hermes homes or profile selections, so an empty picker does not prove that profile data was deleted. `hermes profile list` shows profiles visible to that CLI process, not what another app has loaded. [Confirmed in installed source]
Check: profiles.inventory | `hermes profile list` | current CLI profile inventory only
Next step: Compare the app's selected profile and effective home with the CLI; do not recreate or delete profiles as a test. Need your OK? No

### How many Hermes profiles should I create?
Short answer: There is no standard number. EMH Recommendation: start with one and add a profile only for a distinct credential, memory, tool, or service boundary—not just for every task. [Hypothesis]
Check: profiles.inventory | `hermes profile list` | local profile inventory
Next step: Write down the boundary each profile would provide before creating or cloning one; profile changes need separate approval. Need your OK? Yes

### Why did a plugin disappear or stop working after `hermes update`?
Short answer: Hermes can turn off a plugin when the update's prepared runtime cannot support it; that does not by itself mean the plugin was deleted or that the update is the only cause. `plugins.disabled_by_update` is intended to identify a plugin recorded as disabled by an update and still disabled. [Confirmed in installed source]
Check: plugins.disabled_by_update | none (advice) | offline update-disablement state, not a live plugin test
Next step: Review the named plugin and recorded reason before considering repair; do not install or enable code as a diagnostic probe. Need your OK? Yes

### Why are my skill files present but their commands are missing?
Short answer: A skill file provides agent instructions; it does not automatically create a Hermes CLI subcommand. `hermes skills list` shows installed skills, but file presence or inventory does not prove that the current profile enabled the skill or that the active session loaded it. [Confirmed in installed source]
Check: skills.links | `hermes skills list` | installed-skill inventory, not active-session schema
Next step: Confirm the skill is listed for the intended profile, then check a fresh session's available skills; do not assume a running session reloads changed files. Need your OK? No

### Why are tools from my configured MCP server missing or stale?
Short answer: A configured server and selected tools do not prove that the server connected, its current tool schema reached the model, or the active session refreshed. `hermes mcp list` shows configured servers and selections, not live reachability or the session schema. [Confirmed in installed source]
Check: mcp.servers | `hermes mcp list` | local configuration and selection only
Next step: Compare the intended profile and configured tool selection first. Ask for separate approval before a live connection test that may contact an external server. Need your OK? Yes

### Why does MCP OAuth work in the CLI but fail in the gateway?
Short answer: The CLI and gateway can run with different profile homes or process environments, so a CLI login does not prove the gateway can access the same authorization state. `hermes mcp list` does not reveal tokens or verify gateway authentication. [Confirmed in installed source]
Check: mcp.servers | `hermes mcp list` | server configuration only, not OAuth state or gateway access
Next step: Compare the effective profile and home for both processes without exposing tokens; do not reauthenticate or restart the gateway as a probe. Ask for separate approval before reauthentication or a restart. Need your OK? Yes
