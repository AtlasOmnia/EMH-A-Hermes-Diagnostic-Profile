import importlib.util
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "skills/emh-triage/scripts/emh_check.py"
FACTORY = ROOT / "tests/fixtures/homes/factory.py"
PROFILE_LISTING_FIXTURE = ROOT / "tests/fixtures/profile-listing-short-rows.txt"



def _arrows(text):
    """Legacy Windows consoles render the compact arrow as ASCII '->'."""
    return text.replace(" -> ", " → ")

def load_factory():
    import importlib.util
    spec = importlib.util.spec_from_file_location("emh_home_factory", FACTORY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_check():
    script_directory = str(SCRIPT.parent)
    sys.path.insert(0, script_directory)
    try:
        spec = importlib.util.spec_from_file_location("emh_check_under_test", SCRIPT)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(script_directory)


def test_factory_builds_a_windows_python_shim_with_cmd_wrapper(tmp_path, monkeypatch):
    factory = load_factory()
    monkeypatch.setattr(factory, "os", SimpleNamespace(name="nt"))

    executable = factory.write_fake_hermes(tmp_path / "bin")

    assert executable.name == "hermes.cmd"
    shim = executable.with_name("hermes_shim.py")
    assert shim.is_file()
    shim_source = shim.read_text(encoding="utf-8")
    assert shim_source.startswith("# -*- coding: utf-8 -*-\n")
    compile(shim_source, str(shim), "exec")
    wrapper = executable.read_text(encoding="utf-8")
    assert '"%PYTHON%" "%~dp0hermes_shim.py" %*' in wrapper


def test_windows_hermes_discovery_uses_pathext_launcher_names(monkeypatch):
    module = load_check()
    calls = []

    def which(name):
        calls.append(name)
        return r"C:\Hermes\hermes.cmd" if name == "hermes.cmd" else None

    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt", environ={}))
    monkeypatch.setattr(module.shutil, "which", which)

    executable = module._find_hermes()

    assert str(executable) == r"C:\Hermes\hermes.cmd"
    assert "hermes.cmd" in calls


def test_windows_batch_launcher_uses_cmd_exe_without_shell_true(monkeypatch):
    module = load_check()
    executable = Path(r"C:\Program Files\Hermes\hermes.cmd")
    monkeypatch.setattr(
        module, "os", SimpleNamespace(name="nt", environ={"COMSPEC": r"C:\Windows\System32\cmd.exe"})
    )

    command = module._command_argv(executable, ("--version",))

    assert command == [
        r"C:\Windows\System32\cmd.exe",
        "/d",
        "/s",
        "/c",
        r'set PYTHONIOENCODING=utf-8&&set PYTHONUTF8=1&&"C:\Program Files\Hermes\hermes.cmd" --version',
    ]


def test_pathext_discovery_runs_hermes_without_an_explicit_path(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    guard = factory.write_network_guard(tmp_path / "network-guard")
    env = {
        **os.environ,
        "HOME": str(tmp_path / "user-home"),
        "HERMES_HOME": str(home),
        "PYTHON": sys.executable,
        "PATH": str(executable.parent) + os.pathsep + os.environ.get("PATH", ""),
        "PYTHONPATH": str(guard),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    module = load_check()
    direct = module.run_bounded(executable, ("--version",), env=env)
    assert (direct.returncode, direct.output) == (0, "Hermes Agent v0.23.5"), (
        f"returncode={direct.returncode}; output={direct.output!r}; "
        f"command={module._command_argv(executable, ('--version',))!r}"
    )

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--json"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["hermes"]["version"] == "0.23.5"
    assert report["hermes"]["path_redacted"]


def test_run_bounded_forces_utf8_python_io_without_mutating_input_env(monkeypatch):
    module = load_check()
    supplied_env = {**os.environ, "PYTHONIOENCODING": "latin-1", "PYTHONUTF8": "0"}
    original_env = dict(supplied_env)
    observed = {}

    class FakeProcess:
        def __init__(self):
            self.stdout = io.BytesIO(b"captured")
            self.returncode = None

        def wait(self, timeout=None):
            self.returncode = 0
            return 0

    def fake_popen(command, **kwargs):
        observed.update(kwargs)
        return FakeProcess()

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    result = module.run_bounded(Path("hermes"), ("profile", "list"), env=supplied_env)

    assert result.returncode == 0
    assert result.output == "captured"
    assert observed["env"]["PYTHONIOENCODING"] == "utf-8"
    assert observed["env"]["PYTHONUTF8"] == "1"
    assert supplied_env == original_env


def run_check(tmp_path, home, executable, *arguments, network_guard=True, bytecode=True,
              extra_env=None, encoding=None):
    factory = load_factory()
    guard = factory.write_network_guard(tmp_path / "network-guard") if network_guard else None
    pythonpath = str(guard) if guard else ""
    env = {
        **os.environ,
        "HOME": "/Users/canary-user",
        "HERMES_HOME": str(home),
        "PYTHON": sys.executable,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": pythonpath,
    }
    if extra_env:
        env.update(extra_env)
    if not bytecode:
        env.pop("PYTHONDONTWRITEBYTECODE", None)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--hermes", str(executable), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding=encoding,
        timeout=45,
        check=False,
    )
    if os.environ.get("EMH_TEST_DEBUG") == "1":
        print("\n=== emh_check JSON/stdout ===\n" + result.stdout, flush=True)
        print("\n=== emh_check stderr ===\n" + result.stderr, file=sys.stderr, flush=True)
    return result


def test_default_json_run_is_standalone_read_only_and_offline(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    (home / "profiles" / "stale-directory").mkdir()
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))
    before = factory.tree_fingerprint(home)

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    after = factory.tree_fingerprint(home)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["schema_version"] == 1
    assert report["emh_version"] == "0.4.2"
    assert report["hermes"]["version"] == "0.23.5"
    assert report["mode"] == {"native": False, "network": False}
    assert report["targets"] == ["profile-1", "profile-2"]
    assert report["summary"]["counts"]["pass"] >= 1
    assert report["summary"]["counts"]["fail"] == 0
    assert before == after
    assert "network connect prohibited" not in result.stderr
    assert not (tmp_path / "network-guard" / "network-attempts.log").exists()
    ids = {finding["id"] for finding in report["findings"]}
    assert {"hermes.executable", "hermes.capabilities", "profiles.inventory", "skills.links",
            "cron.store_readable", "state.db.presence"}.issubset(ids)


@pytest.mark.parametrize(
    ("version_output", "expected_status"),
    [
        ("Hermes Agent v0.23.5" + chr(10) + "Up to date" + chr(10), "pass"),
        ("Hermes Agent v0.23.5" + chr(10), "unknown"),
    ],
)
def test_hermes_update_status_uses_only_supported_version_phrases(tmp_path, version_output, expected_status):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",), version_output=version_output)

    result = run_check(tmp_path, home, executable, "--checks", "hermes.update_available", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"]
                   if item["id"] == "hermes.update_available")
    assert finding["status"] == expected_status


def test_hermes_update_available_reuses_one_version_probe_and_shows_backup_advice(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    calls = tmp_path / "calls.log"
    output = (
        "Hermes Agent v0.23.5" + chr(10)
        + "Install directory: /opt/hermes" + chr(10)
        + "Install method: git" + chr(10)
        + "Update available: v0.23.6 — run hermes update" + chr(10)
    )
    executable = factory.write_fake_hermes(
        tmp_path / "bin", names=("default",), version_output=output, all_calls_path=calls)

    result = run_check(tmp_path, home, executable, "--checks",
                       "hermes.executable,hermes.update_available", "--json")

    assert result.returncode == 0, result.stderr
    findings = {item["id"]: item for item in json.loads(result.stdout)["findings"]}
    assert findings["hermes.executable"]["status"] == "pass"
    assert findings["hermes.update_available"]["status"] == "warn"
    assert findings["hermes.update_available"]["severity"] == "low"
    assert findings["hermes.update_available"]["title"] == "Hermes update available"
    assert calls.read_text(encoding="utf-8").splitlines() == ["--version"]

    compact = run_check(tmp_path, home, executable, "--checks", "hermes.update_available")
    assert compact.returncode == 0, compact.stderr
    assert "Hermes update available → Back up first, then update: hermes update --backup" in _arrows(compact.stdout)


def test_hermes_update_status_is_unknown_when_execution_is_skipped_or_fails(tmp_path):
    factory = load_factory()
    output = "Hermes Agent v0.23.5" + chr(10) + "Update available: v0.23.6" + chr(10)
    home = factory.build_home(tmp_path / "home", profile_names=())
    calls = tmp_path / "skipped.log"
    skipped = factory.write_fake_hermes(
        tmp_path / "bin-skipped", names=("default",), version_output=output, all_calls_path=calls)

    skipped_result = run_check(tmp_path / "skip", home, skipped,
                               "--no-hermes-exec", "--checks", "hermes.update_available", "--json")

    assert skipped_result.returncode == 0, skipped_result.stderr
    skipped_finding = next(item for item in json.loads(skipped_result.stdout)["findings"]
                            if item["id"] == "hermes.update_available")
    assert skipped_finding["status"] == "unknown"
    assert not calls.exists()

    failed = factory.write_fake_hermes(
        tmp_path / "bin-failed", names=("default",), version_output=output, version_exit_code=7)
    failed_result = run_check(tmp_path / "fail", home, failed,
                              "--checks", "hermes.update_available", "--json")
    assert failed_result.returncode == 0, failed_result.stderr
    failed_finding = next(item for item in json.loads(failed_result.stdout)["findings"]
                          if item["id"] == "hermes.update_available")
    assert failed_finding["status"] == "unknown"


def test_check_runs_log_signatures_for_targeted_profiles_and_merges_summary(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    log_dir = home / "profiles" / "northstar" / "logs"
    log_dir.mkdir()
    (log_dir / "agent.log").write_text("provider returned HTTP 401 Unauthorized" + chr(10), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    finding = next(item for item in report["findings"]
                   if item["id"] == "logs.signature.provider_auth_401")
    scan = next(item for item in report["findings"] if item["id"] == "logs.scan")
    assert finding["status"] == "fail"
    assert finding["provenance"]["source"] == "emh"
    assert scan["provenance"]["source"] == "emh"
    assert report["summary"]["counts"]["fail"] == 1
    assert json.loads(scan["evidence"])["signature_count"] == 1
    assert result.returncode == 1


def test_log_scan_is_offline_read_only_and_does_not_require_hermes(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    log_dir = home / "logs"
    log_dir.mkdir()
    (log_dir / "agent.log").write_text("MCP server failed to start" + chr(10), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    before = factory.tree_fingerprint(home)

    result = run_check(tmp_path, home, executable, "--no-hermes-exec", "--checks",
                       "logs.signatures", "--json")

    after = factory.tree_fingerprint(home)
    report = json.loads(result.stdout)
    assert {item["id"] for item in report["findings"]} == {
        "logs.scan", "logs.signature.mcp_start_failure"
    }
    finding = next(item for item in report["findings"] if item["id"] == "logs.signature.mcp_start_failure")
    assert finding["provenance"]["source"] == "emh"
    assert report["summary"]["counts"]["fail"] == 1
    assert before == after
    assert not (tmp_path / "network-guard" / "network-attempts.log").exists()
    assert result.returncode == 1


def test_real_profile_inventory_uses_ids_and_ignores_strays_warnings_and_prose(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("default-2",))
    stray = home / "profiles" / "stray-runtime-directory"
    (stray / "cron").mkdir(parents=True)
    (stray / "cron" / "jobs.json").write_text("{}\n", encoding="utf-8")
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "default-2"),
        real_profile_listing=True,
        warning_lines=("⚠ Optional profile metadata could not be read",),
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    assert inventory["status"] == "pass"
    assert "missing from Hermes: 0" in inventory["evidence"]
    assert "missing on disk: 0" in inventory["evidence"]
    assert "non-profile directories ignored: 1" in inventory["evidence"]
    assert "FRIDAY" not in result.stdout
    assert "Deletion of profile" not in result.stdout


def test_profile_inventory_is_not_traversed_without_explicit_scope(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    marker = tmp_path / "profile-list-called"
    executable = factory.write_fake_hermes(
        tmp_path / "bin", names=("default", "northstar"), calls_path=marker
    )

    result = run_check(tmp_path, home, executable, "--json")

    report = json.loads(result.stdout)
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    assert inventory["status"] == "unknown"
    assert "explicit --all-profiles" in inventory["evidence"]
    assert not marker.exists()


def test_sanitized_real_short_rows_preserve_inventory_and_profile_findings(tmp_path):
    factory = load_factory()
    listing = PROFILE_LISTING_FIXTURE.read_text(encoding="utf-8")
    assert "/Users/" not in listing
    home = factory.build_home(
        tmp_path / "home", profile_names=("alpha", "bravo", "charlie", "delta")
    )
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "alpha", "bravo", "charlie", "delta"),
        profile_listing_text=listing,
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    findings = report["findings"]
    inventory = next(item for item in findings if item["id"] == "profiles.inventory")
    assert inventory["status"] == "pass"
    assert result.returncode == 0, result.stderr
    assert "missing from Hermes: 0" in inventory["evidence"]
    incomplete = [item for item in findings if item["id"] == "profiles.delete_incomplete"]
    assert len(incomplete) == 2
    assert {item["status"] for item in incomplete} == {"warn"}
    shared = next(item for item in findings if item["id"] == "profiles.shared_push_credential")
    assert shared["status"] == "warn"
    assert "alpha" not in result.stdout
    assert "bravo" not in result.stdout


def test_deletion_prose_supplies_short_profile_names_and_incomplete_findings(tmp_path):
    factory = load_factory()
    lines = PROFILE_LISTING_FIXTURE.read_text(encoding="utf-8").splitlines()
    listing = "\n".join(
        line for line in lines if not line.strip().startswith(("alpha ", "bravo "))
    ) + "\n"
    home = factory.build_home(tmp_path / "home", profile_names=("charlie", "delta"))
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "alpha", "bravo", "charlie", "delta"),
        profile_listing_text=listing,
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    findings = report["findings"]
    inventory = next(item for item in findings if item["id"] == "profiles.inventory")
    assert inventory["status"] == "pass"
    assert "missing from Hermes: 0" in inventory["evidence"]
    assert "missing on disk: 0" in inventory["evidence"]
    assert "incomplete deletions absent from disk: 2" in inventory["evidence"]
    incomplete = [item for item in findings if item["id"] == "profiles.delete_incomplete"]
    assert len(incomplete) == 2
    assert {item["status"] for item in incomplete} == {"warn"}


def test_short_orphan_alias_row_is_counted_without_alias_column(tmp_path):
    factory = load_factory()
    listing = PROFILE_LISTING_FIXTURE.read_text(encoding="utf-8")
    listing += "  ghost-alias    —                            orphan alias\n"
    home = factory.build_home(
        tmp_path / "home", profile_names=("alpha", "bravo", "charlie", "delta")
    )
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "alpha", "bravo", "charlie", "delta"),
        profile_listing_text=listing,
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    assert inventory["status"] == "fail"
    assert "orphan alias count: 1" in inventory["evidence"]
    assert "ghost-alias" not in result.stdout


def test_real_profile_rows_emit_delete_and_shared_credential_findings(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("default-2",))
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "default-2"),
        real_profile_listing=True,
        incomplete_profiles=("default-2",),
        shared_push_profiles=("default-2",),
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    findings = report["findings"]
    inventory = next(item for item in findings if item["id"] == "profiles.inventory")
    assert inventory["status"] == "pass"
    incomplete = [item for item in findings if item["id"] == "profiles.delete_incomplete"]
    assert len(incomplete) == 1
    assert incomplete[0]["status"] == "warn"
    assert incomplete[0]["severity"] == "medium"
    assert incomplete[0]["profile"] == "profile-2"
    assert incomplete[0]["evidence"] == "Hermes reports an incomplete deletion for profile profile-2."
    assert incomplete[0]["fix_plan"]["requires_approval"] is True
    assert incomplete[0]["fix_plan"]["reversible"] is False
    assert "hermes profile delete" in incomplete[0]["fix_plan"]["summary"]
    assert "hermes profile rename" in incomplete[0]["fix_plan"]["summary"]
    shared = next(item for item in findings if item["id"] == "profiles.shared_push_credential")
    assert shared["status"] == "warn"
    assert shared["severity"] == "medium"
    assert "1" in shared["evidence"]
    assert "profile-2" in shared["evidence"]
    assert "default-2" not in result.stdout


def test_profile_inventory_reports_an_orphan_alias_without_its_name(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    executable = factory.write_fake_hermes(
        tmp_path / "bin", names=("default", "northstar"), orphan_aliases=("ghost-alias",)
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    assert inventory["status"] == "fail"
    assert "orphan alias count: 1" in inventory["evidence"]
    assert "ghost-alias" not in result.stdout


def test_dangling_skill_symlink_is_a_failed_read_only_check(tmp_path):
    factory = load_factory()
    try:
        home = factory.build_home(tmp_path / "home", profile_names=("northstar",),
                                  dangling_skills=("northstar",))
    except RuntimeError:
        pytest.skip("directory symlinks are unavailable on this host")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))
    before = factory.tree_fingerprint(home)

    result = run_check(tmp_path, home, executable, "--profile", "northstar", "--checks", "skills.links", "--json")

    report = json.loads(result.stdout)
    links = next(item for item in report["findings"] if item["id"] == "skills.links")
    assert links["status"] == "fail"
    assert "dangling symlinks: 1" in links["evidence"]
    assert before == factory.tree_fingerprint(home)


def test_malformed_cron_store_fails_without_echoing_file_contents(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=(), bad_jobs=("default",))
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    before = factory.tree_fingerprint(home)

    result = run_check(tmp_path, home, executable, "--checks", "cron.store_readable", "--json")

    report = json.loads(result.stdout)
    cron = next(item for item in report["findings"] if item["id"] == "cron.store_readable")
    assert cron["status"] == "fail"
    assert "invalid JSON" in cron["evidence"]
    assert "definitely not json" not in result.stdout
    assert before == factory.tree_fingerprint(home)


def test_state_db_presence_reports_sizes_without_opening_or_changing_database(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=(), with_wal=True)
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    before = factory.tree_fingerprint(home)
    expected_db_size = (home / "state.db").stat().st_size
    expected_wal_size = (home / "state.db-wal").stat().st_size

    result = run_check(tmp_path, home, executable, "--checks", "state.db.presence", "--json")

    report = json.loads(result.stdout)
    state = next(item for item in report["findings"] if item["id"] == "state.db.presence")
    assert state["status"] == "pass"
    assert "state.db size: {} bytes".format(expected_db_size) in state["evidence"]
    assert "WAL size: {} bytes".format(expected_wal_size) in state["evidence"]
    assert before == factory.tree_fingerprint(home)


def test_json_report_has_stable_finding_contract(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--json")

    report = json.loads(result.stdout)
    assert set(report) == {"schema_version", "emh_version", "hermes", "targets", "mode", "findings", "summary"}
    assert set(report["hermes"]) == {"path_redacted", "version", "capabilities_probed"}
    assert set(report["mode"]) == {"native", "network"}
    assert set(report["summary"]) == {"counts"}
    for finding in report["findings"]:
        assert set(finding) == {"id", "profile", "status", "severity", "title", "evidence", "provenance", "fix_plan"}
        assert finding["status"] in {"pass", "warn", "fail", "unsupported", "unknown"}
        assert finding["severity"] in {"info", "low", "medium", "high", "critical"}
        assert set(finding["provenance"]) == {"source", "command"}
        assert finding["fix_plan"] is None or finding["fix_plan"]["requires_approval"] is True


def test_profile_names_are_opaque_unless_explicitly_requested(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("sensitive-profile",))
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "sensitive-profile"))

    hidden = run_check(tmp_path, home, executable, "--all-profiles", "--json")
    visible = run_check(tmp_path, home, executable, "--all-profiles", "--show-profile-names", "--json")

    assert "sensitive-profile" not in hidden.stdout
    assert "sensitive-profile" in visible.stdout
    assert json.loads(hidden.stdout)["targets"] == ["profile-1", "profile-2"]


def test_emh_redactor_uses_the_breakglass_sanitizer():
    import importlib.util

    redactor_path = ROOT / "skills/emh-triage/scripts/emh_redact.py"
    spec = importlib.util.spec_from_file_location("emh_redact_under_test", redactor_path)
    assert spec and spec.loader
    redactor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(redactor)

    breakglass_path = ROOT / "skills/emh-rescue-media/scripts/breakglass_collect.py"
    breakglass_spec = importlib.util.spec_from_file_location("breakglass_sanitizer_under_test", breakglass_path)
    assert breakglass_spec and breakglass_spec.loader
    breakglass = importlib.util.module_from_spec(breakglass_spec)
    breakglass_spec.loader.exec_module(breakglass)
    samples = (
        "Bearer sample-secret-token",
        "path=/Users/canary/private/profile",
        "host machine.internal addr 10.8.7.6 contact person@example.invalid",
    )

    assert all(redactor.redact(sample) == breakglass.redact(sample) for sample in samples)


def test_emh_redactor_preserves_log_timestamps_and_redacts_phone_numbers():
    import importlib.util

    redactor_path = ROOT / "skills/emh-triage/scripts/emh_redact.py"
    spec = importlib.util.spec_from_file_location("timestamp_emh_redactor", redactor_path)
    assert spec and spec.loader
    redactor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(redactor)

    sample = "2026-11-23 03:49:37,699; +1 727 555 0100; (727) 555-0100; 727-555-0100"
    redacted = redactor.redact(sample)

    assert "2026-11-23 03:49:37,699" in redacted
    assert "+1 727 555 0100" not in redacted
    assert "(727) 555-0100" not in redacted
    assert "727-555-0100" not in redacted
    assert redacted.count("[REDACTED_PHONE]") == 3


@pytest.mark.parametrize("view", ["json", "table"])
def test_seeded_secrets_paths_hosts_and_identifiers_never_escape(tmp_path, view):
    factory = load_factory()
    canary_value = "sk-" + "CANARYSECRET000000000000"
    version_output = (
        "Hermes Agent v0.23.5 home=/Users/canary-user/.hermes/profiles/top-secret-profile "
        + " api" + "_key=" + canary_value
        + " host canary-host.local addr 10.9.8.7 contact canary@example.invalid"
    )
    home = factory.build_home(tmp_path / "home", profile_names=("sensitive-profile",))
    executable = factory.write_fake_hermes(
        tmp_path / "bin",
        names=("default", "sensitive-profile"),
        version_output=version_output,
    )
    arguments = ["--all-profiles"] + (["--json"] if view == "json" else [])

    result = run_check(tmp_path, home, executable, *arguments)

    assert result.returncode == 0, result.stderr
    combined = result.stdout + result.stderr
    for canary in ("/Users/canary-user", "canary-user", "top-secret-profile", canary_value,
                   "canary-host.local", "10.9.8.7", "canary@example.invalid", "sensitive-profile"):
        assert canary.casefold() not in combined.casefold()


def test_short_profile_names_are_redacted_only_as_whole_tokens():
    import importlib.util

    redactor_path = ROOT / "skills/emh-triage/scripts/emh_redact.py"
    spec = importlib.util.spec_from_file_location("short_profile_redactor", redactor_path)
    assert spec and spec.loader
    redactor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(redactor)

    breakglass_path = ROOT / "skills/emh-rescue-media/scripts/breakglass_collect.py"
    breakglass_spec = importlib.util.spec_from_file_location("short_profile_breakglass", breakglass_path)
    assert breakglass_spec and breakglass_spec.loader
    breakglass = importlib.util.module_from_spec(breakglass_spec)
    breakglass_spec.loader.exec_module(breakglass)

    names = ("rea", "uhs", "local", "default")
    private_ids = [(name, "[REDACTED_PROFILE]") for name in names]
    sentence = "Hermes version could not be read; it was already using the locale defaults."
    assert redactor.redact(sentence, private_ids) == sentence
    assert breakglass.redact(sentence, private_ids) == sentence

    path = "/Users/canary/.hermes/profiles/rea/skills"
    redacted_path = redactor.redact(path, private_ids)
    assert "rea" not in redacted_path
    assert "[REDACTED_PROFILE]" in redacted_path
    assert breakglass.redact(path, private_ids) == redacted_path


def test_static_check_title_and_known_filename_survive_redaction():
    module = load_check()

    finding = module._finding(
        "cron.job_health", "profile-1", "pass", "info", "Cron job health", "auth.json present",
        ("stat", "cron/jobs.json"), (("health", "[REDACTED_PROFILE]"),), (),
    )

    assert finding["title"] == "Cron job health"
    assert finding["evidence"] == "auth.json present"


def test_log_signature_static_title_survives_final_profile_redaction(monkeypatch):
    module = load_check()
    monkeypatch.setattr(module, "scan_logs", lambda *args, **kwargs: [{
        "id": "cron.job_health",
        "profile": None,
        "status": "pass",
        "severity": "info",
        "title": "Cron job health",
        "evidence": "auth.json present",
    }])

    finding = module._check_log_signatures(
        [Path("/synthetic/home")], ["profile-1"], [("health", "[REDACTED_PROFILE]")], [], None,
    )[0]

    assert finding["title"] == "Cron job health"
    assert finding["evidence"] == "auth.json present"



def test_runner_does_not_create_bytecode_when_environment_allows_it(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    cache = SCRIPT.parent / "__pycache__"
    before = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in cache.glob("emh_redact*.pyc")
    } if cache.exists() else {}

    result = run_check(tmp_path, home, executable, "--json", bytecode=False)

    after = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in cache.glob("emh_redact*.pyc")
    } if cache.exists() else {}
    assert result.returncode == 0, result.stderr
    assert before == after


