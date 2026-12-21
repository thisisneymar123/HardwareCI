import copy
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from hardwareci.adapters.easyeda import EasyEDAAdapter, _decode_json
from hardwareci.cli import main
from hardwareci.diff.engine import diff_snapshots
from hardwareci.errors import CliError, HardwareCIError, RuleConfigError
from hardwareci.examples import CASES, EVIDENCE, read_json, run_examples
from hardwareci.ir.normalize import copy_design, parse_value, project_sha256
from hardwareci.repair.planner import digest, make_plan
from hardwareci.repair.transaction import apply_approved, verify_approval, verify_result
from hardwareci.rules.engine import check_snapshot, load_rules, validate_rules_document

CASE = Path("examples") / CASES[1]
BAD = next((CASE / "bad").glob("*.eprj3"))
RULES = load_rules(CASE / "rules.yaml")


def example(variant="bad"):
    return read_json(EVIDENCE / f"02-{variant}.json")


def plan_for(snapshot):
    return make_plan(snapshot, check_snapshot(snapshot, RULES))


def test_strict_examples_and_no_stale_output(tmp_path):
    out = tmp_path / "suite"
    result = run_examples(out, offline=True)
    assert len(result["cases"]) == 4
    assert sum(c["good"]["report"]["summary"]["counts"]["PASS"] for c in result["cases"]) == 26
    assert sum(c["bad"]["report"]["summary"]["counts"]["FAIL"] for c in result["cases"]) == 6
    assert (out / "index.html").stat().st_size > 1_000_000
    with pytest.raises(FileExistsError):
        run_examples(out, offline=True)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1mΩ", 0.001),
        ("1MΩ", 1e6),
        ("4R7", 4.7),
        ("2m2", 0.0022),
        ("0", 0),
        ("4K7", 4700),
        ("4k7xyz", None),
        ("1e999", None),
        ("1e-999", None),
        ("100nF", None),
    ],
)
def test_values(raw, expected):
    assert parse_value(raw, "resistor") == (None if expected is None else (expected, "ohm"))


@pytest.mark.parametrize(
    "change",
    [
        {"severity": "off"},
        {"exec": "shell"},
        {"type": "unknown"},
        {"component": " "},
        {"value": {"unit": "ohm", "equals": True}},
        {"value": {"unit": "ohm", "min": -1}},
        {"value": {"unit": "ohm", "min": 4, "max": 3}},
        {"value": {"unit": "ohm", "equals": float("nan")}},
        {"value": {"unit": "ohm", "equals": "4700"}},
        {"value": {"unit": "farad", "min": 0}},
    ],
)
def test_invalid_constraints(change):
    rule = dict(RULES["rules"][1], **change)
    with pytest.raises(RuleConfigError):
        validate_rules_document({"schema_version": 1, "rules": [rule]})


