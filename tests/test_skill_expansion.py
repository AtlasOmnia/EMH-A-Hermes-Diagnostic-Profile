import re
from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
SKILLS_ROOT = ROOT / "skills"
EXPECTED_VERSIONS = {
    name: yaml.safe_load((ROOT / "distribution.yaml").read_text(encoding="utf-8"))["version"]
    for name in ("emh-triage", "emh-runtime", "emh-gateway", "emh-extensions", "emh-rescue-media",
                 "emh-release-intelligence")
}
V02_SKILLS = tuple(EXPECTED_VERSIONS)
REQUIRED_SECTIONS = (
    "## Overview",
    "## When to Use",
    "## Evidence collection workflow",
    "## Decision tree",
    "## Exact commands and tool calls",
    "### Read-only allowlist",
    "## Safety and approval boundaries",
    "## Common pitfalls and recovery",
    "## Verification checklist",
    "## Escalation packet requirements",
)
CASE_LABELS = (
    "Complaint",
    "Vitals",
    "Differential diagnosis",
    "Confirmed diagnosis",
    "Treatment",
    "Post-treatment verification",
    "Discharge summary or escalation packet",
)
EVIDENCE_LABELS = (
    "Observed",
    "Reproduced",
    "Confirmed in installed source",
    "Officially documented",
    "Known upstream fix",
    "Hypothesis",
)
DOMAIN_REFERENCES = {
    "emh-triage": "references/domain-notes.md",
    "emh-runtime": "references/domain-notes.md",
    "emh-gateway": "references/domain-notes.md",
    "emh-extensions": "references/domain-notes.md",
    "emh-rescue-media": "references/domain-notes.md",
    "emh-release-intelligence": "references/domain-notes.md",
}
COMMON_QUESTION_COUNTS = {
    "emh-triage": 2,
    "emh-release-intelligence": 3,
    "emh-runtime": 16,
    "emh-gateway": 10,
    "emh-extensions": 7,
}
COMMON_QUESTION_CHECK_IDS = {
    "none",
    "hermes.executable",
    "hermes.capabilities",
    "profiles.inventory",
    "profiles.config_drift",
    "skills.links",
    "gateway.external_volume_paths",
    "cron.job_health",
    "cron.store_readable",
    "mcp.servers",
    "auth.expiry",
    "memory.provider_ready",
    "memory.builtin_capacity",
    "plugins.disabled_by_update",
    "hermes.update_available",
}


def read_frontmatter(path: Path) -> tuple[dict, str]:
    content = path.read_text(encoding="utf-8")
    assert content.startswith("---\n"), f"frontmatter must start at byte zero: {path}"
    _, frontmatter, body = content.split("---", 2)
    parsed = yaml.safe_load(frontmatter)
    assert isinstance(parsed, dict), f"frontmatter must be a mapping: {path}"
    return parsed, body


def _visible_markdown_lines(body: str) -> list[str]:
    """Return non-fenced Markdown lines so code cannot manufacture contracts."""
    visible: list[str] = []
    in_fence = False
    fence_char = ""
    fence_length = 0
    for line in body.splitlines():
        if in_fence:
            closing = re.fullmatch(r" {0,3}([`~]{3,})\s*", line)
            if closing and closing.group(1)[0] == fence_char and len(closing.group(1)) >= fence_length:
                in_fence = False
            continue
        opening = re.match(r"^ {0,3}([`~]{3,})(?:.*)$", line)
        if opening:
            in_fence = True
            fence_char = opening.group(1)[0]
            fence_length = len(opening.group(1))
            continue
        visible.append(line)
    return visible


def _markdown_headings(body: str) -> list[tuple[int, str]]:
    lines = _visible_markdown_lines(body)
    return [(i, line) for i, line in enumerate(lines) if re.fullmatch(r"(#{1,6}) [^#\s].*", line)]


def section(body: str, heading: str, *, level: int = 2) -> str:
    marker = f"{'#' * level} {heading}"
    lines = _visible_markdown_lines(body)
    headings = _markdown_headings(body)
    matches = [(index, line) for index, line in headings if line == marker]
    assert matches, f"missing section: {marker}"
    start, _ = matches[0]
    end = len(lines)
    for index, line in headings:
        if index > start and len(line) - len(line.lstrip("#")) <= level:
            end = index
            break
    return "\n".join(lines[start + 1:end])


