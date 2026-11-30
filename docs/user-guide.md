# EMH — A Simple Guide

**EMH (Emergency Medical Hermes)** is a diagnostic assistant for when your Hermes Agent is misbehaving. Think of it as a doctor for your software: it checks what's actually wrong, explains its reasoning, and proposes the smallest safe fix — and it never changes your setup without your permission.

---

## Start here

1. Install EMH into a disposable Hermes home using the safe example below.
2. Start `hermes --profile emh chat`, then type `setup` so EMH can explain the optional integrations and ask for consent for each one.
3. Describe the problem in plain language. EMH begins with safe, read-only investigation and labels what it knows.

EMH starts with safe, read-only investigation. Before changing configuration, installing anything, contacting an external service, or sending data, it shows the exact action and asks for explicit consent. Nothing changes until you approve it.

One thing to know: the checker reads files only, but it runs `hermes --version` to learn your Hermes version. Hermes itself may use that to do its once-a-day update lookup online and refresh a small update cache in your Hermes home. EMH never changes your settings to stop this. For a strictly offline run that writes nothing, add `--no-hermes-exec`.

## What EMH does for you

- **Checks** — From the repository root, run `python skills/emh-triage/scripts/emh_check.py --all-profiles` to check every profile and scan bounded logs for redacted problem patterns. Default output is compact plain English; add `--verbose` for the full table or `--json` for machine-readable findings.
- **Watches** — The optional no-agent nightly watch makes no model call, compares findings with its last snapshot, stays silent when healthy, and shows new, worse, or resolved findings.
- **Learns** — Community help threads are collected weekly, candidate fixes are checked by an agent, and a human reviews them before they become EMH knowledge.
- **Rescues** — An optional rescue USB runs a break-glass collector, compares the current baseline with a saved one, and supports the narrowest approved repair.

## Read a check

From the repository root, run:

```bash
python skills/emh-triage/scripts/emh_check.py --all-profiles
```

The default shows only non-pass findings, groups affected profiles by check, and labels unchecked results as not confirmed healthy. Use `--verbose` for the full per-check table or `--json` for schema-versioned machine output.

```text
EMH Check — 1 fail, 2 warnings, 1 unchecked (42 passed, 6 profiles)
Let's stabilize this first.
FAIL:
- Provider login rejected → Check API keys with hermes auth list.
UNCHECKED (not confirmed healthy):
- Profile roster could not be confirmed → Run hermes profile list.
WARN:
- Provider login expiry (2 profiles) → Refresh expiring tokens; check with hermes auth list.
Details: run again with --verbose | Machine output: --json
```

## Install

```bash
REPO_DIR="$PWD"                                    # where you cloned/downloaded EMH
TEST_HERMES_HOME="$(mktemp -d)"                    # a safe scratch space
HERMES_HOME="$TEST_HERMES_HOME" hermes profile install "$REPO_DIR" --name emh -y
```

> Prefer testing in a disposable Hermes home first. EMH ships no provider keys or credentials — bring your own model setup.

## Use it

```bash
hermes -p emh chat
```

Then just describe the problem like you'd describe symptoms:

> "My Telegram gateway stopped sending messages after I updated."

EMH will run read-only checks, give you a diagnosis with evidence labels, and propose a treatment. **Nothing in your setup is changed until you approve it.**

**First time?** Type `setup` to review the optional agent-based nightly review and weekly update-check. Each is billed per run and needs separate consent; the free no-agent watch is installed separately.

## The free no-agent nightly watch (optional)

- Runs daily at 03:00 only after you install its scripts and create the cron job.
- Makes no model call and compares the current findings with the previous snapshot.
- Shows only new, worse, or resolved `warn`/`fail` findings, and stays silent when healthy or unchanged.
- Writes only its snapshot under `--state-dir` (default: `<HERMES_HOME>/emh/state`).
- `--deliver local` stores output in local cron output and sends no proactive notification. On macOS, keep the scripts on the internal disk; the gateway may not be able to read external volumes.

## Rescue media (optional)

For the bad day when Hermes won't start at all, you can build a **rescue USB**:

- A redacted snapshot of your machine's state (no passwords, no private data).
- A **break-glass collector** — a tiny standalone tool that runs even when Hermes is broken or missing, because it doesn't depend on Hermes at all.
- An **encrypted backup** of your Hermes configuration and data (encrypted with a key *you* keep somewhere safe — never on the USB itself).

When recovery day comes: plug in the USB, run the collector first, compare against the last known-good state, then apply the smallest approved fix — one change at a time, verifying after each.

What it is **not**: a bootable operating-system rescue disk. It rescues Hermes on a host that can still run — which covers the vast majority of real incidents.

Type `setup` and ask for rescue media, or load the rescue-media skill directly.

## How EMH learns

1. Help threads from the Hermes community are collected weekly.
2. Each thread is scored automatically (was the problem real? did the fix work?).
3. A vetting agent reads the best candidates, checks the commands against your installed Hermes, and writes evidence-labeled proposals.
4. Proposals are reviewed by a human before anything becomes official EMH knowledge.
5. When you triage a problem, EMH can consult that community knowledge as leads — clearly marked as proposals, never as gospel.

Optionally, a weekly **update-check** compares your installed EMH against its source and tells you when a new version is available. It only reports — it never updates itself.

## What EMH will never do

- ❌ Repair, restart, update, or delete anything without your explicit approval.
- ❌ Show or ask for your API keys, tokens, or passwords.
- ❌ Send your data anywhere (no telemetry, no uploads).
- ❌ Claim something is fixed when it hasn't been verified.

## Need help?

- Official Hermes documentation: https://hermes-agent.nousresearch.com/docs
- Ask EMH to re-run vitals if a symptom changes.
- If EMH itself fails to launch, keep the error message — that's your diagnostic packet.
