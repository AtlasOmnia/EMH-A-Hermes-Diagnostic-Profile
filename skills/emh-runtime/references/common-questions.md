# Common questions — Hermes Agent v0.23.5

These answers are checked against installed Hermes Agent v0.23.5. A community report is an unverified lead unless installed source or version-matched official documentation confirms the claim. EMH Recommendations are guidance, not official Hermes behavior.

### Why did my TUI start without its usual tools?
Short answer: In v0.23.5, `-t` takes a value for `--toolsets`, while `--tui` launches the TUI; `-tui` is not the TUI flag. The reported zero-tools outcome is not confirmed until a fresh session's actual tools are checked. [Confirmed in installed source]
Check: hermes.capabilities | `hermes tools list --platform cli` | local CLI tool list, not a session-schema guarantee
Next step: Launch with `hermes --tui` and inspect the tools in that fresh session before changing configuration. Need your OK? No

### Why does Hermes respond inconsistently or choose the wrong tool with my model?
Short answer: A model being selected does not prove that the session received the expected tool schema or that a call passed approval, dispatch, handler, and result-shaping stages. Keep the same profile and surface while identifying the first stage that differs. [Confirmed in installed source]
Check: hermes.capabilities | `hermes tools list --platform cli` | enabled-tool summary only
Next step: Capture the exact model, surface, sanitized tool name, and failed stage; do not switch models as a diagnostic probe. Need your OK? No

### Why is my local model missing from Hermes's model picker?
Short answer: A configured endpoint, a reachable endpoint, an authenticated request, and a model name accepted by that endpoint are separate facts. A model missing from the picker does not by itself identify which one failed. EMH Recommendation: compare the provider and exact model ID in the same profile. [Hypothesis]
Check: hermes.capabilities | none (advice) | none (advice)
Next step: Record the provider, exact model ID, and redacted error; do not share keys or make a live endpoint request without approval. Need your OK? Yes

### Why are replies from my local model truncated even though I changed the context setting?
Short answer: The context window, output limit, fixed prompt size, and compression trigger are different limits. Hermes Agent v0.23.5 leaves the absolute `compression.threshold_tokens` unset by default, so there is no universal 256K trigger. [Confirmed in installed source]
Check: hermes.capabilities | `hermes prompt-size --platform cli` | offline fixed-prompt estimate, not the provider's context limit
Next step: Compare the selected model's documented context/output limits with the actual response and prompt size; do not raise limits based on an unverified default. Need your OK? No

### Why does my custom provider return 401 when its API key is set?
Short answer: A 401 shows that this request was rejected as unauthorized; it does not prove which profile, credential, or endpoint Hermes used. Do not paste the key or assume that setting a key in another shell makes it available to this Hermes profile. [Observed]
Check: auth.expiry | none (advice) | this check is not a live custom-provider authentication test
Next step: Compare the active profile and redacted provider configuration, then ask before any live request; never include the key in logs or support packets. Need your OK? Yes

### Why does Hermes treat my Anthropic API key differently from my subscription login?
Short answer: API-key and OAuth login are distinct authentication paths; `hermes auth status anthropic` reports local auth status, not subscription entitlement or service terms. Do not infer a plan or policy from that status alone. [Confirmed in installed source]
Check: auth.expiry | `hermes auth status anthropic` | local auth status only
Next step: Confirm which credential type and profile are selected without sharing the credential; ask Anthropic about account-specific plan questions. Need your OK? No

### Why does the model picker say model_not_found or omit my model?
Short answer: A `model_not_found` response means that request's model ID was not accepted by the responding provider; it does not prove the name is unavailable from every endpoint or account. `hermes model --refresh` clears the picker cache and fetches live model lists. [Confirmed in installed source]
Check: hermes.capabilities | none (advice) | none (advice)
Next step: Verify provider and exact model ID first; use `hermes model --refresh` only if you approve clearing the local cache and contacting providers. Need your OK? Yes

### Why does Hermes stay on a fallback after a 429 response?
Short answer: A 429 is a rate-limit response for a request; it does not show that the primary provider has recovered. `hermes auth reset <provider>` clears local credential-exhaustion state, not the provider's limit. [Confirmed in installed source]
Check: auth.expiry | `hermes auth status <provider>` | local auth status, not a quota check
Next step: Review the first provider response and fallback trace; reset exhaustion only for the exact provider after reviewing the effect. Need your OK? Yes

