"""Local replay of public evidence and network-free candidate/approval boundary tests."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from hardwareci import cli
from hardwareci.agent import intent
from hardwareci.agent.benchmark import _fixtures
from hardwareci.agent.provider import AIProviderError, Provider
from hardwareci.diff.engine import diff_snapshots
from hardwareci.errors import HardwareCIError
from hardwareci.repair.planner import digest, make_plan
from hardwareci.rules.engine import check_snapshot, load_rules, parse_rules, rules_hash

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence"
SUITE = EVIDENCE / "online-six-20261221"
DEMO = EVIDENCE / "agent-handoff-20261227"
RUN = json.loads((DEMO / "run.json").read_text("utf-8"))
GOOD, BAD = _fixtures(SUITE)[1]


def test_public_handoff_replays_exact_approved_evidence():
    assert len(_fixtures(SUITE)) == 4
    task = intent.prepare(RUN["prompt"], BAD, "agent")
    assert task["request"] == RUN["request"]
    rules, origin = intent.generate(task, RUN["response"], None, BAD)
    row = RUN["review"]
    approval = row["approval"]
    assert origin == approval["origin"]
    assert "47k" not in task["content"] and "path" not in task["content"]
    assert (
        not RUN["direct_api_request"]
        and not RUN["applied"]
        and not RUN["blind_benchmark"]
    )
    assert digest(approval) == row["review_sha256"]
    assert approval["baseline_sha256"] == digest(GOOD) and approval[
        "snapshot_sha256"
    ] == digest(BAD)
    assert rules == load_rules(DEMO / "rules.yaml")
    assert approval["rules_sha256"] == rules_hash(rules)
    for key, snapshot, status in (("good", GOOD, "PASS"), ("bad", BAD, "FAIL")):
        report = check_snapshot(snapshot, rules, strict=True)
        assert report == RUN[key] and report["summary"]["counts"][status] == 2
        assert snapshot["evidence"]["native_drc"][0]["violations"] == []
    assert digest(RUN["bad"]) == row["report_sha256"]
    assert diff_snapshots(GOOD, BAD) == RUN["diff"]
    plan = make_plan(BAD, RUN["bad"])
    assert plan == RUN["plan"] and plan["status"] == "DRY_RUN_ONLY"
    assert plan["plan_sha256"] == row["plan_sha256"]


@pytest.mark.parametrize(
    "text",
    [
        '{"schema_version":1,"rules":[],"rules":[]}',
        "schema_version: 1\nrules: &rules [*rules]",
        "schema_version: 1\nrules: !!python/name:os.getcwd ''",
        "rules: [",
        "schema_version: 1\nrules: [{type: native_drc, id: n, script: x}]",
    ],
)
def test_untrusted_rule_text_rejected(text):
    with pytest.raises(HardwareCIError):
        parse_rules(text)


def test_json_exponent_and_unapproved_metadata():
    doc = parse_rules(
        '{"schema_version":1,"rules":[{"type":"component_value","component":"C1",'
        '"id":"R","value":{"equals":1e-7,"unit":"farad"}}]}'
    )
    assert doc["rules"][0]["value"]["equals"] == 1e-7
    with pytest.raises(HardwareCIError, match="unreviewed AI"):
        check_snapshot(GOOD, {**doc, "_ai": {"approved": True}})


def test_only_explicit_targets_and_no_unrequested_values():
    with pytest.raises(AIProviderError, match="澄清"):
        intent.prepare("R100 上拉到未指定电源", BAD, "agent")
    with pytest.raises(AIProviderError, match="完整"):
        intent.prepare("R1", {**BAD, "coverage": {}}, "agent")
    task = intent.prepare("R1 must be 4.7k", BAD, "agent")
    duplicate = {**BAD, "nets": [*BAD["nets"], {"name": "3V3"}]}
    with pytest.raises(AIProviderError, match="同名网络"):
        intent.prepare(RUN["prompt"], duplicate, "agent")
    assert task["context"]["nets"] == []
    assert [c["refdes"] for c in task["context"]["components"]] == ["R1"]
    assert "3V3" not in task["content"] and "I2C_SDA" not in task["content"]
    with pytest.raises(AIProviderError, match="超出"):
        intent.generate(task, RUN["response"], None, BAD)


def test_web_model_requires_exact_consent_and_never_uses_other_accounts(monkeypatch):
    monkeypatch.delenv("HARDWARECI_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "mock-default")
    monkeypatch.setenv("ANTHROPIC_MODEL", "mock-default-model")
    assert "anthropic" not in intent.available()
    with pytest.raises(AIProviderError):
        Provider("anthropic")
    monkeypatch.setenv("HARDWARECI_OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("HARDWARECI_OPENAI_MODEL", "mock-model")
    call = Mock()
    monkeypatch.setattr(Provider, "generate_rules", call)
    req = intent.prepare(RUN["prompt"], BAD, "openai")
    assert "mock-key" not in json.dumps(req)
    with pytest.raises(AIProviderError):
        intent.generate(req, None, "wrong", BAD)
    monkeypatch.setenv("HARDWARECI_OPENAI_MODEL", "changed-model")
    with pytest.raises(AIProviderError):
        intent.generate(req, None, req["prompt_sha256"], BAD)
    call.assert_not_called()
    monkeypatch.setenv("HARDWARECI_OPENAI_MODEL", "mock-model")
    call.return_value = {
        "text": RUN["response"],
        "provider": "openai",
        "prompt_sha256": req["prompt_sha256"],
    }
    rules, _ = intent.generate(req, None, req["prompt_sha256"], BAD)
    call.assert_called_once_with(req["content"])
    assert rules_hash(rules) == RUN["review"]["approval"]["rules_sha256"]


def test_cli_candidate_requires_snapshot_bound_explicit_review(tmp_path, capsys):
    candidate = tmp_path / "candidate.json"
    candidate.write_text(
        json.dumps({**json.loads(RUN["response"]), "_ai": {}}), "utf-8"
    )
    snapshots = SUITE / "evidence"
    source = snapshots / "02-resistor-regression-bad.json"
    out = tmp_path / "accepted.yaml"
    args = ["agent", "review", "--candidate", str(candidate), "--snapshot", str(source)]
    assert cli.main(args) == 0
    preview = json.loads(capsys.readouterr().out)
    assert not out.exists()
    flags = ["--approve", preview["review_sha256"], "--out", str(out)]
    assert (
        cli.main(
            [*args[:-1], str(snapshots / "02-resistor-regression-good.json"), *flags]
        )
        == 2
    )
    assert not out.exists()
    assert cli.main(args + flags) == 0
    assert load_rules(out) == load_rules(DEMO / "rules.yaml")
    assert cli.main(args + flags) == 2
