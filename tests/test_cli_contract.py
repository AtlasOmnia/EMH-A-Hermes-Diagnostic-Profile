"""Keep command examples in public EMH docs tied to a committed Hermes CLI snapshot."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).parents[1]
SNAPSHOT = ROOT / "tests/fixtures/hermes-help/v0.23.5.json"
HELP_SNAPSHOTTER = ROOT / "tools/snapshot_hermes_help.py"
_SPEC = importlib.util.spec_from_file_location("emh_help_snapshotter", HELP_SNAPSHOTTER)
assert _SPEC and _SPEC.loader
_SNAPSHOTTER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SNAPSHOTTER)
assert_contract = _SNAPSHOTTER.assert_contract
collect_contract = _SNAPSHOTTER.collect_contract


def test_documented_hermes_commands_and_flags_match_committed_snapshot():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    references = collect_contract(ROOT)

    assert snapshot["hermes_version"] == "0.23.5"
    assert references["commands"]
    assert references["flags"]
    assert_contract(references, snapshot)


def test_plain_signature_action_commands_match_the_hermes_cli_snapshot():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    signatures = json.loads(
        (ROOT / "skills/emh-triage/signatures/log_signatures.json").read_text(encoding="utf-8")
    )["signatures"]
    available = set(snapshot["command_paths"])
    referenced = set()
    for signature in signatures:
        action = signature.get("plain_action", "").casefold()
        for marker in ("with hermes ", "(hermes "):
            if marker in action:
                referenced.add(action.split(marker, 1)[1].rstrip(" .)"))

    assert referenced
    assert referenced <= available


def test_contract_rejects_a_renamed_profile_command_fixture():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    renamed = copy.deepcopy(snapshot)
    renamed["command_paths"] = [
        path for path in renamed["command_paths"] if path != "profile list"
    ] + ["profile roster"]
    renamed["children"]["profile"] = [
        child for child in renamed["children"]["profile"] if child != "list"
    ] + ["roster"]

    with pytest.raises(AssertionError, match="profile list"):
        assert_contract(collect_contract(ROOT), renamed)


def test_contract_rejects_a_flag_supported_only_by_another_command():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    supported = {
        "commands": [["update"]],
        "flags": ["--backup"],
        "invocations": [{"words": ["update"], "flags": ["--backup"]}],
    }
    assert_contract(supported, snapshot)

    reference = {
        "commands": [["backup"]],
        "flags": ["--backup"],
        "invocations": [{"words": ["backup"], "flags": ["--backup"]}],
    }
    with pytest.raises(AssertionError, match=r"backup.*--backup"):
        assert_contract(reference, snapshot)


def test_contract_collects_common_question_references(tmp_path):
    faq = tmp_path / "skills" / "emh-runtime" / "references" / "common-questions.md"
    faq.parent.mkdir(parents=True)
    faq.write_text("Check `hermes update --check` before retrying.\n", encoding="utf-8")

    references = collect_contract(tmp_path)

    assert ["update"] in references["commands"]
    assert any(
        invocation["words"] == ["update"] and invocation["flags"] == ["--check"]
        for invocation in references["invocations"]
    )
