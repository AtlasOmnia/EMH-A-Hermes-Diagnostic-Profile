#!/usr/bin/env python3
"""EMH deterministic, read-only check runner; stdlib only."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# The standalone checker must not create bytecode cache files when importing the shared redactor.
sys.dont_write_bytecode = True

from emh_redact import local_host_identifiers, redact
from emh_logscan import _load_signatures, scan_logs

EMH_VERSION = "0.5.0"
MAX_CAPTURE_BYTES = 64 * 1024
OUTPUT_MARKER = b"\n[OUTPUT TRUNCATED]"
COMMAND_TIMEOUT_SECONDS = 15
PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
PROFILE_IDENTITY_MARKERS = ("config.yaml", ".env", "SOUL.md", "profile.yaml", "auth.json", "state.db")
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
VERSION_PATTERN = re.compile(
    r"(?i)\b(?:Hermes(?:\s+Agent)?\s+)?v?([0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?)"
)
STATUS_NAMES = ("pass", "warn", "fail", "unsupported", "unknown")
SEVERITIES = ("info", "low", "medium", "high", "critical")
CHECK_IDS = (
    "hermes.executable",
    "hermes.update_available",
    "hermes.capabilities",
    "profiles.inventory",
    "profiles.config_drift",
    "skills.links",
    "skills.link_farm",
    "gateway.external_volume_paths",
    "cron.store_readable",
    "cron.job_health",
    "mcp.servers",
    "memory.provider_ready",
    "memory.builtin_capacity",
    "plugins.disabled_by_update",
    "auth.expiry",
    "state.db.presence",
    "state.db.wal",
    "logs.signatures",
)
BASE_CAPABILITIES = ("profile list",)
NATIVE_CAPABILITIES = ("doctor", "cron doctor")
MAX_HUMAN_LINES = 15
_LOG_SIGNATURE_ACTIONS: Optional[Dict[str, str]] = None

PLAIN_CHECK_NAMES = {
    "hermes.executable": "Hermes CLI",
    "hermes.update_available": "Hermes update available",
    "hermes.capabilities": "Hermes CLI commands",
    "profiles.inventory": "Profile roster",
    "profiles.config_drift": "Profile settings differ",
    "profiles.delete_incomplete": "Incomplete profile deletion",
    "profiles.shared_push_credential": "Shared push credentials",
    "skills.links": "Skill links",
    "skills.link_farm": "Linked skills on external storage",
    "gateway.external_volume_paths": "Gateway or cron paths outside internal storage",
    "cron.store_readable": "Scheduled-job file",
    "cron.job_health": "Scheduled job health",
    "mcp.servers": "MCP server commands",
    "memory.provider_ready": "Memory provider not installed",
    "memory.builtin_capacity": "Built-in memory is full",
    "plugins.disabled_by_update": "Plugin turned off by an update",
    "auth.expiry": "Provider login expiry",
    "state.db.presence": "State database file",
    "state.db.wal": "State database growth",
    "logs.scan": "Log scan coverage",
    "logs.signatures": "Log findings",
    "native.doctor": "Native doctor",
    "native.cron.doctor": "Native cron doctor",
    "runner.error": "Check runner",
}

CHECK_ACTIONS = {
    "hermes.executable": "Check that Hermes is installed and on PATH.",
    "hermes.update_available": "Back up first, then update: hermes update --backup.",
    "hermes.capabilities": "Check the installed Hermes version and supported commands.",
    "profiles.inventory": "Run hermes profile list.",
    "profiles.config_drift": "Review the differences; align settings only if unintended.",
    "profiles.delete_incomplete": "Review the profile before considering cleanup.",
    "profiles.shared_push_credential": "Use separate push credentials if the sharing is unintended.",
    "skills.links": "Review the affected skills directory and link targets.",
    "skills.link_farm": "Move shared skills to internal storage.",
    "gateway.external_volume_paths": "Move paths to internal storage or grant Full Disk Access.",
    "cron.store_readable": "Inspect with hermes cron doctor.",
    "cron.job_health": "Inspect with hermes cron doctor.",
    "mcp.servers": "Review configured server commands; endpoints were not contacted.",
    "memory.provider_ready": "Install or reselect it: hermes memory setup.",
    "memory.builtin_capacity": "Trim or consolidate old entries.",
    "plugins.disabled_by_update": "Re-enable with hermes plugins enable <name>.",
    "auth.expiry": "Refresh expiring tokens; check with hermes auth list.",
    "state.db.presence": "Confirm the selected Hermes home and database path.",
    "state.db.wal": "Back up before considering database cleanup.",
    "logs.scan": "Narrow the scan with --profile.",
    "runner.error": "Retry with a narrower read-only scope.",
}

# Problem-shaped titles read badly as "X could not be confirmed"; use neutral names.
PLAIN_UNKNOWN_NAMES = {
    "memory.provider_ready": "Memory provider",
    "memory.builtin_capacity": "Built-in memory size",
    "plugins.disabled_by_update": "Plugin update state",
    "hermes.update_available": "Hermes update status",
}
UNKNOWN_CHECK_ACTIONS = {
    "memory.provider_ready": "Confirm with hermes memory status.",
    "hermes.update_available": "Check with hermes --version.",
}

HEALTHY_PERSONA_LINES = (
    "All vitals normal. I'll be in sickbay if you invent a new crisis.",
    "Nothing broken. Almost disappointing.",
)
WARN_PERSONA_LINES = (
    "Minor flare-up, nothing fatal.",
    "Nothing terminal, just a few loose bandages.",
)
UNKNOWN_PERSONA_LINES = (
    "Some vitals are off-screen; I don't guess.",
    "Incomplete chart—narrow the check before calling it healthy.",
)
SERIOUS_PERSONA_LINES = (
    "Let's stabilize this first.",
    "Priority one: this needs attention.",
)


class RunnerError(Exception):
    """Expected failure of a bounded runner operation."""


class CommandResult:
    def __init__(self, output: str, returncode: Optional[int], timed_out: bool, truncated: bool):
        self.output = output
        self.returncode = returncode
        self.timed_out = timed_out
        self.truncated = truncated


def _command_argv(executable: Path, arguments: Sequence[str]):
    """Build a shell-free command vector or raw cmd.exe command line for batch launchers."""
    path = str(executable)
    if os.name == "nt" and executable.suffix.lower() in (".cmd", ".bat"):
        unsafe = set('%!?^&|<>"\r\n')
        if any(any(char in unsafe for char in value) for value in (path, *arguments)):
            raise RunnerError("unsafe batch-launcher argument")
        if any(not value or any(char.isspace() for char in value) for value in arguments):
            raise RunnerError("unsafe batch-launcher argument")
        comspec = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
        if any(char in unsafe for char in comspec):
            raise RunnerError("unsafe command processor path")
        command_line = subprocess.list2cmdline([path, *arguments])
        command_line = "set PYTHONIOENCODING=utf-8&&set PYTHONUTF8=1&&" + command_line
        return [comspec, "/d", "/s", "/c", command_line]
    return [path, *arguments]


def _find_hermes(explicit: Optional[str] = None) -> Optional[Path]:
    """Resolve an explicit executable or search platform launchers on PATH."""
    if explicit:
        candidate = Path(explicit).expanduser()
        return candidate if candidate.is_file() else None
    candidates = ("hermes", "hermes.exe", "hermes.cmd", "hermes.bat") if os.name == "nt" else ("hermes",)
    for candidate_name in candidates:
        found = shutil.which(candidate_name)
        if found:
            return Path(found)
    return None


def run_bounded(executable: Path, arguments: Sequence[str], *, timeout: int = COMMAND_TIMEOUT_SECONDS,
                env: Optional[Dict[str, str]] = None) -> CommandResult:
    """Run one fixed argument vector with a time and 64-KiB captured-output bound."""
    command = _command_argv(executable, arguments)
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            shell=False,
            bufsize=0,
            env=child_env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return CommandResult(type(exc).__name__, None, False, False)

    captured = bytearray()
    state = {"truncated": False}

    def collect():
        stream = process.stdout
        if stream is None:
            return
        while True:
            remaining = MAX_CAPTURE_BYTES - len(OUTPUT_MARKER) - len(captured)
            chunk = stream.read(min(4096, remaining + 1))
            if not chunk:
                return
            if len(chunk) > remaining:
                captured.extend(chunk[:remaining])
                state["truncated"] = True
                try:
                    process.kill()
                except OSError:
                    pass
                return
            captured.extend(chunk)

    reader = threading.Thread(target=collect, daemon=True)
    reader.start()
    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            process.kill()
        except OSError:
            pass
        process.wait()
    reader.join(timeout=2)
    if reader.is_alive():
        try:
            process.kill()
        except OSError:
            pass
        reader.join(timeout=1)
    if process.stdout is not None and not reader.is_alive():
        process.stdout.close()

    if state["truncated"]:
        captured.extend(OUTPUT_MARKER)
    output = captured.decode("utf-8", errors="replace").strip()
    return CommandResult(output, process.returncode, timed_out, state["truncated"])


def _update_state(text: Optional[str]) -> str:
    """Classify Hermes' own update line (same phrases as release-intelligence source_status.py)."""
    if not text:
        return "unknown"
    if re.search(r"^Update available:", text, re.MULTILINE):
        return "available"
    if re.search(r"^Up to date\b", text, re.MULTILINE | re.IGNORECASE):
        return "current"
    return "unknown"


def _parse_version(text: str) -> Optional[str]:
    match = VERSION_PATTERN.search(text or "")
    return match.group(1) if match else None


def _parse_commands(help_text: str) -> set:
    """Extract argparse subcommand names from usage groups and help rows."""
    commands = set()
    for group in re.findall(r"\{([^{}]+)\}", help_text or ""):
        for value in group.split(","):
            candidate = value.strip().split()[0] if value.strip() else ""
            if candidate and not candidate.startswith("-") and candidate != "...":
                commands.add(candidate)
    for line in (help_text or "").splitlines():
        match = re.match(r"^\s{2,}([A-Za-z0-9][A-Za-z0-9_-]*)\s{2,}\S", line)
        if match:
            commands.add(match.group(1))
    return commands


def _capability(executable: Path, path: str, cache: Dict[Tuple[str, ...], CommandResult],
                root_help: Optional[str]) -> Tuple[str, Optional[str]]:
    """Return pass/unsupported/unknown using only cached, recursively scoped --help probes."""
    parts = tuple(path.split())
    help_text = root_help
    prefix = tuple()
    if help_text is None:
        return "unknown", None
    for part in parts:
        if part not in _parse_commands(help_text):
            return "unsupported", None
        prefix += (part,)
        key = prefix + ("--help",)
        result = cache.get(key)
        if result is None:
            result = run_bounded(executable, key)
            cache[key] = result
        if result.timed_out or result.returncode != 0 or not result.output:
            return "unknown", None
        help_text = result.output
    return "pass", " ".join(parts)


def _root_for_environment() -> Path:
    raw = os.environ.get("HERMES_HOME", "").strip()
    home = Path(raw).expanduser() if raw else Path.home() / ".hermes"
    if home.parent.name.lower() == "profiles":
        return home.parent.parent
    return home


def _current_profile(root: Path) -> str:
    raw_home = os.environ.get("HERMES_HOME", "").strip()
    if raw_home:
        home = Path(raw_home).expanduser()
        if home.parent.name.lower() == "profiles" and PROFILE_ID_PATTERN.fullmatch(home.name):
            return home.name
    explicit = os.environ.get("HERMES_PROFILE", "").strip()
    if explicit and PROFILE_ID_PATTERN.fullmatch(explicit):
        return explicit
    active = root / "active_profile"
    try:
        name = active.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        name = ""
    return name if name and PROFILE_ID_PATTERN.fullmatch(name) else "default"


def _profile_names(root: Path, args: argparse.Namespace) -> List[str]:
    if args.profile:
        names = []
        for name in args.profile:
            if not PROFILE_ID_PATTERN.fullmatch(name):
                raise RunnerError("invalid profile identifier")
            if name not in names:
                names.append(name)
        return names
    if args.all_profiles:
        names = ["default"]
        profiles = root / "profiles"
        if profiles.is_symlink():
            raise RunnerError("profile root is a symlink")
        try:
            for entry in profiles.iterdir():
                if (not entry.name.startswith(".") and PROFILE_ID_PATTERN.fullmatch(entry.name)
                        and not entry.is_symlink() and entry.is_dir()
                        and _has_profile_identity(entry)):
                    names.append(entry.name)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise RunnerError("profile directories could not be read") from exc
        return ["default"] + sorted(set(names) - {"default"}, key=str.casefold)
    return [_current_profile(root)]


def _has_profile_identity(home: Path) -> bool:
    for name in PROFILE_IDENTITY_MARKERS:
        marker = home / name
        if marker.is_file() or marker.is_symlink():
            return True
    return False


def _profile_home(root: Path, name: str) -> Path:
    return root if name == "default" else root / "profiles" / name


def _private_identifiers(root: Path, names: Sequence[str], show_names: bool) -> List[Tuple[str, str]]:
    identifiers = []
    user_home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home())
    username = Path(user_home).name
    if username:
        identifiers.append((username, "[REDACTED_IDENTIFIER]"))
    if not show_names:
        for name in names:
            if name:
                identifiers.append((name, "[REDACTED_PROFILE]"))
        try:
            profiles = root / "profiles"
            identifiers.extend((entry.name, "[REDACTED_PROFILE]") for entry in profiles.iterdir()
                               if not entry.name.startswith("."))
        except OSError:
            pass
    return identifiers


