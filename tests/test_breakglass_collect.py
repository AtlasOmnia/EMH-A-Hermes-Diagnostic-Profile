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
FACTORY = ROOT / "tests/fixtures/homes/factory.py"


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


def test_breakglass_subprocess_output_is_capped(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_executable(
        fake_bin / "df",
        "#!/bin/sh\nprintf '%080000d' 0\n",
    )
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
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
    payload = json.loads(result.stdout)
    disk_output = payload["disk"]
    if disk_output is None:
        assert os.name == "nt"
    else:
        assert len(disk_output.encode("utf-8")) <= 64 * 1024
        assert "[OUTPUT TRUNCATED]" in disk_output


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
    _write_executable(
        fake_bin / "df",
        "#!/bin/sh\n"
        f"printf '%s\\n' 'Filesystem Size Used Avail Use% Mounted on' '/dev/fake 100G 1G 99G 1% {fake_home}/private-volume'\n",
    )
    inherited_pythonpath = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "HOME": fake_home,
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
        assert payload["disk"] is None or isinstance(payload["disk"], str)