def skill_body(name: str) -> str:
    return read_frontmatter(SKILLS_ROOT / name / "SKILL.md")[1]


def domain_notes(name: str) -> str:
    return (SKILLS_ROOT / name / DOMAIN_REFERENCES[name]).read_text(encoding="utf-8")


def test_exact_skill_inventory_is_six_v02_classes():
    actual = {
        path.parent.name: read_frontmatter(path)[0]["version"]
        for path in sorted(SKILLS_ROOT.glob("*/SKILL.md"))
    }
    assert actual == EXPECTED_VERSIONS
    manifest = yaml.safe_load((ROOT / "distribution.yaml").read_text(encoding="utf-8"))
    assert manifest["skills"] == list(EXPECTED_VERSIONS)
    assert manifest["distribution_owned"] == [
        "SOUL.md",
        "skills/emh-triage/",
        "skills/emh-runtime/",
        "skills/emh-gateway/",
        "skills/emh-extensions/",
        "skills/emh-rescue-media/",
        "skills/emh-release-intelligence/",
        "skins/",
    ]


def test_v02_frontmatter_is_real_yaml_and_matches_public_contract():
    for name in V02_SKILLS:
        path = SKILLS_ROOT / name / "SKILL.md"
        metadata, body = read_frontmatter(path)
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", metadata["name"])
        assert metadata["name"] == name
        assert metadata["description"].startswith("Use when ")
        assert len(metadata["description"]) <= 240
        assert metadata["version"] == EXPECTED_VERSIONS[name]
        assert metadata["author"] == "Jonathan Rivera"
        assert metadata["license"] == "MIT"
        assert metadata["platforms"] == ["linux", "macos", "windows"]
        assert metadata["metadata"]["hermes"]["tags"]
        assert metadata["metadata"]["hermes"]["related_skills"]
        assert body.strip()


def test_every_consolidated_skill_keeps_shared_response_and_v02_workflow_contract():
    for name in V02_SKILLS:
        body = skill_body(name)
        headings = _markdown_headings(body)
        assert all(any(line == expected for _, line in headings) for expected in REQUIRED_SECTIONS)
        assert "## Response presentation" in body
        assert "references/response-templates.md" in body
        assert "domain workflow, evidence labels, and safety/approval rules" in body
        overview = section(body, "Overview")
        when_to_use = section(body, "When to Use")
        workflow = section(body, "Evidence collection workflow")
        safety = section(body, "Safety and approval boundaries")
        assert "current runtime and installed source outrank generic guidance" in overview
        assert "official docs are authoritative current documentation" in overview
        assert "Don't use for:" in when_to_use
        assert len(when_to_use.split("Don't use for:", 1)[1].strip()) >= 120
        assert all(label in workflow for label in CASE_LABELS)
        assert all(label in workflow for label in EVIDENCE_LABELS)
        for phrase in ("Read-only first", "Never silently", "explicit approval", "verified backup", "rollback"):
            assert phrase in safety
        approval = section(body, "Approval-gated fix plans and reproductions", level=3)
        for phrase in ("fix_plan", "requires_approval: true", "reversible", "explicit approval", "abort condition", "post-change verification"):
            assert phrase in approval
        escalation = section(body, "Escalation packet requirements").lower()
        for field in ("installed version", "platform", "reproduction", "expected behavior", "actual behavior", "minimal evidence", "residual question"):
            assert field in escalation
        assert "redact" in escalation and "private" in escalation and "raw logs" in escalation


def test_all_skill_references_resolve_and_old_skill_roots_are_not_shipped():
    for name, relative in DOMAIN_REFERENCES.items():
        assert (SKILLS_ROOT / name / relative).is_file()
    assert {p.name for p in SKILLS_ROOT.iterdir() if p.is_dir()} == set(V02_SKILLS)
    assert (SKILLS_ROOT / "emh-triage/scripts/emh_check.py").is_file()
    assert (SKILLS_ROOT / "emh-triage/scripts/emh_redact.py").is_file()
    assert (SKILLS_ROOT / "emh-rescue-media/scripts/breakglass_collect.py").is_file()
    assert (SKILLS_ROOT / "emh-release-intelligence/scripts/source_status.py").is_file()