def _safe_text(value: object, private_ids: Sequence[Tuple[str, str]], hosts: Sequence[str],
               limit: int = 4096) -> str:
    cleaned = redact(value, private_ids, hosts)
    encoded = cleaned.encode("utf-8", errors="replace")
    if len(encoded) <= limit:
        return cleaned
    return encoded[:limit].decode("utf-8", errors="ignore") + " [TRUNCATED]"


def _command_display(arguments: Sequence[str], private_ids: Sequence[Tuple[str, str]],
                     hosts: Sequence[str]) -> List[str]:
    return [_safe_text(item, private_ids, hosts, 512) for item in ("hermes", *arguments)]


def _finding(check_id: str, profile: Optional[str], status: str, severity: str, title: str,
             evidence: str, command: Sequence[str], private_ids: Sequence[Tuple[str, str]],
             hosts: Sequence[str], source: str = "emh") -> Dict[str, object]:
    return {
        "id": check_id,
        "profile": profile,
        "status": status,
        "severity": severity,
        "title": str(title),
        "evidence": _safe_text(evidence, private_ids, hosts),
        "provenance": {
            "source": source,
            "command": _command_display(command, private_ids, hosts),
        },
        "fix_plan": None,
    }


def _summary(findings: Sequence[Dict[str, object]]) -> Dict[str, Dict[str, int]]:
    counts = {name: 0 for name in STATUS_NAMES}
    for finding in findings:
        counts[str(finding["status"])] += 1
    return {"counts": counts}


def _list_profile_names(output: str) -> Tuple[set, int, List[str], List[str]]:
    """Parse profile ids and status columns from Hermes profile-list output."""
    names = set()
    orphan_count = 0
    incomplete = set()
    shared_warnings = []
    display_ids = {}
    header = None
    for raw_line in output.splitlines():
        line = _ANSI_ESCAPE.sub("", raw_line).strip()
        if not line or line.startswith("[OUTPUT TRUNCATED]"):
            continue
        if line.startswith("⚠"):
            warning = re.match(
                r"^⚠\s*Profile\s+['\"](?P<name>[^'\"]+)['\"]\s+shares its push credential with default\b",
                line,
                re.IGNORECASE,
            )
            if warning:
                shared_warnings.append(warning.group("name"))
            continue
        deletion = re.match(
            r"(?i)^Deletion of profile\s+['\"](?P<name>[^'\"]+)['\"]\s+did not finish\b",
            line,
        )
        if deletion:
            profile_name = deletion.group("name")
            if PROFILE_ID_PATTERN.fullmatch(profile_name):
                names.add(profile_name)
                incomplete.add(profile_name)
            continue

        columns = re.split(r"\s{2,}", line)
        lowered = [column.strip().casefold() for column in columns]
        if "profile" in lowered and "gateway" in lowered and "alias" in lowered:
            header = {name: lowered.index(name) for name in ("profile", "gateway", "alias")}
            continue
        if header is None or all(not column.strip("─- | ") for column in columns):
            continue
        if header["profile"] >= len(columns):
            continue

        profile_cell = columns[header["profile"]].strip()
        profile_cell = re.sub(r"^[^\w]+", "", profile_cell)
        profile_id_match = re.search(r"\(([A-Za-z0-9][A-Za-z0-9_-]{0,63})\)", profile_cell)
        if profile_id_match:
            profile_name = profile_id_match.group(1)
            display_name = profile_cell[:profile_id_match.start()].strip()
            if display_name:
                display_ids[display_name.casefold()] = profile_name
        else:
            profile_name = profile_cell.split()[0].strip("*:[]()") if profile_cell else ""
        if not PROFILE_ID_PATTERN.fullmatch(profile_name):
            continue
        names.add(profile_name)
        gateway = (columns[header["gateway"]].strip().casefold()
                   if header["gateway"] < len(columns) else "")
        alias = (columns[header["alias"]].strip().casefold()
                 if header["alias"] < len(columns) else "")
        if re.search(r"\bdelete\s+incomplete\b", line, re.IGNORECASE):
            incomplete.add(profile_name)
        if (gateway == "orphan alias" or alias == "orphan alias"
                or re.search(r"\borphan\s+alias\b", line, re.IGNORECASE)):
            orphan_count += 1

    shared = set()
    for warning_name in shared_warnings:
        resolved = display_ids.get(warning_name.casefold(), warning_name)
        if PROFILE_ID_PATTERN.fullmatch(resolved):
            shared.add(resolved)
    return names, orphan_count, sorted(incomplete, key=str.casefold), sorted(shared, key=str.casefold)


def _profile_directories(root: Path) -> Tuple[set, bool, int]:
    names = {"default"} if root.is_dir() else set()
    profiles = root / "profiles"
    if profiles.is_symlink():
        return names, False, 0
    ignored_directories = 0
    try:
        for entry in profiles.iterdir():
            if entry.name.startswith(".") or not entry.is_dir():
                continue
            is_profile = (
                entry.name != "default"
                and bool(PROFILE_ID_PATTERN.fullmatch(entry.name))
                and _has_profile_identity(entry)
                and not (profiles / ".deleted" / entry.name).exists()
            )
            if is_profile:
                names.add(entry.name)
            else:
                ignored_directories += 1
    except FileNotFoundError:
        pass
    except OSError:
        return names, False, ignored_directories
    return names, True, ignored_directories


def _check_profile_inventory(root: Path, executable: Optional[Path],
                             capability: Tuple[str, Optional[str]],
                             private_ids: Sequence[Tuple[str, str]], hosts: Sequence[str],
                             profile_ids: Dict[str, str], show_profile_names: bool) -> List[Dict[str, object]]:
    command = ("profile", "list")
    if capability[0] == "unsupported":
        return [_finding("profiles.inventory", None, "unsupported", "info", "Profile inventory",
                         "Hermes profile list is unsupported; roster comparison was not run.",
                         command, private_ids, hosts)]
    if capability[0] != "pass" or executable is None:
        return [_finding("profiles.inventory", None, "unknown", "medium", "Profile inventory",
                         "Hermes profile list help could not be verified; roster comparison was not run.",
                         command, private_ids, hosts)]
    env = dict(os.environ)
    env["HERMES_HOME"] = str(root)
    result = run_bounded(executable, command, env=env)
    if result.timed_out or result.returncode != 0:
        return [_finding("profiles.inventory", None, "unknown", "medium", "Profile inventory",
                         "Hermes profile list did not complete successfully.", command, private_ids, hosts)]
    reported, orphan_count, incomplete_profiles, shared_profiles = _list_profile_names(result.output)
    if not reported:
        return [_finding("profiles.inventory", None, "unknown", "medium", "Profile inventory",
                         "Hermes profile list returned no parseable profile roster.", command, private_ids, hosts)]
    local, complete, ignored_directories = _profile_directories(root)
    if not complete:
        return [_finding("profiles.inventory", None, "unknown", "medium", "Profile inventory",
                         "Filesystem profile directories could not be enumerated safely.",
                         command, private_ids, hosts)]
    missing_from_hermes = len(local - reported)
    missing_on_disk_names = reported - local
    incomplete_not_on_disk = len(missing_on_disk_names & set(incomplete_profiles))
    missing_on_disk = len(missing_on_disk_names - set(incomplete_profiles))
    status = "pass" if not (missing_from_hermes or missing_on_disk or orphan_count) else "fail"
    evidence = (
        "Filesystem profiles: {}; Hermes reported: {}; missing from Hermes: {}; "
        "missing on disk: {}; incomplete deletions absent from disk: {}; orphan alias count: {}; "
        "non-profile directories ignored: {}."
    ).format(len(local), len(reported), missing_from_hermes, missing_on_disk,
             incomplete_not_on_disk, orphan_count, ignored_directories)
    findings = [_finding("profiles.inventory", None, status, "info" if status == "pass" else "medium",
                         "Profile inventory", evidence, command, private_ids, hosts)]

    all_profile_ids = dict(profile_ids)
    for profile_name in sorted(reported, key=str.casefold):
        if profile_name not in all_profile_ids:
            all_profile_ids[profile_name] = (
                profile_name if show_profile_names else "profile-{}".format(len(all_profile_ids) + 1)
            )

    for profile_name in incomplete_profiles:
        opaque_id = all_profile_ids.get(profile_name, profile_name if show_profile_names else "profile-unknown")
        finding = _finding(
            "profiles.delete_incomplete", opaque_id, "warn", "medium", "Profile deletion incomplete",
            "Hermes reports an incomplete deletion for profile {}.".format(opaque_id),
            ("profile", "delete", "<profile>"), private_ids, hosts,
        )
        finding["fix_plan"] = {
            "summary": "Finish deletion with hermes profile delete, or keep the profile by renaming it with hermes profile rename.",
            "commands": ["hermes profile delete <profile>", "hermes profile rename <profile> <new-name>"],
            "requires_approval": True,
            "reversible": False,
        }
        findings.append(finding)

    if shared_profiles:
        opaque_ids = [all_profile_ids.get(name, name if show_profile_names else "profile-unknown")
                      for name in shared_profiles]
        findings.append(_finding(
            "profiles.shared_push_credential", None, "warn", "medium", "Shared push credential",
            "Profiles sharing a push credential with default: {}; profile ids: {}. Never print credential tokens.".format(
                len(opaque_ids), ", ".join(opaque_ids)
            ),
            command, private_ids, hosts,
        ))
    return findings


def _is_readable_mode(info) -> bool:
    return bool(info.st_mode & 0o444)


def _check_skill_links(home: Path, profile_id: str, private_ids: Sequence[Tuple[str, str]],
                       hosts: Sequence[str]) -> Dict[str, object]:
    root = home / "skills"
    command = ("stat", "skills")
    try:
        root.lstat()
    except FileNotFoundError:
        return _finding("skills.links", profile_id, "pass", "info", "Skill links",
                        "Skills directory absent; dangling symlinks: 0; unreadable SKILL.md: 0.",
                        command, private_ids, hosts)
    except OSError:
        return _finding("skills.links", profile_id, "unknown", "medium", "Skill links",
                        "Skills directory metadata could not be read.", command, private_ids, hosts)
    if root.is_symlink():
        if not root.exists():
            return _finding("skills.links", profile_id, "fail", "medium", "Skill links",
                            "Skills directory is a dangling symlink.", command, private_ids, hosts)
        return _finding("skills.links", profile_id, "unknown", "medium", "Skill links",
                        "Skills directory is a symlink; target was not traversed.", command, private_ids, hosts)
    if not root.is_dir():
        return _finding("skills.links", profile_id, "unknown", "medium", "Skill links",
                        "Skills path is not a directory.", command, private_ids, hosts)

    dangling = 0
    unreadable = 0
    entries_seen = 0
    unreadable_scan = False
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            entries = list(directory.iterdir())
        except OSError:
            unreadable_scan = True
            continue
        for entry in entries:
            entries_seen += 1
            if entries_seen > 10000:
                unreadable_scan = True
                pending.clear()
                break
            try:
                info = entry.lstat()
                if entry.is_symlink():
                    if not entry.exists():
                        dangling += 1
                    continue
                if entry.is_dir():
                    pending.append(entry)
                    continue
                if entry.name == "SKILL.md":
                    if not info.st_mode & 0o444 or not os.access(str(entry), os.R_OK):
                        unreadable += 1
            except OSError:
                unreadable_scan = True

    if dangling or unreadable:
        status, severity = "fail", "medium"
    elif unreadable_scan:
        status, severity = "unknown", "medium"
    else:
        status, severity = "pass", "info"
    evidence = "Inspected {} skill entries; dangling symlinks: {}; unreadable SKILL.md: {}.".format(
        entries_seen, dangling, unreadable
    )
    if unreadable_scan:
        evidence += " Some directory metadata could not be read."
    return _finding("skills.links", profile_id, status, severity, "Skill links", evidence,
                    command, private_ids, hosts)


def _check_cron_store(home: Path, profile_id: str, private_ids: Sequence[Tuple[str, str]],
                      hosts: Sequence[str]) -> Dict[str, object]:
    path = home / "cron" / "jobs.json"
    command = ("stat", "cron/jobs.json")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return _finding("cron.store_readable", profile_id, "pass", "info", "Cron store",
                        "Cron store absent; job count: 0.", command, private_ids, hosts)
    except OSError:
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "Cron store metadata could not be read.", command, private_ids, hosts)
    if path.is_symlink() or not path.is_file():
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "Cron store is not a regular file.", command, private_ids, hosts)
    if not _is_readable_mode(info):
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "Cron store is not readable by mode metadata.", command, private_ids, hosts)
    if info.st_size > 1024 * 1024:
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "Cron store exceeds the 1-MiB read bound.", command, private_ids, hosts)
    try:
        with path.open("rb") as handle:
            raw = handle.read(1024 * 1024 + 1)
    except OSError:
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "Cron store could not be read.", command, private_ids, hosts)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        return _finding("cron.store_readable", profile_id, "fail", "medium", "Cron store",
                        "jobs.json contains invalid JSON.", command, private_ids, hosts)
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, (dict, list)):
        return _finding("cron.store_readable", profile_id, "unknown", "medium", "Cron store",
                        "jobs.json parsed but its jobs collection has an unsupported shape.",
                        command, private_ids, hosts)
    return _finding("cron.store_readable", profile_id, "pass", "info", "Cron store",
                    "jobs.json parsed; job count: {}.".format(len(jobs)), command, private_ids, hosts)


