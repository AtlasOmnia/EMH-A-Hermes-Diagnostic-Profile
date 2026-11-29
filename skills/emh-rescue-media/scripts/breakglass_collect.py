#!/usr/bin/env python3
"""EMH break-glass collector — stdlib only, no Hermes imports.

Runs on a machine where Hermes may be broken or absent. Emits a redacted
machine baseline as JSON (stdout or --out FILE). Never reads credentials,
memories, raw logs, private paths, or configuration secrets.

Usage:
  python3 breakglass_collect.py --out baseline.json
"""

import argparse
import datetime
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
from urllib.parse import urlsplit


_MAX_OUTPUT_BYTES = 64 * 1024
_OUTPUT_TRUNCATION_MARKER = b"\n[OUTPUT TRUNCATED]"
_CAPTURE_LIMIT = _MAX_OUTPUT_BYTES - len(_OUTPUT_TRUNCATION_MARKER)
_COMMAND_TIMEOUT = 15

_ASSIGNMENT_PREFIX = re.compile(
    r'''(?P<prefix>(?P<key_quote>["']?)(?P<key>[A-Za-z][A-Za-z0-9_-]*)(?P=key_quote)\s*[:=]\s*)(?!/)'''
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\w)")
_EMAIL = re.compile(r"(?i)(?<![\w@])([\w.+-]+@[\w.-]+\.[a-z]{2,})(?![\w@])")
_URL_TOKEN = re.compile(r'''(?i)\bhttps?://[^\s<>'"`,;)}]+''')
_URI_SCHEME = re.compile(r"(?i)(?<![A-Za-z0-9.+-])(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*)://")
_URI_HOME_PATH = re.compile(
    r"(?i)(?:^|[\\/])(?:Users|home)[\\/]+[^\\/?#\s]+|(?:^|[\\/])[A-Za-z]:[\\/]+Users[\\/]+[^\\/?#\s]+"
)
_PUBLIC_HOST_SUFFIXES = ("github.com", "nousresearch.com", "raw.githubusercontent.com")
_HOST_TOKEN = re.compile(
    r"(?i)(?<![A-Za-z0-9_.-])(?P<host>(?:[A-Za-z0-9_-]+\.)+[A-Za-z][A-Za-z0-9_-]*)(?![A-Za-z0-9_.-])"
)
_IPV4_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_.])(?P<address>(?:[0-9]{1,3}\.){3}[0-9]{1,3})(?![A-Za-z0-9_])"
)
_IPV6_TOKEN = re.compile(
    r"(?<![A-Za-z0-9:])(?P<address>[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]+(?:%[A-Za-z0-9_.-]+)?)(?![A-Za-z0-9:])"
)
_PATH_TOKEN = re.compile(
    r"(?<![A-Za-z0-9:/\.\-])(?<!]/)(?<!]\\\\)(?P<path>(?:[A-Za-z]:[\\/]+|\\\\|//|~/|\$HOME[\\/]|%USERPROFILE%[\\/]|/|\.\.?[\\/]|[A-Za-z0-9_.-]+[\\/])(?:[^ \t\r\n<>'\"`,;)\]}]| (?![ \t\r\n]))+)"
)
_CREDENTIAL = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|"
    r"github_pat_[A-Za-z0-9_]{16,}|"
    r"gh[pousr]_[A-Za-z0-9_]{16,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16,}|"
    r"AIza[A-Za-z0-9_-]{16,}|"
    r"hf_[A-Za-z0-9]{16,}|"
    r"xox[a-z]+-[A-Za-z0-9-]{16,}|"
    r"xai-[A-Za-z0-9_-]{16,}|"
    r"\d{8,10}:[A-Za-z0-9_-]{30,}"
    r")(?![A-Za-z0-9_-])"
)
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _normalised_key(key):
    return re.sub(r"[-_]", "", key).lower()


def _is_secret_key(key):
    normalised = _normalised_key(key)
    return any(marker in normalised for marker in (
        "apikey", "accesstoken", "refreshtoken", "authorization", "bearer",
        "password", "passwd", "secret", "cookie", "oauth", "token",
    ))


def _is_path_key(key):
    return _normalised_key(key) in {
        "path", "directory", "dir", "file", "filename", "location", "cwd", "home", "workspace",
    } or _normalised_key(key).endswith("path")


