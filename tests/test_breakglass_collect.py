import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).parents[1]
COLLECTOR = ROOT / "skills/emh-rescue-media/scripts/breakglass_collect.py"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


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
    assert len(payload["disk"].encode("utf-8")) <= 64 * 1024
    assert "[OUTPUT TRUNCATED]" in payload["disk"]


def test_breakglass_output_redacts_hosts_ips_and_profile_names(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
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
    _write_executable(
        fake_bin / "hermes",
        "#!/bin/sh\n"
        "if [ \"$1\" = \"--version\" ]; then\n"
        f"  printf '%s\\n' 'Hermes Agent v0.24.0 path {hermes_home}/profiles/{profile_name} secret-looking {canary_credential} "
        "host canary-host.local node canarybox.tailbff000.ts.net local CANARYHOST short CANARYNODE "
        "lan canary.lan home workstation.home internal build.internal tailscale edge.tailscale.net "
        "addr 10.9.8.7. ipv6 2001:db8::5. fqdn rogue.example.invalid public github.com nousresearch.com raw.githubusercontent.com'\n"
        "elif [ \"$1\" = \"profile\" ]; then\n"
        f"  printf '%s\\n' 'Profiles:' '{profile_name} CANARYNODE.LAN 10.9.8.7'\n"
        "fi\n",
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
        assert payload["disk"] is not None
