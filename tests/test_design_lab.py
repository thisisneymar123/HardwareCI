"""Workstation boundaries: no network, no model or EDA charge and no real writes."""

import copy
import json
import os
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from hardwareci import examples, inputs, pcb, review, ui
from hardwareci.agent import intent
from hardwareci.errors import HardwareCIError
from hardwareci.ir.native import snapshot_from_audit
from hardwareci.ir.normalize import covered
from hardwareci.repair.planner import digest
from hardwareci.rules.engine import check_snapshot, load_rules

ROOT = Path(__file__).resolve().parents[1]
DEMO = json.loads(
    (ROOT / "docs/evidence/agent-handoff-20261227/run.json").read_text("utf-8")
)
BAD = "case:02-resistor-regression:bad"
GOOD = "case:02-resistor-regression:good"


def audit_payload():
    """Minimal synthetic two-sheet payload, not a live EDA result."""
    part = {
        "props": {
            "Designator": "R1",
            "Unique ID": "uid",
            "Value": "47k",
            "Supplier Part": "fixed",
        },
        "pinInfoMap": {
            "1": {"number": 1, "net": "3V3"},
            "2": {"number": "2", "net": "SDA"},
        },
    }
    data = {
        "pcb": {"uuid": "board", "name": "test"},
        "schematic": {
            "uuid": "schematic",
            "components": {"uid": part},
            "sheets": [
                {"uuid": page, "name": page, "parts": [["uid", "R1"]]}
                for page in ("P1", "P2")
            ],
            "drc": [{"type": "warn"}],
        },
        "nets": [{"net": "SDA", "length": 100}],
    }
    report = {
        "pcb": data["pcb"],
        "project_sha256": "e" * 64,
        "schematic": {"pages": ["P1", "P2"]},
        "pcb_drc": {"ratlines": 0},
        "pin_check": {"status": "REVIEW", "components": 1},
        "evidence": {"cli": {"version": "contract"}},
    }
    return report, data


def test_linked_native_ir_with_one_aggregate_drc_and_multiunit_identity():
    report, data = audit_payload()
    s = snapshot_from_audit(report, data, "a" * 64)
    assert covered(s)
    assert s["components"][0]["value_si"] == 47000 and s["components"][0]["fixed_part"]
    assert s["components"][0]["key"] == "P1+P2:uid" and len(s["components"]) == 1
    assert next(n for n in s["nets"] if n["name"] == "SDA")["length_mm"] == 2.54
    rules = {"schema_version": 1, "rules": [{"id": "native", "type": "native_drc"}]}
    row = check_snapshot(s, rules, strict=True)["results"][0]
    assert row["status"] == "FAIL" and row["observed"]["violations"]["warn"] == 1
    s["evidence"]["native_drc"]["page_ids"] = ["P1", "P1"]
    assert check_snapshot(s, rules, strict=True)["summary"]["exit_code"] == 2
    report["pcb_drc"]["ratlines"] = 1
    assert not any(
        "length_mm" in n for n in snapshot_from_audit(report, data, "a" * 64)["nets"]
    )


@pytest.mark.parametrize(
    "fault", ["page", "same", "unknown", "uid", "missing", "pin", "net"]
)
def test_no_partial_ir_for_inconsistent_native_snapshot(fault):
    report, data = audit_payload()
    sch = data["schematic"]
    part = sch["components"]["uid"]
    if fault == "page":
        data["incomplete_schematic"] = {"reason": "wrong index"}
    if fault == "same":
        sch["sheets"][1]["uuid"] = "P1"
    if fault == "unknown":
        report["pin_check"]["status"] = "UNKNOWN"
    if fault == "uid":
        part["props"]["Unique ID"] = "other"
    if fault == "missing":
        sch["sheets"][0]["parts"].append(["extra", "R2"])
    if fault == "pin":
        part["pinInfoMap"]["2"]["number"] = 1
    if fault == "net":
        del part["pinInfoMap"]["1"]["net"]
    with pytest.raises(HardwareCIError, match="UNKNOWN"):
        snapshot_from_audit(report, data, "a" * 64)


@pytest.fixture()
def app(tmp_path):
    return ui.Workshop(tmp_path / "runs", [], [], root=ROOT)


