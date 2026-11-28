import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "skills/emh-triage/scripts/emh_check.py"
FACTORY = ROOT / "tests/fixtures/homes/factory.py"


def load_factory():
    import importlib.util
    spec = importlib.util.spec_from_file_location("emh_home_factory", FACTORY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_check(tmp_path, home, executable, *arguments, network_guard=True, bytecode=True):
    factory = load_factory()
    guard = factory.write_network_guard(tmp_path / "network-guard") if network_guard else None
    pythonpath = str(guard) if guard else ""
    env = {
        **os.environ,
        "HOME": "/Users/canary-user",
        "HERMES_HOME": str(home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": pythonpath,
    }
    if not bytecode:
        env.pop("PYTHONDONTWRITEBYTECODE", None)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--hermes", str(executable), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )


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
    assert report["emh_version"] == "0.3.0"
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
