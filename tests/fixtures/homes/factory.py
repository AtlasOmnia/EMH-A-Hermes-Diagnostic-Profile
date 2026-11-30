"""Build disposable Hermes homes and CLI shims for emh_check tests."""

import json
import os
import stat
import sys
from pathlib import Path


ROOT_HELP = """usage: hermes [-h] [--version] [-p NAME] <command> ...

positional arguments:
  <command>
    profile             Manage profiles
    doctor              Check configuration and dependencies
    cron                Cron job management

options:
  -h, --help            show this help message and exit
  --version             Show version and exit
  -p NAME, --profile NAME
                        Run against a named profile
"""
PROFILE_HELP = """usage: hermes profile [-h] {list,show}

positional arguments:
  {list,show}
    list                List all profiles
    show                Show profile details

options:
  -h, --help            show this help message and exit
"""
PROFILE_HELP_RENAMED = """usage: hermes profile [-h] {show,roster}

positional arguments:
  {show,roster}
    show                Show profile details
    roster              List all profiles (renamed command)

options:
  -h, --help            show this help message and exit
"""
CRON_HELP = """usage: hermes cron [-h] {doctor}

positional arguments:
  {doctor}
    doctor              Check cron jobs

options:
  -h, --help            show this help message and exit
"""
LEAF_HELP = """usage: hermes command [-h]

options:
  -h, --help            show this help message and exit
"""


