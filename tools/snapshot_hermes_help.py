#!/usr/bin/env python3
"""Snapshot the parsed Hermes CLI command/flag surface used by EMH docs."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

sys.dont_write_bytecode = True

MAX_HELP_BYTES = 64 * 1024
TIMEOUT_SECONDS = 15
VALUE_FLAGS = {
    "--profile", "-p", "--skills", "-s", "--toolsets", "-t", "--model", "-m", "-q",
    "--query", "--prompt", "--provider", "--reasoning", "--resume", "-r", "-z", "--oneshot",
    "--usage-file", "--cpu-profile", "--in", "--since", "--subsystem", "--name", "--format",
    "--installed", "--fetch", "--ref", "--hermes", "--checks", "--out", "--output",
}
FENCE_RE = re.compile(r"(?ms)^\s*(`{3,}|~{3,})[^\n]*\n(.*?)^\s*\1\s*$")
INLINE_RE = re.compile(r"`([^`\n]+)`")
COMMAND_ROW_RE = re.compile(
    r"^\s{2,}([A-Za-z][A-Za-z0-9_-]*)(?:\s+\([^)]*\))?\s{2,}\S"
)
ALIAS_ROW_RE = re.compile(r"^\s{2,}[A-Za-z][A-Za-z0-9_-]*\s+\(([^)]*)\)")
FLAG_RE = re.compile(r"(?<![A-Za-z0-9_-])(?:--[A-Za-z0-9][A-Za-z0-9-]*|-[A-Za-z])(?![A-Za-z0-9])")


def _cli_vector(executable: Path, arguments: Sequence[str]) -> List[str]:
    path = str(executable)
    if os.name == "nt" and executable.suffix.casefold() in {".cmd", ".bat"}:
        command = subprocess.list2cmdline([path, *arguments])
        comspec = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
        return [comspec, "/d", "/s", "/c", '"' + command + '"']
    return [path, *arguments]


def _run_help(executable: Path, arguments: Sequence[str]) -> str:
    try:
        completed = subprocess.run(
            _cli_vector(executable, arguments),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TIMEOUT_SECONDS,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Hermes help probe failed: " + type(exc).__name__) from exc
    output = completed.stdout[:MAX_HELP_BYTES].decode("utf-8", errors="replace")
    if completed.returncode != 0 and not output.strip():
        raise RuntimeError("Hermes help probe returned no output")
    return output


def _help_parts(text: str) -> Tuple[Set[str], Set[str]]:
    commands = set()
    flags = {flag.casefold() for flag in FLAG_RE.findall(text)}
    usage_lines = []
    in_usage = False
    for line in text.splitlines():
        if line.strip().casefold().startswith("usage:"):
            in_usage = True
        elif in_usage and (not line.strip() or not line[:1].isspace()):
            break
        if in_usage:
            usage_lines.append(line)
    usage = "\n".join(usage_lines)
    command_groups = []
    for match in re.finditer(r"\{([^{}]+)\}", usage):
        before = usage[:match.start()]
        if re.search(r"--[A-Za-z0-9_-]+\s*$", before):
            continue
        command_groups.append(match.group(1))
    has_command_selector = "<command>" in usage or bool(command_groups)
    in_commands = False
    for line in text.splitlines():
        heading = line.strip().casefold()
        if heading in {"positional arguments:", "commands:"}:
            in_commands = True
            continue
        if heading in {"options:", "optional arguments:"}:
            in_commands = False
        if not in_commands or not has_command_selector:
            continue
        match = COMMAND_ROW_RE.match(line)
        if match:
            commands.add(match.group(1))
            alias_match = ALIAS_ROW_RE.match(line)
            if alias_match:
                commands.update(
                    value.strip() for value in alias_match.group(1).split(",")
                    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", value.strip())
                )
    if has_command_selector:
        for group in command_groups:
            for item in group.split(","):
                command = item.strip().split()[0] if item.strip() else ""
                if command and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", command):
                    commands.add(command)
    return commands, flags


def _fenced_and_inline_code(text: str) -> List[str]:
    fenced = []
    spans = []
    for match in FENCE_RE.finditer(text):
        fenced.append(match.group(2))
        spans.append((match.start(), match.end()))
    remaining = []
    cursor = 0
    for start, end in spans:
        remaining.append(text[cursor:start])
        cursor = end
    remaining.append(text[cursor:])
    inline = [match.group(1) for match in INLINE_RE.finditer("".join(remaining))]
    return fenced + inline


def _shell_tokens(line: str) -> List[str]:
    try:
        return shlex.split(line, comments=True, posix=True)
    except ValueError:
        return re.findall(r"[A-Za-z0-9_./\\-]+|--?[A-Za-z0-9_-]+", line)


def _invocations(code: str) -> Iterable[Tuple[List[str], Set[str]]]:
    for line in code.replace("\\\n", " ").splitlines():
        words_from_line = _shell_tokens(line)
        for index, token in enumerate(words_from_line):
            if token.casefold() != "hermes":
                continue
            words = []
            flags = set()
            skip_value = False
            for value in words_from_line[index + 1:]:
                if value in {";", "&&", "||", "|", "&"}:
                    break
                if skip_value:
                    skip_value = False
                    continue
                if value == "--":
                    break
                if value.startswith("-"):
                    if value.startswith("--"):
                        flag = value.split("=", 1)[0].casefold()
                    elif re.match(r"^-[A-Za-z](?:=|$)", value):
                        flag = value[:2].casefold()
                    else:
                        # Ignore malformed short-option clusters such as the documented -tui typo.
                        continue
                    flags.add(flag)
                    if "=" not in value and flag in VALUE_FLAGS:
                        skip_value = True
                    continue
                if value.startswith(("<", "[")):
                    break
                words.append(value)
            yield words, flags


def _selected_command(words: Sequence[str], children: Dict[str, Sequence[str]]) -> Optional[str]:
    path = []
    for word in words:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", word):
            break
        parent = " ".join(path)
        available = set(children.get(parent, ()))
        if not path:
            path.append(word)
        elif word in available:
            path.append(word)
        elif available:
            # A bare token under a command with subcommands is a possible drifted subcommand.
            path.append(word)
            break
        else:
            break
    return " ".join(path) if path else None


def collect_contract(root: Path) -> Dict[str, Any]:
    sources = [root / "SOUL.md", root / "README.md"]
    sources.extend(sorted((root / "skills").glob("**/SKILL.md")))
    sources.extend(sorted((root / "skills").glob("**/references/common-questions.md")))
    raw_invocations = []
    invocations = []
    flags = set()
    for source in sources:
        if not source.is_file():
            continue
        text = source.read_text(encoding="utf-8", errors="replace")
        for span in _fenced_and_inline_code(text):
            for words, invocation_flags in _invocations(span):
                if words or invocation_flags:
                    raw_invocations.append(words)
                    invocations.append({"words": words, "flags": sorted(invocation_flags)})
                    flags.update(invocation_flags)

    # Resolve nested command boundaries against the snapshot's parent/child map.
    return {"commands": raw_invocations, "flags": sorted(flags), "invocations": invocations}


def assert_contract(references: Dict[str, Any], snapshot: Dict[str, object]) -> None:
    children = snapshot.get("children", {})
    if not isinstance(children, dict):
        raise AssertionError("snapshot is missing a command tree")
    command_paths = set(snapshot.get("command_paths", []))
    available_flags = set(snapshot.get("flags", []))
    flags_by_command = snapshot.get("flags_by_command")
    if not isinstance(flags_by_command, dict):
        raise AssertionError("snapshot is missing per-command flag mappings")
    referenced_paths = set()
    for words in references.get("commands", []):
        command = _selected_command(words, children)
        if command:
            referenced_paths.add(command)
    missing_commands = sorted(referenced_paths - command_paths)
    missing_flags = sorted(set(references.get("flags", [])) - available_flags)
    missing_command_flags = []
    for invocation in references.get("invocations", []):
        words = invocation.get("words", [])
        command = _selected_command(words, children)
        command_chain = [""]
        if command:
            parts = command.split()
            command_chain.extend(" ".join(parts[:index]) for index in range(1, len(parts) + 1))
        command_flags = set()
        for path in command_chain:
            command_flags.update(flags_by_command.get(path, []))
        invalid = sorted(set(invocation.get("flags", [])) - command_flags)
        if invalid:
            missing_command_flags.append(
                (command or "hermes root", ", ".join(invalid))
            )
    missing = []
    if missing_commands:
        missing.append("command paths: " + ", ".join(missing_commands))
    if missing_flags:
        missing.append("flags: " + ", ".join(missing_flags))
    if missing_command_flags:
        missing.append("flags for command: " + "; ".join(
            command + " -> " + flags for command, flags in missing_command_flags
        ))
    if missing:
        raise AssertionError("Hermes CLI contract mismatch — " + "; ".join(missing))


def _version(executable: Path) -> str:
    output = _run_help(executable, ("--version",))
    match = re.search(r"(?i)\b(?:Hermes(?:\s+Agent)?\s+)?v?([0-9]+\.[0-9]+\.[0-9]+)", output)
    if not match:
        raise RuntimeError("could not parse Hermes version")
    return match.group(1)


def create_snapshot(executable: Path, root: Path) -> Dict[str, object]:
    version = _version(executable)
    root_help = _run_help(executable, ("--help",))
    root_commands, root_flags = _help_parts(root_help)
    children: Dict[str, Set[str]] = {"": root_commands}
    flags = set(root_flags)
    flags_by_command: Dict[str, Set[str]] = {"": set(root_flags)}
    help_cache: Dict[Tuple[str, ...], str] = {(): root_help}
    references = collect_contract(root)
    probe_paths = set()

    for words in references["commands"]:
        parent = ""
        path = []
        for word in words:
            available = children.get(parent, set())
            if word not in available:
                break
            path.append(word)
            key = tuple(path)
            probe_paths.add(key)
            if key not in help_cache:
                text = _run_help(executable, (*key, "--help"))
                help_cache[key] = text
                commands, found_flags = _help_parts(text)
                children[" ".join(key)] = commands
                flags_by_command[" ".join(key)] = set(found_flags)
                flags.update(found_flags)
            parent = " ".join(path)

    command_paths = set()
    for path in help_cache:
        if path:
            command_paths.add(" ".join(path))
        command_paths.update(
            (" ".join(path + (command,))).strip()
            for command in children.get(" ".join(path), ())
        )
    snapshot = {
        "schema_version": 1,
        "hermes_version": version,
        "source": "installed Hermes --version/--help; raw help text omitted",
        "command_paths": sorted(command_paths),
        "children": {parent: sorted(values) for parent, values in sorted(children.items())},
        "flags": sorted(flags),
        "flags_by_command": {
            command: sorted(values) for command, values in sorted(flags_by_command.items())
        },
    }
    return snapshot


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes", help="use this Hermes executable; default searches PATH")
    parser.add_argument("--output", help="snapshot JSON path; default is tests/fixtures/hermes-help/<version>.json")
    args = parser.parse_args(argv)
    candidate = Path(args.hermes).expanduser() if args.hermes else None
    if candidate is None:
        for name in ("hermes", "hermes.exe", "hermes.cmd", "hermes.bat"):
            found = shutil.which(name)
            if found:
                candidate = Path(found)
                break
    if candidate is None or not candidate.is_file():
        print("Hermes executable not found", file=sys.stderr)
        return 2
    try:
        snapshot = create_snapshot(candidate, Path(__file__).resolve().parents[1])
    except (OSError, RuntimeError) as exc:
        print("snapshot failed: " + type(exc).__name__, file=sys.stderr)
        return 2
    output = Path(args.output) if args.output else (
        Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "hermes-help" /
        ("v" + str(snapshot["hermes_version"]) + ".json")
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Wrote Hermes v{} help snapshot: {} command paths, {} flags.".format(
        snapshot["hermes_version"], len(snapshot["command_paths"]), len(snapshot["flags"])
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
