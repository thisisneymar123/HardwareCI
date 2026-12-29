"""MCP approval and disclosure boundaries. All workspaces live in pytest temp dirs."""

import json
import secrets
import threading
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace

import pytest

from hardwareci import ui
from hardwareci.agent import bridge, inbox
from hardwareci.agent.mcp_server import Session
from hardwareci.errors import HardwareCIError
from hardwareci.repair.planner import digest

ROOT = Path(__file__).resolve().parents[1]
DEMO = json.loads(
    (ROOT / "docs/evidence/agent-handoff-20261227/run.json").read_text("utf-8")
)
RULES = json.loads(DEMO["response"])["rules"]
BAD = "case:02-resistor-regression:bad"
GOOD = "case:02-resistor-regression:good"
OWNER = "a" * 48


@pytest.fixture()
def queue(tmp_path):
    return inbox.ReviewInbox(ui.Workshop(tmp_path / "runs", [], [], root=ROOT))


def ask(q, action, **fields):
    return q.agent(OWNER, {"action": action, **fields})


def web(q, action, **fields):
    return q.browser({"action": action, "version": q.app.lab.version, **fields})


def prepare(q, case="02", requirement=DEMO["prompt"]):
    return ask(q, "prepare", public_case=case, requirement=requirement)["request_id"]


def propose(q):
    rid = prepare(q)
    ask(q, "propose", request_id=rid, rules=RULES)
    return web(q, "detail", request_id=rid)


def test_only_match_pinned_public_pairs(queue):
    lab = queue.app.lab
    assert inbox.PUBLIC_CASES["02"] == "02-resistor-regression"
    for case, name in inbox.PUBLIC_CASES.items():
        pair = [
            lab.sources["case:" + name + ":" + variant] for variant in ("good", "bad")
        ]
        assert digest(pair) == inbox.PUBLIC_PAIRS[name]
        rid = prepare(queue, case, pair[1]["components"][0]["refdes"])
        assert ask(queue, "cancel", request_id=rid)["state"] == "cancelled"
    lab.sources[GOOD]["project"]["board_id"] = "private lookalike"
    assert "02" not in ask(queue, "status")["public_cases"]
    with pytest.raises(HardwareCIError, match="归档"):
        prepare(queue)
    for case in ("2", "../../02", "11", 2):
        with pytest.raises(HardwareCIError):
            prepare(queue, case)
    assert not queue.app.runs.exists()


def test_private_context_no_implicit_share_or_filename(queue):
    q, lab = queue, queue.app.lab
    # An illustrative local sheet with a non-public title, backed by the public test data.
    secret = "sch:" + "3" * 64 + ":internal-board"
    lab.sources[secret] = lab.sources[BAD]
    lab.scopes[secret] = "private"
    lab.titles[secret] = "Confidential prototype"
    rid = prepare(q, None, "检查 R1 电阻值")
    ref = {"request_id": rid}
    data = ask(q, "result", **ref, wait_seconds=0)
    assert set(data) == {"request_id", "state", "expires_in_seconds"}
    assert data["state"] == "needs_context"
    assert secret not in json.dumps(ask(q, "status"))
    assert "Confidential" not in json.dumps(ask(q, "status"))
    for action in ("preview", "share", "approve", "detail", "repair", "open", "eda"):
        with pytest.raises(HardwareCIError):
            ask(q, action, **ref, target=secret)
    with pytest.raises(HardwareCIError):
        ask(q, "propose", **ref, rules=RULES)
    selection = dict(**ref, target=secret, base=None)
    visible = web(q, "preview", **selection)
    assert ask(q, "result", **ref, wait_seconds=0)["state"] == "needs_context"
    for override in ({"target": BAD}, {"base": GOOD}, {"consent": "guessed hash"}):
        with pytest.raises(HardwareCIError):
            web(q, "share", **({**selection, "consent": visible["consent"]} | override))
    web(q, "share", **selection, consent=visible["consent"])
    shared = ask(q, "result", **ref, wait_seconds=0)
    assert shared["targets"] == visible["context"] and not shared["compare"]
    assert shared["targets"]["components"][0]["refdes"] == "R1"
    assert not shared["targets"]["nets"]
    for value in [
        "Confidential",
        secret,
        "I2C_SDA",
        "47k",
        "project_sha256",
        "value_si",
        "pinInfoMap",
    ]:
        assert value not in json.dumps(shared)
    with pytest.raises(HardwareCIError):
        web(q, "share", **selection, consent=visible["consent"])
    # The second rule uses names not included in this explicit share.
    for rules in (
        RULES,
        [],
        RULES * 17,
        [{"type": "native_drc", "id": "all"}],
        [RULES[0] | {"source": "forged"}],
        [RULES[0] | {"severity": "warning"}],
        [RULES[0] | {"component": "R9999"}],
        [RULES[0] | {"action": "approve"}],
    ):
        with pytest.raises(HardwareCIError):
            ask(q, "propose", **ref, rules=rules)
    answer = ask(q, "propose", **ref, rules=RULES[:1])
    assert answer["state"] == "needs_review"
    assert not q.app.runs.exists()
    view = web(q, "detail", **ref)
    assert "ticket" not in view and view["target"]["title"] == lab.titles[secret]
    web(q, "approve", **ref, approval=view["review_sha256"])
    done = ask(q, "result", **ref, wait_seconds=0)
    assert done["state"] == "completed" and done["result"]["baseline"] is None
    assert done["result"]["checks"][0]["current"]["value_si"] == 47000
    for value in (
        "Confidential",
        secret,
        "3V3",
        "I2C_SDA",
        "device_id",
        "snapshot",
        "repair_ticket",
        "evidence",
        "gge",
    ):
        assert value not in json.dumps(done)