def _summarize_path(path):
    candidate = path.strip().strip("\\\"'")
    home_match = re.match(r"^/(?:Users|home)/[^/\\]+(?P<rest>[\\/].*)?$", candidate, re.IGNORECASE)
    if home_match:
        rest = home_match.group("rest") or ""
        rest = re.sub(r"(?i)([\\/](?:profiles?)[\\/])[^\\/]+", r"\1[REDACTED_PROFILE]", rest)
        return "~" + rest
    windows_home_match = re.match(
        r"^[A-Za-z]:[\\/]+Users[\\/]+[^\\/]+(?P<rest>[\\/].*)?$", candidate, re.IGNORECASE
    )
    if windows_home_match:
        rest = windows_home_match.group("rest") or ""
        rest = re.sub(r"(?i)([\\/](?:profiles?)[\\/])[^\\/]+", r"\1[REDACTED_PROFILE]", rest)
        return "~" + rest
    if re.match(r"^(?:~/|\$HOME[\\/]|%USERPROFILE%[\\/])", candidate, re.IGNORECASE):
        rest = re.sub(r"^(?:~|\$HOME|%USERPROFILE%)", "", candidate, flags=re.IGNORECASE)
        rest = re.sub(r"(?i)([\\/](?:profiles?)[\\/])[^\\/]+", r"\1[REDACTED_PROFILE]", rest)
        return "~" + rest
    if candidate.startswith(("/", "\\\\", "//")) or re.match(r"^[A-Za-z]:[\\/]", candidate):
        return "[REDACTED_PATH]"
    if candidate.startswith(("./", "../", ".\\", "..\\")) or "/" in candidate or "\\" in candidate:
        return "[REDACTED_RELATIVE_PATH]"
    return candidate


def _read_assignment_value(text, start):
    quote = text[start] if start < len(text) and text[start] in "\"'" else ""
    if not quote:
        end = start
        while end < len(text) and text[end] not in " \t\r\n,;}]":
            end += 1
        return end, text[start:end], "", True
    end = start + 1
    while end < len(text):
        if text[end] == "\\":
            end += 2
            continue
        if text[end] == quote:
            return end + 1, text[start + 1:end], quote, True
        end += 1
    return len(text), text[start + 1:], quote, False


def _redact_assignments(text):
    output = []
    cursor = 0
    for match in _ASSIGNMENT_PREFIX.finditer(text):
        if match.start() < cursor:
            continue
        value_start = match.end()
        if value_start >= len(text):
            continue
        value_end, raw_value, value_quote, closed = _read_assignment_value(text, value_start)
        if value_end <= value_start:
            continue
        key = match.group("key")
        if _is_secret_key(key):
            replacement = "[REDACTED]"
        elif _is_path_key(key):
            replacement = _summarize_path(raw_value)
        else:
            continue
        output.append(text[cursor:match.start()])
        prefix = match.group("prefix")
        closing_quote = value_quote if value_quote and closed else ""
        output.append(prefix + value_quote + replacement + closing_quote)
        cursor = value_end
    output.append(text[cursor:])
    return "".join(output)


def _uri_end(text, start):
    end = start
    while end < len(text):
        character = text[end]
        if character in "<>`;,)}]" or ord(character) in (34, 39):
            break
        if character in " \t\r\n":
            whitespace_end = end + 1
            while whitespace_end < len(text) and text[whitespace_end].isspace():
                whitespace_end += 1
            if whitespace_end - end >= 2 or text[end] != " ":
                break
            end += 1
            continue
        end += 1
    return end


def _redact_uri_paths(text):
    output = []
    cursor = 0
    for match in _URI_SCHEME.finditer(text):
        if match.start() < cursor:
            continue
        end = _uri_end(text, match.end())
        if end <= match.end():
            continue
        uri = text[match.start():end]
        output.append(text[cursor:match.start()])
        if match.group("scheme").casefold() == "file" or _URI_HOME_PATH.search(uri):
            output.append("[REDACTED_PATH]")
        else:
            output.append(uri)
        cursor = end
    output.append(text[cursor:])
    return "".join(output)


