#!/usr/bin/env python3
"""Install the standalone EMH nightly scripts into an explicit Hermes home."""

import argparse
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence, Tuple

SCRIPT_NAMES = (
    "emh_nightly.py",
    "emh_check.py",
    "emh_logscan.py",
    "emh_redact.py",
    "breakglass_collect.py",
)
SIGNATURE_NAME = "log_signatures.json"
CRON_COMMAND = (
    'hermes cron create "0 3 * * *" --name emh-nightly --script emh_nightly.py '
    "--no-agent --deliver local"
)


class InstallError(Exception):
    """An unsafe or incomplete installation request."""


def _sources() -> Tuple[Tuple[Path, Path], ...]:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parents[2]
    rows = [(script_dir / name, Path("scripts") / name) for name in SCRIPT_NAMES[:-1]]
    rows.append((repo_root / "skills" / "emh-rescue-media" / "scripts" / SCRIPT_NAMES[-1],
                 Path("scripts") / SCRIPT_NAMES[-1]))
    rows.append((repo_root / "skills" / "emh-triage" / "signatures" / SIGNATURE_NAME,
                 Path("signatures") / SIGNATURE_NAME))
    for source, _ in rows:
        if source.is_symlink() or not source.is_file():
            raise InstallError("required source file is missing or not a regular file: " + source.name)
    return tuple(rows)


def _check_directory(path: Path) -> None:
    if path.is_symlink():
        raise InstallError("refusing to use a symlink directory: " + str(path))
    if path.exists() and not path.is_dir():
        raise InstallError("destination is not a directory: " + str(path))


def _check_file(path: Path) -> None:
    if path.is_symlink():
        raise InstallError("refusing to replace a symlink: " + str(path))
    if path.exists() and not path.is_file():
        raise InstallError("destination is not a regular file: " + str(path))


def _atomic_copy(source: Path, destination: Path) -> None:
    _check_file(destination)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".emh-nightly-", dir=str(destination.parent))
    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
        os.chmod(temporary_name, stat.S_IMODE(source.stat().st_mode))
        os.replace(temporary_name, destination)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hermes-home", required=True, type=Path,
        help="target Hermes home (required; the installer never chooses a home implicitly)",
    )
    parser.add_argument("--dry-run", action="store_true", help="show planned copies without writing")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        home = args.hermes_home.expanduser().resolve()
        rows = _sources()
        scripts_dir = home / "scripts"
        signatures_dir = home / "signatures"
        _check_directory(home)
        _check_directory(scripts_dir)
        _check_directory(signatures_dir)
        destinations = []
        for source, relative in rows:
            destination = home / relative
            _check_file(destination)
            destinations.append((source, destination))
        if not args.dry_run:
            home.mkdir(parents=True, exist_ok=True)
            scripts_dir.mkdir(parents=True, exist_ok=True)
            signatures_dir.mkdir(parents=True, exist_ok=True)
            for source, destination in destinations:
                _atomic_copy(source, destination)
        action = "Would copy" if args.dry_run else "Installed"
        for source, destination in destinations:
            print("{} {} -> {}".format(action, source.name, destination))
        print("Cron job was not created. To schedule it, run:")
        print(CRON_COMMAND)
        return 0
    except (InstallError, OSError, RuntimeError) as exc:
        print("EMH nightly installer error: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