def submit(app, action, target=BAD, **kw):
    return app.lab.request(
        {"action": action, "version": app.snapshot[0], "target": target, **kw}
    )


def stage(app):
    request = submit(app, "prepare", channel="agent", prompt=DEMO["prompt"], base=GOOD)
    assert request["request"] == DEMO["request"]
    return submit(app, "response", ticket=request["ticket"], text=DEMO["response"])


def approve(app):
    row = stage(app)
    return submit(app, "approve", ticket=row["ticket"], approval=row["review_sha256"])


def test_handoff_review_persistence_diff_replay_and_no_automatic_write(
    app, monkeypatch
):
    monkeypatch.setattr(
        intent.Provider,
        "generate_rules",
        lambda *a: pytest.fail("unexpected model call"),
    )
    monkeypatch.setattr(
        ui.EasyEDAAdapter, "apply_operation", lambda *a: pytest.fail("unexpected write")
    )
    staged = stage(app)
    assert not app.runs.exists() and "report" not in staged
    assert (
        staged["review"]["rules_sha256"] == DEMO["review"]["approval"]["rules_sha256"]
    )
    assert digest(staged["review"]) == staged["review_sha256"]
    with pytest.raises(HardwareCIError):
        submit(
            app,
            "approve",
            target=GOOD,
            ticket=staged["ticket"],
            approval=staged["review_sha256"],
        )
    for invalid in ("", staged["review_sha256"][:12], staged["review"]["rules_sha256"]):
        with pytest.raises(HardwareCIError):
            submit(app, "approve", ticket=stage(app)["ticket"], approval=invalid)
    assert not app.runs.exists()
    result = submit(
        app, "approve", ticket=staged["ticket"], approval=staged["review_sha256"]
    )
    assert result["baseline"] == DEMO["good"] and result["report"] == DEMO["bad"]
    assert result["diff"] == DEMO["diff"] and result["plan"] == DEMO["plan"]
    run = result["record"]["id"]
    path = app.runs / "design" / run
    assert (
        not (path / "repair").exists()
        and (path / "report.md").is_file()
        and (path / "diff.md").is_file()
    )
    assert load_rules(path / "rules.yaml") == staged["candidate"]
    with pytest.raises(HardwareCIError):
        submit(
            app, "approve", ticket=staged["ticket"], approval=staged["review_sha256"]
        )
    restored = ui.Workshop(app.runs, [], [], root=ROOT)
    assert submit(restored, "describe")["history"][0]["id"] == run
    record = submit(restored, "record", run=run)
    assert record["report"] == result["report"] and "repair_ticket" not in record
    previous = submit(restored, "history", target=GOOD, run=run, base=BAD)
    assert previous["candidate"] == staged["candidate"] and "report" not in previous
    with pytest.raises(HardwareCIError):
        submit(restored, "record", target=GOOD, run=run)
    (path / "rules.yaml").write_text("rules: []", "utf-8")
    assert not submit(restored, "describe")["history"]


def test_repair_is_fresh_session_bound_single_use_and_not_a_browser_plan(app):
    result = approve(app)
    assert "repair_ticket" in result
    body = {
        "version": app.snapshot[0],
        "target": BAD,
        "ticket": result["repair_ticket"],
        "action": "repair",
        "approval": result["plan"]["plan_sha256"],
    }
    with pytest.raises(HardwareCIError):
        app.lab.approved_repair({**body, "path": "example", "plan": result["plan"]})
    with pytest.raises(HardwareCIError):
        app.lab.approved_repair({**body, "approval": body["approval"][:8]})
    with pytest.raises(HardwareCIError):
        app.lab.approved_repair(body)
    assert not list(app.runs.rglob("repair"))
    other = approve(app)
    execute = app.lab.approved_repair({**body, "ticket": other["repair_ticket"]})
    assert callable(execute) and not list(app.runs.rglob("repair"))
    # No invocation of the real adapter; a fresh grant is needed even for the same plan.
    with pytest.raises(HardwareCIError):
        app.lab.approved_repair({**body, "ticket": other["repair_ticket"]})


