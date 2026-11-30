import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).parents[1]
SCRIPT_DIR = ROOT / "skills/emh-triage/scripts"
SCANNER = SCRIPT_DIR / "emh_logscan.py"
NIGHTLY = SCRIPT_DIR / "emh_nightly.py"
REGISTRY = ROOT / "skills/emh-triage/signatures/log_signatures.json"


SIGNATURE_CASES = {
    "provider_auth_401": (
        "API call failed (attempt 1/3, not retryable) error_type=AuthenticationError summary=HTTP 401: invalid API key",
        "HTTP 401 from origin: The target server denied access to this URL",
    ),
    "provider_forbidden_403": (
        "API call failed (attempt 1/3, not retryable) error_type=PermissionDeniedError summary=HTTP 403: Forbidden",
        "HTTP 403 from origin: The target server denied access to this URL",
    ),
    "web_fetch_forbidden": (
        "HTTP 403 from origin: The target server denied access to this URL",
        "API call failed (attempt 1/3, not retryable) error_type=PermissionDeniedError summary=HTTP 403: Forbidden",
    ),
    "provider_rate_limit_429": (
        "API call failed (attempt 1/3) error_type=RateLimitError summary=HTTP 429: rate limit exceeded",
        "HTTP 429 from origin: The target server rate-limited this fetch",
    ),
    "provider_quota_exhausted": ("insufficient_quota: provider quota exceeded", "provider quota available"),
    "model_not_found": ("The requested model was not found", "The requested model was found"),
    "context_length_exceeded": ("maximum context length exceeded for request", "context window maximum is 128k tokens"),
    "provider_timeout": (
        "API call failed (attempt 1/3) error_type=APITimeoutError summary=Request timed out waiting for the provider to respond",
        "Memory provider 'mnemosyne' prefetch timed out",
    ),
    "tool_timeout": ("Tool call timed out after 30 seconds", "tool timeout configuration is 30 seconds"),
    "delegation_failure": ("Subagent delegation failed: timed out", "Subagent delegation completed successfully"),
    "mcp_start_failure": ("MCP server failed to start", "MCP server started"),
    "mcp_connection_closed": ("MCP connection closed unexpectedly", "MCP connection closed normally after server shutdown"),
    "plugin_import_error": ("Plugin import failed: ModuleNotFoundError", "Plugin import succeeded and loaded module"),
    "provider_plugin_refused": ("Refusing to load provider plugin 'sample'", "Loading provider plugin 'sample'"),
    "skill_load_failure": ("Failed to parse skill file: invalid YAML", "Parsed skill file: valid YAML"),
    "cron_delivery_failure": ("Job 'daily' delivery error: target unavailable", "Job 'daily' delivery succeeded: target unavailable"),
    "cron_run_failure": ("Cron job execution failed", "Cron job execution completed"),
    "gateway_telegram_auth": ("Telegram bot HTTP 401: invalid token", "Telegram update id 401 processed"),
    "gateway_discord_auth": ("Discord bot HTTP 401: unauthorized", "Discord heartbeat sequence 403 completed"),
    "sqlite_locked": ("sqlite3.OperationalError: database is locked", "sqlite3.OperationalError: database is open"),
    "sqlite_io_error": ("SQLite error: disk I/O error", "SQLite error: disk I/O recovered"),
    "filesystem_permission_tcc": ("macOS TCC: Operation not permitted", "macOS TCC: Operation permitted"),
    "compression_failure": ("Context compression failed: compressor returned error", "Context compression completed successfully"),
}


def load_module(name, path):
    script_directory = str(SCRIPT_DIR)
    sys.path.insert(0, script_directory)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(script_directory)


def load_scanner():
    return load_module("emh_logscan_under_test", SCANNER)


def load_nightly():
    return load_module("emh_nightly_under_test", NIGHTLY)


def signature_by_id():
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    return {entry["id"]: entry for entry in payload["signatures"]}


def parse_scan_summary(findings):
    summary = next(item for item in findings if item["id"] == "logs.scan")
    return json.loads(summary["evidence"])