def test_invalid_yaml(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text("schema_version: 1\nrules: []\nrules: []")
    with pytest.raises(RuleConfigError, match="duplicate key"):
        load_rules(path)
    with pytest.raises(RuleConfigError):
        validate_rules_document({"schema_version": 1, "rules": []})


@pytest.mark.parametrize(
    "evidence",
    [
        [],
        [{}],
        [None],
        [{"page_id": "p1", "status": "ERROR"}],
        [{"page_id": "p1", "violations": []}],
        [{"page_id": "3a51eecf1a5ed2a7", "violations": [{"type": "new"}]}],
    ],
)
def test_invalid_native_drc_never_passes(evidence):
    current = example("good")
    current["evidence"]["native_drc"] = evidence
    assert check_snapshot(current, RULES)["summary"]["exit_code"] == 2


def test_unknown_inputs_and_strict_warning():
    s = example("good")
    rules = copy.deepcopy(RULES)
    for r in rules["rules"]:
        r["severity"] = "warning"
    s["components"][2]["value_raw"] = "not a value"
    report = check_snapshot(s, rules)
    assert report["summary"]["counts"]["UNKNOWN"] == 2
    assert report["summary"]["exit_code"] == 0
    assert check_snapshot(s, rules, strict=True)["summary"]["exit_code"] == 2
    s["coverage"]["pages_loaded"] = 0
    assert check_snapshot(s, rules)["summary"]["exit_code"] == 2


def test_missing_pin_or_net_unknown():
    s = example("good")
    rule = {"type": "pin_connected_to", "id": "test", "component": "J1", "pin": "1", "net": "I2C_SDA"}
    s["components"][0]["pins"][0]["net_name"] = None
    assert check_snapshot(s, {"schema_version": 1, "rules": [rule]})["summary"]["exit_code"] == 2
    s["nets"] = []
    assert check_snapshot(s, RULES)["summary"]["exit_code"] == 2


def test_diff_rename_not_rewire():
    s = example()
    head = example()
    for component in head["components"]:
        for pin in component["pins"]:
            if pin["net_name"] == "I2C_SDA":
                pin.update(net_name="SDA", net_id="name:SDA")
    diff = diff_snapshots(s, head)
    assert [e["type"] for e in diff["events"]] == ["NET_RENAMED"]
    head["coverage"]["unresolved"] = ["p2"]
    assert not diff_snapshots(s, head)["comparable"]
    head = example()
    head["components"].append(head["components"][0])
    assert not diff_snapshots(s, head)["comparable"]


def test_repair_approval_integrity():
    plan = plan_for(example())
    verify_approval(plan, plan["plan_sha256"], plan)
    for approval in (None, "", plan["plan_id"], "other"):
        with pytest.raises(HardwareCIError):
            verify_approval(plan, approval, plan)
    changed = copy.deepcopy(plan)
    changed["operations"][0]["new_value"]["raw"] = "1k"
    with pytest.raises(HardwareCIError):
        verify_approval(changed, plan["plan_sha256"], plan)
    changed.pop("plan_sha256")
    changed["plan_sha256"] = digest(changed)
    with pytest.raises(HardwareCIError):
        verify_approval(changed, changed["plan_sha256"], plan)


@pytest.mark.parametrize(
    "change",
    [
        {"fixed_part": True},
        {"device_name": "part-47k"},
        {"unique_id": None},
        {"value_policy": None},
    ],
)
def test_no_cosmetic_or_unverified_bom_fixes(change):
    s = example()
    s["components"][2].update(change)
    assert plan_for(s)["status"] == "BLOCKED"


def test_exact_diff_and_reopen_contract():
    plan = plan_for(example())
    before, after = (check_snapshot(example(v), RULES) for v in ("bad", "good"))
    diff = diff_snapshots(example(), example("good"))
    assert not verify_result(plan, before, after, diff)
    diff["events"][0]["after"]["si"] = 123
    assert verify_result(plan, before, after, diff)
    diff["events"].clear()
    assert verify_result(plan, before, after, diff)


def test_transaction_rejects_stale_or_retargeted_input(tmp_path):
    adapter = Mock()
    adapter.extract.return_value = example()
    plan = plan_for(example())
    out = tmp_path / "new" / "project.eprj3"
    changed = copy.deepcopy(RULES)
    changed["rules"][1]["value"]["equals"] = 5100
    for output, report, rules in [
        (out, tmp_path / "r.json", changed),
        (BAD, tmp_path / "r.json", RULES),
        (out, BAD.parent / "r.json", RULES),
        (out, out.parent / "r.json", RULES),
    ]:
        with pytest.raises(HardwareCIError):
            apply_approved(adapter, BAD, output, report, rules, plan, plan["plan_sha256"])
    adapter.apply_operation.assert_not_called()
    assert not out.exists()


def test_mocked_transaction_save_failure_retains_copy(tmp_path):
    adapter = Mock()
    adapter.extract.return_value = example()
    adapter.apply_operation.side_effect = CliError("save failed")
    plan = plan_for(example())
    out = tmp_path / "copy" / "project.eprj3"
    report = tmp_path / "r.json"
    result = apply_approved(adapter, BAD, out, report, RULES, plan, plan["plan_sha256"])
    assert result["status"] == "REPAIR_FAILED" and out.is_file()
    assert read_json(report)["reasons"] == ["save failed"]
    assert result["source_hash_after"] == result["source_hash_before"]


def test_copy_only_design_trees(tmp_path):
    source = copy_design(BAD, tmp_path / "source" / BAD.name)
    (source.parent / "secret.txt").write_text("not design data")
    out = copy_design(source, tmp_path / "dest" / BAD.name)
    assert not (out.parent / "secret.txt").exists()
    assert project_sha256(out) == project_sha256(BAD)
    with pytest.raises(HardwareCIError):
        copy_design(source, source.parent / "nested" / BAD.name)
    link = source.parent / "sch" / "outside"
    try:
        link.symlink_to(source)
    except OSError:
        return  # Windows without developer mode
    with pytest.raises(HardwareCIError):
        project_sha256(source)


def test_adapter_timeout_and_bad_envelope(monkeypatch):
    adapter = EasyEDAAdapter(executable="python")
    with pytest.raises(CliError):
        _decode_json('broken {"ok": true}')
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("eda", 1)))
    with pytest.raises(CliError, match="timeout"):
        adapter.probe()


