import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).parents[1]
COLLECTOR = ROOT / "skills/emh-rescue-media/scripts/breakglass_collect.py"
REDACTOR = ROOT / "skills/emh-triage/scripts/emh_redact.py"
FACTORY = ROOT / "tests/fixtures/homes/factory.py"


def load_redactor():
    spec = importlib.util.spec_from_file_location("emh_redactor_under_test", REDACTOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_factory():
    spec = importlib.util.spec_from_file_location("breakglass_home_factory", FACTORY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_collector():
    spec = importlib.util.spec_from_file_location("breakglass_collector_under_test", COLLECTOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_breakglass_hermes_calls_receive_utf8_environment(monkeypatch):
    collector = load_collector()
    monkeypatch.setattr(
        collector.shutil, "which", lambda name: "/fake/hermes" if name == "hermes" else None
    )
    calls = []

    def fake_run(command, *, env=None):
        calls.append((command, env))
        if command[0] == "/fake/hermes":
            return "default" if command[-2:] == ["profile", "list"] else "Hermes v0.23.5"
        return None

    monkeypatch.setattr(collector, "_run", fake_run)
    monkeypatch.setattr(collector.sys, "argv", [str(COLLECTOR)])
    original_environment = dict(os.environ)

    assert collector.main() == 0

    hermes_calls = [(command, env) for command, env in calls if command[0] == "/fake/hermes"]
    assert len(hermes_calls) == 2
    assert all(env["PYTHONIOENCODING"] == "utf-8" for _, env in hermes_calls)
    assert all(env["PYTHONUTF8"] == "1" for _, env in hermes_calls)
    assert all(env is not os.environ for _, env in hermes_calls)
    assert dict(os.environ) == original_environment


def test_breakglass_empty_subprocess_output_is_none():
    collector = load_collector()

    assert collector._run([sys.executable, "-c", "pass"]) is None


def test_windows_batch_command_line_uses_cmd_exe_with_shell_false(monkeypatch):
    collector = load_collector()
    monkeypatch.setattr(
        collector,
        "os",
        SimpleNamespace(name="nt", path=os.path, environ={"COMSPEC": r"C:\Windows\System32\cmd.exe"}),
    )

    command = collector._command_for_subprocess(
        [r"C:\Program Files\Hermes\hermes.cmd", "--version"]
    )

    assert command == (
        r'C:\Windows\System32\cmd.exe /d /s /c "set PYTHONIOENCODING=utf-8&&set PYTHONUTF8=1&&"C:\Program Files\Hermes\hermes.cmd" --version"'
    )


def test_breakglass_subprocess_output_is_capped():
    collector = load_collector()
    output = collector._run(
        [sys.executable, "-c", "print('x' * 80000)"]
    )

    assert output is not None
    assert len(output.encode("utf-8")) <= 64 * 1024
    assert "[OUTPUT TRUNCATED]" in output


def test_breakglass_disk_reports_only_hermes_home_usage_without_running_df(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    hermes_home = home / ".hermes"
    hermes_home.mkdir()
    df_marker = tmp_path / "df-invoked"
    _write_executable(
        fake_bin / "df",
        "#!/bin/sh\nprintf '%s\\n' invoked >> \"$DF_CALL_LOG\"\n",
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "HERMES_HOME": str(hermes_home),
        "DF_CALL_LOG": str(df_marker),
        "PATH": str(fake_bin) + os.pathsep + os.defpath,
    }

    result = subprocess.run(
        [sys.executable, str(COLLECTOR)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert not df_marker.exists(), "collector must not invoke df"
    disk = json.loads(result.stdout)["disk"]
    assert set(disk) == {"total_bytes", "used_bytes", "free_bytes", "percent_used"}
    assert all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in disk.values())
    assert all(not isinstance(value, str) or not any(token in value for token in ("/", ":")) for value in disk.values())


def test_redactor_redacts_space_paths_and_home_paths_inside_uris():
    redactor = load_redactor()
    canaries = (
        ("/Volumes/My Drive/x", ("My Drive", "Drive/x")),
        ("/Volumes/My Drive/x  SAFE", ("My Drive", "Drive/x")),
        (r"C:\Users\a b\x", ("a b", "b\\x")),
        (r"C:\Users\a b\x  SAFE", ("a b", "b\\x")),
        (
            "file:///Users/canary/Library/Containers/com.example.app/Data",
            ("file://", "/Users/", "canary", "Library/Containers"),
        ),
        (
            "file:///C:/Users/canary/Library/Containers/com.example.app/Data",
            ("file://", "C:/Users/", "canary", "Library/Containers"),
        ),
        (
            "vscode-file://vscode-app/Users/canary/Library/Containers/com.example.app/Data",
            ("vscode-file://", "/Users/", "canary", "Library/Containers"),
        ),
        (
            "vscode-file://vscode-app/C:/Users/canary/Library/Containers/com.example.app/Data",
            ("vscode-file://", "C:/Users/", "canary", "Library/Containers"),
        ),
        ("file:///Volumes/My Drive/x  SAFE", ("file://", "My Drive", "Drive/x")),
    )

    for value, forbidden in canaries:
        result = redactor.redact(value)
        assert "[REDACTED" in result or result.startswith("~"), value
        if value.endswith("  SAFE"):
            assert result.endswith("  SAFE"), (value, result)
        for token in forbidden:
            assert token.casefold() not in result.casefold(), (value, result, token)


def test_redactor_preserves_common_filenames_and_allowlisted_public_domains():
    redactor = load_redactor()
    value = "auth.json config.yaml settings.yml state.db agent.log README.md tool.py config.toml notes.txt cache.sqlite github.com nousresearch.com raw.githubusercontent.com"

    result = redactor.redact(value)

    assert result == value



def test_breakglass_redactor_preserves_log_timestamps_and_redacts_phone_numbers():
    collector = load_collector()

    sample = "2026-11-23 03:49:37,699; +1 727 555 0100; (727) 555-0100; 727-555-0100"
    redacted = collector.redact(sample)

    assert "2026-11-23 03:49:37,699" in redacted
    assert "+1 727 555 0100" not in redacted
    assert "(727) 555-0100" not in redacted
    assert "727-555-0100" not in redacted
    assert redacted.count("[REDACTED_PHONE]") == 3


def test_breakglass_output_redacts_hosts_ips_and_profile_names(tmp_path):
    fake_bin = tmp_path / "bin"
    preload = tmp_path / "preload"
    preload.mkdir()
    (preload / "sitecustomize.py").write_text(
        "import platform, socket\n"
        "socket.gethostname = lambda: 'CanaryHost.local'\n"
        "platform.node = lambda: 'CANARYNODE.LAN'\n",
        encoding="utf-8",
    )
    fake_home = "/Users/canaryuser"
    test_home = tmp_path / "canaryuser"
    test_home.mkdir()
    (test_home / ".hermes").mkdir()
    profile_name = "canary-secret-profile"
    canary_credential = "sk-" + "CANARY" + "-FAKE-" + "SECRET-" + "VALUE-" + "000000000000"
    hermes_home = fake_home + "/.hermes"
    version_output = (
        f"Hermes Agent v0.24.0 path {hermes_home}/profiles/{profile_name} "
        f"secret-looking {canary_credential} host canary-host.local "
        "node canarybox.tailbff000.ts.net local CANARYHOST short CANARYNODE "
        "lan canary.lan home workstation.home internal build.internal tailscale "
        "edge.tailscale.net addr 10.9.8.7. ipv6 2001:db8::5. "
        "fqdn rogue.example.invalid public github.com nousresearch.com raw.githubusercontent.com"
    )
    factory = load_factory()
    factory.write_fake_hermes(
        fake_bin,
        names=(profile_name,),
        version_output=version_output,
        profile_listing_text="Profiles:\n{} CANARYNODE.LAN 10.9.8.7\n".format(profile_name),
    )
    inherited_pythonpath = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "HOME": str(test_home),
        "HERMES_HOME": hermes_home,
        "PYTHON": sys.executable,
        "PATH": str(fake_bin) + os.pathsep + os.defpath,
        "PYTHONPATH": str(preload) + (os.pathsep + inherited_pythonpath if inherited_pythonpath else ""),
    }
    sensitive_values = (
        "canaryuser", fake_home, profile_name, canary_credential,
        "canary-host.local", "canarybox.tailbff000.ts.net", "CANARYHOST",
        "CANARYNODE", "CANARYNODE.LAN", "canary.lan", "workstation.home",
        "build.internal", "edge.tailscale.net", "10.9.8.7", "2001:db8::5",
        "rogue.example.invalid",
    )

    stdout_run = subprocess.run(
        [sys.executable, str(COLLECTOR)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert stdout_run.returncode == 0, stdout_run.stderr
    stdout_payload = json.loads(stdout_run.stdout)
    for value in sensitive_values:
        assert value.casefold() not in stdout_run.stdout.casefold()

    out_path = tmp_path / "baseline.json"
    file_run = subprocess.run(
        [sys.executable, str(COLLECTOR), "--out", str(out_path)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert file_run.returncode == 0, file_run.stderr
    file_text = out_path.read_text(encoding="utf-8")
    file_payload = json.loads(file_text)
    for value in sensitive_values:
        assert value.casefold() not in file_text.casefold()
        assert value.casefold() not in file_run.stdout.casefold()

    for text in (stdout_run.stdout, file_text):
        assert "[REDACTED_HOST]" in text
        assert "[REDACTED_IP]" in text
        assert "github.com" in text
        assert "nousresearch.com" in text
        assert "raw.githubusercontent.com" in text
        assert re.search("[0-9a-fA-F]{16}", text) is None

    for payload in (stdout_payload, file_payload):
        assert "node" not in payload["platform"]
        assert payload["hermes"]["home"] == "~/.hermes"
        assert payload["hermes"]["profiles"] == {"count": 1}
        assert set(payload["disk"]) == {"total_bytes", "used_bytes", "free_bytes", "percent_used"}