def run_nightly(home, state_dir, extra_env=None, encoding="utf-8"):
    env = dict(os.environ)
    env.update({"HERMES_HOME": str(home), "HOME": str(home.parent), "PYTHONDONTWRITEBYTECODE": "1"})
    env.pop("HERMES_PROFILE", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", str(NIGHTLY), "--state-dir", str(state_dir)],
        cwd=str(ROOT), env=env, text=True, encoding=encoding, errors="replace",
        capture_output=True, timeout=60,
    )


def tree_fingerprint(root, excluded=()):
    excluded = {Path(path).resolve() for path in excluded}
    rows = []
    for path in sorted(Path(root).rglob("*"), key=lambda item: str(item)):
        resolved = path.resolve()
        if any(resolved == item or item in resolved.parents for item in excluded):
            continue
        if path.is_file():
            rows.append((str(path.relative_to(root)), path.read_bytes()))
        elif path.is_dir():
            rows.append((str(path.relative_to(root)) + "/", b""))
    return tuple(rows)


def test_registry_is_schema_versioned_and_cites_relative_upstream_sources():
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    signatures = payload["signatures"]
    assert 15 <= len(signatures) <= 25
    assert len({item["id"] for item in signatures}) == len(signatures)
    required = {"id", "title", "regex", "severity", "applies_to", "explanation", "fix_plan", "docs", "source"}
    for item in signatures:
        assert required <= set(item)
        assert re.compile(item["regex"], re.IGNORECASE)
        assert item["applies_to"] and all(isinstance(glob, str) and glob for glob in item["applies_to"])
        assert item["severity"] in {"low", "medium", "high", "critical"}
        assert item["docs"] is None
        assert item["source"] and not Path(item["source"]).is_absolute()
        assert ".." not in Path(item["source"]).parts
        assert "\\" not in item["source"]
        assert item["fix_plan"] is None or item["fix_plan"].get("requires_approval") is True


def test_every_signature_has_a_specific_plain_action_used_by_compact_output(tmp_path):
    signatures = signature_by_id()
    logs = tmp_path / "home" / "logs"
    logs.mkdir(parents=True)
    (logs / "agent.log").write_text(
        "\n".join(positive for positive, _negative in SIGNATURE_CASES.values()) + "\n",
        encoding="utf-8",
    )

    scanner = load_scanner()
    findings = scanner.scan_logs([(tmp_path / "home", "profile-1")], since_days=7)
    by_id = {finding["id"]: finding for finding in findings}
    checker = load_module("emh_check_plain_actions", SCRIPT_DIR / "emh_check.py")
    generic = "Review the related component before changing anything."

    assert len(signatures) == len(SIGNATURE_CASES)
    for signature_id, signature in signatures.items():
        finding = by_id["logs.signature." + signature_id]
        action = signature["plain_action"]
        assert isinstance(action, str) and action.strip()
        assert "\n" not in action and "\r" not in action
        assert checker._human_action(finding) == action
        assert action != generic


def test_every_signature_has_positive_and_near_miss_negative_cases():
    signatures = signature_by_id()
    assert signatures.keys() == SIGNATURE_CASES.keys()
    for signature_id, (positive, negative) in SIGNATURE_CASES.items():
        matcher = re.compile(signatures[signature_id]["regex"], re.IGNORECASE)
        assert matcher.search(positive), signature_id
        assert not matcher.search(negative), signature_id


def test_every_registry_regex_is_bounded_on_a_64k_adversarial_line():
    signatures = signature_by_id()
    adversarial = ("mcp server " + "a" * 4096 + " HTTP " + "x" * 4096) * 8
    adversarial = adversarial[:65536]
    for signature in signatures.values():
        matcher = re.compile(signature["regex"], re.IGNORECASE)
        started = time.perf_counter()
        matcher.search(adversarial)
        elapsed = time.perf_counter() - started
        assert elapsed < 0.05, "{} took {:.3f}s".format(signature["id"], elapsed)


def test_web_fetch_403_is_a_low_severity_website_finding(tmp_path):
    signatures = signature_by_id()
    website_signature = signatures["web_fetch_forbidden"]
    assert website_signature["title"] == "Website blocked a fetch (HTTP 403)"
    assert website_signature["severity"] == "low"
    assert website_signature["fix_plan"] is None
    assert "target site refused the request" in website_signature["explanation"].lower()
    assert website_signature["source"] == "plugins/web/_common.py"

    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    (logs / "agent.log").write_text(
        "HTTP 403 from origin: The target server denied access to this URL\\n", encoding="utf-8"
    )
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    website_finding = next(item for item in findings if item["id"] == "logs.signature.web_fetch_forbidden")
    assert website_finding["severity"] == "low"
    assert website_finding["title"] == "Website blocked a fetch (HTTP 403)"
    assert website_finding["fix_plan"] is None


