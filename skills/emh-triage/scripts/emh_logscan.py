#!/usr/bin/env python3
"""Bounded, read-only Hermes log signature scan; stdlib only."""

from __future__ import annotations

import argparse
import datetime as _datetime
import fnmatch
import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

sys.dont_write_bytecode = True

from emh_redact import local_host_identifiers, redact


SCHEMA_VERSION = 1
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_FILES = 256
MAX_LINE_BYTES = 64 * 1024
MAX_TOTAL_LINES = 250000
MAX_SCAN_SECONDS = 10.0
PROFILE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ROTATED_LOG_NAME = re.compile(r".+\.log(?:\.\d+)?$", re.IGNORECASE)
TIMESTAMP = re.compile(
    r"(?<![0-9])(?P<value>20[0-9]{2}-[0-9]{2}-[0-9]{2}[ T]"
    r"[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.,][0-9]{1,9})?"
    r"(?:Z|[+-][0-9]{2}:?[0-9]{2})?)"
)
TIMESTAMP_PREFIX = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}[,.]\d{3}\s*"
)
IDENTITY_MARKERS = ("config.yaml", ".env", "SOUL.md", "profile.yaml", "auth.json", "state.db")


class LogScanError(Exception):
    """A registry or scanner contract error that prevents a trustworthy report."""


def _registry_path() -> Path:
    return Path(__file__).resolve().parents[1] / "signatures" / "log_signatures.json"


def _load_signatures() -> List[Dict[str, object]]:
    try:
        payload = json.loads(_registry_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise LogScanError("signature registry could not be read") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise LogScanError("unsupported signature registry schema")
    raw_signatures = payload.get("signatures")
    if not isinstance(raw_signatures, list) or not 15 <= len(raw_signatures) <= 25:
        raise LogScanError("signature registry has an invalid signature count")
    required = {
        "id", "title", "regex", "severity", "applies_to", "explanation",
        "fix_plan", "docs", "source",
    }
    seen = set()
    signatures = []
    for entry in raw_signatures:
        if not isinstance(entry, dict) or not required.issubset(entry):
            raise LogScanError("signature registry entry is incomplete")
        sig_id = entry.get("id")
        pattern = entry.get("regex")
        globs = entry.get("applies_to")
        source = entry.get("source")
        if (not isinstance(sig_id, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", sig_id)
                or sig_id in seen):
            raise LogScanError("signature registry contains an invalid or duplicate id")
        if entry.get("severity") not in ("low", "medium", "high", "critical"):
            raise LogScanError("signature registry contains an invalid severity")
        if (not isinstance(pattern, str) or not pattern or len(pattern) > 512
                or not isinstance(globs, list) or not globs
                or any(not isinstance(glob, str) or not glob or len(glob) > 128 for glob in globs)):
            raise LogScanError("signature registry contains an invalid pattern or file glob")
        if (not isinstance(source, str) or not source or Path(source).is_absolute()
                or ".." in Path(source).parts or "\\" in source):
            raise LogScanError("signature registry source must be a relative Hermes source path")
        plain_action = entry.get("plain_action")
        if plain_action is not None and (
                not isinstance(plain_action, str) or not plain_action.strip()
                or len(plain_action) > 180 or "\n" in plain_action or "\r" in plain_action):
            raise LogScanError("signature plain actions must be bounded single-line text")
        if entry.get("docs") is not None:
            raise LogScanError("signature docs must be an approved pointer or null")
        fix_plan = entry.get("fix_plan")
        if fix_plan is not None and (not isinstance(fix_plan, dict) or fix_plan.get("requires_approval") is not True):
            raise LogScanError("signature fix plans must require approval")
        try:
            matcher = re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise LogScanError("signature registry contains an invalid regular expression") from exc
        normalized = dict(entry)
        normalized["_matcher"] = matcher
        normalized["_globs"] = tuple(globs)
        seen.add(sig_id)
        signatures.append(normalized)
    return signatures


def _root_for_environment() -> Path:
    raw = os.environ.get("HERMES_HOME", "").strip()
    home = Path(raw).expanduser() if raw else Path.home() / ".hermes"
    if home.parent.name.casefold() == "profiles":
        return home.parent.parent
    return home


def _profile_names(root: Path, args: argparse.Namespace) -> List[str]:
    if args.profile:
        names = []
        for name in args.profile:
            if not PROFILE_ID_PATTERN.fullmatch(name):
                raise LogScanError("invalid profile identifier")
            if name not in names:
                names.append(name)
        return names
    if args.all_profiles:
        names = ["default"]
        profiles = root / "profiles"
        if profiles.is_symlink():
            raise LogScanError("profile root is a symlink")
        try:
            for entry in profiles.iterdir():
                if (not entry.name.startswith(".") and PROFILE_ID_PATTERN.fullmatch(entry.name)
                        and not entry.is_symlink() and entry.is_dir()
                        and any((entry / marker).exists() for marker in IDENTITY_MARKERS)):
                    names.append(entry.name)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise LogScanError("profile directories could not be enumerated safely") from exc
        return ["default"] + sorted(set(names) - {"default"}, key=str.casefold)
    raw_home = os.environ.get("HERMES_HOME", "").strip()
    if raw_home:
        selected_home = Path(raw_home).expanduser()
        if selected_home.parent.name.casefold() == "profiles" and PROFILE_ID_PATTERN.fullmatch(selected_home.name):
            return [selected_home.name]
    explicit = os.environ.get("HERMES_PROFILE", "").strip()
    if explicit and PROFILE_ID_PATTERN.fullmatch(explicit):
        return [explicit]
    try:
        active = (root / "active_profile").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        active = ""
    return [active] if active and PROFILE_ID_PATTERN.fullmatch(active) else ["default"]


def _profile_home(root: Path, name: str) -> Path:
    return root if name == "default" else root / "profiles" / name


def _private_identifiers(names: Sequence[str]) -> List[Tuple[str, str]]:
    identifiers = []
    user_home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home())
    username = Path(user_home).name
    if username:
        identifiers.append((username, "[REDACTED_IDENTIFIER]"))
    identifiers.extend((name, "[REDACTED_PROFILE]") for name in names if name)
    return identifiers


def _version_tuple(value: Optional[str]) -> Optional[Tuple[int, int, int]]:
    if not value:
        return None
    match = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(value))
    return tuple(int(part) for part in match.groups()) if match else None