def test_manual_reply_can_be_corrected_but_not_reused(app):
    task = submit(app, "prepare", channel="agent", prompt=DEMO["prompt"], base=GOOD)
    with pytest.raises(HardwareCIError):
        submit(app, "response", ticket=task["ticket"], text='{"truncated":')
    reply = {"ticket": task["ticket"], "text": DEMO["response"]}
    assert submit(app, "response", **reply)["candidate"]["rules"]
    with pytest.raises(HardwareCIError):
        submit(app, "response", **reply)
    assert not app.runs.exists()


def test_same_rules_on_distinct_versions_retain_each_approval(app):
    first = approve(app)
    old = first["record"]["id"]
    draft = submit(app, "history", target=GOOD, base=BAD, run=old)
    second = submit(
        app,
        "approve",
        target=GOOD,
        ticket=draft["ticket"],
        approval=draft["review_sha256"],
    )
    assert second["report"] == first["baseline"]
    assert {e["target"] for e in submit(app, "describe")["history"]} == {BAD, GOOD}
    assert submit(app, "record", run=old)["report"] == first["report"]
    assert not list(app.runs.rglob("repair"))


@pytest.mark.parametrize(
    "name",
    [
        "snapshot.json",
        "plan.json",
        "diff.json",
        "baseline.json",
        "baseline-report.json",
    ],
)
def test_replayed_record_cannot_conceal_changed_evidence(app, name):
    run = approve(app)["record"]["id"]
    path = app.runs / "design" / run / name
    path.write_text("{}", "utf-8")
    with pytest.raises(HardwareCIError):
        submit(app, "record", run=run)


def test_incomplete_or_altered_repair_log_is_never_a_verified_fix(app):
    from hardwareci.design_log import repair_summary

    result = approve(app)
    run = result["record"]["id"]
    log = app.runs / "design" / run / "repair"
    log.mkdir()
    assert submit(app, "record", run=run)["repair"]["status"] == "REPAIR_UNVERIFIED"
    failure = {
        "status": "REPAIR_FAILED",
        "plan_sha256": result["plan"]["plan_sha256"],
        "source_hash_before": result["plan"]["base_project_hash"],
        "original_check": result["report"],
        "reasons": ["contract failure"],
    }
    output = log / "result.json"
    output.write_text(json.dumps(failure), "utf-8")
    app.lab.log.finish_repair(log, failure, repair_summary(run, failure))
    assert submit(app, "record", run=run)["repair"]["status"] == "REPAIR_FAILED"
    output.write_text(json.dumps({**failure, "status": "VERIFIED_FIX"}), "utf-8")
    assert submit(app, "record", run=run)["repair"]["status"] == "REPAIR_UNVERIFIED"


def test_review_refuses_wrong_base_stale_ticket_foreign_object_and_model_command(app):
    for base in (BAD, "case:01-i2c-pullup:good", "not-a-path"):
        with pytest.raises(HardwareCIError):
            submit(app, "compare", base=base)
    for text in (
        DEMO["response"].replace('"R1"', '"R9999"'),
        DEMO["response"].replace('"type":', '"action":"apply","type":'),
    ):
        req = submit(app, "prepare", channel="agent", prompt=DEMO["prompt"], base=GOOD)
        with pytest.raises(HardwareCIError):
            submit(app, "response", ticket=req["ticket"], text=text)
    row = stage(app)
    app._publish(app._catalog())
    with pytest.raises(HardwareCIError):
        submit(app, "approve", ticket=row["ticket"], approval=row["review_sha256"])
    assert not app.runs.exists()


def test_all_suites_selectable_from_real_evidence_and_complete_reference_rules(app):
    for name in examples.CASES:
        key = "case:" + name + ":bad"
        ref = submit(
            app, "validate", target=key, base="case:" + name + ":good", text=None
        )
        assert ref["candidate"] == load_rules(
            examples._case_folder(ROOT, name) / "rules.yaml"
        )
    assert not app.runs.exists()
    value = submit(app, "value", ref="R1", value="4k7", base=GOOD)
    assert value["candidate"]["rules"][0]["value"] == {"equals": 4700, "unit": "ohm"}
    with pytest.raises(HardwareCIError):
        submit(app, "value", ref="R1", value="10pF", base=None)