def test_scanner_requires_http_error_context_and_skips_prefetch_timeouts(tmp_path):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    path = logs / "agent.log"
    negatives = [
        "2026-11-29 15:49:29,401 INFO ... registered dashboard-auth provider",
        "2026-11-29 15:46:49,403 INFO ... tool chrome_dom_snapshot completed",
        "HTTP 401 from origin: The target server requires authentication",
        "HTTP 429 from origin: The target server rate-limited this fetch",
        "2026-11-29 16:20:13,429 INFO Plugin ... registered image_gen provider",
        "2026-11-29 16:20:14,430 INFO Plugin rate-limit configuration loaded",
        "Memory provider 'mnemosyne' prefetch timed out",
    ]
    path.write_text("\n".join(negatives) + "\n", encoding="utf-8")

    false_positive_findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    false_positive_ids = {item["id"] for item in false_positive_findings}
    assert not false_positive_ids.intersection({
        "logs.signature.provider_auth_401",
        "logs.signature.provider_forbidden_403",
        "logs.signature.provider_rate_limit_429",
        "logs.signature.provider_timeout",
    })

    positives = [
        "API call failed (attempt 1/3, not retryable) error_type=AuthenticationError summary=HTTP 401: invalid API key",
        "API call failed (attempt 1/3, not retryable) error_type=PermissionDeniedError summary=HTTP 403: Forbidden",
        "API call failed (attempt 1/3) error_type=RateLimitError summary=HTTP 429: rate limit exceeded",
        "API call failed (attempt 1/3) error_type=APITimeoutError summary=Request timed out waiting for the provider to respond",
    ]
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n".join(positives) + "\n")
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    for signature_id in (
        "provider_auth_401", "provider_forbidden_403", "provider_rate_limit_429", "provider_timeout",
    ):
        finding = next(item for item in findings if item["id"] == "logs.signature." + signature_id)
        assert json.loads(finding["evidence"])["count"] == 1



def test_scanner_counts_matches_and_redacts_bounded_samples(tmp_path):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    fixture_value = "sk-proj-" + "abcdefghijklmnopQRST"
    source = (
        b"2026-11-28T10:00:00Z provider returned HTTP 401 Unauthorized\r\n"
        b"2026-11-28T10:01:00Z provider returned HTTP 401 Unauthorized path=/Users/synthetic-owner/.hermes/profiles/secretprofile/config.yaml "
        + b"api" + b"_key=" + fixture_value.encode("ascii") + b" host=synthetic-host.example.net\r\n"
        + b"2026-11-28T10:02:00Z provider returned HTTP 401 Unauthorized\xff\r\n"
    )
    (logs / "agent.log").write_bytes(source)
    findings = scanner.scan_logs(
        [(profile, "profile-1")],
        private_ids=[("synthetic-owner", "[REDACTED_IDENTIFIER]"), ("secretprofile", "[REDACTED_PROFILE]")],
        hosts=["synthetic-host"],
        since_days=7,
    )
    matched = next(item for item in findings if item["id"] == "logs.signature.provider_auth_401")
    evidence = json.loads(matched["evidence"])
    assert matched["status"] in {"warn", "fail"}
    assert evidence["count"] == 3
    assert evidence["first_timestamp"].startswith("2026-11-28T10:00:00")
    assert evidence["last_timestamp"].startswith("2026-11-28T10:02:00")
    assert 1 <= len(evidence["samples"]) <= 2
    assert all(len(sample) <= 240 for sample in evidence["samples"])
    rendered = json.dumps(findings, ensure_ascii=False)
    for canary in ("synthetic-owner", "secretprofile", "synthetic-host", fixture_value, "/Users/"):
        assert canary not in rendered
    stats = parse_scan_summary(findings)
    assert stats["files_scanned"] == 1
    assert stats["bytes_read"] <= 2 * 1024 * 1024
    assert stats["matched_signatures"]["provider_auth_401"] == 3