def test_review_hash_not_rule_hash_and_no_write_ticket(queue, monkeypatch):
    q = queue
    monkeypatch.setattr(
        "hardwareci.agent.intent.configured", lambda *_: pytest.fail("provider called")
    )
    monkeypatch.setattr(q.app, "repair", lambda *_: pytest.fail("EDA write requested"))
    first, second = propose(q), propose(q)
    assert first["review_sha256"] != second["review_sha256"]
    assert first["rules_sha256"] == second["rules_sha256"]
    assert first["rules_sha256"] == DEMO["review"]["approval"]["rules_sha256"]
    assert not q.app.runs.exists()
    ids = []
    for row in (first, second):
        ref = {"request_id": row["request_id"]}
        for wrong in (first["rules_sha256"], "other", "", None):
            with pytest.raises(HardwareCIError):
                web(q, "approve", **ref, approval=wrong)
        with pytest.raises(HardwareCIError):
            ask(q, "approve", **ref, approval=row["review_sha256"])
        q.app.job["state"] = "running"
        with pytest.raises(HardwareCIError):
            web(q, "approve", **ref, approval=row["review_sha256"])
        q.app.job["state"] = "idle"
        assert len(list(q.app.runs.rglob("review.json"))) == len(ids)
        run = web(q, "approve", **ref, approval=row["review_sha256"])["run"]
        ids.append(run)
        with pytest.raises(HardwareCIError):
            web(q, "approve", **ref, approval=row["review_sha256"])
        result = ask(q, "result", **ref, wait_seconds=0)["result"]
        assert result["current"] == DEMO["bad"]["summary"]
        assert result["baseline"] == DEMO["good"]["summary"]
        assert result["checks"][1]["current"]["qualifying_count"] == 0
        assert result["checks"][1]["baseline"]["qualifying_count"] == 1
        assert result["preview"] == [{"ref": "R1", "expected_ohm": 4700}]
        assert result["applied"] is False
    assert len(set(ids)) == 2
    for run, request in zip(ids, (first, second), strict=True):
        record = q.app.lab.request(
            {
                "action": "record",
                "version": q.app.lab.version,
                "target": BAD,
                "run": run,
            }
        )
        origin = record["record"]["approval"]["origin"]
        assert (
            origin["provider"] == "mcp"
            and origin["request_id"] == request["request_id"]
        )
        assert not record.get("repair_ticket")
    assert not q.app.lab.pending
    assert not list(q.app.runs.rglob("repair"))


def test_unshared_request_survives_import_but_preview_and_draft_expire(queue):
    q = queue
    old = q.app.lab
    selection = {"request_id": prepare(q, None), "target": BAD, "base": GOOD}
    consent = web(q, "preview", **selection)["consent"]
    rid = propose(q)["request_id"]
    q.app._publish(q.app._catalog())
    with pytest.raises(HardwareCIError):
        web(q, "share", **selection, consent=consent)
    with pytest.raises(HardwareCIError):
        ask(q, "result", request_id=rid, wait_seconds=0)
    assert not old.pending
    assert web(q, "preview", **selection)["consent"] != consent
    assert not q.app.runs.exists()


def test_limits_expiry_decline_and_owner_isolation(queue):
    q = queue
    row = propose(queue)
    rid = row["request_id"]
    with pytest.raises(HardwareCIError):
        q.agent("b" * 48, {"action": "cancel", "request_id": rid})
    with pytest.raises(HardwareCIError):
        ask(q, "result", request_id=rid, wait_seconds=21)
    assert not q.agent("b" * 48, {"action": "status"})["requests"]
    assert web(q, "reject", request_id=rid)["state"] == "rejected"
    assert not q.app.lab.pending
    with pytest.raises(HardwareCIError):
        web(q, "approve", request_id=rid, approval=row["review_sha256"])
    req = propose(q)
    q.items[req["request_id"]].expires = 0
    assert not web(q, "list")["items"] and not q.app.lab.pending
    for _ in range(12):
        prepare(q, None)
    with pytest.raises(HardwareCIError, match="过多"):
        prepare(q, None)
    assert not q.app.runs.exists()