def test_schematic_import_is_opt_in_and_never_substitutes_a_clean_pcb(tmp_path):
    for case in examples.CASES[:8]:
        source = examples._project(ROOT, case, "bad")
        assert ui._choices(source, [])[0].kind == "schematic"
        with pytest.raises(HardwareCIError):
            inputs.inspect(source, tmp_path, None)
        assert inputs.inspect(source, tmp_path, None, allow_schematic=True) == (
            source,
            [],
        )
    with pytest.raises(HardwareCIError):
        inputs.schematic_id(examples._project(ROOT, examples.CASES[-1], "good"))


def test_http_requires_local_token_exact_fields_and_version(app):
    with ui.ReviewServer(app, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            headers = {
                "X-HardwareCI": app.token,
                "Origin": "http://" + server.host,
                "Content-Type": "application/json",
            }
            body = {"action": "describe", "target": BAD, "version": app.snapshot[0]}

            def post(payload, **override):
                conn = HTTPConnection(server.host, timeout=3)
                try:
                    data = payload if isinstance(payload, str) else json.dumps(payload)
                    conn.request("POST", "/api/design", data, {**headers, **override})
                    reply = conn.getresponse()
                    return reply.status, reply.read()
                finally:
                    conn.close()

            assert post(body)[0] == 200
            assert post(body, Origin="https://external.invalid")[0] == 403
            assert post(body, **{"X-HardwareCI": "wrong"})[0] == 403
            for bad in (
                {"version": "deadbeef"},
                {"target": "../x"},
                {"project": "x"},
                {"url": "https://invalid.invalid"},
            ):
                assert post({**body, **bad})[0] == 422
            assert post('{"target":1,"target":2}')[0] == 400
            assert post(" " * 131073)[0] == 400
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_cache_invalidated_by_real_bytes_even_if_mtime_is_preserved(
    tmp_path, monkeypatch
):
    folder = tmp_path / "audit"
    folder.mkdir()
    path = folder / "native.json"
    path.write_bytes(b"abc")
    (folder / "report.json").write_text("{}", "utf-8")
    cache = {}
    calls = []
    shell = {
        "id": "independent",
        "stamp": "test",
        "path": "audit",
        "report": {
            "pcb": {"uuid": "board", "name": "board"},
            "project_sha256": "e" * 64,
            "evidence": {},
            "pcb_drc": {"violations": 0},
        },
    }

    def read(f, signature):
        calls.append(signature)
        if path.read_bytes() != b"abc":
            raise HardwareCIError("mismatch")
        return copy.deepcopy(shell), {}

    monkeypatch.setattr(review, "_load_board", read)
    monkeypatch.setattr(review, "_drawing", lambda _: {})
    db = review.catalog(tmp_path, [], tmp_path, cache=cache)
    assert db == review.catalog(tmp_path, [], tmp_path, cache=cache) and len(calls) == 1
    stat = path.stat()
    path.write_bytes(b"xyz")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    changed = review.catalog(tmp_path, [], tmp_path, cache=cache)
    assert not changed["boards"] and changed["notices"] and len(calls) == 2


@pytest.mark.skipif(
    os.getenv("HARDWARECI_RUN_ONLINE") != "1", reason="requires local EDA bridge"
)
def test_schematic_only_extraction_from_real_project(tmp_path):
    project = examples._project(ROOT, "02-resistor-regression", "bad")
    before = pcb.design_hash(project)
    app = ui.Workshop(tmp_path / "runs", [], [project], root=ROOT)
    app._run(app.targets[0], "native-only")
    assert app.job["state"] == "done"
    (sheet,) = app.snapshot[1]["sheets"]
    assert sheet["id"] == app.job["sheet"] and sheet["drc"]["status"] == "PASS"
    assert (
        sheet["components"] == 4
        and len(sheet["pages"]) == 1
        and sheet["image"].startswith("iVBOR")
    )
    assert (
        submit(app, "describe", target=sheet["id"])["sha"]
        == before
        == pcb.design_hash(project)
    )
    assert review._session(sheet["evidence"])
    manifest = tmp_path / "runs/ui/native-only/schematic.json"
    data = json.loads(manifest.read_text("utf-8"))
    manifest.write_text(json.dumps({**data, "pages": data["pages"] * 2}), "utf-8")
    assert app._catalog()["sheets"] == []
    manifest.write_text(json.dumps(data), "utf-8")
    f = tmp_path / "runs/ui/native-only/snapshot.json"
    f.write_text("{}", "utf-8")
    assert app._catalog()["sheets"] == []