def test_emh_check_preserves_json_valid_log_evidence_with_structured_samples(tmp_path):
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    sample = """{"type": "x", "path": "/Users/synthetic-owner/one", "python_repr": "{'type': 'value'}", "escaped": "bad\\escape", "unicode": "λ ☃"}"""
    line = (
        "2026-11-29T15:00:00Z API call failed (attempt 1/3, not retryable) "
        "error_type=AuthenticationError summary=HTTP 401: invalid API key sample=" + sample
    )
    (logs / "agent.log").write_text(line + "\n", encoding="utf-8")
    checker = load_module("emh_check_log_evidence_under_test", SCRIPT_DIR / "emh_check.py")

    findings = checker._check_log_signatures([profile], ["profile-1"], [], [], None)

    auth = next(item for item in findings if item["id"] == "logs.signature.provider_auth_401")
    assert json.loads(auth["evidence"])["samples"]


def test_scanner_reads_rotated_crlf_and_invalid_utf8_logs(tmp_path):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    (logs / "agent.log").write_bytes(b"ordinary\xff log text\r\n")
    (logs / "errors.log.1").write_bytes(b"2026-11-28 12:00:00,000 MCP server failed to start\r\n")
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    matched = next(item for item in findings if item["id"] == "logs.signature.mcp_start_failure")
    assert json.loads(matched["evidence"])["count"] == 1
    stats = parse_scan_summary(findings)
    assert stats["files_scanned"] == 2
    assert stats["bytes_read"] == len((logs / "agent.log").read_bytes()) + len((logs / "errors.log.1").read_bytes())


def test_scanner_reads_only_the_tail_per_file(tmp_path):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    path = logs / "agent.log"
    with path.open("wb") as stream:
        stream.write(b"2020-01-01T00:00:00Z SQLite error: disk I/O error\n")
        stream.write((b"routine line with no diagnostic\n" * 90000))
    assert path.stat().st_size > 2 * 1024 * 1024
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    assert not any(item["id"] == "logs.signature.sqlite_io_error" for item in findings)
    stats = parse_scan_summary(findings)
    assert stats["bytes_read"] <= 2 * 1024 * 1024
    assert stats["files_scanned"] == 1


def test_scanner_skips_old_timestamped_matches_but_keeps_recent_ones(tmp_path):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    (logs / "agent.log").write_text(
        "2020-01-01T00:00:00Z MCP server failed to start\n"
        "2026-11-28T10:00:00Z MCP server failed to start\n",
        encoding="utf-8",
    )
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    matched = next(item for item in findings if item["id"] == "logs.signature.mcp_start_failure")
    assert json.loads(matched["evidence"])["count"] == 1


def test_unreadable_log_produces_unknown_scan_finding_with_reason(tmp_path, monkeypatch):
    scanner = load_scanner()
    profile = tmp_path / "home"
    logs = profile / "logs"
    logs.mkdir(parents=True)
    path = logs / "agent.log"
    path.write_text("ordinary line\n", encoding="utf-8")
    def denied(_path):
        raise PermissionError("synthetic unreadable fixture")

    monkeypatch.setattr(scanner, "_open_regular", denied)
    findings = scanner.scan_logs([(profile, "profile-1")], since_days=7)
    summary = next(item for item in findings if item["id"] == "logs.scan")
    assert summary["status"] == "unknown"
    evidence = json.loads(summary["evidence"])
    assert evidence["unreadable_files"] == 1
    assert "PermissionError" in evidence["reason"]


def test_standalone_scanner_emits_json_for_targeted_profiles(tmp_path):
    home = tmp_path / "home"
    logs = home / "logs"
    logs.mkdir(parents=True)
    (logs / "gateway.log").write_text("MCP server failed to start\n", encoding="utf-8")
    env = dict(os.environ, HERMES_HOME=str(home), HOME=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-B", str(SCANNER), "--all-profiles", "--json"],
        cwd=str(ROOT), env=env, text=True, encoding="utf-8", capture_output=True, timeout=20,
    )
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert any(item["id"] == "logs.signature.mcp_start_failure" for item in payload["findings"])
    assert any(item["id"] == "logs.scan" for item in payload["findings"])