def test_common_questions_are_owned_routed_and_follow_the_compact_template():
    for name, expected_count in COMMON_QUESTION_COUNTS.items():
        faq_path = SKILLS_ROOT / name / "references/common-questions.md"
        assert faq_path.is_file(), faq_path
        text = faq_path.read_text(encoding="utf-8")
        entries = re.split(r"(?m)^### ", text)[1:]
        assert len(entries) == expected_count, (name, len(entries))

        for entry in entries:
            heading, *body = entry.splitlines()
            assert heading.endswith("?"), (name, heading)
            rendered = "\n".join(body)
            answer = re.search(r"(?m)^Short answer: .+ \[(?:Observed|Reproduced|Confirmed in installed source|Officially documented|Known upstream fix|Hypothesis)\]$", rendered)
            check = re.search(r"(?m)^Check: ([^|]+) \| .+ \| .+$", rendered)
            next_step = re.search(r"(?m)^Next step: .+ Need your OK\? (?:Yes|No)$", rendered)
            assert answer, (name, heading)
            assert check, (name, heading)
            assert check.group(1).strip() in COMMON_QUESTION_CHECK_IDS, (name, heading, check.group(1))
            assert next_step, (name, heading)

        skill = skill_body(name)
        assert skill.count("references/common-questions.md") == 1, name

    triage_tree = section(skill_body("emh-triage"), "Decision tree")
    assert "If the complaint matches a common question, open the owning skill's references/common-questions.md first." in triage_tree

    routing = (SKILLS_ROOT / "emh-triage/references/subsystem-map.md").read_text(encoding="utf-8").lower()
    for keyword, owner in (
        ("installer", "emh-triage"),
        ("docker", "emh-release-intelligence"),
        ("model", "emh-runtime"),
        ("telegram", "emh-gateway"),
        ("mcp", "emh-extensions"),
    ):
        assert keyword in routing and owner in routing


def test_triage_treats_unknown_as_not_healthy_and_uses_native_fix_plans_only():
    body = skill_body("emh-triage")
    notes = domain_notes("emh-triage")
    combined = (body + "\n" + notes).lower()
    for phrase in (
        "emh_check.py --json",
        "unsupported",
        "unknown",
        "never healthy",
        "fix_plan",
        "requires_approval: true",
        "hermes doctor --fix",
        "--native",
        "explicit consent",
        "one hermes_home",
        "human-readable",
        "connectivity",
        "transient file",
    ):
        assert phrase in combined
    assert "doctor --fix" in combined and "doctor-owned" in combined
    assert "does not prove" in combined


def test_runtime_notes_preserve_cross_profile_session_memory_provider_and_interface_gaps():
    notes = domain_notes("emh-runtime").lower()
    for phrase in (
        "stored session",
        "active context snapshot",
        "fresh session",
        "memory.write_approval",
        "durable facts/preferences",
        "configured",
        "reachable",
        "authenticated",
        "requested model capability",
        "native image route",
        "auxiliary vision route",
        "tail_mode",
        "correlation, not causation",
        "classic cli",
        "prompt_toolkit",
        "node.js",
        "json-rpc",
        "electron main process",
        "preload/ipc bridge",
        "react renderer",
        "execution backend",
        "wsl",
        "path mapping",
        "kanban",
        "queued",
        "claimed",
        "dispatched",
        "worker",
    ):
        assert phrase in notes


def test_gateway_notes_keep_context_delivery_and_cron_ownership_distinct():
    body = skill_body("emh-gateway")
    notes = domain_notes("emh-gateway")
    combined = (body + "\n" + notes).lower()
    for phrase in (
        "hermes cron doctor",
        "last delivery unverified",
        "does not prove gateway can read it",
        "tcc",
        "getcwd: operation not permitted",
        "profile-scoped",
        "owning profile",
        "deliver: local",
        "no proactive notification",
        "no per-job toolset restriction",
        "self-contained prompt",
        "never replay",
        "recipient acknowledgement",
        "03:00",
        "04:00",
        "separate consent",
    ):
        assert phrase in combined