def _strip_yaml_comment(text: str) -> str:
    quote = ""
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "#" and (index == 0 or text[index - 1].isspace()):
            return text[:index].rstrip()
    return text.rstrip()


def _yaml_inline_parts(text: str) -> List[str]:
    parts, start, quote, escaped, depth = [], 0, "", False, 0
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return parts


def _yaml_scalar(raw: str):
    value = _strip_yaml_comment(raw).strip()
    if not value:
        return None
    if value[0] in "!&*|>":
        raise ValueError("unsupported YAML scalar")
    if value.startswith("[") and value.endswith("]"):
        body = value[1:-1].strip()
        return [] if not body else [_yaml_scalar(part) for part in _yaml_inline_parts(body)]
    if value.startswith("{") and value.endswith("}"):
        mapping = {}
        body = value[1:-1].strip()
        if not body:
            return mapping
        for part in _yaml_inline_parts(body):
            key, separator, item = part.partition(":")
            if not separator:
                raise ValueError("unsupported inline YAML mapping")
            mapping[str(_yaml_scalar(key))] = _yaml_scalar(item)
        return mapping
    if value[0] == '"':
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, (str, int, float, bool)) or decoded is None else value
        except ValueError:
            raise ValueError("invalid quoted YAML scalar")
    if value[0] == "'" and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    lowered = value.casefold()
    if lowered in ("null", "~"):
        return None
    if lowered in ("true", "false"):
        return lowered == "true"
    if re.fullmatch(r"[-+]?[0-9]+", value):
        try:
            return int(value)
        except ValueError:
            pass
    return value



CONFIG_DRIFT_PATHS = {
    "model provider": ("model", "provider"),
    "selected model": ("model", "default"),
    "enabled toolsets": ("toolsets", "enabled"),
    "terminal backend": ("terminal", "backend"),
    "memory provider": ("memory", "provider"),
    "approval mode": ("approvals", "mode"),
    "delegation model": ("delegation", "model"),
}


MCP_CONFIG_FIELDS = frozenset(("command", "url", "type", "transport"))
MAX_SCOPED_CONFIG_LINES = 131072


def _read_config_text(home: Path) -> Optional[str]:
    path = home / "config.yaml"
    try:
        info = path.lstat()
        if path.is_symlink() or not path.is_file() or info.st_size > 256 * 1024:
            return None
        with path.open("rb") as handle:
            raw = handle.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            return None
        return raw.decode("utf-8-sig")
    except (OSError, UnicodeError, ValueError):
        return None


def _scoped_yaml_lines(text: str):
    lines = []
    for raw in text.splitlines():
        leading = raw[:len(raw) - len(raw.lstrip(" \t"))]
        content = _strip_yaml_comment(raw).strip()
        if not content or content in ("---", "..."):
            continue
        lines.append((len(leading), content, "\t" in leading))
        if len(lines) > MAX_SCOPED_CONFIG_LINES:
            raise ValueError("config line bound exceeded")
    return lines