def test_emh_check_registers_logs_signatures_id():
    checker = load_module("emh_check_registration_under_test", SCRIPT_DIR / "emh_check.py")
    assert "logs.signatures" in checker.CHECK_IDS


def test_nightly_digest_ignores_count_and_evidence_only_changes():
    nightly = load_nightly()
    previous = {
        "logs.signature.provider_forbidden_403\x1f": {
            "id": "logs.signature.provider_forbidden_403",
            "profile": None,
            "status": "fail",
            "severity": "high",
            "title": "Provider authorization denied",
            "evidence": '{"count":94,"samples":["old evidence"]}',
        },
    }
    current = {
        "logs.signature.provider_forbidden_403\x1f": {
            "id": "logs.signature.provider_forbidden_403",
            "profile": None,
            "status": "fail",
            "severity": "high",
            "title": "Provider authorization denied",
            "evidence": '{"count":92,"samples":["new evidence"]}',
        },
    }

    new, worsened, resolved, _next_snapshot = nightly._compare(previous, current, preserve_missing=False)

    assert new == []
    assert worsened == []
    assert resolved == []
    assert nightly._digest(new, worsened, resolved) == ""



def test_nightly_reports_new_worsened_and_resolved_status_transitions_only():
    nightly = load_nightly()
    previous = {
        "pass-to-info\\x1f": {"id": "pass-to-info", "profile": None, "status": "pass", "severity": "info", "title": "A", "evidence": ""},
        "info-to-unknown\\x1f": {"id": "info-to-unknown", "profile": None, "status": "info", "severity": "info", "title": "B", "evidence": ""},
        "unknown-to-warn\\x1f": {"id": "unknown-to-warn", "profile": None, "status": "unknown", "severity": "medium", "title": "C", "evidence": ""},
        "same-rank\\x1f": {"id": "same-rank", "profile": None, "status": "unknown", "severity": "info", "title": "D", "evidence": "old"},
        "stable-fail\\x1f": {"id": "stable-fail", "profile": None, "status": "fail", "severity": "high", "title": "E", "evidence": "old count"},
        "resolved-pass\\x1f": {"id": "resolved-pass", "profile": None, "status": "warn", "severity": "medium", "title": "F", "evidence": ""},
        "resolved-absent\\x1f": {"id": "resolved-absent", "profile": None, "status": "fail", "severity": "high", "title": "G", "evidence": ""},
    }
    current = {
        "pass-to-info\\x1f": {"id": "pass-to-info", "profile": None, "status": "info", "severity": "info", "title": "A", "evidence": ""},
        "info-to-unknown\\x1f": {"id": "info-to-unknown", "profile": None, "status": "unknown", "severity": "info", "title": "B", "evidence": ""},
        "unknown-to-warn\\x1f": {"id": "unknown-to-warn", "profile": None, "status": "warn", "severity": "medium", "title": "C", "evidence": ""},
        "same-rank\\x1f": {"id": "same-rank", "profile": None, "status": "unsupported", "severity": "info", "title": "D", "evidence": "new"},
        "stable-fail\\x1f": {"id": "stable-fail", "profile": None, "status": "fail", "severity": "high", "title": "E", "evidence": "new count"},
        "resolved-pass\\x1f": {"id": "resolved-pass", "profile": None, "status": "pass", "severity": "info", "title": "F", "evidence": ""},
        "new-warn\\x1f": {"id": "new-warn", "profile": None, "status": "warn", "severity": "medium", "title": "H", "evidence": ""},
    }

    new, worsened, resolved, _next_snapshot = nightly._compare(previous, current, preserve_missing=False)

    assert {item["id"] for item in new} == {"new-warn"}
    assert {item["id"] for item in worsened} == {"pass-to-info", "info-to-unknown", "unknown-to-warn"}
    assert {item["id"] for item in resolved} == {"resolved-pass", "resolved-absent"}



def test_nightly_uses_plain_check_names_without_private_evidence():
    nightly = load_nightly()
    finding = {
        "id": "cron.job_health",
        "profile": None,
        "status": "fail",
        "title": "Cron job health",
        "evidence": "auth.json present",
    }

    rendered = nightly._render_item("WORSENED", finding, [], ())

    assert "Scheduled job health" in rendered
    assert "[FAIL]" in rendered
    assert "cron.job_health" not in rendered
    assert "auth.json present" not in rendered
    assert "{" not in rendered and "}" not in rendered


