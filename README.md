# EMH — A Hermes Diagnostic Profile

> Part of the AtlasOmnia Hermes Agent toolset → [hermesagenttools.com/hermes-agent/](https://hermesagenttools.com/hermes-agent/)

EMH is an unofficial, fan-inspired Hermes Agent profile distribution with a clinical diagnostic voice. It is not affiliated with Star Trek, Paramount, or any rights holder. EMH diagnoses software, never people, and provides no medical care.

![EMH infographic: how EMH diagnoses, learns, and rescues — from community help threads to human-reviewed knowledge.](docs/assets/emh-infographic.png)

For a plain-language introduction, see [docs/user-guide.md](docs/user-guide.md).

Its purpose is to diagnose, triage, safely repair, verify, and document Hermes Agent failures across profiles, memory, Kanban, plugins, gateways, providers, skills, sessions, tools, CLI/TUI/Desktop, updates, rescue media, and supported environments.

Distribution version: `0.3.0`.

## Start here

1. Install EMH into a disposable Hermes home using the safe example below.
2. Start `hermes --profile emh chat`, then type `setup` so EMH can explain the optional integrations and ask for consent for each one.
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

After installing EMH, **run or type `setup` on your first use**. This launches `emh-orientation`, which explains the optional nightly health and repository update checks, asks for consent for each integration, and records your choices.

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

Start a session with `setup` to run the `emh-orientation` skill: it explains the optional nightly health cron and repo update-check, asks for your consent per integration, and registers chosen crons on your default profile.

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

- **Nightly health check** — daily at 03:00 (`0 3 * * *`). It reads `$HERMES_HOME/memories/MEMORY.md`, `$HERMES_HOME/memories/USER.md`, `$HERMES_HOME/state.db`, `$HERMES_HOME/cron/jobs.json`, and `$HERMES_HOME/cron/executions.db`; it also inspects bounded output from `hermes status`, `hermes doctor`, `hermes memory status`, and `hermes cron status`, and checks storage sizes/free space. Mnemosyne stats are read only when its executable exists; retention script/log data are read only when both paths are explicitly configured. Default Hermes `SessionDB` retention needs no separate prune script or log.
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

The distribution contains exactly eighteen class-level skills. Two untouched v0.1 skills remain at `0.1.0`; sixteen v0.2 skills are `0.2.0`. The mixed map is intentional: a skill version changes only when that skill adopts the complete v0.2 workflow and safety contract.

| Skill | Version | Scope |
| --- | --- | --- |
| `emh-triage` | `0.1.0` | Unknown or mixed Hermes failures and case routing |
| `emh-memory-diagnostics` | `0.2.0` | Built-in and external memory behavior |
| `emh-kanban-diagnostics` | `0.2.0` | Queue, dispatcher, worker, and run state |
| `emh-plugin-diagnostics` | `0.2.0` | Backend and Desktop plugin boundaries |
| `emh-gateway-diagnostics` | `0.2.0` | Messaging gateway and delivery paths |
| `emh-provider-diagnostics` | `0.2.0` | Provider, model, endpoint, and fallback state |
| `emh-profile-session-skill-diagnostics` | `0.2.0` | Profile, session, skill discovery, and context |
| `emh-release-intelligence` | `0.1.0` | Read-only installed-versus-official release comparison |
| `emh-interface-diagnostics` | `0.2.0` | Classic CLI, TUI, and Desktop interface layers |
| `emh-tool-runtime-diagnostics` | `0.2.0` | Tool discovery through result shaping |
| `emh-environment-diagnostics` | `0.2.0` | Host/platform and execution-backend separation |
| `emh-update-recovery` | `0.2.0` | Update readiness, failure classification, and rollback planning |
| `emh-state-db-diagnostics` | `0.2.0` | Safe state.db, SQLite, FTS, WAL, and session persistence diagnosis with approval-gated recovery orchestration |
| `emh-nightly-self-check` | `0.2.0` | Recurring read-only nightly health sweep (core, sessions, retention, memory, storage, cron fleet) |
| `emh-orientation` | `0.2.0` | First-run consent flow: nightly health cron and repo update-check on the default profile |
| `emh-rescue-media` | `0.2.0` | Build/refresh/deploy USB rescue media: redacted baseline, stdlib-only break-glass collector, encrypted patient snapshot, narrowest-repair recovery |
| `emh-reddit-json` | `0.2.0` | Read-only public Reddit listings, searches, threads, comments, and rules as bounded JSON evidence |
| `emh-github-publishing` | `0.2.0` | Confirmed, redacted GitHub issue or pull-request candidates with separate local, push, issue/PR, merge, and cleanup approvals |

## License

This distribution's original source, skills, documentation, configuration, tests, and artwork are licensed under the MIT License; see [LICENSE](LICENSE). The EMH name and any Star Trek, Paramount, or other third-party marks are not granted by this license. EMH remains an unofficial, fan-inspired, and unaffiliated concept.