def _is_official_url(url):
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https" or parsed.username is not None or parsed.password is not None:
            return False
        if parsed.query or parsed.fragment or parsed.port is not None:
            return False
        host = parsed.hostname.lower() if parsed.hostname else ""
    except ValueError:
        return False
    path = parsed.path
    return (
        (host == "hermes-agent.nousresearch.com" and (path == "/docs" or path.startswith("/docs/")))
        or (host == "github.com" and (path == "/NousResearch/hermes-agent" or path.startswith("/NousResearch/hermes-agent/")))
        or (host == "api.github.com" and (path == "/repos/NousResearch/hermes-agent" or path.startswith("/repos/NousResearch/hermes-agent/")))
    )


def _local_host_identifiers():
    identifiers = set()
    for getter in (socket.gethostname, platform.node):
        try:
            hostname = getter()
        except (OSError, RuntimeError):
            continue
        if not isinstance(hostname, str):
            continue
        hostname = hostname.strip().rstrip(".")
        if not hostname:
            continue
        identifiers.add(hostname)
        short_name = hostname.split(".", 1)[0]
        if short_name:
            identifiers.add(short_name)
    return tuple(sorted(identifiers, key=lambda item: (-len(item), item.casefold())))


def _redact_ip_addresses(text):
    def redact_address(match):
        raw_address = match.group("address")
        address = raw_address.rstrip(".")
        trailing_punctuation = raw_address[len(address):]
        try:
            ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError:
            return raw_address
        return "[REDACTED_IP]" + trailing_punctuation

    text = _IPV6_TOKEN.sub(redact_address, text)
    return _IPV4_TOKEN.sub(redact_address, text)


def _redact_host_token(match):
    host = match.group("host").casefold()
    if host in {"state.db", "state.db-wal", "jobs.json", "skill.md"}:
        return match.group(0)
    if host.count(".") == 1 and re.search(r"\.(?:json|yaml|yml|db|log|md|py|toml|txt|sqlite)$", host):
        return match.group(0)
    if any(host == suffix or host.endswith("." + suffix) for suffix in _PUBLIC_HOST_SUFFIXES):
        return match.group(0)
    return "[REDACTED_HOST]"


def _redact_local_hostnames(text, identifiers):
    for identifier in identifiers:
        pattern = re.compile(
            "(?i)(?<![A-Za-z0-9_-])" + re.escape(identifier) + "(?![A-Za-z0-9_-])"
        )
        text = pattern.sub("[REDACTED_HOST]", text)
    return text


