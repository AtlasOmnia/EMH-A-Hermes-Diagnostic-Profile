#!/usr/bin/env python3
"""EMH deterministic, read-only check runner; stdlib only."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# The standalone checker must not create bytecode cache files when importing the shared redactor.
sys.dont_write_bytecode = True

from emh_redact import local_host_identifiers, redact

EMH_VERSION = "0.3.0"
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
    "hermes.capabilities",
    "profiles.inventory",
    "skills.links",
    "cron.store_readable",
    "state.db.presence",
)
BASE_CAPABILITIES = ("profile list",)
NATIVE_CAPABILITIES = ("doctor", "cron doctor")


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
        result = CommandResult(type(exc).__name__, None, False, False)
        if os.environ.get("EMH_TEST_DEBUG") == "1":
            print("emh_check debug command={!r} error={!r}".format(command, exc), file=sys.stderr)
        return result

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
    result = CommandResult(output, process.returncode, timed_out, state["truncated"])
    if os.environ.get("EMH_TEST_DEBUG") == "1":
        print("emh_check debug command={!r} returncode={!r} timed_out={!r} output={!r}".format(
            command, result.returncode, result.timed_out, result.output
        ), file=sys.stderr)
    return result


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
        "title": _safe_text(title, private_ids, hosts, 512),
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
    if not args.no_hermes_exec and executable is not None and "hermes.executable" in selected:
        version_result = run_bounded(executable, ("--version",))
        if not version_result.timed_out and version_result.returncode == 0:
            version = _parse_version(version_result.output)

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

    for name in names:
        profile_id = profile_ids[name]
        home = _profile_home(root, name)
        if "skills.links" in selected:
            findings.append(_check_skill_links(home, profile_id, private_ids, hosts))
        if "cron.store_readable" in selected:
            findings.append(_check_cron_store(home, profile_id, private_ids, hosts))
        if "state.db.presence" in selected:
            findings.append(_check_state_db(home, profile_id, private_ids, hosts))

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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--profile", action="append", metavar="NAME", help="check one named profile (repeatable)")
    selection.add_argument("--all-profiles", action="store_true", help="explicitly check the complete profile inventory")
    parser.add_argument("--native", action="store_true", help="opt in to native Hermes doctor commands")
    parser.add_argument("--no-hermes-exec", action="store_true",
                        help="skip all Hermes CLI subprocesses; run filesystem-only checks")
    parser.add_argument("--json", action="store_true", help="emit schema-versioned JSON findings")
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
        print(_render_table(report))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())