def test_extensions_notes_distinguish_native_checks_from_session_and_execution_paths():
    body = skill_body("emh-extensions")
    notes = domain_notes("emh-extensions")
    combined = (body + "\n" + notes).lower()
    for phrase in (
        "registration",
        "requirement gate",
        "toolset resolution",
        "schema exposure",
        "approval",
        "dispatch",
        "handler",
        "result shaping",
        "fresh session",
        "backend plugin",
        "desktop plugin",
        "ui reachability",
        "hermes plugins doctor",
        "hermes hooks",
        "hermes mcp",
        "executes configured plugin code",
        "already-allowlisted hook",
        "external server",
        "hermes skills",
        "network approval",
    ):
        assert phrase in combined


def test_rescue_notes_are_preservation_first_and_keep_collector_private():
    body = skill_body("emh-rescue-media")
    notes = domain_notes("emh-rescue-media")
    combined = (body + "\n" + notes).lower()
    for phrase in (
        "state.db",
        "fts-only",
        "structural corruption",
        "separate healthy profile",
        "verified backup",
        "exclusive guard",
        "integrity check",
        "code rollback distinct from state restore",
        "encrypted patient snapshot",
        "key is not stored on the usb",
        "checksums",
        "redacted baseline",
        "treat collector output as private",
        "review and redact before sharing",
    ):
        assert phrase in combined


def test_release_notes_preserve_update_regression_and_community_publication_gates():
    body = skill_body("emh-release-intelligence")
    notes = domain_notes("emh-release-intelligence")
    combined = (body + "\n" + notes).lower()
    for phrase in (
        "source_status.py --offline",
        "installed version",
        "version-matched",
        "pinned",
        "upstream — not installed",
        "hypothesis",
        "backup archive",
        "tested recovery point",
        "code rollback distinct from state restore",
        "update lock",
        "first failing stage",
        "ebadengine",
        "do not guess",
        "community evidence",
        "not official",
        "rate-limit",
        "anti-bot",
        "confirmed diagnosis",
        "push approval",
        "issue or pr approval",
        "merge approval",
        "remote readback",
        "no_required_checks",
    ):
        assert phrase in combined


def test_consolidated_skills_and_references_name_only_snapshot_supported_hermes_commands():
    snapshot = yaml.safe_load((ROOT / "tests/fixtures/hermes-help/v0.23.5.json").read_text(encoding="utf-8"))
    command_paths = set(snapshot["command_paths"])
    expected = {
        "hermes doctor": "doctor",
        "hermes doctor --fix": "doctor",
        "hermes cron doctor": "cron doctor",
        "hermes plugins doctor": "plugins doctor",
        "hermes hooks": "hooks",
        "hermes mcp": "mcp",
        "hermes skills": "skills",
        "hermes computer-use doctor": "computer-use doctor",
        "hermes status --deep": "status",
        "hermes dump": "dump",
    }
    all_skill_text = "\n".join(path.read_text(encoding="utf-8") for path in SKILLS_ROOT.glob("**/*.md"))
    for literal, path in expected.items():
        if literal in all_skill_text:
            assert path in command_paths
    for unsupported in (
        "hermes hooks doctor",
        "hermes mcp test",
        "hermes skills audit",
        "hermes security audit --json",
    ):
        assert unsupported not in all_skill_text


def test_profile_cron_issue_8_guidance_is_integrated_without_inventing_toolset_isolation():
    notes = domain_notes("emh-gateway").lower()
    for phrase in (
        "hermes --profile default cron list",
        "hermes --profile default cron status",
        "hermes --profile default cron create",
        "hermes --profile default cron remove",
        "each prompt must be self-contained",
        "no per-job toolset restriction",
        "cron is profile-scoped",
        "does not inherit",
    ):
        assert phrase in notes
    assert "toolsets `terminal, file`" not in notes
    assert "--prompt-file" not in notes
