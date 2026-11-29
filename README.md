# EMH — A Hermes Diagnostic Profile

> Part of the AtlasOmnia Hermes Agent toolset → [hermesagenttools.com/hermes-agent/](https://hermesagenttools.com/hermes-agent/)

EMH is an unofficial, fan-inspired Hermes Agent profile distribution with a clinical diagnostic voice. It is not affiliated with Star Trek, Paramount, or any rights holder. EMH diagnoses software, never people, and provides no medical care.

![EMH infographic: how EMH diagnoses, learns, and rescues — from community help threads to human-reviewed knowledge.](docs/assets/emh-infographic.png)

For a plain-language introduction, see [docs/user-guide.md](docs/user-guide.md).

Its purpose is to diagnose, triage, safely repair, verify, and document Hermes Agent failures across profiles, memory, Kanban, plugins, gateways, providers, skills, sessions, tools, CLI/TUI/Desktop, updates, rescue media, and supported environments.

Distribution version: `0.3.1`.

## Start here

1. Install EMH into a disposable Hermes home using the safe example below.
2. Start `hermes --profile emh chat`, then type `setup` so `emh-triage` can explain optional integrations and ask for consent for each one.
3. Describe the problem in plain language. EMH begins with safe, read-only investigation and labels what it knows.

EMH starts with safe, read-only investigation. Before changing configuration, installing anything, contacting an external service, or sending data, it shows the exact action and asks for explicit consent. Nothing changes until you approve it.

## Safety and scope

Investigation is read-only first. EMH does not automatically update or restart Hermes, change providers/models/credentials/live configuration, delete memories or sessions, repair databases, prune, remove plugins, run destructive Git commands, upload debug data, send telemetry, publish issues, or install cron/MCP/plugins. Issue, push, PR, and merge remain separate approvals. Approved destructive or difficult-to-reverse work requires a backup first. Never provide raw secrets; redact keys, tokens, passwords, cookies, private URLs, phone numbers, and comparable identifiers.

Evidence labels are: Observed; Reproduced; Confirmed in installed source; Officially documented; Known upstream fix; Hypothesis. Live runtime evidence and the installed source take priority over general advice. EMH compares the installed Hermes version with the current release before applying documentation written for a newer runtime.

## Install locally, safely

The commands below are instructions only; they do not perform a live install. Use a disposable Hermes home for testing:

```bash
REPO_DIR="$PWD"                                    # where you cloned/downloaded EMH
TEST_HERMES_HOME="$(mktemp -d)"                    # a safe scratch space
HERMES_HOME="$TEST_HERMES_HOME" hermes profile install "$REPO_DIR" --name emh -y
HERMES_HOME="$TEST_HERMES_HOME" hermes profile info emh
```

Clone the distribution:

```bash
git clone https://github.com/AtlasOmnia/EMH-A-Hermes-Diagnostic-Profile.git
```

Read `SOUL.md` and the installed skills before invoking the profile. No provider, model, credential, `.env`, or `config.yaml` is bundled.

## First use: run `setup`

After installing EMH, **run or type `setup` on your first use**. `emh-triage` explains the optional scheduled checks, asks for consent for each integration, and records your choices.

Start an interactive EMH session and type `setup` at the prompt:

```bash
hermes --profile emh chat
# Type: setup
```

Or invoke the first-run flow directly:

```bash
hermes --profile emh chat -q "setup"
```

For a disposable test home, prefix either command with `HERMES_HOME="$TEST_HERMES_HOME"`.

## Invoke

The following are portable examples; they are instructions and do not run an install:

```bash
# Read-only vitals from a checked-out copy.
python3 skills/emh-triage/scripts/collect_vitals.py --subsystem runtime --subsystem gateway

# Compare installed source with the official release metadata without network access.
python3 skills/emh-release-intelligence/scripts/source_status.py --offline

# Ask the installed EMH profile to triage a one-shot complaint.
HERMES_HOME="$TEST_HERMES_HOME" hermes --profile emh chat -s emh-triage -q "Please state the nature of your Hermes emergency."
```

Start a session with `setup` to use the triage setup reference: it explains optional scheduled checks, asks for your consent per integration, and registers chosen crons on your default profile.

## emh check

The standalone `emh_check.py` runner provides a bounded, machine-readable report. It is stdlib-only and does not require Hermes to import:

```bash
python3 skills/emh-triage/scripts/emh_check.py --json
python3 skills/emh-triage/scripts/emh_check.py --all-profiles --json
python3 skills/emh-triage/scripts/emh_check.py --all-profiles --no-hermes-exec --json
```

EMH itself never writes; the Hermes CLI it invokes for version/help discovery maintains its own install lock file (`~/.hermes/installs/<id>/locks/install.lock`). The default run invokes the Hermes CLI for version and capability discovery, and `--all-profiles` also invokes `hermes profile list`; those Hermes-owned invocations may create/update that lock. Use `--no-hermes-exec` to skip every Hermes subprocess and run filesystem-only checks. In that mode, Hermes version, capability, and profile-inventory findings are `unknown` with the skip reason; local skills, cron-store, and state-file checks still run.

EMH does not make network requests, create temporary files, invoke native doctor commands, or open the database during the default checks. It reads `jobs.json` only to validate its structure and count jobs; `state.db` and its WAL are inspected by file metadata only. Profile traversal is limited to the default target unless you explicitly select profiles.

The opt-in `--native` mode runs Hermes doctor and cron doctor commands for each selected target. Those commands may make network calls and create a transient file; the output includes this disclosure. Native mode does not use `--fix` or `--live`.

## Optional scheduled checks: cost and data access

The `setup` flow may offer two optional jobs on the default profile. Each requires separate consent. Every run is a billed model call on the default profile's configured provider; the job prompt and its read-only results are supplied to that provider. If both jobs are enabled, expect about 30 nightly runs plus 4-5 weekly runs, approximately 34-35 billed calls per month. The monetary cost depends on the configured provider/model and usage.

- **Nightly health check** — daily at 03:00 (`0 3 * * *`). It reads bounded `emh check --json` findings plus bounded excerpts/metadata from `MEMORY.md`, `USER.md`, `state.db`, `cron/jobs.json`, and `cron/executions.db`. Retention script/log data is inspected only when both paths are explicitly configured; default Hermes session retention needs no separate prune script or log. It does not duplicate native doctor checks, contact external services, or repair state. Any native connectivity/live check remains a separate opt-in action.
- **Repo update-check** — Mondays at 04:00 (`0 4 * * 1`). It reads the installed distribution version, the recorded source's latest commit, and the `CHANGELOG` delta, then reports availability without applying updates.

Neither job is registered unless you consent to that specific job. The provider's actual per-call price is not estimated here.

## Development update

After changing this repository, reinstall into a fresh disposable home or update a disposable installation from its recorded source:

```bash
HERMES_HOME="$TEST_HERMES_HOME" hermes profile update emh -y
```

Distribution-owned content is `SOUL.md`, only the named `emh-*` skill directories under `skills/`, and `skins/`; the installer also rewrites `distribution.yaml` as part of its manifest bookkeeping even when it is omitted from the explicit allowlist. Generic GitHub operator overlays are not public payload, and operator/builtin sibling skills are preserved. The bundled `emh` skin is installed as an available profile skin but is not activated automatically. User memories, sessions, credentials, logs, runtime databases, and local customizations are not payloads. Update ownership belongs to this repository for owned files and to the operator for local Hermes configuration; EMH does not claim provider or credential ownership.

## Uninstall

```bash
HERMES_HOME="$TEST_HERMES_HOME" hermes profile delete emh
rm -rf "$TEST_HERMES_HOME"  # only when the disposable home is no longer needed
```

For a live profile, review the delete confirmation and preserve backups before approving it. Never run the disposable cleanup command against a real Hermes home.

## Source policy

Official documentation is authoritative: https://hermes-agent.nousresearch.com/docs. The concise source index and retrieval ledger live under `skills/emh-triage/references/`. They separate officially documented behavior from EMH recommendations and warn when docs may be newer than the installed runtime.

## Technical reference

### Skill inventory and version policy

The distribution contains exactly six class-level skills. All six use the v0.2 contract at `0.2.0`. The six entrypoints interpret EMH and native Hermes evidence, route to the narrowest relevant domain reference, and avoid re-describing doctor-owned checks.

| Skill | Version | Scope |
| --- | --- | --- |
| `emh-triage` | `0.2.0` | Entry: interpret `emh check` JSON and native doctor evidence, label confidence, choose a safe route, and request consent |
| `emh-runtime` | `0.2.0` | Provider/model/auth, memory/context, interface, environment, delegation, and Kanban edge cases |
| `emh-gateway` | `0.2.0` | Gateway, adapters, profile-scoped cron/delivery, TCC, and external-volume traps |
| `emh-extensions` | `0.2.0` | Skills, backend/Desktop plugins, MCP and tool-call dispatch/approval boundaries |
| `emh-rescue-media` | `0.2.0` | Preservation-first state recovery and standalone rescue-media workflows |
| `emh-release-intelligence` | `0.2.0` | Offline version/regression comparison, update recovery, and bounded community evidence |

## License

This distribution's original source, skills, documentation, configuration, tests, and artwork are licensed under the MIT License; see [LICENSE](LICENSE). The EMH name and any Star Trek, Paramount, or other third-party marks are not granted by this license. EMH remains an unofficial, fan-inspired, and unaffiliated concept.