def test_adapter_closes_on_failed_invoke(monkeypatch):
    adapter = EasyEDAAdapter(executable="python")
    monkeypatch.setattr(adapter, "probe", lambda: {"status": "VERIFIED", "version": "fake"})
    call = Mock(
        side_effect=[
            {"value": {"sessionId": "own"}},
            CliError("failed invoke"),
            {"value": {"sessionId": "own", "status": "closed"}},
        ]
    )
    monkeypatch.setattr(adapter, "_json", call)
    with pytest.raises(CliError, match="failed invoke"):
        adapter.extract(BAD)
    assert call.call_args.args[0] == ["session", "close", "--session", "own", "--destroy"]


@pytest.mark.parametrize("missing_page", [True, False])
def test_adapter_checks_index_and_uses_temporary_copy(monkeypatch, missing_page, tmp_path):
    import base64

    recorded = example()
    adapter = EasyEDAAdapter(executable="python")
    monkeypatch.setattr(adapter, "probe", lambda: {"status": "VERIFIED", "version": "fake"})
    pages = recorded["evidence"]["pages"]
    payload = {
        "pages": [] if missing_page else pages,
        "loaded_pages": pages,
        "coverage": recorded["coverage"],
        "components": recorded["components"],
        "native_drc": recorded["evidence"]["native_drc"],
        "png": base64.b64encode((EVIDENCE / "02-bad.png").read_bytes()).decode(),
    }
    paths = []

    def cli(args, timeout=None):
        if args[0] == "open":
            path = Path(args[2])
            paths.append(path)
            assert path != BAD.resolve() and project_sha256(path) == project_sha256(BAD)
            return {"value": {"sessionId": "mock"}}
        if args[0] == "invoke":
            return {"value": payload}
        return {"value": {"sessionId": "mock", "status": "closed"}}

    monkeypatch.setattr(adapter, "_json", cli)
    if missing_page:
        with pytest.raises(CliError, match="disagree"):
            adapter.extract(BAD)
    else:
        extracted = adapter.extract(BAD, preview=tmp_path / "demo.png")
        assert (tmp_path / "demo.png").read_bytes() == (EVIDENCE / "02-bad.png").read_bytes()
        assert extracted["nets"] == recorded["nets"]
        assert check_snapshot(extracted, RULES)["summary"]["exit_code"] == 1
    assert not paths[0].exists()


def test_native_business_failure_is_not_cli_success(monkeypatch, tmp_path):
    data = example()
    monkeypatch.setattr("hardwareci.cli._adapter", lambda _: Mock(extract=Mock(return_value=data)))
    out = tmp_path / "native.json"
    command = ["native-check", "--project", str(BAD), "--out", str(out)]
    assert main(command) == 0
    data["evidence"]["native_drc"][0]["violations"] = [{"type": "warn"}]
    assert main(command) == 1 and read_json(out)["status"] == "FAIL"
    data["evidence"]["native_drc"] = []
    assert main(command) == 2 and read_json(out)["status"] == "UNKNOWN"


def test_cli_paths_and_safe_html(tmp_path):
    snap = example()
    snap["project"]["name"] = "</script><script>bad()</script>"
    src = tmp_path / "test.json"
    src.write_text(json.dumps(snap))
    args = ["--snapshot", str(src), "--rules", str(CASE / "rules.yaml")]
    assert main(["check", *args, "--out", str(src)]) == 2
    html = tmp_path / "result.html"
    assert main(["check", *args, "--out", str(html)]) == 1
    assert "<script>bad()" not in html.read_text("utf-8")
    assert main(["repair", "plan", *args, "--out", str(tmp_path / "plan.json")]) == 0
    assert main(["diff", "--base", str(src), "--head", str(src), "--out", str(tmp_path / "diff")]) == 0