### What does “Waiting on Provider” or “Service busy” tell me?
Short answer: That message alone does not establish remaining quota, account limits, or a provider outage. `hermes usage --provider <provider>` queries account-usage data where supported; it does not diagnose why a request is waiting. [Confirmed in installed source]
Check: hermes.capabilities | `hermes usage --provider <provider>` | external provider query; may be unavailable
Next step: If you want account-usage data, approve the provider request and share only a redacted summary; do not infer a limit from the waiting message. Need your OK? Yes

### Why do usage or cost totals differ, or does a simple task use more than expected?
Short answer: Totals can cover different providers, time windows, cached input, retries, and tool calls; a short prompt does not prove a request used little context. A discrepancy alone does not establish a subscription or service-policy issue. EMH Recommendation: compare like-for-like provider data. [Hypothesis]
Check: none | none (advice) | none (advice)
Next step: Align provider, account, time window, and units before comparing; do not share prompts or credentials to explain a bill. Need your OK? No

### When should compression happen, and why is context_length ignored?
Short answer: Compression is controlled by the configured strategy and model context, not by a universal 256K threshold; `threshold_tokens` is unset in the v0.23.5 defaults. `hermes prompt-size` reports a fixed prompt estimate, not the provider's context ceiling or exact compression trigger. [Confirmed in installed source]
Check: hermes.capabilities | `hermes prompt-size --platform cli` | offline fixed-prompt estimate
Next step: Compare the active model, compression settings, and actual prompt size; treat any proposed threshold change as a separate, approval-gated configuration change. Need your OK? Yes

### Why is my external memory provider missing or not initialized?
Short answer: Built-in `MEMORY.md` and `USER.md` memory remains available, while an external provider is optional and separately configured. `hermes memory status` reports provider configuration; it does not prove a provider write completed or that data was persisted. [Confirmed in installed source]
Check: memory.provider_ready | `hermes memory status` | configured provider status
Next step: Verify the active profile and provider status before considering setup; do not install, enable, or reinitialize a provider as a probe. Need your OK? Yes

### Are my built-in MEMORY.md and USER.md files full?
Short answer: The v0.23.5 defaults allow 2,200 characters for built-in memory and 1,375 for the user profile, and either limit can be configured. `memory.builtin_capacity` reports counts only; it does not expose the file contents. [Confirmed in installed source]
Check: memory.builtin_capacity | none (advice) | count-only capacity check
Next step: Review the files privately and edit only the specific content you intend to keep; do not reset them to clear a capacity warning. Need your OK? Yes

### Do I need to add another memory system?
Short answer: Built-in memory is always available; an external memory provider is optional and only one is active at a time. EMH Recommendation: add one only for a specific retrieval need that the built-in files and session context do not meet. [Confirmed in installed source]
Check: memory.provider_ready | `hermes memory status` | configured provider status
Next step: Keep the built-in system if it meets the need; evaluate an external provider only after reviewing its data handling and requesting separate approval. Need your OK? Yes

### How can I stop Hermes from writing duplicate memory notes or skills without review?
Short answer: In the intended profile, `hermes config set memory.write_approval true` and `hermes config set skills.write_approval true` gate future memory and skill writes for review. These gates do not deduplicate or clean up existing content. [Confirmed in installed source]
Check: none | none (advice) | none (advice)
Next step: Confirm the target profile and review how pending writes are handled before changing either setting. Need your OK? Yes

### Why does vision still use the old provider after I change my default model?
Short answer: The default chat model and the separate `auxiliary.vision.provider` route are distinct settings; changing one does not prove the other changed. A working image tool also does not prove which provider handled a particular request. [Confirmed in installed source]
Check: hermes.capabilities | none (advice) | none (advice)
Next step: Verify the active profile's vision route and a fresh session before changing it; a live image request may send private content or incur cost. Need your OK? Yes

### Why can lean compression stall on one model or provider?
Short answer: A stalled `compression.tail_mode: lean` summary can be model- or provider-specific; the current runtime also supports `legacy`, and `auxiliary.compression` can use a separate route. A community workaround is not a universal fix. [Confirmed in installed source]
Check: hermes.capabilities | none (advice) | none (advice)
Next step: Preserve the current configuration, then with approval test `compression.tail_mode: legacy` or a bounded auxiliary compression model with reasoning disabled; verify the same long-session compression behavior and confirm no messages were lost. Need your OK? Yes