def _yaml_key(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("empty YAML mapping key")
    if value.startswith('"'):
        parsed = json.loads(value)
        if not isinstance(parsed, str):
            raise ValueError("YAML mapping key is not text")
        return parsed
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise ValueError("invalid quoted YAML mapping key")
        return value[1:-1].replace("''", "'")
    return value


def _yaml_mapping_entry(content: str):
    quote = ""
    escaped = False
    stack = []
    expected = {"[": "]", "{": "}"}
    for index, char in enumerate(content):
        if escaped:
            escaped = False
            continue
        if quote == '"' and char == "\\":
            escaped = True
            continue
        if quote == "'":
            if char == "'":
                if index + 1 < len(content) and content[index + 1] == "'":
                    continue
                quote = ""
            continue
        if quote == '"':
            if char == '"':
                quote = ""
            continue
        if char in ("'", '"'):
            quote = char
        elif char in expected:
            stack.append(expected[char])
        elif char in ("]", "}"):
            if not stack or stack.pop() != char:
                raise ValueError("unbalanced YAML flow collection")
        elif char == ":" and not stack and (index + 1 == len(content) or content[index + 1].isspace()):
            return _yaml_key(content[:index]), content[index + 1:].strip()
    if quote or stack:
        raise ValueError("unterminated YAML mapping entry")
    return None


def _yaml_flow_parts(text: str) -> List[str]:
    parts, start, quote, escaped, stack = [], 0, "", False, []
    expected = {"[": "]", "{": "}"}
    index = 0
    while index < len(text):
        char = text[index]
        if escaped:
            escaped = False
        elif quote == '"' and char == "\\":
            escaped = True
        elif quote == "'":
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    index += 1
                else:
                    quote = ""
        elif quote == '"':
            if char == '"':
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char in expected:
            stack.append(expected[char])
        elif char in ("]", "}"):
            if not stack or stack.pop() != char:
                raise ValueError("unbalanced YAML flow collection")
        elif char == "," and not stack:
            parts.append(text[start:index].strip())
            start = index + 1
        index += 1
    if quote or stack:
        raise ValueError("unterminated YAML flow collection")
    parts.append(text[start:].strip())
    return parts


def _yaml_value_anchor(raw: str):
    value = raw.strip()
    if not value.startswith("&"):
        return None, value
    match = re.match(r"^&([A-Za-z0-9_-]+)(?:[ ]+(.*))?$", value, re.DOTALL)
    if not match:
        raise ValueError("invalid YAML anchor")
    return match.group(1), (match.group(2) or "").strip()


def _yaml_target_scalar(raw: str, anchors):
    value = _strip_yaml_comment(raw).strip()
    if not value:
        return None
    anchor, value = _yaml_value_anchor(value)
    if not value:
        raise ValueError("YAML anchor has no inline value")
    alias = re.fullmatch(r"\*([A-Za-z0-9_-]+)", value)
    if alias:
        if alias.group(1) not in anchors:
            raise ValueError("unresolved YAML alias")
        parsed = anchors[alias.group(1)]
    elif value.startswith("["):
        if not value.endswith("]"):
            raise ValueError("invalid YAML sequence")
        body = value[1:-1].strip()
        parsed = [] if not body else [_yaml_target_scalar(part, anchors) for part in _yaml_flow_parts(body)]
    elif value.startswith("{"):
        if not value.endswith("}"):
            raise ValueError("invalid YAML mapping")
        body = value[1:-1].strip()
        parsed = {}
        if body:
            for part in _yaml_flow_parts(body):
                pair = _yaml_mapping_entry(part)
                if pair is None:
                    raise ValueError("invalid YAML flow mapping entry")
                key, item = pair
                if key in parsed:
                    raise ValueError("duplicate YAML mapping key")
                parsed[key] = _yaml_target_scalar(item, anchors)
    else:
        parsed = _yaml_scalar(value)
    if anchor:
        anchors[anchor] = parsed
    return parsed


def _yaml_flow_mapping(raw: str):
    value = raw.strip()
    if not value.startswith("{") or not value.endswith("}"):
        raise ValueError("expected YAML flow mapping")
    body = value[1:-1].strip()
    if not body:
        return []
    pairs = []
    seen = set()
    for part in _yaml_flow_parts(body):
        pair = _yaml_mapping_entry(part)
        if pair is None:
            raise ValueError("invalid YAML flow mapping entry")
        key, item = pair
        if key in seen:
            raise ValueError("duplicate YAML mapping key")
        seen.add(key)
        pairs.append((key, item))
    return pairs


def _top_level_block(lines, key: str):
    matches = []
    for index, (indent, content, has_tab) in enumerate(lines):
        if indent != 0 or has_tab:
            continue
        pair = _yaml_mapping_entry(content)
        if pair is not None:
            if pair[0] == key:
                matches.append((index, pair[1]))
        elif content == key or content.startswith(key + " ") or content.startswith(key + chr(9)):
            raise ValueError("malformed targeted YAML key")
    if len(matches) > 1:
        raise ValueError("duplicate targeted YAML key")
    if not matches:
        return None
    index, raw_value = matches[0]
    end = index + 1
    while end < len(lines):
        if lines[end][0] == 0:
            if lines[end][2]:
                raise ValueError("tab indentation at top level")
            break
        end += 1
    return index, end, raw_value


def _parse_target_node(lines, index: int, end: int, parent_indent: int, anchors, depth: int = 0):
    if depth > 16 or index >= end or lines[index][0] <= parent_indent:
        raise ValueError("invalid nested YAML value")
    indent, content, has_tab = lines[index]
    if has_tab:
        raise ValueError("YAML indentation uses tabs")
    is_sequence = content == "-" or content.startswith("- ")
    result = [] if is_sequence else {}
    while index < end and lines[index][0] == indent:
        current_indent, current, current_has_tab = lines[index]
        if current_has_tab:
            raise ValueError("YAML indentation uses tabs")
        if is_sequence:
            if not (current == "-" or current.startswith("- ")):
                raise ValueError("mixed YAML sequence and mapping")
            item_text = current[1:].strip()
            index += 1
            if not item_text:
                if index < end and lines[index][0] > indent:
                    item, index = _parse_target_node(lines, index, end, indent, anchors, depth + 1)
                else:
                    item = None
                result.append(item)
                continue
            item_pair = _yaml_mapping_entry(item_text)
            if item_pair is None:
                item = _yaml_target_scalar(item_text, anchors)
                if index < end and lines[index][0] > indent:
                    raise ValueError("scalar YAML sequence item has nested content")
                result.append(item)
                continue
            key, raw_value = item_pair
            item = {}
            if raw_value:
                item[key] = _yaml_target_scalar(raw_value, anchors)
            elif index < end and lines[index][0] > indent:
                item[key], index = _parse_target_node(lines, index, end, indent, anchors, depth + 1)
            else:
                item[key] = {}
            if index < end and lines[index][0] > indent:
                nested, index = _parse_target_node(lines, index, end, indent, anchors, depth + 1)
                if not isinstance(nested, dict):
                    raise ValueError("sequence mapping continuation is not a mapping")
                item.update(nested)
            result.append(item)
        else:
            pair = _yaml_mapping_entry(current)
            if pair is None:
                raise ValueError("invalid targeted YAML mapping")
            key, raw_value = pair
            index += 1
            if raw_value:
                anchor, inline = _yaml_value_anchor(raw_value)
                if inline:
                    parsed = _yaml_target_scalar(inline, anchors)
                elif index < end and lines[index][0] > indent:
                    parsed, index = _parse_target_node(lines, index, end, indent, anchors, depth + 1)
                else:
                    parsed = None
                if anchor:
                    anchors[anchor] = parsed
                result[key] = parsed
            elif index < end and lines[index][0] > indent:
                result[key], index = _parse_target_node(lines, index, end, indent, anchors, depth + 1)
            else:
                result[key] = {}
    return result, index


def _parse_selected_mapping_block(lines, index: int, end: int, parent_indent: int,
                                  wanted, anchors, *, strict: bool):
    if index >= end or lines[index][0] <= parent_indent:
        return {}, index
    first_indent = lines[index][0]
    if lines[index][2]:
        raise ValueError("YAML indentation uses tabs")
    if lines[index][1].startswith("-"):
        if strict:
            raise ValueError("targeted YAML block is not a mapping")
        return {}, end
    result = {}
    while index < end and lines[index][0] > parent_indent:
        indent, content, has_tab = lines[index]
        if has_tab:
            raise ValueError("YAML indentation uses tabs")
        if indent < first_indent:
            raise ValueError("inconsistent YAML indentation")
        if indent > first_indent:
            raise ValueError("orphan nested YAML value")
        pair = _yaml_mapping_entry(content)
        if pair is None:
            if strict:
                raise ValueError("invalid targeted YAML mapping entry")
            index += 1
            while index < end and lines[index][0] > first_indent:
                index += 1
            continue
        key, raw_value = pair
        index += 1
        if key not in wanted:
            while index < end and lines[index][0] > first_indent:
                index += 1
            continue
        if key in result:
            raise ValueError("duplicate targeted YAML field")
        anchor, inline = _yaml_value_anchor(raw_value)
        if inline:
            value = _yaml_target_scalar(inline, anchors)
            if index < end and lines[index][0] > first_indent:
                raise ValueError("inline YAML scalar has nested content")
        elif index < end and lines[index][0] > first_indent:
            value, index = _parse_target_node(lines, index, end, first_indent, anchors)
        else:
            value = None
        if anchor:
            anchors[anchor] = value
        result[key] = value
    return result, index


def _parse_mcp_fields_flow(raw: str, anchors):
    fields = {}
    for key, value in _yaml_flow_mapping(raw):
        if key in MCP_CONFIG_FIELDS:
            fields[key] = _yaml_target_scalar(value, anchors)
    return fields


def _parse_mcp_server_inline(raw: str, anchors):
    anchor, value = _yaml_value_anchor(raw)
    alias = re.fullmatch(r"\*([A-Za-z0-9_-]+)", value)
    if alias:
        server = anchors.get(alias.group(1))
        if not isinstance(server, dict):
            raise ValueError("unresolved MCP server alias")
    elif value.startswith("{"):
        server = _parse_mcp_fields_flow(value, anchors)
    else:
        raise ValueError("MCP server entry is not a mapping")
    if anchor:
        anchors[anchor] = server
    return server


def _parse_mcp_servers(text: str):
    lines = _scoped_yaml_lines(text)
    block = _top_level_block(lines, "mcp_servers")
    if block is None:
        return {}
    root_index, end, raw_value = block
    anchors = {}
    root_anchor, inline = _yaml_value_anchor(raw_value)
    if inline and inline.startswith("{"):
        servers = {}
        for name, server_raw in _yaml_flow_mapping(inline):
            if name in servers:
                raise ValueError("duplicate MCP server name")
            servers[name] = _parse_mcp_server_inline(server_raw, anchors)
        if root_anchor:
            anchors[root_anchor] = servers
        return servers
    if inline:
        alias = re.fullmatch(r"\*([A-Za-z0-9_-]+)", inline)
        if alias and isinstance(anchors.get(alias.group(1)), dict):
            return anchors[alias.group(1)]
        parsed = _yaml_target_scalar(inline, anchors)
        if parsed is None:
            return {}
        raise ValueError("mcp_servers is not a mapping")

    index = root_index + 1
    if index >= end:
        return {}
    server_indent = lines[index][0]
    if server_indent <= 0 or lines[index][2] or lines[index][1].startswith("-"):
        raise ValueError("mcp_servers block is not a mapping")
    servers = {}
    while index < end and lines[index][0] > 0:
        indent, content, has_tab = lines[index]
        if has_tab:
            raise ValueError("YAML indentation uses tabs")
        if indent != server_indent:
            raise ValueError("inconsistent MCP server indentation")
        pair = _yaml_mapping_entry(content)
        if pair is None:
            raise ValueError("invalid MCP server mapping entry")
        name, raw_server = pair
        if name in servers:
            raise ValueError("duplicate MCP server name")
        index += 1
        anchor, server_value = _yaml_value_anchor(raw_server)
        if server_value:
            server = _parse_mcp_server_inline(server_value, anchors)
            if index < end and lines[index][0] > server_indent:
                raise ValueError("inline MCP server has nested content")
        else:
            server, index = _parse_selected_mapping_block(
                lines, index, end, server_indent, MCP_CONFIG_FIELDS, anchors, strict=True,
            )
        if anchor:
            anchors[anchor] = server
        servers[name] = server
    if root_anchor:
        anchors[root_anchor] = servers
    return servers


def _parse_drift_flow_section(raw: str, wanted, anchors):
    anchor, value = _yaml_value_anchor(raw)
    if value.startswith("*"):
        alias = re.fullmatch(r"\*([A-Za-z0-9_-]+)", value)
        if not alias or not isinstance(anchors.get(alias.group(1)), dict):
            raise ValueError("unresolved config section alias")
        section = anchors[alias.group(1)]
    elif value.startswith("{"):
        section = {}
        for key, item in _yaml_flow_mapping(value):
            if key in wanted:
                section[key] = _yaml_target_scalar(item, anchors)
    else:
        return {}
    selected = {key: section[key] for key in wanted if key in section}
    if anchor:
        anchors[anchor] = section
    return selected


def _config_drift_alias_wants(lines, wanted_by_root):
    alias_wants = {}
    for indent, content, has_tab in lines:
        if indent != 0 or has_tab:
            continue
        pair = _yaml_mapping_entry(content)
        if pair is None or pair[0] not in wanted_by_root:
            continue
        alias = re.fullmatch(r"\*([A-Za-z0-9_-]+)", pair[1].strip())
        if alias:
            alias_wants.setdefault(alias.group(1), set()).update(wanted_by_root[pair[0]])
    return alias_wants


def _scoped_yaml_anchors(lines, alias_wants):
    """Resolve bounded YAML anchors without parsing unrelated configuration values."""
    anchors = {}
    for index, (indent, content, has_tab) in enumerate(lines):
        if has_tab:
            continue
        entry = content[2:].strip() if content.startswith("- ") else content
        try:
            pair = _yaml_mapping_entry(entry)
        except ValueError:
            # Block scalar text and other unrelated sibling values are outside this scoped read.
            continue
        if pair is None:
            continue
        _, raw_value = pair
        try:
            anchor, inline = _yaml_value_anchor(raw_value)
        except ValueError:
            continue
        if not anchor:
            continue
        if inline:
            try:
                parsed = _yaml_target_scalar(inline, anchors)
            except (ValueError, TypeError, RecursionError):
                continue
        else:
            end = index + 1
            while end < len(lines) and lines[end][0] > indent:
                end += 1
            if end == index + 1:
                parsed = None
            elif anchor in alias_wants:
                try:
                    parsed, _ = _parse_selected_mapping_block(
                        lines, index + 1, end, indent, alias_wants[anchor], anchors,
                        strict=False,
                    )
                except (ValueError, TypeError, RecursionError):
                    continue
            else:
                try:
                    parsed, _ = _parse_target_node(
                        lines, index + 1, end, indent, anchors,
                    )
                except (ValueError, TypeError, RecursionError):
                    continue
        anchors[anchor] = parsed
    return anchors


def _parse_config_drift_stdlib(text: str, extra_paths=(), strict_roots=()):
    lines = _scoped_yaml_lines(text)
    wanted_by_root = {}
    for path in (*CONFIG_DRIFT_PATHS.values(), *extra_paths):
        wanted_by_root.setdefault(path[0], set()).add(path[1])
    strict_roots = set(strict_roots)
    result = {}
    alias_wants = _config_drift_alias_wants(lines, wanted_by_root)
    anchors = _scoped_yaml_anchors(lines, alias_wants)
    for root_key, wanted in wanted_by_root.items():
        block = _top_level_block(lines, root_key)
        if block is None:
            continue
        root_index, end, raw_value = block
        anchor, inline = _yaml_value_anchor(raw_value)
        if inline:
            if inline.startswith("{") or inline.startswith("*"):
                selected = _parse_drift_flow_section(inline, wanted, anchors)
            else:
                parsed = _yaml_target_scalar(inline, anchors)
                if parsed is None:
                    selected = {}
                elif isinstance(parsed, dict):
                    selected = {key: value for key, value in parsed.items() if key in wanted}
                elif root_key in strict_roots:
                    raise ValueError("targeted YAML section is not a mapping")
                else:
                    selected = {}
            if anchor:
                anchors[anchor] = selected
        else:
            selected, _ = _parse_selected_mapping_block(
                lines, root_index + 1, end, 0, wanted, anchors,
                strict=root_key in strict_roots,
            )
            if anchor:
                anchors[anchor] = selected
        result[root_key] = selected
    return result


def _load_config_for_drift(home: Path):
    text = _read_config_text(home)
    if text is None:
        return None
    try:
        import yaml
    except ImportError:
        try:
            parsed = _parse_config_drift_stdlib(text)
        except (ValueError, TypeError, RecursionError):
            return None
    else:
        try:
            parsed = yaml.safe_load(text)
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _load_config_for_checks(home: Path, extra_paths=()):
    """Read only the bounded config document; never execute Hermes or plugin code."""
    path = home / "config.yaml"
    text = _read_config_text(home)
    if text is None:
        try:
            path.lstat()
        except FileNotFoundError:
            return {}
        except OSError:
            return None
        return None
    try:
        import yaml
    except ImportError:
        try:
            parsed = _parse_config_drift_stdlib(
                text,
                extra_paths=extra_paths,
                strict_roots={path[0] for path in extra_paths},
            )
        except (ValueError, TypeError, RecursionError):
            return None
    else:
        try:
            parsed = yaml.safe_load(text)
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _nested_value(data, path):
    current = data
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return None, False
        current = current[key]
    if current is None or isinstance(current, (dict, list)) and not current:
        return None, False
    try:
        stable = json.dumps(current, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return None, False
    if len(stable.encode("utf-8")) > 512:
        return None, False
    return stable, True


def _check_config_drift(homes, ids, private_ids, hosts):
    command = ("stat", "config.yaml")
    configs = [_load_config_for_drift(home) for home in homes]
    unavailable = [index for index, config in enumerate(configs) if config is None]
    drift = []
    for key, path in CONFIG_DRIFT_PATHS.items():
        seen = {}
        for index, config in enumerate(configs):
            if config is None:
                continue
            value, present = _nested_value(config, path)
            if present:
                seen.setdefault(value, []).append(index)
        if len(seen) > 1:
            different = sorted({ids[index] for group in seen.values() for index in group})
            drift.append((key, different))
    if drift:
        evidence = "Allowlisted config keys differ: " + "; ".join(
            "{} across {}".format(key, ", ".join(profile_ids))
            for key, profile_ids in drift
        ) + ". Values are not reported."
        status, severity = "warn", "low"
    elif unavailable:
        evidence = "Config comparison is unknown for {} targeted profile(s); values are not reported.".format(len(unavailable))
        status, severity = "unknown", "info"
    elif len(homes) < 2:
        evidence = "Config drift requires at least two targeted profiles; values are not reported."
        status, severity = "unsupported", "info"
    else:
        evidence = "No differences found in the allowlisted config keys across {} profiles.".format(len(homes))
        status, severity = "pass", "info"
    return _finding("profiles.config_drift", None, status, severity, "Profile config drift",
                    evidence, command, private_ids, hosts)


def _plugin_tree_has_files(path: Path, *, limit: int = 10000) -> Optional[bool]:
    """Inspect a plugin directory without following symlinks or reading file contents."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return None
    if path.is_symlink():
        # Hermes loads symlinked plugin folders (e.g. a provider linked from its own venv).
        # Follow only far enough to confirm a regular entry-point file exists; read nothing.
        try:
            target = path.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        if not target.is_dir():
            return None
        for marker in ("__init__.py", "plugin.yaml"):
            candidate = target / marker
            try:
                if not candidate.is_symlink() and candidate.is_file():
                    return True
            except OSError:
                return None
        return None
    if not path.is_dir():
        return None
    pending = [path]
    entries_seen = 0
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    entries_seen += 1
                    if entries_seen > limit:
                        return None
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            return True
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                    except OSError:
                        return None
        except OSError:
            return None
    return False


def _bundled_plugins_dir(executable: Optional[Path]) -> Optional[Path]:
    """Resolve Hermes' bundled plugin directory from its documented environment or source root."""
    override = os.environ.get("HERMES_BUNDLED_PLUGINS", "").strip()
    if override:
        candidate = Path(override).expanduser()
        try:
            info = candidate.lstat()
            if candidate.is_symlink() or not candidate.is_dir():
                return None
            return candidate
        except OSError:
            return None
    if executable is None:
        return None
    try:
        resolved = executable.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    for candidate in (resolved.parent, *resolved.parents):
        try:
            if (candidate.is_dir() and not candidate.is_symlink()
                    and (candidate / "hermes_cli").is_dir()
                    and (candidate / "plugins").is_dir()
                    and not (candidate / "plugins").is_symlink()):
                return candidate / "plugins"
        except OSError:
            continue
    return None


def _bundled_memory_provider_present(plugins_dir: Path, provider: str) -> Optional[bool]:
    path = plugins_dir / "memory" / provider / "__init__.py"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return None
    if path.is_symlink():
        return None
    return path.is_file()


def _check_memory_provider_ready(home: Path, profile_id: str, executable: Optional[Path],
                                 private_ids, hosts) -> Dict[str, object]:
    command = ("stat", "config.yaml", "plugins")
    config = _load_config_for_checks(home, extra_paths=(("memory", "provider"),))
    if config is None:
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Memory provider configuration could not be read safely.",
                        command, private_ids, hosts)
    memory = config.get("memory", {})
    if memory is None:
        memory = {}
    if not isinstance(memory, dict):
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Memory provider configuration has an unsupported shape.",
                        command, private_ids, hosts)
    provider = memory.get("provider", "")
    if provider is None:
        provider = ""
    if not isinstance(provider, str):
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Memory provider selection is not a text name.",
                        command, private_ids, hosts)
    provider = provider.strip()
    if not provider or provider.casefold() == "builtin":
        return _finding("memory.provider_ready", profile_id, "pass", "info",
                        "Memory provider readiness", "Built-in memory is selected.",
                        command, private_ids, hosts)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", provider):
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Provider selection is not a filesystem plugin name.",
                        command, private_ids, hosts)

    home_install = _plugin_tree_has_files(home / "plugins" / provider)
    if home_install is True:
        return _finding("memory.provider_ready", profile_id, "pass", "info",
                        "Memory provider readiness", "Memory provider files are present in this profile.",
                        command, private_ids, hosts)
    plugins_dir = _bundled_plugins_dir(executable)
    if plugins_dir is None:
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Hermes bundled plugin location could not be resolved.",
                        command, private_ids, hosts)
    bundled_install = _bundled_memory_provider_present(plugins_dir, provider)
    if bundled_install is True:
        return _finding("memory.provider_ready", profile_id, "pass", "info",
                        "Memory provider readiness", "Memory provider entry point is present in the bundled files.",
                        command, private_ids, hosts)
    if home_install is None or bundled_install is None:
        return _finding("memory.provider_ready", profile_id, "unknown", "info",
                        "Memory provider readiness", "Memory provider installation metadata could not be checked safely.",
                        command, private_ids, hosts)
    return _finding("memory.provider_ready", profile_id, "warn", "low",
                    "Memory provider readiness", "Memory provider not installed.",
                    command, private_ids, hosts)


