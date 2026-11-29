import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "skills/emh-triage/scripts/emh_check.py"
FACTORY = ROOT / "tests/fixtures/homes/factory.py"
PROFILE_LISTING_FIXTURE = ROOT / "tests/fixtures/profile-listing-short-rows.txt"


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


def run_check(tmp_path, home, executable, *arguments, network_guard=True, bytecode=True):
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
    if not bytecode:
        env.pop("PYTHONDONTWRITEBYTECODE", None)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--hermes", str(executable), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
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
    assert report["emh_version"] == "0.3.1"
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