def redact(value, private_identifiers=(), host_identifiers=()):
    """Redact secrets, local identifiers, private URLs, and paths in text."""
    text = "" if value is None else str(value)
    text = _redact_uri_paths(text)
    text = _URL_TOKEN.sub(lambda match: match.group(0) if _is_official_url(match.group(0)) else "[REDACTED_URL]", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    text = _redact_assignments(text)
    text = _JWT.sub("[REDACTED_JWT]", text)
    text = _CREDENTIAL.sub("[REDACTED_CREDENTIAL]", text)
    text = _PHONE.sub(
        lambda match: "[REDACTED_PHONE]"
        if 10 <= sum(character.isdigit() for character in match.group(0)) <= 15
        else match.group(0),
        text,
    )
    text = _EMAIL.sub("[REDACTED_IDENTIFIER]", text)
    text = _PATH_TOKEN.sub(lambda match: _summarize_path(match.group("path")), text)
    text = _HOST_TOKEN.sub(_redact_host_token, text)
    text = _redact_ip_addresses(text)
    text = _redact_local_hostnames(text, host_identifiers)
    for identifier, marker in sorted(private_identifiers, key=lambda item: len(item[0]), reverse=True):
        if identifier and len(identifier) >= 3:
            if marker == "[REDACTED_PROFILE]":
                pattern = re.compile(r"(?<![\w-])" + re.escape(identifier) + r"(?![\w-])", re.IGNORECASE)
                text = pattern.sub(marker, text)
            else:
                text = re.sub(re.escape(identifier), marker, text, flags=re.IGNORECASE)
    return text


def _read_bounded_output(process):
    captured = bytearray()
    state = {"truncated": False}

    def collect():
        stream = process.stdout
        if stream is None:
            return
        while True:
            remaining = _CAPTURE_LIMIT - len(captured)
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
        process.wait(timeout=_COMMAND_TIMEOUT)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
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
    if timed_out:
        return None
    if state["truncated"]:
        captured.extend(_OUTPUT_TRUNCATION_MARKER)
    text = captured.decode("utf-8", errors="replace").strip()
    return text or None


def _command_for_subprocess(command):
    """Build a raw cmd.exe command line for Windows batch launchers."""
    if os.name != "nt" or os.path.splitext(command[0])[1].lower() not in (".cmd", ".bat"):
        return command
    executable, *arguments = command
    unsafe = set('%!?^&|<>"\r\n')
    if any(any(char in unsafe for char in value) for value in (executable, *arguments)):
        raise ValueError("unsafe batch-launcher argument")
    if any(not value or any(char.isspace() for char in value) for value in arguments):
        raise ValueError("unsafe batch-launcher argument")
    comspec = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
    if any(char in unsafe for char in comspec):
        raise ValueError("unsafe command processor path")
    return '{} /d /s /c "set PYTHONIOENCODING=utf-8&&set PYTHONUTF8=1&&"{}" {}"'.format(
        subprocess.list2cmdline([comspec]), executable, " ".join(arguments)
    )


def _hermes_environment():
    """Return a child-only environment that keeps Hermes Python output UTF-8."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _run(command, *, env=None):
    try:
        command = _command_for_subprocess(command)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            shell=False,
            bufsize=0,
            env=env,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return _read_bounded_output(process)


def _disk_usage_summary(hermes_home, home):
    usage_path = hermes_home if os.path.exists(hermes_home) else home
    usage = shutil.disk_usage(usage_path)
    percent_used = round(usage.used / usage.total * 100, 1) if usage.total else 0.0
    return {
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "percent_used": percent_used,
    }


def _profile_summary(output):
    names = set()
    if output:
        for line in output.splitlines():
            line = _ANSI_ESCAPE.sub("", line).strip()
            if not line or line.startswith("[OUTPUT TRUNCATED]"):
                continue
            line = re.sub(r"^[*+•-]+\s*", "", line)
            if re.fullmatch(r"(?i)(?:available\s+)?profiles?(?:\s+name)?\s*:?", line):
                continue
            if set(line) <= set("-=| "):
                continue
            name = re.split(r"\s{2,}", line, maxsplit=1)[0].split()[0].strip("*:[]()")
            if name and name.lower() not in {"name", "profile", "profiles", "no", "none"}:
                names.add(name)
    ordered = sorted(names, key=str.casefold)
    return {"count": len(ordered)}, ordered


def _sanitize_tree(value, private_identifiers, host_identifiers):
    if isinstance(value, str):
        return redact(value, private_identifiers, host_identifiers)
    if isinstance(value, dict):
        return {key: _sanitize_tree(item, private_identifiers, host_identifiers) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_tree(item, private_identifiers, host_identifiers) for item in value]
    return value


def main():
    global redact, _local_host_identifiers
    import importlib.util
    shared_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "emh-triage", "scripts", "emh_redact.py"
    )
    spec = importlib.util.spec_from_file_location("_emh_redact_shared", shared_path)
    if spec is None or spec.loader is None:
        raise ImportError("EMH shared redactor could not be loaded")
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)
    redact = shared.redact
    _local_host_identifiers = shared.local_host_identifiers

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=None, help="write baseline JSON to FILE")
    args = ap.parse_args()

    hermes_path = shutil.which("hermes")
    profile_output = (
        _run([hermes_path, "profile", "list"], env=_hermes_environment()) if hermes_path else None
    )
    profile_data, profile_names = _profile_summary(profile_output)
    user_home = os.environ.get("HOME") or os.path.expanduser("~")
    user_name = os.path.basename(os.path.normpath(user_home))
    private_identifiers = [(name, "[REDACTED_PROFILE]") for name in profile_names]
    private_identifiers.append((user_name, "[REDACTED_IDENTIFIER]"))
    host_identifiers = _local_host_identifiers()
    hermes_home = os.environ.get("HERMES_HOME") or os.path.join(os.path.expanduser("~"), ".hermes")

    baseline = {
        "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "disk": _disk_usage_summary(hermes_home, user_home),
        "hermes": {
            "on_path": hermes_path is not None,
            "version": (
                _run([hermes_path, "--version"], env=_hermes_environment()) if hermes_path else None
            ),
            "home": hermes_home,
            "profiles": profile_data,
        },
    }

    payload = json.dumps(_sanitize_tree(baseline, private_identifiers, host_identifiers), indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(payload)
        print("baseline written")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