def build_home(root, profile_names=("northstar",), *, bad_jobs=(), dangling_skills=(), unreadable_skills=(), with_wal=True):
    """Create a healthy default home and optional named-profile variations."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    _build_profile_home(root, bad_jobs="default" in bad_jobs, dangling="default" in dangling_skills,
                        unreadable="default" in unreadable_skills, with_wal=with_wal)
    profiles_root = root / "profiles"
    for name in profile_names:
        profile_home = profiles_root / name
        profile_home.mkdir(parents=True, exist_ok=True)
        (profile_home / "config.yaml").write_text("profile: synthetic\n", encoding="utf-8")
        _build_profile_home(
            profile_home,
            bad_jobs=name in bad_jobs,
            dangling=name in dangling_skills,
            unreadable=name in unreadable_skills,
            with_wal=with_wal,
        )
    return root


def _build_profile_home(home, *, bad_jobs=False, dangling=False, unreadable=False, with_wal=True):
    (home / "skills" / "triage").mkdir(parents=True, exist_ok=True)
    (home / "skills" / "triage" / "SKILL.md").write_text("synthetic skill\n", encoding="utf-8")
    if dangling:
        link = home / "skills" / "broken-skill"
        try:
            link.symlink_to(home / "missing-skill-target", target_is_directory=True)
        except (NotImplementedError, OSError) as exc:
            raise RuntimeError("directory symlinks are unavailable") from exc
    if unreadable:
        skill = home / "skills" / "triage" / "SKILL.md"
        skill.chmod(0)
    cron = home / "cron"
    cron.mkdir(parents=True, exist_ok=True)
    jobs = cron / "jobs.json"
    if bad_jobs:
        jobs.write_text("{ definitely not json\n", encoding="utf-8")
    else:
        jobs.write_text(json.dumps({"jobs": {}}) + "\n", encoding="utf-8")
    (home / "state.db").write_bytes(b"synthetic state marker\n")
    if with_wal:
        (home / "state.db-wal").write_bytes(b"wal marker\n")


def profile_listing(names, orphan_aliases=(), *, real_format=False, incomplete_profiles=(),
                    shared_push_profiles=(), warning_lines=(), deletion_prose_profiles=()):
    if real_format:
        rows = [
            " Profile                     Model                         Gateway             Alias         Distribution",
            " ──────────────────────────  ────────────────────────────  ──────────────────  ────────────  ────────────────────",
        ]
        display_names = {"default": "◆FRIDAY", "default-2": "FRIDAY-@"}
        for name in names:
            display = display_names.get(name, name)
            gateway = "delete incomplete" if name in incomplete_profiles else "stopped"
            profile_cell = display + " (" + name + ")"
            rows.append(" " + f"{profile_cell:<16}" + "  " + f"{'—':<28}" + "  "
                        + f"{gateway:<18}" + "  " + f"{'—':<12}" + "  —")
        for alias in orphan_aliases:
            rows.append(" " + f"{alias:<16}" + " " + f"{'—':<28}" + "  "
                        + f"{'orphan alias':<18}" + "  " + f"{alias:<12}" + "  —")
        rows.extend(warning_lines)
        rows.extend("⚠ Profile '{}' shares its push credential with default".format(name)
                    for name in shared_push_profiles)
        rows.extend("Deletion of profile '{}' did not finish; run hermes profile delete to finish.".format(name)
                    for name in deletion_prose_profiles)
        return "\n".join(rows) + "\n"

    rows = [
        " Profile           Model                        Gateway      Alias        Distribution",
        " ───────────────   ───────────────────────────  ───────────  ───────────  ────────────────────",
    ]
    for name in names:
        rows.append(" " + f"{name:<16}" + " " + f"{'—':<28}" + " " + f"{'stopped':<12}" + " " + f"{'—':<12}" + " —")
    for alias in orphan_aliases:
        rows.append(" " + f"{alias:<16}" + " " + f"{'—':<28}" + " " + f"{'orphan alias':<12}" + " " + f"{alias:<12}" + " —")
    return "\n".join(rows) + "\n"


def write_fake_hermes(bin_dir, *, names=("default", "northstar"), orphan_aliases=(), renamed=False,
                      version_output=None, version_exit_code=0, calls_path=None, all_calls_path=None, sleep_seconds=0,
                      real_profile_listing=False, incomplete_profiles=(), shared_push_profiles=(),
                      warning_lines=(), profile_listing_text=None):
    """Create a fake Hermes executable; use a .cmd trampoline on Windows."""
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    version_output = version_output or "Hermes Agent v0.23.5"
    profile_help = PROFILE_HELP_RENAMED if renamed else PROFILE_HELP
    listing = profile_listing_text if profile_listing_text is not None else profile_listing(
        names, orphan_aliases, real_format=real_profile_listing,
        incomplete_profiles=incomplete_profiles, shared_push_profiles=shared_push_profiles,
        warning_lines=warning_lines,
    )
    embedded = {
        "version": version_output,
        "version_exit_code": version_exit_code,
        "root_help": ROOT_HELP,
        "profile_help": profile_help,
        "cron_help": CRON_HELP,
        "leaf_help": LEAF_HELP,
        "listing": listing,
        "calls_path": str(calls_path) if calls_path else None,
        "all_calls_path": str(all_calls_path) if all_calls_path else None,
        "sleep_seconds": sleep_seconds,
    }
    # The embedded profile listing can contain Unicode glyphs; declare source encoding.
    script = (
        "# -*- coding: utf-8 -*-\n"
        "import json, sys, time\n"
        "DATA = " + repr(embedded) + "\n"
        "args = sys.argv[1:]\n"
        "if DATA['all_calls_path']:\n"
        "    with open(DATA['all_calls_path'], 'a', encoding='utf-8') as marker:\n"
        "        marker.write(' '.join(args) + '\\n')\n"
        "if DATA['sleep_seconds'] and args == ['--version']:\n"
        "    time.sleep(DATA['sleep_seconds'])\n"
        "if args == ['--version']:\n"
        "    print(DATA['version'])\n"
        "    if DATA['version_exit_code']:\n"
        "        sys.exit(DATA['version_exit_code'])\n"
        "elif args in (['--help'], ['-h']):\n"
        "    print(DATA['root_help'], end='')\n"
        "elif args == ['profile', '--help']:\n"
        "    print(DATA['profile_help'], end='')\n"
        "elif args in (['profile', 'list', '--help'], ['profile', 'roster', '--help']):\n"
        "    print(DATA['leaf_help'], end='')\n"
        "elif args == ['profile', 'list']:\n"
        "    if DATA['calls_path']:\n"
        "        with open(DATA['calls_path'], 'a', encoding='utf-8') as marker:\n"
        "            marker.write('profile list called\\n')\n"
        "    print(DATA['listing'], end='')\n"
        "elif args == ['doctor', '--help']:\n"
        "    print(DATA['leaf_help'], end='')\n"
        "elif args == ['cron', '--help']:\n"
        "    print(DATA['cron_help'], end='')\n"
        "elif args == ['cron', 'doctor', '--help']:\n"
        "    print(DATA['leaf_help'], end='')\n"
        "elif args in (['doctor'], ['cron', 'doctor']):\n"
        "    print('native checks completed')\n"
        "else:\n"
        "    print('unsupported fake invocation', file=sys.stderr)\n"
        "    sys.exit(2)\n"
    )
    if os.name == "nt":
        py_script = bin_dir / "hermes_shim.py"
        py_script.write_text(script, encoding="utf-8")
        executable = bin_dir / "hermes.cmd"
        executable.write_text(
            '@"%PYTHON%" "%~dp0hermes_shim.py" %*\r\n',
            encoding="utf-8",
        )
    else:
        executable = bin_dir / "hermes"
        executable.write_text("#!" + sys.executable + "\n" + script, encoding="utf-8")
        executable.chmod(executable.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return executable


def tree_fingerprint(root):
    """Return metadata and content hashes for a tree without following symlinks."""
    root = Path(root)
    rows = []
    paths = [root]
    if root.exists():
        paths.extend(sorted(root.rglob("*"), key=lambda path: path.as_posix()))
    for path in paths:
        relative = "." if path == root else path.relative_to(root).as_posix()
        info = path.lstat()
        row = [relative, stat.S_IMODE(info.st_mode), info.st_size, info.st_mtime_ns]
        if path.is_symlink():
            row.append(os.readlink(path))
        elif path.is_file():
            import hashlib
            row.append(hashlib.sha256(path.read_bytes()).hexdigest())
        rows.append(tuple(row))
    return tuple(rows)


def write_network_guard(directory):
    """Arrange for Python subprocesses to fail immediately on attempted sockets."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    attempts = directory / "network-attempts.log"
    (directory / "sitecustomize.py").write_text(
        "import socket\n"
        "LOG = " + repr(str(attempts)) + "\n"
        "def _deny(*args, **kwargs):\n"
        "    with open(LOG, 'a', encoding='utf-8') as log:\n"
        "        log.write('socket attempt\\n')\n"
        "    raise RuntimeError('network connect prohibited by fixture')\n"
        "socket.create_connection = _deny\n"
        "socket.socket.connect = _deny\n"
        "socket.socket.connect_ex = _deny\n",
        encoding="utf-8",
    )
    return directory