MEMORY_CAPACITY_CONFIG_PATHS = (
    ("memory", "memory_char_limit"),
    ("memory", "user_char_limit"),
)
MEMORY_FILE_READ_LIMIT = 4 * 1024 * 1024


def _memory_file_character_count(path: Path) -> Optional[Tuple[int, bool]]:
    """Return a bounded decoded-character count and a missing flag, never the memory text."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0, True
    except OSError:
        return None
    if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_size > MEMORY_FILE_READ_LIMIT:
        return None
    if not _is_readable_mode(info):
        return None
    descriptor = None
    try:
        descriptor = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MEMORY_FILE_READ_LIMIT:
            return None
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = None
            raw = handle.read(MEMORY_FILE_READ_LIMIT + 1)
        if len(raw) > MEMORY_FILE_READ_LIMIT:
            return None
        return len(raw.decode("utf-8")), False
    except (OSError, UnicodeError):
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _check_memory_builtin_capacity(home: Path, profile_id: str, private_ids, hosts) -> Dict[str, object]:
    command = ("stat", "config.yaml", "memories/MEMORY.md", "memories/USER.md")
    config = _load_config_for_checks(home, extra_paths=MEMORY_CAPACITY_CONFIG_PATHS)
    if config is None:
        return _finding("memory.builtin_capacity", profile_id, "unknown", "info",
                        "Built-in memory capacity", "Memory limits could not be read safely.",
                        command, private_ids, hosts)
    memory_config = config.get("memory", {})
    if memory_config is None:
        memory_config = {}
    if not isinstance(memory_config, dict):
        return _finding("memory.builtin_capacity", profile_id, "unknown", "info",
                        "Built-in memory capacity", "Memory limits have an unsupported configuration shape.",
                        command, private_ids, hosts)
    limits = {}
    for key, default in (("memory_char_limit", 2200), ("user_char_limit", 1375)):
        value = memory_config.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return _finding("memory.builtin_capacity", profile_id, "unknown", "info",
                            "Built-in memory capacity", "Memory character limits are not valid positive integers.",
                            command, private_ids, hosts)
        limits[key] = value

    memory_root = home / "memories"
    try:
        root_info = memory_root.lstat()
    except FileNotFoundError:
        root_info = None
    except OSError:
        root_info = False
    if root_info is False or (root_info is not None and
                              (memory_root.is_symlink() or not stat.S_ISDIR(root_info.st_mode))):
        return _finding("memory.builtin_capacity", profile_id, "unknown", "info",
                        "Built-in memory capacity", "Built-in memory directory metadata could not be checked safely.",
                        command, private_ids, hosts)

    rows = []
    for filename, label, limit_key in (("MEMORY.md", "agent memory", "memory_char_limit"),
                                       ("USER.md", "user profile", "user_char_limit")):
        count = (0, True) if root_info is None else _memory_file_character_count(memory_root / filename)
        if count is None:
            return _finding("memory.builtin_capacity", profile_id, "unknown", "info",
                            "Built-in memory capacity", "Built-in memory file metadata or text could not be counted safely.",
                            command, private_ids, hosts)
        chars, missing = count
        rows.append((label, chars, limits[limit_key], missing))
    full_count = sum(chars >= limit for _label, chars, limit, _missing in rows)
    evidence = "Built-in memory character counts: " + "; ".join(
        "{}: {}{} of {} chars".format(label, "missing, " if missing else "", chars, limit)
        for label, chars, limit, missing in rows
    ) + "; at or over limit: {} file(s).".format(full_count)
    return _finding("memory.builtin_capacity", profile_id,
                    "warn" if full_count else "pass", "low" if full_count else "info",
                    "Built-in memory capacity", evidence, command, private_ids, hosts)


PLUGIN_UPDATE_CONFIG_PATHS = (
    ("plugins", "disabled_by_update"),
    ("plugins", "disabled"),
)
PLUGIN_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
MAX_PLUGIN_NAMES_EVIDENCE = 20


def _check_plugins_disabled_by_update(home: Path, profile_id: str, private_ids, hosts) -> Dict[str, object]:
    command = ("stat", "config.yaml")
    config = _load_config_for_checks(home, extra_paths=PLUGIN_UPDATE_CONFIG_PATHS)
    if config is None:
        return _finding("plugins.disabled_by_update", profile_id, "unknown", "info",
                        "Plugin turned off by an update", "Plugin update state could not be read safely.",
                        command, private_ids, hosts)
    plugins = config.get("plugins", {})
    if plugins is None:
        plugins = {}
    if not isinstance(plugins, dict):
        return _finding("plugins.disabled_by_update", profile_id, "unknown", "info",
                        "Plugin turned off by an update", "Plugin configuration has an unsupported shape.",
                        command, private_ids, hosts)
    recorded = plugins.get("disabled_by_update") or {}
    disabled = plugins.get("disabled") or []
    if not isinstance(recorded, dict) or not isinstance(disabled, list) or any(
            not isinstance(name, str) for name in disabled):
        return _finding("plugins.disabled_by_update", profile_id, "unknown", "info",
                        "Plugin turned off by an update", "Plugin update state has an unsupported shape.",
                        command, private_ids, hosts)
    affected = sorted(set(recorded).intersection(disabled), key=lambda name: (name.casefold(), name))
    if any(not isinstance(name, str) or not PLUGIN_NAME_PATTERN.fullmatch(name) for name in affected):
        return _finding("plugins.disabled_by_update", profile_id, "unknown", "info",
                        "Plugin turned off by an update", "Affected plugin names could not be reported safely.",
                        command, private_ids, hosts)
    if not affected:
        return _finding("plugins.disabled_by_update", profile_id, "pass", "info",
                        "Plugin turned off by an update",
                        "No plugins are both recorded as disabled by an update and currently disabled.",
                        command, private_ids, hosts)
    visible = affected[:MAX_PLUGIN_NAMES_EVIDENCE]
    evidence = "Plugins turned off by an update and still disabled: {}.".format(", ".join(visible))
    if len(affected) > len(visible):
        evidence += " {} more omitted.".format(len(affected) - len(visible))
    return _finding("plugins.disabled_by_update", profile_id, "warn", "low",
                    "Plugin turned off by an update", evidence, command, private_ids, hosts)


def _read_json_bounded(path: Path, limit: int = 1024 * 1024):
    try:
        info = path.lstat()
        if path.is_symlink() or not path.is_file() or info.st_size > limit:
            return None
        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
        if len(raw) > limit:
            return None
        return json.loads(raw.decode("utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None


def _cron_jobs(home: Path):
    payload = _read_json_bounded(home / "cron" / "jobs.json")
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if isinstance(jobs, dict):
        return [job for job in jobs.values() if isinstance(job, dict)]
    if isinstance(jobs, list):
        return [job for job in jobs if isinstance(job, dict)]
    return None


def _is_under(path: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath((str(path), str(parent))) == str(parent)
    except (ValueError, OSError):
        return False


def _resolved_path(raw: object, base: Path) -> Optional[Path]:
    if not isinstance(raw, str) or not raw or len(raw) > 4096 or "\n" in raw or "\r" in raw:
        return None
    try:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = base / path
        return path.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def _is_external_mount_path(path: Path) -> bool:
    rendered = os.path.normcase(os.path.abspath(str(path)))
    if sys.platform == "darwin" and (rendered == "/Volumes" or rendered.startswith("/Volumes/")):
        return True
    if sys.platform.startswith("win"):
        import ntpath
        drive = ntpath.splitdrive(rendered)[0].casefold()
        home_drive = ntpath.splitdrive(os.path.abspath(str(Path.home())))[0].casefold()
        return bool(drive and home_drive and drive != home_drive)
    excluded_mounts = {"/", "/proc", "/sys", "/dev", "/run"}
    current = path
    while True:
        rendered_parent = os.path.normcase(os.path.abspath(str(current)))
        if rendered_parent not in excluded_mounts:
            try:
                if os.path.ismount(str(current)):
                    return True
            except OSError:
                pass
        parent = current.parent
        if parent == current:
            return False
        current = parent


def _is_tcc_protected_path(path: Path) -> bool:
    if sys.platform != "darwin":
        return False
    user_home = Path.home().resolve(strict=False)
    return any(_is_under(path, user_home / name) for name in ("Desktop", "Documents", "Downloads"))


def _profile_skill_symlinks(home: Path, profile_id: str):
    root = home / "skills"
    try:
        root.lstat()
    except FileNotFoundError:
        return [], True
    except OSError:
        return [], False
    result = []
    if root.is_symlink():
        result.append((root, profile_id))
        return result, False
    if not root.is_dir():
        return result, False
    try:
        for index, entry in enumerate(root.iterdir()):
            if index >= 1000:
                return result, False
            try:
                if entry.is_symlink():
                    result.append((entry, profile_id))
            except OSError:
                return result, False
    except OSError:
        return result, False
    return result, True


def _check_skill_link_farm(homes, ids, private_ids, hosts):
    command = ("stat", "skills")
    target_profiles = {}
    dangling_profiles = set()
    external_profiles = set()
    external_targets = set()
    unknown_profiles = set()
    dangling_count = 0
    link_count = 0
    for home, profile_id in zip(homes[:256], ids[:256]):
        links, complete = _profile_skill_symlinks(home, profile_id)
        if not complete:
            unknown_profiles.add(profile_id)
        for link, link_profile in links:
            link_count += 1
            try:
                target = link.resolve(strict=False)
                if not link.exists():
                    dangling_profiles.add(link_profile)
                    dangling_count += 1
                else:
                    target_key = os.path.normcase(str(target))
                    target_profiles.setdefault(target_key, set()).add(link_profile)
                    if _is_external_mount_path(target):
                        external_profiles.add(link_profile)
                        external_targets.add(target_key)
            except (OSError, RuntimeError):
                unknown_profiles.add(link_profile)
    shared = {target: profiles for target, profiles in target_profiles.items() if len(profiles) > 1}
    shared_ids = sorted({profile for profiles in shared.values() for profile in profiles})
    affected_ids = sorted(dangling_profiles | external_profiles | set(shared_ids))
    evidence = (
        "Inspected {} skill symlinks across {} targeted profiles; shared target count: {}; "
        "dangling targets: {}; external-volume targets: {}; affected profile ids: {}."
    ).format(
        link_count, min(len(homes), 256), len(shared), dangling_count,
        len(external_targets), ", ".join(affected_ids[:20]) or "none",
    )
    if len(homes) > 256:
        evidence += " Profile scan capped at 256."
    if dangling_count or external_targets:
        status, severity = "warn", "low"
    elif unknown_profiles or len(homes) > 256:
        status, severity = "unknown", "info"
    elif shared:
        status, severity = "pass", "info"
    else:
        status, severity = "pass", "info"
    return _finding("skills.link_farm", None, status, severity, "Skill link farm", evidence,
                    command, private_ids, hosts)


def _gateway_runner_present() -> bool:
    home = Path.home()
    if sys.platform == "darwin":
        root = home / "Library" / "LaunchAgents"
        try:
            entries = list(root.iterdir())[:256]
        except OSError:
            return False
        try:
            import plistlib
        except ImportError:
            return False
        for entry in entries:
            if entry.suffix != ".plist":
                continue
            try:
                info = entry.lstat()
                if entry.is_symlink() or not entry.is_file() or info.st_size > 256 * 1024:
                    continue
                with entry.open("rb") as handle:
                    data = plistlib.loads(handle.read(256 * 1024 + 1))
                if not isinstance(data, dict):
                    continue
                command = [data.get("Label", ""), data.get("Program", "")]
                args = data.get("ProgramArguments", [])
                if isinstance(args, list):
                    command.extend(item for item in args if isinstance(item, str))
                text = " ".join(str(item) for item in command).casefold()
                if "hermes" in text and "gateway" in text:
                    return True
            except (OSError, ValueError, TypeError, plistlib.InvalidFileException):
                continue
        return False
    if sys.platform.startswith("linux"):
        roots = (home / ".config" / "systemd" / "user", home / ".local" / "share" / "systemd" / "user")
        for root in roots:
            try:
                entries = list(root.glob("*.service"))[:256]
            except OSError:
                continue
            for entry in entries:
                try:
                    info = entry.lstat()
                    if entry.is_symlink() or not entry.is_file() or info.st_size > 64 * 1024:
                        continue
                    with entry.open("rb") as handle:
                        text = handle.read(64 * 1024 + 1).decode("utf-8", errors="ignore").casefold()
                    if "hermes" in text and "gateway" in text:
                        return True
                except OSError:
                    continue
    return False


def _check_gateway_external_paths(homes, ids, private_ids, hosts):
    command = ("stat", "cron/jobs.json", "skills")
    tcc_platform = sys.platform == "darwin"
    gateway_present = _gateway_runner_present()
    external_profiles, tcc_profiles = set(), set()
    external_path_count, tcc_path_count = 0, 0
    scanned_paths = 0
    for home, profile_id in zip(homes[:256], ids[:256]):
        jobs = _cron_jobs(home)
        if jobs is not None:
            for job in jobs[:1000]:
                for key in ("workdir", "script_path", "monitor_script", "monitor_script_path", "script"):
                    raw = job.get(key)
                    if key in ("script", "monitor_script") and isinstance(raw, str):
                        if not (raw.startswith(("/", "~")) or ":\\" in raw or "/" in raw):
                            continue
                    path = _resolved_path(raw, home)
                    if path is None:
                        continue
                    scanned_paths += 1
                    if _is_external_mount_path(path):
                        external_profiles.add(profile_id)
                        external_path_count += 1
                    if tcc_platform and _is_tcc_protected_path(path):
                        tcc_profiles.add(profile_id)
                        tcc_path_count += 1
        links, _ = _profile_skill_symlinks(home, profile_id)
        for link, link_profile in links:
            try:
                target = link.resolve(strict=False)
            except (OSError, RuntimeError):
                continue
            scanned_paths += 1
            if _is_external_mount_path(target):
                external_profiles.add(link_profile)
            if tcc_platform and _is_tcc_protected_path(target):
                tcc_profiles.add(link_profile)
    affected = sorted(external_profiles | tcc_profiles)
    if tcc_platform:
        issue_count = len(external_profiles | tcc_profiles)
        evidence = (
            "Inspected {} configured paths; external-mount profile count: {}; "
            "TCC-protected profile count: {}; affected profile ids: {}; gateway runner present: {}."
        ).format(scanned_paths, len(external_profiles), len(tcc_profiles),
                 ", ".join(affected[:20]) or "none", "yes" if gateway_present else "no")
        finding = _finding("gateway.external_volume_paths", None,
                           "warn" if issue_count else "pass",
                           "medium" if issue_count and gateway_present else ("low" if issue_count else "info"),
                           "Gateway external-volume paths", evidence, command, private_ids, hosts)
        if issue_count:
            finding["fix_plan"] = {
                "summary": "Move cron scripts, workdirs, and linked skills to the internal disk, or grant Full Disk Access to the gateway Python executable.",
                "commands": [], "requires_approval": True, "reversible": True,
            }
        return [finding]
    evidence = "External-mount profile count: {}; affected profile ids: {}.".format(
        len(external_profiles), ", ".join(sorted(external_profiles)[:20]) or "none")
    external = _finding("gateway.external_volume_paths", None,
                        "warn" if external_profiles else "pass",
                        "low" if external_profiles else "info",
                        "External-mount paths", evidence, command, private_ids, hosts)
    unsupported = _finding(
        "gateway.external_volume_paths", None, "unsupported", "info",
        "TCC path assessment",
        "TCC-protected location checks are unsupported on this platform; gateway runner presence: {}.".format(
            "yes" if gateway_present else "no"),
        command, private_ids, hosts,
    )
    return [external, unsupported]


def _job_interval_seconds(schedule):
    if not isinstance(schedule, dict):
        return None
    if schedule.get("kind") == "interval":
        minutes = schedule.get("minutes")
        if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and 0 < minutes <= 5256000:
            return float(minutes) * 60
    if schedule.get("kind") == "cron":
        fields = str(schedule.get("expr") or "").split()
        if len(fields) >= 5:
            minute = fields[0]
            if minute == "*":
                return 60.0
            match = re.fullmatch(r"\*/([1-9][0-9]*)", minute)
            if match:
                return float(int(match.group(1)) * 60)
            if fields[1] == "*":
                hour_step = re.fullmatch(r"\*/([1-9][0-9]*)", fields[1])
                if hour_step:
                    return float(int(hour_step.group(1)) * 3600)
    return None


def _parse_job_time(value):
    if not isinstance(value, str) or len(value) > 128:
        return None
    try:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _job_reference_exists(raw, home: Path) -> Optional[bool]:
    if not isinstance(raw, str) or not raw or len(raw) > 4096 or "\n" in raw or "\r" in raw:
        return None
    path = _resolved_path(raw, home)
    if path is None:
        return None
    try:
        return path.exists()
    except OSError:
        return False


def _check_cron_job_health(home: Path, profile_id: str, private_ids, hosts,
                           include_model_evidence: bool = False):
    command = ("stat", "cron/jobs.json")
    jobs = _cron_jobs(home)
    if jobs is None:
        path = home / "cron" / "jobs.json"
        try:
            path.lstat()
        except FileNotFoundError:
            return _finding("cron.job_health", profile_id, "pass", "info", "Cron job health",
                            "Cron store absent; jobs by state: none.", command, private_ids, hosts)
        except OSError:
            pass
        return _finding("cron.job_health", profile_id, "unknown", "info", "Cron job health",
                        "Cron store could not be parsed within the read bound.", command, private_ids, hosts)
    state_counts = {name: 0 for name in ("scheduled", "paused", "running", "error", "completed", "other")}
    enabled_errors = 0
    delivery_errors = 0
    queued_stale = 0
    model_calling_jobs = 0
    model_calling_runs_per_day = 0.0
    resolved_model_schedules = 0
    stale = 0
    missing_references = 0
    paused = 0
    now = datetime.now(timezone.utc)
    for job in jobs[:1000]:
        state = job.get("state")
        safe_state = state if state in ("scheduled", "paused", "running", "error", "completed") else "other"
        state_counts[safe_state] += 1
        if state == "paused":
            paused += 1
        enabled = job.get("enabled") is True
        interval = _job_interval_seconds(job.get("schedule"))
        if enabled and job.get("no_agent") is not True:
            model_calling_jobs += 1
            if interval:
                model_calling_runs_per_day += 86400.0 / interval
                resolved_model_schedules += 1
        last_status = str(job.get("last_status") or "").casefold()
        if enabled and last_status == "error":
            enabled_errors += 1
        if last_status == "delivery_queued":
            last_run = _parse_job_time(job.get("last_run_at"))
            if last_run and (now - last_run).total_seconds() > 6 * 60 * 60:
                queued_stale += 1
        if job.get("last_delivery_error"):
            delivery_errors += 1
        next_run = _parse_job_time(job.get("next_run_at"))
        if enabled and interval and next_run and (now - next_run).total_seconds() > 2 * interval:
            stale += 1
        for key in ("workdir", "script", "script_path", "monitor_script", "monitor_script_path"):
            raw = job.get(key)
            if key in ("script", "monitor_script") and isinstance(raw, str):
                if not (raw.startswith(("/", "~")) or ":\\" in raw or "/" in raw):
                    continue
            exists = _job_reference_exists(raw, home)
            if exists is False:
                missing_references += 1
    if len(jobs) > 1000:
        status, severity = "unknown", "info"
        extra = " Job scan capped at 1000."
    else:
        issues = enabled_errors + delivery_errors + queued_stale + stale + missing_references
        status, severity = ("warn", "low") if issues else ("pass", "info")
        extra = ""
    title = "Scheduled job health"
    if queued_stale:
        title = "Scheduled message record still queued ({} jobs)".format(queued_stale)
    evidence = (
        "Jobs by state: scheduled={}, paused={}, running={}, error={}, completed={}, other={}; "
        "enabled job errors: {}; delivery errors: {}; queued delivery records: {}; stale scheduled jobs: {}; "
        "missing file references: {}; paused jobs: {}.{}"
    ).format(state_counts["scheduled"], state_counts["paused"], state_counts["running"],
             state_counts["error"], state_counts["completed"], state_counts["other"],
             enabled_errors, delivery_errors, queued_stale, stale, missing_references, paused, extra)
    if include_model_evidence:
        if len(jobs) > 1000:
            model_jobs_value = "unavailable (scan capped)"
            runs_per_day_value = "unavailable (scan capped)"
        else:
            model_jobs_value = str(model_calling_jobs)
            if model_calling_jobs and not resolved_model_schedules:
                runs_per_day_value = "unresolved"
            else:
                runs_per_day_value = "{:.2f}".format(model_calling_runs_per_day)
        evidence += " model_calling_jobs: {}; model_calling_runs_per_day: {}.".format(
            model_jobs_value, runs_per_day_value)
    return _finding("cron.job_health", profile_id, status, severity, title, evidence,
                    command, private_ids, hosts)


def _mcp_servers(config):
    servers = config.get("mcp_servers")
    if isinstance(servers, dict):
        return [value for value in servers.values() if isinstance(value, dict)]
    if isinstance(servers, list):
        return [value for value in servers if isinstance(value, dict)]
    if servers is None:
        return []
    return None


def _check_mcp_servers(home: Path, profile_id: str, private_ids, hosts):
    command = ("stat", "config.yaml")
    config_path = home / "config.yaml"
    try:
        home.lstat()
    except OSError:
        servers_data = None
    else:
        if home.is_symlink() or not home.is_dir():
            servers_data = None
        else:
            try:
                config_path.lstat()
            except FileNotFoundError:
                servers_data = {}
            except OSError:
                servers_data = None
            else:
                text = _read_config_text(home)
                try:
                    servers_data = _parse_mcp_servers(text) if text is not None else None
                except (ValueError, TypeError, RecursionError):
                    servers_data = None
    if servers_data is None:
        return _finding("mcp.servers", profile_id, "unknown", "info", "MCP servers",
                        "MCP configuration could not be parsed within the read bound.", command,
                        private_ids, hosts)
    servers = list(servers_data.values())
    stdio_count, http_count, unknown_count = 0, 0, 0
    unresolved = []
    for server in servers[:1000]:
        url = server.get("url")
        transport = str(server.get("transport") or server.get("type") or "").casefold()
        if isinstance(url, str) and url or transport in ("http", "streamable-http", "sse"):
            http_count += 1
            continue
        binary = server.get("command")
        if not isinstance(binary, str) or not binary or len(binary) > 1024:
            unknown_count += 1
            continue
        stdio_count += 1
        candidate = Path(binary).expanduser()
        if candidate.is_absolute() or "/" in binary or "\\" in binary:
            resolved = candidate.is_file()
        else:
            resolved = shutil.which(binary) is not None
        if not resolved:
            base = Path(binary).name
            safe_base = base if re.fullmatch(r"[A-Za-z0-9_.+-]{1,64}", base) and not base.lower().startswith(("sk-", "token")) else "[redacted]"
            if safe_base not in unresolved:
                unresolved.append(safe_base)
    if len(servers) > 1000:
        unknown_count += len(servers) - 1000
    evidence = "MCP counts: stdio servers: {}; HTTP servers: {}; entries unknown: {}; unresolved commands: {}; unresolved command basenames: {}. HTTP endpoints were not contacted; args, env and headers are not reported.".format(
        stdio_count, http_count, unknown_count, len(unresolved), ", ".join(unresolved[:20]) or "none")
    status, severity = ("warn", "low") if unresolved else (("unknown", "info") if unknown_count else ("pass", "info"))
    return _finding("mcp.servers", profile_id, status, severity, "MCP server commands",
                    evidence, command, private_ids, hosts)


def _expiry_value(value):
    parsed = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            epoch = float(value) / (1000.0 if abs(float(value)) > 100000000000 else 1.0)
            parsed = datetime.fromtimestamp(epoch, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str) and len(value) <= 128:
        text = value.strip()
        if not text:
            return None
        try:
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
                epoch = float(text) / (1000.0 if float(text) > 100000000000 else 1.0)
                parsed = datetime.fromtimestamp(epoch, timezone.utc)
            else:
                if text.endswith("Z"):
                    text = text[:-1] + "+00:00"
                parsed = datetime.fromisoformat(text)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                parsed = parsed.astimezone(timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    return parsed


def _provider_expiry_state(value, now):
    expiry_keys = {"expires_at", "expires_at_ms", "access_token_expires_at", "expiry"}
    found = []
    nodes = [(value, 0)]
    seen = 0
    while nodes and seen < 2000:
        current, depth = nodes.pop()
        seen += 1
        if depth > 6:
            continue
        if isinstance(current, dict):
            for key, item in current.items():
                if isinstance(key, str) and key.casefold() in expiry_keys:
                    found.append(_expiry_value(item))
                elif isinstance(item, (dict, list)):
                    nodes.append((item, depth + 1))
        elif isinstance(current, list):
            nodes.extend((item, depth + 1) for item in current[:256] if isinstance(item, (dict, list)))
    if nodes:
        return "unknown"
    if not found:
        return "no expiry timestamp"
    parsed = [item for item in found if item is not None]
    if not parsed:
        return "unknown"
    earliest = min(parsed)
    if earliest <= now:
        return "past"
    if earliest <= now + timedelta(days=7):
        return "within 7 days"
    return "future"


def _check_auth_expiry(home: Path, profile_id: str, private_ids, hosts):
    command = ("stat", "auth.json")
    path = home / "auth.json"
    try:
        path.lstat()
    except FileNotFoundError:
        return _finding("auth.expiry", profile_id, "pass", "info", "Auth expiry metadata",
                        "auth.json absent; providers: 0.", command, private_ids, hosts)
    except OSError:
        return _finding("auth.expiry", profile_id, "unknown", "info", "Auth expiry metadata",
                        "auth.json metadata could not be read.", command, private_ids, hosts)
    payload = _read_json_bounded(path)
    if not isinstance(payload, dict):
        return _finding("auth.expiry", profile_id, "unknown", "info", "Auth expiry metadata",
                        "auth.json format is unknown or exceeds the read bound.", command, private_ids, hosts)
    containers = []
    for container_name in ("providers", "credential_pool"):
        container = payload.get(container_name)
        if isinstance(container, dict):
            containers.append(container)
    if not containers and isinstance(payload.get("systems"), dict):
        systems = payload["systems"]
        if "nous_portal" in systems:
            containers = [{"nous": systems["nous_portal"]}]
    if not containers:
        return _finding("auth.expiry", profile_id, "unknown", "info", "Auth expiry metadata",
                        "auth.json provider-store format is unknown.", command, private_ids, hosts)
    provider_values = {}
    for container in containers:
        for name, value in list(container.items())[:256]:
            if not isinstance(name, str):
                continue
            safe_name = name if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name) and not name.lower().startswith(("sk-", "token")) else "[redacted provider]"
            provider_values.setdefault(safe_name, value)
    if len(provider_values) > 256:
        return _finding("auth.expiry", profile_id, "unknown", "info", "Auth expiry metadata",
                        "Provider scan exceeded the 256-provider bound.", command, private_ids, hosts)
    now = datetime.now(timezone.utc)
    states = [(name, _provider_expiry_state(value, now)) for name, value in sorted(provider_values.items())]
    if any(state in ("past", "within 7 days") for _, state in states):
        status, severity = "warn", "low"
    elif any(state == "unknown" for _, state in states):
        status, severity = "unknown", "info"
    else:
        status, severity = "pass", "info"
    evidence = "auth.json present; provider expiry metadata: {}.".format(
        "; ".join("{}: {}".format(name, state) for name, state in states[:40]) or "no providers")
    if len(states) > 40:
        evidence += " Additional providers omitted."
    return _finding("auth.expiry", profile_id, status, severity, "Auth expiry metadata",
                    evidence, command, private_ids, hosts)


STATE_WAL_WARN_BYTES = 256 * 1024 * 1024


def _check_state_db_wal(home: Path, profile_id: str, private_ids, hosts):
    command = ("stat", "state.db", "state.db-wal")
    sizes = {}
    for name in ("state.db", "state.db-wal"):
        path = home / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            sizes[name] = None
            continue
        except OSError:
            return _finding("state.db.wal", profile_id, "unknown", "info", "State database WAL",
                            "State database metadata could not be read.", command, private_ids, hosts)
        if path.is_symlink() or not path.is_file():
            return _finding("state.db.wal", profile_id, "unknown", "info", "State database WAL",
                            "State database path is not a regular file.", command, private_ids, hosts)
        sizes[name] = info.st_size
    db_size = sizes["state.db"]
    wal_size = sizes["state.db-wal"] or 0
    status, severity = ("warn", "low") if wal_size > STATE_WAL_WARN_BYTES else ("pass", "info")
    evidence = "Database size: {}; WAL size: {} bytes; warning threshold: greater than {} bytes (metadata only).".format(
        "absent" if db_size is None else "{} bytes".format(db_size), wal_size, STATE_WAL_WARN_BYTES)
    return _finding("state.db.wal", profile_id, status, severity, "State database WAL size",
                    evidence, command, private_ids, hosts)


def _check_state_db(home: Path, profile_id: str, private_ids: Sequence[Tuple[str, str]],
                    hosts: Sequence[str]) -> Dict[str, object]:
    command = ("stat", "state.db", "state.db-wal")
    sizes = {}
    for name in ("state.db", "state.db-wal"):
        path = home / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            sizes[name] = None
            continue
        except OSError:
            return _finding("state.db.presence", profile_id, "unknown", "medium", "State database presence",
                            "State database metadata could not be read.", command, private_ids, hosts)
        if path.is_symlink() or not path.is_file():
            return _finding("state.db.presence", profile_id, "unknown", "medium", "State database presence",
                            "State database path is not a regular file.", command, private_ids, hosts)
        sizes[name] = info.st_size
    if sizes["state.db"] is None:
        status, severity = "warn", "low"
    else:
        status, severity = "pass", "info"
    wal_size = sizes["state.db-wal"] if sizes["state.db-wal"] is not None else 0
    evidence = "state.db size: {}; WAL size: {} bytes.".format(
        "absent" if sizes["state.db"] is None else "{} bytes".format(sizes["state.db"]), wal_size
    )
    return _finding("state.db.presence", profile_id, status, severity, "State database presence",
                    evidence, command, private_ids, hosts)


def _check_log_signatures(homes, profile_ids, private_ids, hosts, hermes_version):
    command = ("emh_check.py", "--checks", "logs.signatures")
    try:
        results = scan_logs(
            list(zip(homes, profile_ids)),
            private_ids=private_ids,
            hosts=hosts,
            hermes_version=hermes_version,
        )
    except Exception as exc:
        results = [_finding(
            "logs.scan", None, "unknown", "medium", "Hermes log scan",
            "Log signatures could not be scanned safely ({}).".format(type(exc).__name__),
            command, private_ids, hosts,
        )]
    findings = []
    for result in results:
        finding = dict(result)
        # Check/signature titles are EMH-owned labels; only evidence is dynamic.
        finding["title"] = str(finding.get("title", ""))
        # Scanner evidence is a JSON serialization of individually redacted sample strings; re-redacting
        # the serialized form can rewrite escaped quotes/backslashes and corrupt that JSON.
        finding["evidence"] = str(finding.get("evidence", ""))
        finding["provenance"] = {"source": "emh", "command": _command_display(command, private_ids, hosts)}
        findings.append(finding)
    return findings


def _make_report(args: argparse.Namespace) -> Tuple[Dict[str, object], int]:
    root = _root_for_environment()
    names = _profile_names(root, args)
    private_ids = _private_identifiers(root, names, args.show_profile_names)
    hosts = local_host_identifiers()
    identifiers = names if args.show_profile_names else ["profile-" + str(index + 1) for index in range(len(names))]
    profile_ids = dict(zip(names, identifiers))
    selected = set(CHECK_IDS if args.checks is None else args.checks)
    if args.checks is not None and selected.difference(CHECK_IDS):
        raise RunnerError("unknown check identifier")

    executable = _find_hermes(args.hermes)

    version = None
    version_output = None
    if (not args.no_hermes_exec and executable is not None
            and selected.intersection(("hermes.executable", "hermes.update_available"))):
        version_result = run_bounded(executable, ("--version",))
        if not version_result.timed_out and version_result.returncode == 0:
            version = _parse_version(version_result.output)
            version_output = version_result.output

    inventory_requested = "profiles.inventory" in selected
    needs_profile_roster = inventory_requested and args.all_profiles
    required_capabilities: List[str] = []
    if "hermes.capabilities" in selected or needs_profile_roster:
        required_capabilities.append("profile list")
    if args.native:
        required_capabilities.extend(NATIVE_CAPABILITIES)
    required_capabilities = list(dict.fromkeys(required_capabilities))
    help_cache: Dict[Tuple[str, ...], CommandResult] = {}
    root_help = None
    attempted_capabilities = []
    if not args.no_hermes_exec and executable is not None and required_capabilities:
        root_help_result = run_bounded(executable, ("--help",))
        if root_help_result.returncode == 0 and not root_help_result.timed_out:
            help_cache[("--help",)] = root_help_result
            root_help = root_help_result.output
        attempted_capabilities = list(required_capabilities)

    capability_results = {}
    if args.no_hermes_exec:
        capability_results = {path: ("unknown", None) for path in required_capabilities}
    elif root_help is not None and executable is not None:
        for path in required_capabilities:
            capability_results[path] = _capability(executable, path, help_cache, root_help)
    elif required_capabilities:
        default = "unknown" if executable is not None else "unsupported"
        capability_results = {path: (default, None) for path in required_capabilities}

    path_redacted = _safe_text(str(executable), private_ids, hosts, 1024) if executable else None
    findings = []

    if "hermes.executable" in selected:
        if args.no_hermes_exec:
            status, severity, evidence = "unknown", "medium", "Version not checked: --no-hermes-exec skipped Hermes CLI execution."
        elif executable is None:
            status, severity, evidence = "fail", "high", "Hermes executable was not found."
        elif version is not None:
            status, severity, evidence = "pass", "info", "Hermes executable found; version parsed."
        else:
            status, severity, evidence = "unknown", "medium", "Hermes version could not be read or parsed."
        findings.append(_finding("hermes.executable", None, status, severity, "Hermes executable",
                                 evidence, ("--version",), private_ids, hosts))

    if "hermes.update_available" in selected:
        update_state = _update_state(version_output)
        if args.no_hermes_exec:
            status, severity = "unknown", "info"
            evidence = "Update status not checked: --no-hermes-exec skipped Hermes CLI execution."
        elif executable is None or version_output is None:
            status, severity = "unknown", "info"
            evidence = "Update status unavailable: Hermes version output could not be read."
        elif update_state == "available":
            status, severity = "warn", "low"
            evidence = "Hermes reports an update is available."
        elif update_state == "current":
            status, severity = "pass", "info"
            evidence = "Hermes reports it is up to date."
        else:
            status, severity = "unknown", "info"
            evidence = "Hermes version output did not state update status."
        findings.append(_finding("hermes.update_available", None, status, severity,
                                 "Hermes update available", evidence, ("--version",), private_ids, hosts))

    if "hermes.capabilities" in selected:
        missing = [path for path, result in capability_results.items() if result[0] == "unsupported"]
        uncertain = [path for path, result in capability_results.items() if result[0] == "unknown"]
        if args.no_hermes_exec:
            status, severity = "unknown", "medium"
            evidence = "Unknown: --no-hermes-exec skipped Hermes capability help discovery."
        elif missing:
            status, severity = "unsupported", "info"
            evidence = "Unsupported command paths: " + ", ".join(missing) + "."
        elif uncertain:
            status, severity = "unknown", "medium"
            evidence = "Capability help could not be parsed for: " + ", ".join(uncertain) + "."
        else:
            status, severity = "pass", "info"
            evidence = "Required command help is present: " + ", ".join(required_capabilities) + "."
        findings.append(_finding("hermes.capabilities", None, status, severity, "Hermes CLI capabilities",
                                 evidence, ("--help",), private_ids, hosts))

    if "profiles.inventory" in selected:
        if not args.all_profiles:
            findings.append(_finding(
                "profiles.inventory", None, "unknown", "info", "Profile inventory",
                "Not evaluated: full profile roster requires explicit --all-profiles.",
                ("profile", "list"), private_ids, hosts,
            ))
        elif args.no_hermes_exec:
            findings.append(_finding(
                "profiles.inventory", None, "unknown", "medium", "Profile inventory",
                "Not evaluated: --no-hermes-exec skipped Hermes profile-list discovery.",
                ("profile", "list"), private_ids, hosts,
            ))
        else:
            findings.extend(_check_profile_inventory(
                root, executable, capability_results.get("profile list", ("unknown", None)),
                private_ids, hosts, profile_ids, args.show_profile_names,
            ))

    if "profiles.config_drift" in selected:
        targeted_homes = [_profile_home(root, name) for name in names]
        targeted_ids = [profile_ids[name] for name in names]
        findings.append(_check_config_drift(targeted_homes, targeted_ids, private_ids, hosts))
    if "skills.link_farm" in selected or "gateway.external_volume_paths" in selected:
        targeted_homes = [_profile_home(root, name) for name in names]
        targeted_ids = [profile_ids[name] for name in names]
        if "skills.link_farm" in selected:
            findings.append(_check_skill_link_farm(targeted_homes, targeted_ids, private_ids, hosts))
        if "gateway.external_volume_paths" in selected:
            findings.extend(_check_gateway_external_paths(targeted_homes, targeted_ids, private_ids, hosts))

    for name in names:
        profile_id = profile_ids[name]
        home = _profile_home(root, name)
        if "skills.links" in selected:
            findings.append(_check_skill_links(home, profile_id, private_ids, hosts))
        if "cron.store_readable" in selected:
            findings.append(_check_cron_store(home, profile_id, private_ids, hosts))
        if "state.db.presence" in selected:
            findings.append(_check_state_db(home, profile_id, private_ids, hosts))
        if "cron.job_health" in selected:
            findings.append(_check_cron_job_health(
                home, profile_id, private_ids, hosts,
                include_model_evidence=args.json or args.verbose))
        if "mcp.servers" in selected:
            findings.append(_check_mcp_servers(home, profile_id, private_ids, hosts))
        if "auth.expiry" in selected:
            findings.append(_check_auth_expiry(home, profile_id, private_ids, hosts))
        if "state.db.wal" in selected:
            findings.append(_check_state_db_wal(home, profile_id, private_ids, hosts))
        if "memory.provider_ready" in selected:
            findings.append(_check_memory_provider_ready(home, profile_id, executable, private_ids, hosts))
        if "memory.builtin_capacity" in selected:
            findings.append(_check_memory_builtin_capacity(home, profile_id, private_ids, hosts))
        if "plugins.disabled_by_update" in selected:
            findings.append(_check_plugins_disabled_by_update(home, profile_id, private_ids, hosts))

        if args.native:
            for native_path in NATIVE_CAPABILITIES:
                capability = capability_results.get(native_path, ("unknown", None))
                native_id = "native." + native_path.replace(" ", ".")
                command = tuple(native_path.split())
                if args.no_hermes_exec:
                    findings.append(_finding(native_id, profile_id, "unknown", "medium",
                                             "Native " + native_path,
                                             "Not run: --no-hermes-exec skipped Hermes CLI execution.",
                                             command, private_ids, hosts, "native:" + native_path))
                    continue
                if capability[0] == "unsupported":
                    findings.append(_finding(native_id, profile_id, "unsupported", "info",
                                             "Native " + native_path,
                                             "Native command is not supported by this Hermes install.",
                                             command, private_ids, hosts, "native:" + native_path))
                    continue
                if capability[0] != "pass" or executable is None:
                    findings.append(_finding(native_id, profile_id, "unknown", "medium",
                                             "Native " + native_path,
                                             "Native command help could not be verified; command was not run.",
                                             command, private_ids, hosts, "native:" + native_path))
                    continue
                env = dict(os.environ)
                env["HERMES_HOME"] = str(home)
                result = run_bounded(executable, command, timeout=60, env=env)
                if result.timed_out or result.returncode is None:
                    status, severity, evidence = "unknown", "medium", "Native command timed out or could not start."
                else:
                    status, severity = "warn", "low"
                    evidence = "Native command completed with exit code {}; output is not interpreted by EMH.".format(result.returncode)
                findings.append(_finding(native_id, profile_id, status, severity,
                                         "Native " + native_path, evidence, command,
                                         private_ids, hosts, "native:" + native_path))

    if "logs.signatures" in selected:
        targeted_homes = [_profile_home(root, name) for name in names]
        targeted_ids = [profile_ids[name] for name in names]
        findings.extend(_check_log_signatures(
            targeted_homes, targeted_ids, private_ids, hosts, version,
        ))

    report = {
        "schema_version": 1,
        "emh_version": EMH_VERSION,
        "hermes": {
            "path_redacted": path_redacted,
            "version": version,
            "capabilities_probed": sorted(attempted_capabilities),
        },
        "targets": identifiers,
        "mode": {"native": bool(args.native and not args.no_hermes_exec), "network": bool(args.native and not args.no_hermes_exec)},
        "findings": findings,
        "summary": _summary(findings),
    }
    exit_code = 1 if any(item["status"] == "fail" or item["severity"] in ("high", "critical")
                         for item in findings) else 0
    return report, exit_code


def _render_table(report: Dict[str, object]) -> str:
    lines = ["EMH check v" + str(report["emh_version"])]
    hermes = report["hermes"]
    version = hermes.get("version")
    lines.append("Hermes: " + ("v" + str(version) if version else "unknown"))
    if report["mode"]["native"]:
        lines.append("Disclosure: --native runs hermes doctor and hermes cron doctor; these may make network calls and a transient write.")
    lines.append("")
    lines.append("PROFILE     CHECK                     STATUS       EVIDENCE")
    for finding in report["findings"]:
        profile = finding["profile"] or "machine"
        lines.append("{:<11} {:<25} {:<12} {}".format(profile, finding["id"], finding["status"], finding["evidence"]))
    counts = report["summary"]["counts"]
    lines.append("")
    lines.append("Counts: " + ", ".join(name + "=" + str(counts[name]) for name in STATUS_NAMES))
    return "\n".join(lines)


def _human_category(finding: Dict[str, object]) -> Optional[str]:
    status = str(finding.get("status", "unknown"))
    if status == "pass":
        return None
    if status == "fail" or str(finding.get("severity", "")).lower() == "critical":
        return "fail"
    if status == "warn":
        return "warn"
    return "unchecked"


def _human_name(finding: Dict[str, object]) -> str:
    identifier = str(finding.get("id", ""))
    if identifier == "cron.job_health":
        title = finding.get("title")
        if isinstance(title, str) and title.startswith("Scheduled message record still queued ("):
            return title
    if identifier == "logs.signature.provider_auth_401":
        return "Provider login rejected"
    if identifier.startswith("logs.signature."):
        title = finding.get("title")
        return str(title) if isinstance(title, str) and title else "Log finding"
    return PLAIN_CHECK_NAMES.get(identifier, "Other diagnostic check")


def _human_action(finding: Dict[str, object]) -> str:
    identifier = str(finding.get("id", ""))
    title = finding.get("title")
    if (identifier == "cron.job_health" and isinstance(title, str)
            and title.startswith("Scheduled message record still queued (")):
        return "The message may have arrived; check with hermes cron list"
    if identifier.startswith("logs.signature."):
        signature_id = identifier.rsplit(".", 1)[-1]
        action = finding.get("plain_action")
        if not isinstance(action, str) or not action.strip():
            global _LOG_SIGNATURE_ACTIONS
            if _LOG_SIGNATURE_ACTIONS is None:
                try:
                    actions: Dict[str, str] = {}
                    for signature in _load_signatures():
                        registered_action = signature.get("plain_action")
                        if isinstance(registered_action, str) and registered_action.strip():
                            actions[str(signature["id"])] = registered_action
                    _LOG_SIGNATURE_ACTIONS = actions
                except Exception:
                    _LOG_SIGNATURE_ACTIONS = {}
            action = _LOG_SIGNATURE_ACTIONS.get(signature_id)
        if isinstance(action, str) and action.strip():
            return action
        return "No verified plain action is available; use --verbose before acting."
    if identifier.startswith("native."):
        return "Use --native only after reviewing its network and write disclosure."
    return CHECK_ACTIONS.get(identifier, "Review the related component before changing anything.")


def _profile_count(items: Sequence[Dict[str, object]]) -> int:
    profiles = set()
    for finding in items:
        profile = finding.get("profile")
        if isinstance(profile, str) and profile:
            profiles.add(profile)
        evidence = str(finding.get("evidence", ""))
        profiles.update(re.findall(r"\bprofile-[0-9]+\b", evidence))
    return len(profiles)


def _group_count_suffix(identifier: str, items: Sequence[Dict[str, object]]) -> str:
    if identifier == "profiles.config_drift":
        evidence = str(items[0].get("evidence", "")) if items else ""
        match = re.search(r"Allowlisted config keys differ:\s*(.*)", evidence)
        if match:
            count = len([part for part in match.group(1).split(";") if part.strip()])
            if count:
                return " ({} {})".format(count, "key" if count == 1 else "keys")
    if identifier == "logs.scan":
        evidence = str(items[0].get("evidence", "")) if items else ""
        try:
            payload = json.loads(evidence)
        except (TypeError, ValueError):
            payload = {}
        skipped = payload.get("skipped_files", 0) if isinstance(payload, dict) else 0
        if isinstance(skipped, int) and skipped > 0:
            return " ({} files skipped)".format(skipped)
    profiles = _profile_count(items)
    if profiles:
        return " ({} {})".format(profiles, "profile" if profiles == 1 else "profiles")
    return ""


def _truncate_words(text: str, limit: int = 190) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    boundary = cleaned[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:")
    if not boundary:
        return cleaned
    return boundary + "…"


def _persona_line(findings: Sequence[Dict[str, object]], pass_count: int) -> str:
    categories = [_human_category(item) for item in findings]
    if "fail" in categories:
        options = SERIOUS_PERSONA_LINES
    elif "unchecked" in categories or pass_count == 0 and not categories:
        options = UNKNOWN_PERSONA_LINES
    elif "warn" in categories:
        options = WARN_PERSONA_LINES
    else:
        options = HEALTHY_PERSONA_LINES
    material = "\n".join(sorted(
        "{}:{}:{}".format(item.get("id", ""), item.get("status", ""), item.get("profile", ""))
        for item in findings
    ))
    index = int.from_bytes(hashlib.sha256(material.encode("utf-8")).digest()[:4], "big") % len(options)
    return options[index]


def _render_human(report: Dict[str, object]) -> str:
    findings = [item for item in report.get("findings", []) if isinstance(item, dict)]
    summary = report.get("summary", {})
    raw_counts = summary.get("counts", {}) if isinstance(summary, dict) else {}
    pass_count = raw_counts.get("pass", sum(1 for item in findings if item.get("status") == "pass"))
    if not isinstance(pass_count, int):
        pass_count = 0

    groups: Dict[Tuple[str, str], List[Dict[str, object]]] = {}
    counts = {"fail": 0, "warn": 0, "unchecked": 0}
    for finding in findings:
        category = _human_category(finding)
        if category is None:
            continue
        counts[category] += 1
        key = (str(finding.get("id", "")), category)
        groups.setdefault(key, []).append(finding)

    summary_parts = []
    if counts["fail"]:
        summary_parts.append("{} fail{}".format(counts["fail"], "" if counts["fail"] == 1 else "s"))
    if counts["warn"]:
        summary_parts.append("{} warning{}".format(counts["warn"], "" if counts["warn"] == 1 else "s"))
    if counts["unchecked"]:
        summary_parts.append("{} unchecked".format(counts["unchecked"]))
    if not summary_parts and pass_count == 0:
        summary_text = "no findings"
    elif not summary_parts:
        summary_text = "0 issues"
    else:
        summary_text = ", ".join(summary_parts)
    targets = report.get("targets", [])
    profile_count = len(targets) if isinstance(targets, list) else 0
    profile_label = "profile" if profile_count == 1 else "profiles"
    summary_line = "EMH Check — {} ({} passed, {} {})".format(
        summary_text, pass_count, profile_count, profile_label,
    )

    section_labels = {
        "fail": "FAIL:",
        "warn": "WARN:",
        "unchecked": "UNCHECKED (not confirmed healthy):",
    }
    category_order = {"fail": 0, "unchecked": 1, "warn": 2}
    ordered_groups = sorted(
        ((identifier, category, items)
         for (identifier, category), items in groups.items()),
        key=lambda group: (category_order[group[1]], _human_name(group[2][0]).casefold(), group[0]),
    )
    required_groups = [group for group in ordered_groups if group[1] != "warn"]
    warning_groups = [group for group in ordered_groups if group[1] == "warn"]

    def compose(selected_warnings: Sequence[Tuple[str, str, List[Dict[str, object]]]]) -> List[str]:
        selected = required_groups + list(selected_warnings)
        omitted_count = sum(len(items) for _identifier, _category, items in warning_groups[len(selected_warnings):])
        lines = [summary_line, _persona_line(findings, pass_count)]
        for category in ("fail", "unchecked", "warn"):
            matching = [group for group in selected if group[1] == category]
            if not matching:
                continue
            lines.append(section_labels[category])
            for identifier, _group_category, items in matching:
                status = str(items[0].get("status", "unknown"))
                name = _human_name(items[0])
                if status == "unknown":
                    name = PLAIN_UNKNOWN_NAMES.get(identifier, name) + " could not be confirmed"
                elif status == "unsupported":
                    name += " is unavailable"
                suffix = _group_count_suffix(identifier, items)
                action = _human_action(items[0])
                if status == "unknown" and identifier in UNKNOWN_CHECK_ACTIONS:
                    action = UNKNOWN_CHECK_ACTIONS[identifier]
                lines.append(_truncate_words("- {}{} → {}".format(name, suffix, action)))
        if omitted_count:
            lines.append("- +{} more warnings (use --verbose)".format(omitted_count))
        lines.append("Details: run again with --verbose | Machine output: --json")
        return lines

    for keep_count in range(len(warning_groups), -1, -1):
        lines = compose(warning_groups[:keep_count])
        if len(lines) <= MAX_HUMAN_LINES:
            return "\n".join(lines)
    return "\n".join(compose([]))


def _print_console_text(text: str) -> None:
    """Print output, using an ASCII arrow when the active console cannot encode it."""
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding:
        try:
            text.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            text = text.replace(" → ", " -> ")
            try:
                text.encode(encoding)
            except (LookupError, UnicodeEncodeError):
                text = text.encode(encoding, errors="replace").decode(encoding)
    sys.stdout.write(text + "\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--profile", action="append", metavar="NAME", help="check one named profile (repeatable)")
    selection.add_argument("--all-profiles", action="store_true", help="explicitly check the complete profile inventory")
    parser.add_argument("--native", action="store_true", help="opt in to native Hermes doctor commands")
    parser.add_argument("--no-hermes-exec", action="store_true",
                        help="skip all Hermes CLI subprocesses (hermes --version may do its own daily update lookup and cache write); run strictly offline, filesystem-only checks")
    parser.add_argument("--json", action="store_true", help="emit schema-versioned JSON findings")
    parser.add_argument("--verbose", action="store_true", help="show the full per-check evidence table")
    parser.add_argument("--checks", metavar="ID,...", help="comma-separated check IDs")
    parser.add_argument("--hermes", metavar="PATH", help="use this Hermes executable")
    parser.add_argument("--show-profile-names", action="store_true", help="show selected profile names explicitly")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    args.checks = None if args.checks is None else [value.strip() for value in args.checks.split(",") if value.strip()]
    try:
        report, exit_code = _make_report(args)
    except Exception as exc:
        if args.json:
            error_report = {
                "schema_version": 1,
                "emh_version": EMH_VERSION,
                "hermes": {"path_redacted": None, "version": None, "capabilities_probed": []},
                "targets": [],
                "mode": {"native": bool(args.native and not args.no_hermes_exec), "network": bool(args.native and not args.no_hermes_exec)},
                "findings": [{
                    "id": "runner.error", "profile": None, "status": "unknown", "severity": "high",
                    "title": "Runner error", "evidence": "Runner stopped safely: " + type(exc).__name__,
                    "provenance": {"source": "emh", "command": []}, "fix_plan": None,
                }],
                "summary": {"counts": {name: (1 if name == "unknown" else 0) for name in STATUS_NAMES}},
            }
            print(json.dumps(error_report, indent=2))
        else:
            print("EMH check runner error: " + type(exc).__name__, file=sys.stderr)
        return 2

    if args.json:
        if args.native and not args.no_hermes_exec:
            print("Disclosure: --native runs hermes doctor and hermes cron doctor; these may make network calls and a transient write.", file=sys.stderr)
        print(json.dumps(report, indent=2))
    else:
        if args.verbose:
            print(_render_table(report))
        else:
            _print_console_text(_render_human(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())