@contextmanager
def listening(app, *, enabled=True):
    with ui.ReviewServer(app, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            if enabled:
                with bridge.advertise(server) as ep:
                    yield ep
            else:
                yield server
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_http_interfaces_are_separate_and_local_only(queue):
    app = queue.app
    with listening(app) as ep:
        assert ep == bridge.discover(app.runs, None)
        assert ep.key not in repr(ep)
        assert ep.send(OWNER, {"action": "status"})["state"] == "connected"
        browser = {"Origin": ep.url.rstrip("/"), "X-HardwareCI": app.token}
        caller = {"X-HardwareCI-Bridge": ep.key, "X-HardwareCI-Caller": OWNER}

        def post(route, auth, body=None):
            # Authentication precedes parsing. Send no payload on denied requests:
            # Windows can reset the socket if a body is still in flight on close.
            conn = HTTPConnection("127.0.0.1", ep.port, timeout=3)
            try:
                conn.request(
                    "POST",
                    route,
                    json.dumps(body) if body is not None else b"",
                    headers={"Content-Type": "application/json", **auth},
                )
                return conn.getresponse().status
            finally:
                conn.close()

        agent = {"action": "status"}
        review = {"action": "list", "version": app.lab.version}
        assert post(bridge.BROWSER_ROUTE, browser, review) == 200
        assert post(bridge.BROWSER_ROUTE, caller) == 403
        assert post(bridge.ROUTE, browser) == 403
        assert post(bridge.ROUTE, caller | browser) == 403
        assert post(bridge.ROUTE, caller | {"Sec-Fetch-Site": "same-origin"}) == 403
        assert post(bridge.ROUTE, caller | {"Host": "untrusted"}) == 403
        assert post(bridge.ROUTE, caller | {"X-HardwareCI-Bridge": app.token}) == 403
        assert post("/api/design", caller) == 403
        assert post("/api/eda", caller) == 403
        assert post(bridge.ROUTE, caller, {"action": "approve"}) == 422
        assert post(bridge.ROUTE, caller, agent | {"path": "forbidden"}) == 422
        assert (
            post(
                bridge.BROWSER_ROUTE,
                browser | {"Origin": "http://untrusted.invalid"},
            )
            == 403
        )
        with listening(app) as second:
            assert bridge.discover(app.runs, second.port) == second
            with pytest.raises(HardwareCIError, match="多个"):
                bridge.discover(app.runs, None)
        with listening(app, enabled=False) as plain:
            assert bridge.discover(app.runs, plain.server_port) is None
    assert not list((app.runs / ".mcp").iterdir())


def test_stale_descriptor_never_sends_prompt(queue):
    with listening(queue.app) as ep:
        stale = bridge.Endpoint(ep.port, secrets.token_hex(16), ep.key)
        with pytest.raises(ConnectionError):
            stale.send(
                OWNER, {"action": "prepare", "requirement": "R1", "public_case": "02"}
            )
        assert not ep.send(OWNER, {"action": "status"})["requests"]


def test_status_recovers_after_workbench_restart(queue):
    args = SimpleNamespace(runs=queue.app.runs, port=None, start_ui=False)
    with ExitStack() as stack:
        session = Session(args, stack)
        with listening(queue.app) as old:
            assert session.call("status")["workbench_url"] == old.url
        with listening(queue.app) as current:
            assert session.call("status")["workbench_url"] == current.url
            assert session.endpoint == current
        assert session.call("status")["state"] == "offline"


@pytest.mark.parametrize("action", ["prepare", "propose", "result", "cancel", "status"])
def test_only_empty_status_can_retry_lost_transport(queue, monkeypatch, action):
    args = SimpleNamespace(runs=queue.app.runs, port=None, start_ui=False)
    attempts = []

    def fail(endpoint, owner, fields):
        attempts.append(fields)
        raise ConnectionError("lost reply")

    monkeypatch.setattr(bridge, "discover", lambda *_: bridge.Endpoint(1, "test", "test"))
    monkeypatch.setattr(bridge.Endpoint, "send", fail)
    with ExitStack() as stack:
        session = Session(args, stack)
        with pytest.raises(ValueError, match="工作台未响应"):
            session.call(action)
        assert len(attempts) == (2 if action == "status" else 1)
        assert session.endpoint is None