def test_nightly_digest_is_bounded_plain_and_keeps_unknown_unhealthy_and_voice():
    nightly = load_nightly()
    failed = {
        "id": "logs.signature.provider_auth_401", "profile": None, "status": "fail",
        "severity": "high", "title": "Provider authentication rejected",
        "evidence": '{"count":1,"samples":["NIGHTLY_RAW_SAMPLE"]}',
    }
    warning_a = {
        "id": "auth.expiry", "profile": "profile-1", "status": "warn",
        "severity": "medium", "title": "Auth expiry", "evidence": "private provider detail",
    }
    warning_b = {**warning_a, "profile": "profile-2"}
    unknown = {
        "id": "logs.scan", "profile": None, "status": "unknown", "severity": "medium",
        "title": "Hermes log scan", "evidence": '{"skipped_files":77}',
    }
    resolved = {
        "id": "cron.job_health", "profile": "profile-3", "status": "pass",
        "severity": "info", "title": "Cron job health", "evidence": "resolved detail",
    }

    rendered = nightly._digest([failed, warning_a, warning_b], [unknown], [resolved])
    lines = rendered.splitlines()

    assert len(lines) <= 8
    assert "[FAIL] Provider login rejected" in rendered
    assert "[WARN] Provider login expiry (2 profiles)" in rendered
    assert "Log scan coverage could not be confirmed" in rendered
    assert "not confirmed healthy" in rendered
    assert "[OK] Scheduled job health (1 profile) — resolved" in rendered
    assert "Let's stabilize this first." in lines or "Priority one: this needs attention." in lines
    assert rendered.count("Let's stabilize this first.") + rendered.count(
        "Priority one: this needs attention."
    ) == 1
    assert "NIGHTLY_RAW_SAMPLE" not in rendered
    assert "private provider detail" not in rendered
    assert "{" not in rendered and "}" not in rendered
    assert "logs.signature." not in rendered
    assert "cron.job_health" not in rendered
    assert "profiles." not in rendered
    assert not any("Log scan coverage is healthy" in line for line in lines)


def test_nightly_warn_digest_uses_one_light_line_and_verbose_details_footer():
    nightly = load_nightly()
    warning = {
        "id": "cron.job_health", "profile": "profile-1", "status": "warn",
        "severity": "medium", "title": "Cron job health", "evidence": "private detail",
    }

    rendered = nightly._digest([warning], [], [])
    lines = rendered.splitlines()

    assert len(lines) <= 8
    assert "Minor flare-up, nothing fatal." in lines or "Nothing terminal, just a few loose bandages." in lines
    assert rendered.count("Minor flare-up, nothing fatal.") + rendered.count(
        "Nothing terminal, just a few loose bandages."
    ) == 1
    assert "Details: run emh_check.py --verbose" in rendered
    assert "private detail" not in rendered




def test_nightly_keeps_fail_and_unchecked_and_counts_omitted_changes():
    nightly = load_nightly()
    failed = {
        "id": "logs.signature.provider_auth_401", "profile": None, "status": "fail",
        "severity": "high", "title": "Provider login rejected", "evidence": "private",
    }
    unknown = {
        "id": "logs.scan", "profile": None, "status": "unknown", "severity": "medium",
        "title": "Hermes log scan", "evidence": "private",
    }
    warning_ids = (
        "provider_forbidden_403", "web_fetch_forbidden", "provider_rate_limit_429",
        "provider_quota_exhausted", "context_length_exceeded", "tool_timeout",
        "delegation_failure", "mcp_start_failure", "mcp_connection_closed",
    )
    warnings = [{
        "id": "logs.signature." + signature_id, "profile": None, "status": "warn",
        "severity": "medium", "title": "Warning {}".format(index), "evidence": "private",
        "plain_action": "Review this warning.",
    } for index, signature_id in enumerate(warning_ids)]

    rendered = nightly._digest([failed] + warnings, [unknown], [])
    lines = rendered.splitlines()

    assert len(lines) <= 8
    assert "[FAIL] Provider login rejected" in rendered
    assert "[UNCHECKED] Log scan coverage could not be confirmed" in rendered
    fail_index = next(index for index, line in enumerate(lines) if "[FAIL] Provider login rejected" in line)
    unchecked_index = next(
        index for index, line in enumerate(lines)
        if "[UNCHECKED] Log scan coverage could not be confirmed" in line
    )
    assert fail_index < unchecked_index
    assert sum("[WARN] Warning " in line for line in lines) == 1
    assert "- +8 more changes" in lines
    assert lines[-1] == "Details: run emh_check.py --verbose"


