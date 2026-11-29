#!/usr/bin/env python3
"""Run the offline EMH checks and print only a bounded change digest."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.dont_write_bytecode = True

from emh_redact import local_host_identifiers, redact


SCHEMA_VERSION = 1
MAX_REPORT_BYTES = 2 * 1024 * 1024
MAX_DIGEST_LINES = 40
RUNNER_TIMEOUT_SECONDS = 120
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
STATUS_RANK = {"pass": 0, "info": 1, "unknown": 2, "unsupported": 2, "warn": 3, "fail": 4}


class NightlyError(Exception):
    """The check runner or persisted snapshot was not safe to use."""


def _hermes_root() -> Path:
    raw = os.environ.get("HERMES_HOME", "").strip()
    home = Path(raw).expanduser() if raw else Path.home() / ".hermes"
    if home.parent.name.casefold() == "profiles":
        return home.parent.parent
    return home


def _runner_path() -> Path:
    return Path(__file__).resolve().with_name("emh_check.py")


def _run_checks() -> Dict[str, object]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [
        sys.executable, "-B", str(_runner_path()),
        "--all-profiles", "--json", "--no-hermes-exec",
    ]
    try:
        result = subprocess.run(
            command,
            cwd=str(_runner_path().parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=RUNNER_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise NightlyError("check runner could not complete: " + type(exc).__name__) from exc
    if len(result.stdout) > MAX_REPORT_BYTES:
        raise NightlyError("check runner output exceeded the safety limit")
    if result.returncode not in (0, 1):
        raise NightlyError("check runner returned an error")
    try:
        report = json.loads(result.stdout.decode("utf-8", errors="strict"))
    except (UnicodeError, ValueError) as exc:
        raise NightlyError("check runner returned invalid JSON") from exc
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        raise NightlyError("check runner returned an unsupported report schema")
    if not isinstance(report.get("findings"), list):
        raise NightlyError("check runner report has no findings list")

    scanner_command = [
        sys.executable, "-B", str(_runner_path().with_name("emh_logscan.py")),
        "--all-profiles", "--json",
    ]
    try:
        scanner_result = subprocess.run(
            scanner_command,
            cwd=str(_runner_path().parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=RUNNER_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise NightlyError("log scanner could not complete: " + type(exc).__name__) from exc
    if len(scanner_result.stdout) > MAX_REPORT_BYTES:
        raise NightlyError("log scanner output exceeded the safety limit")
    if scanner_result.returncode not in (0, 1):
        raise NightlyError("log scanner returned an error")
    try:
        scanner_report = json.loads(scanner_result.stdout.decode("utf-8", errors="strict"))
    except (UnicodeError, ValueError) as exc:
        raise NightlyError("log scanner returned invalid JSON") from exc
    if (not isinstance(scanner_report, dict) or scanner_report.get("schema_version") != 1
            or not isinstance(scanner_report.get("findings"), list)):
        raise NightlyError("log scanner returned an unsupported report schema")
    report["findings"].extend(scanner_report["findings"])
    return report


def _finding_key(finding: Dict[str, object]) -> str:
    return str(finding.get("id", "")) + "\x1f" + str(finding.get("profile") or "")


def _finding_snapshot(report: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    findings = report["findings"]
    snapshot = {}
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        status = finding.get("status")
        if not isinstance(status, str) or status not in STATUS_RANK:
            continue
        if not isinstance(finding.get("id"), str) or not finding["id"]:
            continue
        item = {
            "id": str(finding["id"]),
            "profile": finding.get("profile"),
            "status": str(finding.get("status")),
            "severity": str(finding.get("severity", "info")),
            "title": str(finding.get("title", "")),
            "evidence": str(finding.get("evidence", "")),
        }
        snapshot[_finding_key(item)] = item
    return snapshot


def _load_snapshot(path: Path) -> Dict[str, Dict[str, object]]:
    if path.is_symlink():
        raise NightlyError("snapshot file is a symlink")
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise NightlyError("snapshot file could not be inspected") from exc
    if size > MAX_REPORT_BYTES:
        raise NightlyError("snapshot file exceeded the safety limit")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise NightlyError("snapshot file could not be read") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise NightlyError("snapshot schema is unsupported")
    findings = payload.get("findings")
    if not isinstance(findings, dict):
        raise NightlyError("snapshot has no findings map")
    cleaned = {}
    for key, finding in findings.items():
        status = finding.get("status") if isinstance(finding, dict) else None
        if isinstance(key, str) and isinstance(status, str) and status in STATUS_RANK:
            cleaned[key] = finding
    return cleaned


def _write_snapshot(state_dir: Path, path: Path, findings: Dict[str, Dict[str, object]]) -> None:
    if state_dir.is_symlink():
        raise NightlyError("state directory is a symlink")
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise NightlyError("snapshot file is a symlink")
    data = json.dumps({"schema_version": SCHEMA_VERSION, "findings": findings}, ensure_ascii=True, sort_keys=True, indent=2)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", delete=False,
            dir=str(state_dir), prefix=".snapshot-", suffix=".tmp",
        ) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(str(temporary), 0o600)
        except OSError:
            pass
        os.replace(str(temporary), str(path))
    except OSError as exc:
        raise NightlyError("snapshot could not be written inside the state directory") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def _signature_uncertain(report: Dict[str, object]) -> bool:
    return any(
        isinstance(finding, dict) and finding.get("id") == "logs.scan" and finding.get("status") == "unknown"
        for finding in report["findings"]
    )


def _compare(
    previous: Dict[str, Dict[str, object]],
    current: Dict[str, Dict[str, object]],
    preserve_missing: bool,
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]], List[Dict[str, object]], Dict[str, Dict[str, object]]]:
    new = []
    worsened = []
    resolved = []
    for key, finding in current.items():
        prior = previous.get(key)
        if prior is None:
            if finding.get("status") in ("warn", "fail"):
                new.append(finding)
            continue
        prior_status = str(prior.get("status", "unknown"))
        current_status = str(finding.get("status", "unknown"))
        if STATUS_RANK.get(current_status, -1) > STATUS_RANK.get(prior_status, -1):
            worsened.append(finding)
        elif prior_status in ("warn", "fail") and current_status == "pass":
            resolved.append(finding)
    for key, finding in previous.items():
        if key not in current and finding.get("status") in ("warn", "fail") and not preserve_missing:
            resolved.append(finding)
    next_snapshot = dict(previous) if preserve_missing else {}
    next_snapshot.update(current)
    return new, worsened, resolved, next_snapshot


def _private_identifiers() -> List[Tuple[str, str]]:
    identifiers = []
    user_home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home())
    username = Path(user_home).name
    if username:
        identifiers.append((username, "[REDACTED_IDENTIFIER]"))
    root = _hermes_root()
    profiles = root / "profiles"
    try:
        for entry in profiles.iterdir():
            if not entry.name.startswith("."):
                identifiers.append((entry.name, "[REDACTED_PROFILE]"))
    except OSError:
        pass
    return identifiers


def _render_item(label: str, finding: Dict[str, object], private_ids, hosts) -> str:
    status = str(finding.get("status", "unknown")).upper()
    identifier = str(finding.get("id", "finding"))
    title = str(finding.get("title", ""))
    evidence = redact(finding.get("evidence", ""), private_ids, hosts)
    evidence = " ".join(str(evidence).split())[:420]
    profile = finding.get("profile")
    profile_text = "" if not profile else " (" + str(redact(profile, private_ids, hosts)) + ")"
    line = "- {} [{}] {}{} — {}".format(label, status, identifier, profile_text, title)
    if evidence:
        line += ": " + evidence
    return line[:1000]


def _digest(new, worsened, resolved) -> str:
    private_ids = _private_identifiers()
    hosts = local_host_identifiers()
    lines = []
    for heading, label, items in (
        ("New findings", "NEW", new),
        ("Worsened findings", "WORSENED", worsened),
        ("Resolved findings", "RESOLVED", resolved),
    ):
        if not items:
            continue
        lines.append("## " + heading)
        for finding in items:
            lines.append(_render_item(label, finding, private_ids, hosts))
    if len(lines) > MAX_DIGEST_LINES:
        lines = lines[:MAX_DIGEST_LINES - 1] + ["- Additional changes omitted to keep this digest bounded."]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", help="snapshot directory (default: <HERMES_HOME>/emh/state)")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = _run_checks()
        state_dir = Path(args.state_dir).expanduser() if args.state_dir else _hermes_root() / "emh" / "state"
        state_dir = state_dir.absolute()
        snapshot_path = state_dir / "snapshot.json"
        previous = _load_snapshot(snapshot_path)
        current = _finding_snapshot(report)
        new, worsened, resolved, next_snapshot = _compare(
            previous, current, preserve_missing=_signature_uncertain(report),
        )
        digest = _digest(new, worsened, resolved)
        _write_snapshot(state_dir, snapshot_path, next_snapshot)
    except Exception as exc:
        print("EMH nightly runner error: " + type(exc).__name__, file=sys.stderr)
        return 1
    if digest:
        print(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