def test_renamed_profile_list_is_unsupported_not_healthy(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",), renamed=True)

    result = run_check(tmp_path, home, executable, "--all-profiles", "--json")

    report = json.loads(result.stdout)
    capabilities = next(item for item in report["findings"] if item["id"] == "hermes.capabilities")
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    assert capabilities["status"] == "unsupported"
    assert inventory["status"] == "unsupported"


def test_no_hermes_exec_skips_every_subprocess_and_keeps_filesystem_checks(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    calls = tmp_path / "hermes-invocations"
    executable = factory.write_fake_hermes(
        tmp_path / "bin", names=("default", "northstar"), all_calls_path=calls
    )

    result = run_check(tmp_path, home, executable, "--all-profiles", "--native", "--no-hermes-exec", "--json")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert not calls.exists()
    assert report["hermes"]["version"] is None
    assert report["hermes"]["capabilities_probed"] == []
    assert report["mode"] == {"native": False, "network": False}
    executable_finding = next(item for item in report["findings"] if item["id"] == "hermes.executable")
    capabilities = next(item for item in report["findings"] if item["id"] == "hermes.capabilities")
    inventory = next(item for item in report["findings"] if item["id"] == "profiles.inventory")
    for finding in (executable_finding, capabilities, inventory):
        assert finding["status"] == "unknown"
        assert "--no-hermes-exec" in finding["evidence"]
    native = [item for item in report["findings"] if item["provenance"]["source"].startswith("native:")]
    assert native and {item["status"] for item in native} == {"unknown"}
    assert all("--no-hermes-exec" in item["evidence"] for item in native)
    assert {item["status"] for item in report["findings"]
            if item["id"] in {"skills.links", "cron.store_readable", "state.db.presence"}} == {"pass"}


def test_native_mode_discloses_side_effects_and_keeps_exit_zero_as_warning(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--native", "--json")

    report = json.loads(result.stdout)
    assert result.returncode == 0
    assert report["mode"] == {"native": True, "network": True}
    assert "may make network calls and a transient write" in result.stderr
    native = [item for item in report["findings"] if item["provenance"]["source"].startswith("native:")]
    assert {item["status"] for item in native} == {"warn"}
    assert {item["provenance"]["source"] for item in native} == {
        "native:doctor", "native:cron doctor"
    }


def test_invalid_check_identifier_is_a_runner_error_with_exit_two(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "not-a-check", "--json")

    report = json.loads(result.stdout)
    assert result.returncode == 2
    assert report["findings"][0]["id"] == "runner.error"
    assert report["findings"][0]["severity"] == "high"
    assert "not-a-check" not in result.stdout


def test_config_drift_compares_only_allowlisted_values_and_hides_values(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    (home / "config.yaml").write_text(
        "model:\n  provider: openai\n  default: model-alpha\n"
        "toolsets:\n  enabled: [filesystem, terminal]\n"
        "terminal:\n  backend: local\n"
        "memory:\n  provider: sqlite\n"
        "approvals:\n  mode: confirm\n"
        "delegation:\n  model: model-small\n" + "api" + "_key: " + "sk-" + "SYNTHETICSECRET1234567890\n",
        encoding="utf-8",
    )
    profile = home / "profiles" / "northstar" / "config.yaml"
    profile.write_text(
        "model:\n  provider: openai\n  default: model-beta\n"
        "toolsets:\n  enabled: [filesystem]\n"
        "terminal:\n  backend: local\n"
        "memory:\n  provider: sqlite\n"
        "approvals:\n  mode: confirm\n"
        "delegation:\n  model: model-small\n",
        encoding="utf-8",
    )
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(tmp_path, home, executable, "--all-profiles", "--checks", "profiles.config_drift", "--json")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    finding = next(item for item in report["findings"] if item["id"] == "profiles.config_drift")
    assert finding["status"] == "warn"
    assert "selected model" in finding["evidence"]
    assert "enabled toolsets" in finding["evidence"]
    assert "profile-1" in finding["evidence"] and "profile-2" in finding["evidence"]
    assert "model-alpha" not in result.stdout and "model-beta" not in result.stdout
    assert "SYNTHETICSECRET" not in result.stdout


def test_skill_link_farm_counts_shared_external_targets_and_dangling_links(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    shared = tmp_path / "shared-skill"
    shared.mkdir()
    (shared / "SKILL.md").write_text("synthetic", encoding="utf-8")
    links = [home / "skills" / "shared-a", home / "profiles" / "northstar" / "skills" / "shared-b"]
    try:
        for link in links:
            link.symlink_to(shared, target_is_directory=True)
        (home / "skills" / "missing-link").symlink_to(tmp_path / "missing-target", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this host")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(tmp_path, home, executable, "--all-profiles", "--checks", "skills.link_farm", "--json")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    finding = next(item for item in report["findings"] if item["id"] == "skills.link_farm")
    assert finding["status"] == "warn"
    assert "shared target count: 1" in finding["evidence"]
    assert "dangling targets: 1" in finding["evidence"]
    assert "profile-1" in finding["evidence"] and "profile-2" in finding["evidence"]
    assert str(shared) not in result.stdout and "northstar" not in result.stdout


def test_gateway_external_volume_paths_are_warned_with_approval_plan_on_macos(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": {
        "job-001": {"id": "job-001", "name": "secret-title", "prompt": "secret-prompt",
                    "enabled": True, "workdir": "/Volumes/synthetic-volume/work",
                    "script": "/Volumes/synthetic-volume/run.py"}
    }}), encoding="utf-8")
    try:
        (home / "skills" / "external-skill").symlink_to(
            "/Volumes/synthetic-volume/skill", target_is_directory=True
        )
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this host")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "gateway.external_volume_paths", "--json")

    assert result.returncode == 0, result.stderr
    findings = [item for item in json.loads(result.stdout)["findings"]
                if item["id"] == "gateway.external_volume_paths"]
    if sys.platform == "darwin":
        finding = findings[0]
        assert finding["status"] == "warn"
        assert finding["severity"] == "low"
        assert finding["fix_plan"]["requires_approval"] is True
        assert "external-mount profile count: 1" in finding["evidence"]
    else:
        assert any(item["status"] == "unsupported" and "TCC-protected location" in item["evidence"]
                   for item in findings)
    assert "secret-title" not in result.stdout and "secret-prompt" not in result.stdout
    assert "/Volumes/synthetic-volume" not in result.stdout


def test_cron_job_health_reports_issues_without_job_names_or_prompts(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    marker = "PRIVATE JOB TITLE SEED"
    prompt = "PRIVATE PROMPT SEED"
    payload = {"jobs": {
        "job-safe-id-1": {"id": "job-safe-id-1", "name": marker, "prompt": prompt,
                          "enabled": True, "state": "scheduled", "last_status": "error",
                          "last_delivery_error": "private delivery detail",
                          "next_run_at": "2000-01-01T00:00:00+00:00",
                          "schedule": {"kind": "interval", "minutes": 30},
                          "workdir": "/missing/workdir", "script": "/missing/script.py"},
        "job-safe-id-2": {"id": "job-safe-id-2", "name": "paused title", "prompt": "paused prompt",
                          "enabled": False, "state": "paused", "last_status": None,
                          "schedule": {"kind": "interval", "minutes": 10}},
    }}
    (home / "cron" / "jobs.json").write_text(json.dumps(payload), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "cron.job_health")
    assert finding["status"] == "warn"
    assert "enabled job errors: 1" in finding["evidence"]
    assert "delivery errors: 1" in finding["evidence"]
    assert "stale scheduled jobs: 1" in finding["evidence"]
    assert "missing file references: 2" in finding["evidence"]
    assert "paused jobs: 1" in finding["evidence"]
    assert marker not in result.stdout and prompt not in result.stdout
    assert "private delivery detail" not in result.stdout


def test_cron_job_health_warns_for_an_old_queued_record_without_opening_delivery_ledger(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    now = datetime.now(timezone.utc)
    old_run = (now - timedelta(hours=6, minutes=1)).isoformat()
    recent_run = (now - timedelta(hours=5, minutes=59)).isoformat()
    payload = {"jobs": {
        "queued-old": {"enabled": True, "state": "scheduled", "last_status": "delivery_queued",
                       "last_run_at": old_run},
        "queued-recent": {"enabled": True, "state": "scheduled", "last_status": "delivery_queued",
                           "last_run_at": recent_run},
        "finished-old": {"enabled": True, "state": "scheduled", "last_status": "delivered",
                          "last_run_at": old_run},
        "queued-no-time": {"enabled": True, "state": "scheduled", "last_status": "delivery_queued"},
    }}
    (home / "cron" / "jobs.json").write_text(json.dumps(payload), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "cron.job_health")
    assert finding["status"] == "warn"
    assert finding["severity"] == "low"
    assert finding["title"] == "Scheduled message record still queued (1 jobs)"
    assert "queued delivery records: 1" in finding["evidence"]
    assert not (home / "cron" / "deliveries.db").exists()

    compact = run_check(tmp_path, home, executable, "--checks", "cron.job_health")
    assert compact.returncode == 0, compact.stderr
    assert "- Scheduled message record still queued (1 jobs)" in compact.stdout
    assert "→ The message may have arrived; check with hermes cron list" in _arrows(compact.stdout)
    assert "queued delivery records" not in compact.stdout


def test_cron_job_model_call_evidence_does_not_change_status_or_enter_compact_output(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    payload = {"jobs": {
        "hourly-agent": {"enabled": True, "schedule": {"kind": "interval", "minutes": 60}},
        "unknown-agent": {"enabled": True, "no_agent": False, "schedule": {"kind": "unsupported"}},
        "local-job": {"enabled": True, "no_agent": True, "schedule": {"kind": "interval", "minutes": 15}},
        "disabled-agent": {"enabled": False, "schedule": {"kind": "interval", "minutes": 5}},
    }}
    jobs_path = home / "cron" / "jobs.json"
    jobs_path.write_text(json.dumps(payload), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    clean = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--json")

    assert clean.returncode == 0, clean.stderr
    clean_finding = next(item for item in json.loads(clean.stdout)["findings"] if item["id"] == "cron.job_health")
    assert clean_finding["status"] == "pass"
    assert "model_calling_jobs: 2" in clean_finding["evidence"]
    assert "model_calling_runs_per_day: 24.00" in clean_finding["evidence"]

    payload["jobs"]["hourly-agent"]["last_delivery_error"] = "synthetic send failure"
    jobs_path.write_text(json.dumps(payload), encoding="utf-8")
    warned = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--json")
    assert warned.returncode == 0, warned.stderr
    warned_finding = next(item for item in json.loads(warned.stdout)["findings"] if item["id"] == "cron.job_health")
    assert warned_finding["status"] == "warn"
    assert "model_calling_jobs: 2" in warned_finding["evidence"]
    assert "model_calling_runs_per_day: 24.00" in warned_finding["evidence"]

    compact = run_check(tmp_path, home, executable, "--checks", "cron.job_health")
    verbose = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--verbose")
    assert compact.returncode == verbose.returncode == 0
    assert "Scheduled job health" in compact.stdout
    for label in ("model_calling_jobs", "model_calling_runs_per_day"):
        assert label not in compact.stdout
        assert label in verbose.stdout


def test_mcp_servers_checks_stdio_commands_without_emitting_args_or_env(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    (home / "config.yaml").write_text(
        "mcp_servers:\n"
        "  missing-local:\n"
        "    command: emh-nonexistent-command\n"
        "    args: [--token, SECRET-ARG]   \n"
        "    env: {API_KEY: SECRET-ENV}\n"
        "  remote-http:\n"
        "    url: " + "https" + "://example.invalid/mcp\n"
        "    headers: {Authorization: SECRET-HEADER}\n",
        encoding="utf-8",
    )
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "mcp.servers", "--json")

    assert result.returncode == 0, result.stderr
    assert {item["id"] for item in json.loads(result.stdout)["findings"]} == {"mcp.servers"}
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "mcp.servers")
    assert finding["status"] == "warn"
    assert "stdio servers: 1" in finding["evidence"]
    assert "unresolved commands: 1" in finding["evidence"]
    assert "HTTP servers: 1" in finding["evidence"]
    assert "emh-nonexistent-command" in finding["evidence"]
    for secret in ("SECRET-ARG", "SECRET-ENV", "SECRET-HEADER", "Authorization"):
        assert secret not in result.stdout


def test_scoped_stdlib_yaml_reader_handles_realistic_mcp_and_config_drift(tmp_path, monkeypatch):
    import builtins

    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))
    command = Path(sys.executable).as_posix()

    def realistic_config(model_name, binary):
        endpoint = "https" + "://example.invalid/mcp"
        return f"""# Unrelated provider data is intentionally rich YAML.
providers:
  custom:
    setup:
      features: [tools, 'quoted, value']
      headers: &provider_headers {{X-Header: 'synthetic'}}
  secondary:
    headers: *provider_headers
model:
  provider: 'openai' # allowlisted key
  default: '{model_name}'
toolsets:
  enabled: [filesystem, 'terminal']
terminal:
  backend: local
memory:
  provider: sqlite
approvals:
  mode: confirm
delegation:
  model: small
mcp_servers: # only this block is inspected for MCP
  local-one:
    command: &local_command '{binary}'
    args: &shared_args ['-m', 'server', 'not-secret-output'] # ignored
    env: {{API_KEY: 'not-secret-output'}}
  local-two:
    command: *local_command
    args: *shared_args
    type: stdio
  remote-http:
    url: '{endpoint}'
    transport: streamable-http
    headers: {{Authorization: 'not-secret-output'}}
""".replace("\n", "\r\n")

    (home / "config.yaml").write_text(realistic_config("model-alpha", command), encoding="utf-8")
    profile_home = home / "profiles" / "northstar"
    (profile_home / "config.yaml").write_text(
        realistic_config("model-beta", "emh-nonexistent-command"), encoding="utf-8"
    )
    module = load_check()
    original_import = builtins.__import__

    def without_pyyaml(name, *args, **kwargs):
        if name == "yaml":
            raise ImportError("PyYAML intentionally unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_pyyaml)
    good = module._check_mcp_servers(home, "profile-1", [], [])
    warning = module._check_mcp_servers(profile_home, "profile-2", [], [])
    drift = module._check_config_drift(
        [home, profile_home], ["profile-1", "profile-2"], [], []
    )

    assert good["status"] == "pass"
    assert "stdio servers: 2" in good["evidence"]
    assert "HTTP servers: 1" in good["evidence"]
    assert warning["status"] == "warn"
    assert "unresolved commands: 1" in warning["evidence"]
    assert drift["status"] == "warn"
    assert "selected model" in drift["evidence"]
    assert "model-alpha" not in str((good, warning, drift))
    assert "not-secret-output" not in str((good, warning, drift))


def test_config_drift_stdlib_matches_pyyaml_for_realistic_anchored_configs(tmp_path, monkeypatch):
    import builtins
    import yaml

    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    profile_home = home / "profiles" / "northstar"
    module = load_check()

    def realistic_config(model_name, toolset_name, backend, memory_provider, delegation_model,
                         provider_name, approval_mode):
        return f"""# Shape follows Hermes config examples; values are synthetic.
providers:
  fixture-provider:
    models:
      - name: 'fixture-model'
        capabilities: [tools, 'quoted, value']
        options: {{temperature: 0.2, regions: [one, two]}}
toolset_defaults: &drift_toolsets
  enabled:
    - filesystem
    - '{toolset_name}'
  extensions:
    - name: 'fixture-extension'
      settings: {{flags: [a, b], active: true}}
  notes: |
    this unrelated anchored value may contain: colons and # markers
model:
  provider: &drift_provider '{provider_name}' # quoted scalar + comment
  default: '{model_name}'
  routing:
    candidates:
      - name: 'fallback'
        weights: [1, 2]
      - {{name: 'secondary', settings: {{enabled: true}}}}
toolsets: *drift_toolsets
terminal:
  cwd: '/work/project # not a comment'
  backend: '{backend}'
  environments:
    - [development, 'quoted, item']
memory:
  provider: '{memory_provider}'
  extensions: {{indexes: [primary, secondary]}}
approvals:
  mode: '{approval_mode}'
  rules:
    - {{name: 'fixture-rule', actions: [read, write]}}
delegation:
  model: '{delegation_model}'
  fallbacks:
    - provider: 'fixture-provider'
      model: 'fixture-small'
notes: |
  unrelated block scalar may contain: colons and # markers
  : this is block text, not an empty YAML mapping key
  this block text has an unmatched ' quote
"""

    contents = (
        realistic_config("fixture-large-a", "terminal", "local", "sqlite", "fixture-small-a",
                         "fixture-provider-a", "confirm"),
        realistic_config("fixture-large-b", "browser", "container", "memory-store", "fixture-small-b",
                         "fixture-provider-b", "review"),
    )
    for target_home, content in zip((home, profile_home), contents):
        (target_home / "config.yaml").write_bytes(content.replace("\n", "\r\n").encode("utf-8"))

    expected = module._check_config_drift(
        [home, profile_home], ["profile-1", "profile-2"], [], []
    )

    original_import = builtins.__import__

    def without_pyyaml(name, *args, **kwargs):
        if name == "yaml":
            raise ImportError("PyYAML intentionally unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_pyyaml)
    fallback = module._check_config_drift(
        [home, profile_home], ["profile-1", "profile-2"], [], []
    )

    expected_keys = (
        "model provider", "selected model", "enabled toolsets", "terminal backend",
        "memory provider", "approval mode", "delegation model",
    )
    assert expected["status"] == "warn"
    assert all(key in expected["evidence"] for key in expected_keys)
    assert fallback["status"] == expected["status"]
    assert fallback["evidence"] == expected["evidence"]


def test_malformed_mcp_servers_block_is_unknown_without_pyyaml(tmp_path, monkeypatch):
    import builtins

    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    malformed = "providers:" + chr(10) + "  irrelevant: [one, two]" + chr(10)
    malformed += "mcp_servers:" + chr(10) + "  malformed entry" + chr(10)
    malformed += "    command: python3" + chr(10)
    (home / "config.yaml").write_text(malformed, encoding="utf-8")
    module = load_check()
    original_import = builtins.__import__

    def without_pyyaml(name, *args, **kwargs):
        if name == "yaml":
            raise ImportError("PyYAML intentionally unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_pyyaml)

    finding = module._check_mcp_servers(home, "profile-1", [], [])

    assert finding["status"] == "unknown"


def test_mcp_servers_without_config_has_no_entries_not_unknown(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    module = load_check()

    finding = module._check_mcp_servers(home, "profile-1", [], [])

    assert finding["status"] == "pass"
    assert "stdio servers: 0" in finding["evidence"]
    assert "HTTP servers: 0" in finding["evidence"]


def test_auth_expiry_reports_metadata_only_by_provider(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    soon = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    payload = {
        "version": 1,
        "providers": {
            "synthetic-expired": {("access" + "_token"): "SECRET-ACCESS-TOKEN", "email": "person@example.invalid",
                                  "expires_at": "2000-01-01T00:00:00+00:00"},
            "synthetic-soon": {("refresh" + "_token"): "SECRET-REFRESH-TOKEN", "account_id": "PRIVATE-ID",
                                "expires_at": soon},
            "synthetic-no-expiry": {("access" + "_token"): "SECRET-NO-EXPIRY"},
        },
    }
    (home / "auth.json").write_text(json.dumps(payload), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "auth.expiry", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "auth.expiry")
    assert finding["status"] == "warn"
    assert "synthetic-expired: past" in finding["evidence"]
    assert "synthetic-soon: within 7 days" in finding["evidence"]
    assert "synthetic-no-expiry: no expiry timestamp" in finding["evidence"]
    for secret in ("SECRET-ACCESS-TOKEN", "SECRET-REFRESH-TOKEN", "SECRET-NO-EXPIRY", "person@example.invalid", "PRIVATE-ID"):
        assert secret not in result.stdout


def test_state_db_wal_warns_above_threshold_using_metadata_only(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=(), with_wal=False)
    wal_path = home / "state.db-wal"
    wal_path.touch()
    wal_path.touch()
    with wal_path.open("r+b") as handle:
        handle.truncate(256 * 1024 * 1024 + 1)
    before = wal_path.stat()
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "state.db.wal", "--json")

    after = wal_path.stat()
    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "state.db.wal")
    assert finding["status"] == "warn"
    assert "WAL size: {} bytes".format(256 * 1024 * 1024 + 1) in finding["evidence"]
    assert "Database size:" in finding["evidence"]
    assert before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns


def test_config_drift_single_profile_is_unsupported_not_a_runner_error(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    (home / "config.yaml").write_text("model:\n  provider: openai\n", encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--all-profiles", "--checks", "profiles.config_drift", "--json")

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    finding = next(item for item in report["findings"] if item["id"] == "profiles.config_drift")
    assert finding["status"] == "unsupported"
    assert report["summary"]["counts"]["unsupported"] == 1


def test_shared_skill_target_without_other_issues_is_pass_not_a_runner_error(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    shared = tmp_path / "shared-skill"
    shared.mkdir()
    (shared / "SKILL.md").write_text("synthetic", encoding="utf-8")
    try:
        (home / "skills" / "shared-a").symlink_to(shared, target_is_directory=True)
        (home / "profiles" / "northstar" / "skills" / "shared-b").symlink_to(shared, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this host")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(tmp_path, home, executable, "--all-profiles", "--checks", "skills.link_farm", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "skills.link_farm")
    assert finding["status"] == "pass"
    assert "shared target count: 1" in finding["evidence"]


def test_paused_cron_jobs_without_issues_are_pass_not_a_runner_error(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": {
        "paused-id": {"id": "paused-id", "state": "paused", "enabled": False,
                      "schedule": {"kind": "interval", "minutes": 10}}
    }}), encoding="utf-8")
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    result = run_check(tmp_path, home, executable, "--checks", "cron.job_health", "--json")

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"] if item["id"] == "cron.job_health")
    assert finding["status"] == "pass"
    assert "paused jobs: 1" in finding["evidence"]


def test_gateway_external_mount_finding_uses_allowed_status_on_non_macos(tmp_path, monkeypatch):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": {
        "mount-id": {"workdir": "/synthetic-mount/work"}
    }}), encoding="utf-8")
    module = load_check()
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "_gateway_runner_present", lambda: False)
    monkeypatch.setattr(module, "_is_external_mount_path", lambda path: True)

    findings = module._check_gateway_external_paths([home], ["profile-1"], [], [])
    summary = module._summary(findings)

    assert [item["status"] for item in findings] == ["warn", "unsupported"]
    assert summary["counts"]["warn"] == 1
    assert summary["counts"]["unsupported"] == 1


def test_default_human_output_is_compact_private_and_uses_serious_doctor_voice(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    logs = home / "logs"
    logs.mkdir()
    sample = "PRIVATE_LOG_SAMPLE_401"
    (logs / "gateway.log").write_text(
        "provider returned HTTP 401 Unauthorized " + sample + "\\n", encoding="utf-8"
    )
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(tmp_path, home, executable, "--all-profiles")

    assert result.returncode == 1, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].startswith("EMH Check — ")
    assert len(lines) <= 15
    assert "Provider login rejected" in result.stdout
    assert "Let's stabilize this first." in lines or "Priority one: this needs attention." in lines
    assert sample not in result.stdout
    assert "{" not in result.stdout and "}" not in result.stdout
    assert "logs.signature." not in result.stdout
    assert not any(line.startswith("profile-") for line in lines)
    assert result.stdout.count("Let's stabilize this first.") + result.stdout.count(
        "Priority one: this needs attention."
    ) == 1


def test_default_human_output_falls_back_when_console_cannot_encode_arrow(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    logs = home / "logs"
    logs.mkdir()
    (logs / "gateway.log").write_text(
        "provider returned HTTP 401 Unauthorized\\n", encoding="utf-8"
    )
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))

    result = run_check(
        tmp_path, home, executable, "--all-profiles",
        extra_env={"PYTHONIOENCODING": "cp1252"}, encoding="cp1252",
    )

    assert result.returncode == 1, result.stderr
    assert "Provider login rejected -> Check API keys with hermes auth list." in result.stdout
    assert "UnicodeEncodeError" not in result.stderr


def test_human_renderer_bounds_typical_and_all_pass_outputs_without_leaks():
    module = load_check()
    profiles = ["profile-{}".format(index) for index in range(1, 26)]
    findings = [{
        "id": "logs.signature.provider_auth_401", "profile": None, "status": "fail",
        "severity": "high", "title": "Provider authentication rejected",
        "evidence": '{"count":1,"samples":["RAW_LOG_SAMPLE"]}',
    }]
    findings.extend({
        "id": check_id, "profile": profile, "status": "warn", "severity": "medium",
        "title": title, "evidence": "synthetic evidence",
    } for check_id, title, profile in (
        ("auth.expiry", "Provider login expiry", profiles[0]),
        ("auth.expiry", "Provider login expiry", profiles[1]),
        ("auth.expiry", "Provider login expiry", profiles[2]),
        ("cron.job_health", "Scheduled job health", profiles[3]),
        ("cron.job_health", "Scheduled job health", profiles[4]),
        ("skills.link_farm", "Shared skill links", profiles[5]),
        ("skills.link_farm", "Shared skill links", profiles[6]),
        ("gateway.external_volume_paths", "Gateway external paths", profiles[7]),
    ))
    findings.extend({
        "id": check_id, "profile": None, "status": "unknown", "severity": "medium",
        "title": title, "evidence": '{"reason":"not verified"}',
    } for check_id, title in (
        ("profiles.inventory", "Profile inventory"),
        ("logs.scan", "Hermes log scan"),
    ))
    report = {
        "emh_version": "0.4.2", "targets": profiles, "mode": {"native": False},
        "findings": findings,
        "summary": {"counts": {"pass": 172, "warn": 8, "fail": 1, "unsupported": 0, "unknown": 2}},
    }

    rendered = module._render_human(report)
    lines = rendered.splitlines()

    assert len(lines) <= 15
    assert "UNCHECKED (not confirmed healthy):" in rendered
    assert "Provider login rejected" in rendered
    assert "RAW_LOG_SAMPLE" not in rendered
    assert "{" not in rendered and "}" not in rendered
    assert "profiles." not in rendered and "logs.signature." not in rendered
    assert not any(line.startswith("- Profile inventory healthy") for line in lines)
    assert sum(line in {"Let's stabilize this first.", "Priority one: this needs attention."}
               for line in lines) == 1

    healthy = {
        "emh_version": "0.4.2", "targets": profiles[:1], "mode": {"native": False},
        "findings": [],
        "summary": {"counts": {"pass": 4, "warn": 0, "fail": 0, "unsupported": 0, "unknown": 0}},
    }
    healthy_lines = module._render_human(healthy).splitlines()
    assert len(healthy_lines) <= 3
    assert sum(line in {
        "All vitals normal. I'll be in sickbay if you invent a new crisis.",
        "Nothing broken. Almost disappointing.",
        "Minor flare-up, nothing fatal.",
    } for line in healthy_lines) == 1


def test_compact_output_keeps_fail_and_unchecked_and_counts_trimmed_warnings():
    module = load_check()
    findings = [
        {
            "id": "logs.signature.provider_auth_401", "profile": None, "status": "fail",
            "severity": "high", "title": "Provider login rejected", "evidence": "private",
        },
        {
            "id": "logs.signature.model_not_found", "profile": None, "status": "fail",
            "severity": "high", "title": "Provider model not found", "evidence": "private",
        },
        {
            "id": "profiles.inventory", "profile": None, "status": "unknown",
            "severity": "medium", "title": "Profile inventory", "evidence": "private",
        },
        {
            "id": "logs.scan", "profile": None, "status": "unknown",
            "severity": "medium", "title": "Hermes log scan", "evidence": "private",
        },
    ]
    findings.extend({
        "id": "logs.signature.warning_{}".format(index), "profile": None, "status": "warn",
        "severity": "medium", "title": "Warning {}".format(index), "evidence": "private",
        "plain_action": "Review this warning.",
    } for index in range(8))
    report = {
        "emh_version": "0.4.2", "targets": ["profile-1"], "mode": {"native": False},
        "findings": findings,
        "summary": {"counts": {"pass": 172, "warn": 8, "fail": 2, "unsupported": 0, "unknown": 2}},
    }

    rendered = module._render_human(report)
    lines = rendered.splitlines()

    assert len(lines) <= 15
    assert "Provider login rejected" in rendered
    assert "Provider model not found" in rendered
    assert "Profile roster could not be confirmed" in rendered
    assert "Log scan coverage could not be confirmed" in rendered
    assert lines.index("FAIL:") < lines.index("UNCHECKED (not confirmed healthy):") < lines.index("WARN:")
    assert sum(line.startswith("- Warning ") for line in lines) == 4
    assert "- +4 more warnings (use --verbose)" in lines
    assert lines[-1] == "Details: run again with --verbose | Machine output: --json"


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("builtin", "pass"),
        ("bundled", "pass"),
        ("empty-bundled", "warn"),
        ("home-plugin", "pass"),
        ("unresolved-install", "unknown"),
        ("entry-point", "unknown"),
        ("invalid-provider-shape", "unknown"),
        ("unreadable-config", "unknown"),
    ],
)
def test_memory_provider_ready_checks_presence_without_exposing_config_or_mutating_trees(
        tmp_path, scenario, expected):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    bundled = tmp_path / "hermes-install" / "plugins"
    bundled.mkdir(parents=True)
    provider = {
        "builtin": "",
        "bundled": "retaindb",
        "empty-bundled": "honcho",
        "home-plugin": "local-memory",
        "unresolved-install": "not-installed",
        "entry-point": "vendor:MemoryProvider",
        "invalid-provider-shape": "secret-provider",
        "unreadable-config": "secret-provider",
    }[scenario]
    if scenario == "unreadable-config":
        (home / "config.yaml").write_text(
            "memory: [PRIVATE_CONFIG_CANARY\n", encoding="utf-8")
    elif scenario == "invalid-provider-shape":
        (home / "config.yaml").write_text("memory: []\n", encoding="utf-8")
    else:
        (home / "config.yaml").write_text(
            "memory:\n  provider: {!r}\n".format(provider), encoding="utf-8")
    if scenario in ("bundled", "empty-bundled"):
        provider_dir = bundled / "memory" / provider
        provider_dir.mkdir(parents=True)
        if scenario == "bundled":
            (provider_dir / "__init__.py").write_text("PRIVATE_PLUGIN_CANARY\n", encoding="utf-8")
    if scenario == "home-plugin":
        plugin_dir = home / "plugins" / provider
        plugin_dir.mkdir(parents=True)
        (plugin_dir / "plugin.yaml").write_text("PRIVATE_PLUGIN_CANARY\n", encoding="utf-8")
    extra_env = {"HERMES_BUNDLED_PLUGINS": str(bundled) if scenario in
                 ("bundled", "empty-bundled") else ""}
    before_home = factory.tree_fingerprint(home)
    before_bundled = factory.tree_fingerprint(bundled)

    result = run_check(
        tmp_path, home, executable, "--checks", "memory.provider_ready", "--json",
        extra_env=extra_env,
    )
    human = None
    if scenario == "empty-bundled":
        human = run_check(
            tmp_path, home, executable, "--checks", "memory.provider_ready",
            extra_env=extra_env,
        )

    after_home = factory.tree_fingerprint(home)
    after_bundled = factory.tree_fingerprint(bundled)
    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"]
                   if item["id"] == "memory.provider_ready")
    assert finding["status"] == expected
    assert finding["profile"] == "profile-1"
    assert "PRIVATE_CONFIG_CANARY" not in finding["evidence"]
    assert "PRIVATE_PLUGIN_CANARY" not in finding["evidence"]
    assert str(tmp_path) not in finding["evidence"]
    if human is not None:
        assert human.returncode == 0, human.stderr
        assert "Memory provider not installed (1 profile) → Install or reselect it: hermes memory setup." in _arrows(human.stdout)
    assert before_home == after_home
    assert before_bundled == after_bundled


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("under-limit", "pass"),
        ("at-limit-unicode", "warn"),
        ("over-limit", "warn"),
        ("missing-files", "pass"),
        ("invalid-limit", "unknown"),
        ("non-file-memory", "unknown"),
    ],
)
def test_memory_builtin_capacity_uses_character_counts_without_exposing_content_or_writing(
        tmp_path, scenario, expected):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    if scenario != "missing-files":
        memory_config = {
            "under-limit": "memory_char_limit: 64\n  user_char_limit: 64",
            "at-limit-unicode": "memory_char_limit: 4\n  user_char_limit: 1",
            "over-limit": "memory_char_limit: 4\n  user_char_limit: 4",
            "invalid-limit": "memory_char_limit: invalid\n  user_char_limit: 4",
            "non-file-memory": "memory_char_limit: 4\n  user_char_limit: 4",
        }[scenario]
        (home / "config.yaml").write_text("memory:\n  " + memory_config + "\n", encoding="utf-8")
    memory_dir = home / "memories"
    if scenario == "under-limit":
        memory_dir.mkdir()
        (memory_dir / "MEMORY.md").write_text("ENTRY_BODY_CANARY_7Q", encoding="utf-8")
        (memory_dir / "USER.md").write_text("user", encoding="utf-8")
    elif scenario == "at-limit-unicode":
        memory_dir.mkdir()
        (memory_dir / "MEMORY.md").write_text("café", encoding="utf-8")
        (memory_dir / "USER.md").write_text("é", encoding="utf-8")
    elif scenario == "over-limit":
        memory_dir.mkdir()
        (memory_dir / "MEMORY.md").write_text("ABCDE", encoding="utf-8")
    elif scenario == "non-file-memory":
        (memory_dir / "MEMORY.md").mkdir(parents=True)
    before = factory.tree_fingerprint(home)

    result = run_check(tmp_path, home, executable, "--checks", "memory.builtin_capacity", "--json")

    after = factory.tree_fingerprint(home)
    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"]
                   if item["id"] == "memory.builtin_capacity")
    assert finding["status"] == expected
    assert finding["profile"] == "profile-1"
    assert "ENTRY_BODY_CANARY_7Q" not in finding["evidence"]
    assert str(tmp_path) not in finding["evidence"]
    assert before == after
    if scenario == "at-limit-unicode":
        assert "agent memory: 4 of 4 chars" in finding["evidence"]
        assert "user profile: 1 of 1 chars" in finding["evidence"]
        human = run_check(tmp_path, home, executable, "--checks", "memory.builtin_capacity")
        assert "Built-in memory is full (1 profile) → Trim or consolidate old entries." in _arrows(human.stdout)


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [("intersection", "warn"), ("record-only", "pass"), ("not-recorded", "pass"),
     ("invalid-shape", "unknown"), ("unreadable-config", "unknown")],
)
def test_plugins_disabled_by_update_uses_disabled_intersection_without_exposing_config_or_writing(
        tmp_path, scenario, expected):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=("northstar",))
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default", "northstar"))
    default_config = {
        "intersection": (
            "plugins:\n  disabled_by_update:\n    public-addon:\n      reason: PRIVATE_REASON_CANARY\n"
            "  disabled: [public-addon]\n"),
        "record-only": "plugins:\n  disabled_by_update: {public-addon: {enabled: true}}\n  disabled: []\n",
        "not-recorded": "plugins:\n  disabled_by_update: {}\n  disabled: [public-addon]\n",
        "unreadable-config": "plugins: [PRIVATE_CONFIG_CANARY\n",
    }.get(scenario, "plugins: []\n")
    (home / "config.yaml").write_text(default_config, encoding="utf-8")
    profile_home = home / "profiles" / "northstar"
    profile_home_config = profile_home / "config.yaml"
    profile_home_config.write_text(
        "plugins:\n  disabled_by_update: {another-addon: {enabled: true}}\n  disabled: []\n",
        encoding="utf-8",
    )
    before = factory.tree_fingerprint(home)

    result = run_check(
        tmp_path, home, executable, "--all-profiles", "--checks", "plugins.disabled_by_update", "--json",
    )

    after = factory.tree_fingerprint(home)
    assert result.returncode == 0, result.stderr
    findings = json.loads(result.stdout)["findings"]
    assert [item["status"] for item in findings] == [expected, "pass"]
    assert [item["profile"] for item in findings] == ["profile-1", "profile-2"]
    assert "northstar" not in result.stdout
    assert "PRIVATE_REASON_CANARY" not in result.stdout
    assert "PRIVATE_CONFIG_CANARY" not in result.stdout
    assert str(tmp_path) not in " ".join(item["evidence"] for item in findings)
    assert before == after
    if scenario == "intersection":
        assert "public-addon" in findings[0]["evidence"]
        human = run_check(
            tmp_path, home, executable, "--all-profiles", "--checks", "plugins.disabled_by_update",
        )
        assert "Plugin turned off by an update (1 profile) → Re-enable with hermes plugins enable <name>." in _arrows(human.stdout)