def test_nightly_is_silent_when_healthy_and_when_snapshot_is_unchanged(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "state.db").write_bytes(b"")
    state = tmp_path / "snapshot-state"
    first = run_nightly(home, state)
    second = run_nightly(home, state)
    assert first.returncode == 0, first.stderr
    assert first.stdout == ""
    assert second.returncode == 0, second.stderr
    assert second.stdout == ""
    assert (state / "snapshot.json").is_file()


def test_nightly_reports_new_worsened_and_resolved_findings_and_only_writes_state_dir(tmp_path):
    home = tmp_path / "home"
    logs = home / "logs"
    logs.mkdir(parents=True)
    (home / "state.db").write_bytes(b"")
    state = tmp_path / "state"
    baseline = tree_fingerprint(tmp_path, excluded=(state,))
    healthy = run_nightly(home, state)
    assert healthy.returncode == 0, healthy.stderr
    assert healthy.stdout == ""
    assert tree_fingerprint(tmp_path, excluded=(state,)) == baseline

    log_path = logs / "gateway.log"
    fixture_value = "sk-proj-" + "abcdefghijklmnopQRST"
    fixture_marker = "«redacted:" + fixture_value + "»"
    private_sample = "NIGHTLY_PRIVATE_LOG_SAMPLE"
    log_path.write_text(
        "MCP server failed to start " + "to" + "ken" + "=" + fixture_marker
        + " " + private_sample + " host=nightly-host.example.com\n",
        encoding="utf-8",
    )
    before = tree_fingerprint(tmp_path, excluded=(state,))
    introduced = run_nightly(home, state)
    assert introduced.returncode == 0, introduced.stderr
    assert introduced.stdout
    assert "[FAIL] MCP server failed to start" in introduced.stdout
    assert "logs.signature.mcp_start_failure" not in introduced.stdout
    assert "nightly-host" not in introduced.stdout
    assert fixture_value not in introduced.stdout
    assert private_sample not in introduced.stdout
    assert "{" not in introduced.stdout and "}" not in introduced.stdout
    assert "logs.signature." not in introduced.stdout
    assert len(introduced.stdout.splitlines()) <= 8
    assert tree_fingerprint(tmp_path, excluded=(state,)) == before

    unchanged = run_nightly(home, state)
    assert unchanged.returncode == 0, unchanged.stderr
    assert unchanged.stdout == ""

    with log_path.open("a", encoding="utf-8") as stream:
        stream.write("MCP server failed to start second occurrence\n")
    changed = run_nightly(home, state)
    assert changed.returncode == 0, changed.stderr
    assert changed.stdout == ""
    stable = run_nightly(home, state)
    assert stable.returncode == 0, stable.stderr
    assert stable.stdout == ""

    log_path.write_text("", encoding="utf-8")
    after_remove = tree_fingerprint(tmp_path, excluded=(state,))
    resolved = run_nightly(home, state)
    assert resolved.returncode == 0, resolved.stderr
    assert "Resolved:" in resolved.stdout
    assert "[OK] MCP server failed to start" in resolved.stdout
    assert "logs.signature.mcp_start_failure" not in resolved.stdout
    assert len(resolved.stdout.splitlines()) <= 8
    assert tree_fingerprint(tmp_path, excluded=(state,)) == after_remove


def test_nightly_digest_falls_back_when_console_cannot_encode_arrow(tmp_path):
    home = tmp_path / "home"
    logs = home / "logs"
    logs.mkdir(parents=True)
    (home / "state.db").write_bytes(b"")
    state = tmp_path / "state"

    healthy = run_nightly(
        home, state, extra_env={"PYTHONIOENCODING": "cp1252"}, encoding="cp1252"
    )
    assert healthy.returncode == 0, healthy.stderr
    assert healthy.stdout == ""

    (logs / "gateway.log").write_text("MCP server failed to start\\n", encoding="utf-8")
    changed = run_nightly(
        home, state, extra_env={"PYTHONIOENCODING": "cp1252"}, encoding="cp1252"
    )

    assert changed.returncode == 0, changed.stderr
    assert "[FAIL] MCP server failed to start -> Check the configured MCP server command and its startup requirements." in changed.stdout
    assert "UnicodeEncodeError" not in changed.stderr


