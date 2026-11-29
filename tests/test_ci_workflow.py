from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]


def test_ci_workflow_uses_least_privilege_permissions():
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )

    assert workflow["permissions"] == {"contents": "read"}
    assert all(
        job.get("permissions") is None or job["permissions"] == {"contents": "read"}
        for job in workflow["jobs"].values()
    )