def test_new_memory_and_plugin_unknown_findings_fit_default_output_budget(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    (home / "config.yaml").write_text("memory: [PRIVATE_CONFIG_CANARY\n", encoding="utf-8")

    result = run_check(
        tmp_path, home, executable, "--checks",
        "memory.provider_ready,memory.builtin_capacity,plugins.disabled_by_update",
    )

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) <= 15
    assert "PRIVATE_CONFIG_CANARY" not in result.stdout


def test_verbose_keeps_the_legacy_table_and_json_schema(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))

    json_result = run_check(tmp_path, home, executable, "--json")
    verbose_result = run_check(tmp_path, home, executable, "--verbose")

    assert json_result.returncode == 0, json_result.stderr
    assert verbose_result.returncode == 0, verbose_result.stderr
    report = json.loads(json_result.stdout)
    assert set(report) == {"schema_version", "emh_version", "hermes", "targets", "mode", "findings", "summary"}
    assert verbose_result.stdout == load_check()._render_table(report) + "\n"
    assert "PROFILE     CHECK                     STATUS       EVIDENCE" in verbose_result.stdout


def test_memory_provider_ready_accepts_symlinked_plugin_folder_with_entry_point(tmp_path):
    # Hermes loads plugin folders that are symlinks (e.g. a provider linked from its own venv).
    if os.name == "nt":
        pytest.skip("symlink creation needs privileges on Windows")
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    target = tmp_path / "venv-site" / "provider_pkg"
    target.mkdir(parents=True)
    (target / "__init__.py").write_text("ENTRY_BODY_CANARY_9Z\n", encoding="utf-8")
    (home / "plugins").mkdir(exist_ok=True)
    (home / "plugins" / "linked-memory").symlink_to(target, target_is_directory=True)
    (home / "config.yaml").write_text("memory:\n  provider: 'linked-memory'\n", encoding="utf-8")
    before = factory.tree_fingerprint(target)

    result = run_check(tmp_path, home, executable, "--checks", "memory.provider_ready", "--json",
                       extra_env={"HERMES_BUNDLED_PLUGINS": ""})

    assert result.returncode == 0, result.stderr
    finding = next(item for item in json.loads(result.stdout)["findings"]
                   if item["id"] == "memory.provider_ready")
    assert finding["status"] == "pass"
    assert "ENTRY_BODY_CANARY_9Z" not in result.stdout
    assert factory.tree_fingerprint(target) == before


def test_unknown_memory_provider_uses_neutral_wording_in_compact_output(tmp_path):
    factory = load_factory()
    home = factory.build_home(tmp_path / "home", profile_names=())
    executable = factory.write_fake_hermes(tmp_path / "bin", names=("default",))
    (home / "config.yaml").write_text("memory:\n  provider: 'vendor:MemoryProvider'\n", encoding="utf-8")

    result = run_check(tmp_path, home, executable, "--checks", "memory.provider_ready",
                       extra_env={"HERMES_BUNDLED_PLUGINS": ""})

    assert "Memory provider could not be confirmed" in result.stdout
    assert "not installed could not be confirmed" not in result.stdout
    assert "hermes memory status" in result.stdout