def _version_applies(signature: Dict[str, object], version: Optional[Tuple[int, int, int]]) -> bool:
    if version is None:
        return True
    min_version = _version_tuple(signature.get("min_hermes"))
    max_version = _version_tuple(signature.get("max_hermes"))
    if min_version is not None and version < min_version:
        return False
    if max_version is not None and version > max_version:
        return False
    return True


def _parse_timestamp(line: str) -> Optional[_datetime.datetime]:
    match = TIMESTAMP.search(line)
    if not match:
        return None
    value = match.group("value").replace(",", ".")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    # Normalize compact numeric offsets accepted in some Python log formats.
    if re.search(r"[+-][0-9]{4}$", value):
        value = value[:-5] + value[-5:-2] + ":" + value[-2:]
    try:
        parsed = _datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(_datetime.timezone.utc)


def _timestamp_text(value: Optional[_datetime.datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value is not None else None


def _open_regular(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(str(path), flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("not a regular file")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _matching_signatures(filename: str, signatures: Sequence[Dict[str, object]]) -> List[Dict[str, object]]:
    matches = []
    for signature in signatures:
        globs = signature["_globs"]
        if any(fnmatch.fnmatchcase(filename.casefold(), pattern.casefold()) for pattern in globs):
            matches.append(signature)
    return matches


def _consume_tail(
    path: Path,
    read_limit: int,
    signatures: Sequence[Dict[str, object]],
    accumulators: Dict[str, Dict[str, object]],
    private_ids: Sequence[Tuple[str, str]],
    hosts: Sequence[str],
    cutoff: _datetime.datetime,
    deadline: float,
    line_budget: List[int],
) -> Tuple[int, bool]:
    bytes_read = 0
    timed_out = False
    file_signatures = _matching_signatures(path.name, signatures)
    if not file_signatures or read_limit <= 0:
        return bytes_read, timed_out
    try:
        stream = _open_regular(path)
    except OSError as exc:
        raise exc
    with stream:
        size = os.fstat(stream.fileno()).st_size
        tail_length = min(size, MAX_FILE_BYTES, read_limit)
        start_offset = max(0, size - tail_length)
        stream.seek(start_offset)
        remaining = tail_length
        if start_offset:
            # The first bytes in a tail can start halfway through a record; discard that partial line.
            while remaining > 0:
                part = stream.readline(min(remaining, MAX_LINE_BYTES + 1))
                if not part:
                    break
                remaining -= len(part)
                bytes_read += len(part)
                if part.endswith(b"\n"):
                    break
        dropping_long_line = False
        while remaining > 0:
            if time.monotonic() >= deadline or line_budget[0] <= 0:
                timed_out = time.monotonic() >= deadline
                break
            raw = stream.readline(min(remaining, MAX_LINE_BYTES + 1))
            if not raw:
                break
            remaining -= len(raw)
            bytes_read += len(raw)
            line_budget[0] -= 1
            if dropping_long_line:
                if raw.endswith(b"\n"):
                    dropping_long_line = False
                continue
            if len(raw) > MAX_LINE_BYTES:
                if not raw.endswith(b"\n"):
                    dropping_long_line = True
                continue
            # A final unterminated line is complete because this range ends at the original EOF.
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            timestamp = _parse_timestamp(line)
            if timestamp is not None and timestamp < cutoff:
                continue
            matching_line = TIMESTAMP_PREFIX.sub("", line, count=1)
            for signature in file_signatures:
                matcher = signature["_matcher"]
                if not matcher.search(matching_line):
                    continue
                sig_id = str(signature["id"])
                state = accumulators[sig_id]
                state["count"] = int(state["count"]) + 1
                if timestamp is not None:
                    first = state["first_timestamp"]
                    last = state["last_timestamp"]
                    if first is None or timestamp < first:
                        state["first_timestamp"] = timestamp
                    if last is None or timestamp > last:
                        state["last_timestamp"] = timestamp
                if len(state["samples"]) < 2:
                    sample = line
                    sample = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", sample)
                    sample = sample[:240]
                    state["samples"].append(sample)
    return bytes_read, timed_out


def _discover_log_files(profiles: Sequence[Tuple[Path, str]]) -> Tuple[List[Path], List[str]]:
    candidates = []
    reasons = []
    for home, _profile_id in profiles:
        log_dir = home / "logs"
        if log_dir.is_symlink():
            reasons.append("a logs directory was a symlink")
            continue
        try:
            if not log_dir.exists():
                continue
            if not log_dir.is_dir():
                reasons.append("a logs path was not a directory")
                continue
            for entry in log_dir.iterdir():
                if not ROTATED_LOG_NAME.fullmatch(entry.name):
                    continue
                try:
                    mode = entry.lstat().st_mode
                except OSError:
                    reasons.append("a log file could not be inspected")
                    continue
                if stat.S_ISLNK(mode):
                    reasons.append("a log file was a symlink and was skipped")
                    continue
                if not stat.S_ISREG(mode):
                    continue
                candidates.append(entry)
        except OSError:
            reasons.append("a logs directory could not be enumerated")
    unique = {str(path): path for path in candidates}
    ordered = list(unique.values())
    try:
        ordered.sort(key=lambda item: (-item.stat().st_mtime, item.name.casefold()))
    except OSError:
        ordered.sort(key=lambda item: item.name.casefold())
    return ordered, reasons


def scan_logs(
    profiles: Sequence[Tuple[Path, str]],
    private_ids: Sequence[Tuple[str, str]] = (),
    hosts: Sequence[str] = (),
    since_days: int = 7,
    hermes_version: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Scan bounded log tails for selected profiles; return common EMH findings."""
    if not isinstance(since_days, int) or since_days < 0 or since_days > 3650:
        raise LogScanError("since-days must be between 0 and 3650")
    signatures = _load_signatures()
    version = _version_tuple(hermes_version)
    signatures = [entry for entry in signatures if _version_applies(entry, version)]
    accumulators = {
        str(entry["id"]): {"count": 0, "first_timestamp": None, "last_timestamp": None, "samples": []}
        for entry in signatures
    }
    files, reasons = _discover_log_files(profiles)
    skipped_files = max(0, len(files) - MAX_FILES)
    if skipped_files:
        reasons.append("file-count scan budget reached")
    files = files[:MAX_FILES]
    bytes_read = 0
    files_scanned = 0
    unreadable_files = 0
    line_budget = [MAX_TOTAL_LINES]
    deadline = time.monotonic() + MAX_SCAN_SECONDS
    cutoff = _datetime.datetime.now(_datetime.timezone.utc) - _datetime.timedelta(days=since_days)
    for path in files:
        remaining_budget = MAX_TOTAL_BYTES - bytes_read
        if remaining_budget <= 0:
            skipped_files += 1
            reasons.append("total-byte scan budget reached")
            continue
        try:
            before = path.stat()
            byte_limit = min(MAX_FILE_BYTES, max(0, before.st_size), remaining_budget)
            file_bytes, timed_out = _consume_tail(
                path, byte_limit, signatures, accumulators, private_ids, hosts,
                cutoff, deadline, line_budget,
            )
            bytes_read += file_bytes
            files_scanned += 1
            if timed_out:
                skipped_files += 1
                reasons.append("time or line scan budget reached")
                break
            if line_budget[0] <= 0:
                skipped_files += 1
                reasons.append("line scan budget reached")
                break
        except (OSError, ValueError) as exc:
            unreadable_files += 1
            reasons.append("a log file could not be read ({})".format(type(exc).__name__))
    matched = {
        sig_id: int(state["count"])
        for sig_id, state in accumulators.items()
        if int(state["count"]) > 0
    }
    results = []
    for signature in signatures:
        sig_id = str(signature["id"])
        state = accumulators[sig_id]
        count = int(state["count"])
        if count == 0:
            continue
        severity = str(signature["severity"])
        status = "fail" if severity in ("high", "critical") else "warn"
        evidence = {
            "count": count,
            "first_timestamp": _timestamp_text(state["first_timestamp"]),
            "last_timestamp": _timestamp_text(state["last_timestamp"]),
            "samples": [redact(sample, private_ids, hosts)[:240] for sample in list(state["samples"][:2])],
        }
        results.append({
            "id": "logs.signature." + sig_id,
            "profile": None,
            "status": status,
            "severity": severity,
            "title": str(signature["title"]),
            "evidence": json.dumps(evidence, ensure_ascii=True, sort_keys=True),
            "provenance": {"source": "logs.signatures", "command": ["emh_logscan.py"]},
            "fix_plan": signature["fix_plan"],
        })
    if not files and not reasons:
        reasons.append("no matching Hermes log files were found")
    unknown = bool(reasons or unreadable_files or skipped_files)
    summary_evidence = {
        "files_scanned": files_scanned,
        "bytes_read": bytes_read,
        "signature_count": len(matched),
        "matched_signatures": matched,
        "unreadable_files": unreadable_files,
        "skipped_files": skipped_files,
        "reason": "; ".join(dict.fromkeys(reasons)) if unknown else None,
    }
    results.append({
        "id": "logs.scan",
        "profile": None,
        "status": "unknown" if unknown else "pass",
        "severity": "medium" if unknown else "info",
        "title": "Hermes log scan",
        "evidence": json.dumps(summary_evidence, ensure_ascii=True, sort_keys=True),
        "provenance": {"source": "logs.signatures", "command": ["emh_logscan.py"]},
        "fix_plan": None,
    })
    return results


def _profile_targets(root: Path, args: argparse.Namespace) -> Tuple[List[Tuple[Path, str]], List[str]]:
    names = _profile_names(root, args)
    targets = []
    for index, name in enumerate(names, 1):
        targets.append((_profile_home(root, name), "profile-" + str(index)))
    return targets, names


def _counts(findings: Sequence[Dict[str, object]]) -> Dict[str, int]:
    counts = {"pass": 0, "warn": 0, "fail": 0, "unsupported": 0, "unknown": 0}
    for finding in findings:
        status = str(finding.get("status", "unknown"))
        if status in counts:
            counts[status] += 1
    return counts


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--profile", action="append", metavar="NAME", help="scan one named profile (repeatable)")
    selection.add_argument("--all-profiles", action="store_true", help="scan default and discovered profiles")
    parser.add_argument("--since-days", type=int, default=7, help="ignore timestamped records older than N days (default: 7)")
    parser.add_argument("--hermes-version", help="optional Hermes semantic version for version-bounded signatures")
    parser.add_argument("--json", action="store_true", help="emit schema-versioned JSON findings")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        root = _root_for_environment()
        targets, names = _profile_targets(root, args)
        private_ids = _private_identifiers(names)
        findings = scan_logs(
            targets,
            private_ids=private_ids,
            hosts=local_host_identifiers(),
            since_days=args.since_days,
            hermes_version=args.hermes_version,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({
                "schema_version": SCHEMA_VERSION,
                "findings": [{
                    "id": "logs.scan", "profile": None, "status": "unknown", "severity": "high",
                    "title": "Hermes log scan", "evidence": json.dumps({"reason": type(exc).__name__}),
                    "provenance": {"source": "logs.signatures", "command": ["emh_logscan.py"]},
                    "fix_plan": None,
                }],
                "summary": {"counts": {"unknown": 1}},
            }, indent=2))
        else:
            print("EMH log scanner error: " + type(exc).__name__, file=sys.stderr)
        return 2
    report = {"schema_version": SCHEMA_VERSION, "findings": findings, "summary": {"counts": _counts(findings)}}
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for finding in findings:
            print("{:<42} {:<9} {}".format(finding["id"], finding["status"], finding["evidence"]))
    return 1 if any(item["status"] == "fail" for item in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