def test_nightly_does_not_overwrite_snapshot_after_runner_error(tmp_path, monkeypatch, capsys):
    module = load_nightly()
    state = tmp_path / "state"
    state.mkdir()
    snapshot = state / "snapshot.json"
    snapshot.write_text('{"schema_version":1,"findings":{}}', encoding="utf-8")
    original = snapshot.read_bytes()
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=2, stdout="", stderr="runner error"))
    result = module.main(["--state-dir", str(state)])
    output = capsys.readouterr()
    assert result != 0
    assert output.out == ""
    assert snapshot.read_bytes() == original


def test_flat_nightly_installation_runs_scanner_nightly_and_check_cli(tmp_path):
    installer = SCRIPT_DIR / "install_nightly.py"
    hermes_home = tmp_path / "hermes-home"
    state_dir = tmp_path / "nightly-state"
    logs = hermes_home / "logs"
    logs.mkdir(parents=True)
    (logs / "gateway.log").write_text("MCP server failed to start\n", encoding="utf-8")
    (hermes_home / "state.db").write_bytes(b"")

    base_env = dict(os.environ)
    base_env.update({
        "HERMES_HOME": str(hermes_home),
        "HOME": str(tmp_path),
        "PATH": "",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    })
    base_env.pop("HERMES_PROFILE", None)
    dry_run = subprocess.run(
        [sys.executable, str(installer), "--hermes-home", str(hermes_home), "--dry-run"],
        cwd=str(tmp_path), env=base_env, text=True, encoding="utf-8", capture_output=True,
        timeout=30,
    )
    assert dry_run.returncode == 0, dry_run.stderr
    assert not (hermes_home / "scripts").exists()
    assert not (hermes_home / "signatures").exists()
    assert 'hermes cron create "0 3 * * *" --name emh-nightly --script emh_nightly.py --no-agent --deliver local' in dry_run.stdout

    installed = subprocess.run(
        [sys.executable, str(installer), "--hermes-home", str(hermes_home)],
        cwd=str(tmp_path), env=base_env, text=True, encoding="utf-8", capture_output=True,
        timeout=30,
    )
    assert installed.returncode == 0, installed.stderr
    scripts = hermes_home / "scripts"
    assert {path.name for path in scripts.iterdir()} == {
        "breakglass_collect.py", "emh_check.py", "emh_logscan.py", "emh_nightly.py", "emh_redact.py",
    }
    assert {path.name for path in (hermes_home / "signatures").iterdir()} == {"log_signatures.json"}

    nightly_path = scripts / "emh_nightly.py"
    nightly_args = [sys.executable, "-B", str(nightly_path), "--state-dir", str(state_dir)]
    first = subprocess.run(
        nightly_args, cwd=str(scripts), env=base_env, text=True, encoding="utf-8", capture_output=True,
        timeout=60,
    )
    second = subprocess.run(
        nightly_args, cwd=str(scripts), env=base_env, text=True, encoding="utf-8", capture_output=True,
        timeout=60,
    )
    assert first.returncode == 0, first.stderr
    assert "[FAIL] MCP server failed to start" in first.stdout
    assert "logs.signature." not in first.stdout
    assert "{" not in first.stdout and "}" not in first.stdout
    assert len(first.stdout.splitlines()) <= 8
    assert second.returncode == 0, second.stderr
    assert second.stdout == ""
    assert (state_dir / "snapshot.json").is_file()

    check = subprocess.run(
        [sys.executable, "-B", str(scripts / "emh_check.py"), "--json"],
        cwd=str(scripts), env=base_env, text=True, encoding="utf-8", capture_output=True,
        timeout=60,
    )
    assert check.returncode in (0, 1), check.stderr
    report = json.loads(check.stdout)
    assert report["schema_version"] == 1
    assert isinstance(report["findings"], list)
    assert any(item["id"] == "logs.signature.mcp_start_failure" for item in report["findings"])
