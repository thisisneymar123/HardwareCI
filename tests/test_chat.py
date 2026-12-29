"""Direct chat contracts. No model calls, real login, or external editor."""

import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from hardwareci import ui
from hardwareci.agent import chat, codex_cli
from hardwareci.errors import HardwareCIError

ROOT = Path(__file__).parents[1]
BAD = "case:02-resistor-regression:bad"
GOOD = "case:02-resistor-regression:good"
RULE = {
    "id": "R1-OHM",
    "type": "component_value",
    "component": "R1",
    "value": {"equals": 4700, "unit": "ohm"},
}


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_cli, "executable", lambda: "codex-test")
    monkeypatch.setattr(codex_cli, "_run", lambda *a: pytest.fail("unexpected real CLI"))
    return ui.Workshop(tmp_path / "runs", [], [], root=ROOT)


def request(app, action, target=BAD, **kwargs):
    return app.lab.request(
        {"version": app.lab.version, "target": target, "action": action, **kwargs}
    )


def prepare(app, question="检查 R1", **kw):
    fields = {"channel": "codex", "thread": None, "share": False, "base": GOOD}
    return request(app, "chat-preview", prompt=question, **{**fields, **kw})


def send(app, row, target=BAD):
    return request(app, "chat-send", target, ticket=row["ticket"], consent=row["prompt_sha256"])


def reply(prompt, text):
    return {
        "provider": "codex",
        "model": None,
        "text": text,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "response_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def test_two_turns_minimal_context_then_review_only(app, monkeypatch):
    calls = []

    def fake(prompt, cli):
        calls.append(prompt)
        assert cli == "codex-test"
        candidate = json.dumps({"schema_version": 1, "rules": [RULE]}) if len(calls) == 2 else ""
        return reply(
            prompt,
            json.dumps({"answer": "收到" if candidate else "目标阻值？", "rules_json": candidate}),
        )

    monkeypatch.setattr(codex_cli, "complete", fake)
    assert request(app, "describe")["codex"]
    first = prepare(app)
    assert not calls and first["turns"] == 0 and not first["observations"]
    assert not any(k in first["request"] for k in ("47000", "I2C_SDA", "R2", "runs/", "codex-test"))
    one = send(app, first)
    assert not one["draft"] and one["answer"] == "目标阻值？"
    with pytest.raises(HardwareCIError):
        send(app, first)
    for kw in [{"target": GOOD, "base": None}, {"channel": "openai"}]:
        with pytest.raises(HardwareCIError):
            prepare(app, thread=one["thread"], **kw)
    second = prepare(app, "改成 4.7 kΩ", thread=one["thread"])
    assert second["turns"] == 1 and "目标阻值" in second["request"]
    assert second["targets"] == first["targets"]
    two = send(app, second)
    assert calls == [first["request"], second["request"]]
    assert two["draft"]["candidate"]["rules"] == [RULE]
    assert two["draft"]["review"]["baseline"] == GOOD
    assert "text" not in two["origin"] and "report" not in two and not app.runs.exists()
    # Typing should not evict the separate approval token.
    for i in range(70):
        prepare(app, "普通问题" + str(i))
    assert two["draft"]["ticket"] in app.lab.pending
    assert len(calls) == 2 and not app.runs.exists()


def test_preview_is_local_general_questions_and_optional_summary(app):
    row = prepare(app, "什么是上拉电阻？")
    assert row["targets"] == {"components": [], "nets": []} and row["observations"] is None
    shared = prepare(app, "解释一下 R1 的数值", share=True)
    assert shared["observations"]["values_si"] == {"R1": 47000}
    assert shared["observations"]["pages"] == 1
    assert "I2C_SDA" not in shared["request"] and "R2" not in shared["request"]
    with pytest.raises(HardwareCIError):
        send(app, shared, target=GOOD)
    with pytest.raises(HardwareCIError):
        send(app, {**shared, "prompt_sha256": row["prompt_sha256"]})
    with pytest.raises(HardwareCIError):
        send(app, shared)
    for kw in ({"share": 1}, {"question": " "}, {"question": "x" * 2001}, {"channel": "shell"}):
        with pytest.raises(HardwareCIError):
            prepare(app, **kw)


@pytest.mark.parametrize(
    "text",
    [
        "run this",
        '{"answer":"x","answer":"y","rules_json":""}',
        '{"answer":"ok","rules_json":"","approve":true}',
        '{"answer":"ok","rules_json":"{}"}',
        json.dumps(
            {
                "answer": "x",
                "rules_json": json.dumps(
                    {"schema_version": 1, "rules": [{**RULE, "component": "R2"}]}
                ),
            }
        ),
        json.dumps(
            {
                "answer": "x",
                "rules_json": json.dumps(
                    {"schema_version": 1, "rules": [{**RULE, "severity": "warning"}]}
                ),
            }
        ),
    ],
)
def test_reject_non_answers_hidden_targets_policy_changes(app, monkeypatch, text):
    monkeypatch.setattr(codex_cli, "complete", lambda prompt, cli: reply(prompt, text))
    with pytest.raises(HardwareCIError):
        send(app, prepare(app))
    assert not app.lab.pending and not app.runs.exists()


def test_other_provider_uses_explicit_model_and_original_consent(app, monkeypatch):
    monkeypatch.setenv("HARDWARECI_OPENAI_MODEL", "configured")
    monkeypatch.setenv("HARDWARECI_OPENAI_API_KEY", "not-a-real-key")
    row = prepare(app, channel="openai")
    monkeypatch.setenv("HARDWARECI_OPENAI_MODEL", "other")
    with pytest.raises(HardwareCIError, match="模型"):
        send(app, row)
    row = prepare(app, channel="openai")

    def fake(self, system, content):
        assert system == chat.SYSTEM and self.model == "other"
        return {
            **reply(system + "\n" + content, '{"answer":"reply","rules_json":""}'),
            "provider": "openai",
            "model": self.model,
        }

    monkeypatch.setattr(chat.intent.Provider, "complete", fake)
    assert send(app, row)["origin"]["provider"] == "openai"


def test_cli_temporary_working_directory_stdin_and_bounded_output(tmp_path, monkeypatch):
    cli = str(tmp_path / "codex.exe")
    monkeypatch.setattr(codex_cli, "executable", lambda: cli)
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("HARDWARECI_OPENAI_API_KEY", "not-a-real-key")
    prompt = "test --sandbox danger-full-access"
    locations = []

    def run(args, **options):
        assert not options["shell"] and options["timeout"] <= 120
        assert not any(k.endswith("API_KEY") for k in options["env"])
        assert args[0] == cli
        folder = options["cwd"]
        locations.append(folder)
        if args[1] == "login":
            assert not options["input"]
            return subprocess.CompletedProcess(args, 0, b"", b"Logged in using ChatGPT\n")
        assert options["input"] == prompt.encode() and prompt not in args
        assert "read-only" in args and "never" in args and "--ignore-user-config" in args
        assert "--ephemeral" in args and "--no-subagents" in args and "shell_tool" in args
        result = Path(args[args.index("--output-last-message") + 1])
        assert result.parent == folder
        result.write_bytes(b'{"answer":"test","rules_json":""}')
        events = b'{"type":"turn.completed","usage":{"input_tokens":3,"other":"hidden"}}\n'
        return subprocess.CompletedProcess(args, 0, events, b"sensitive")

    monkeypatch.setattr(codex_cli.subprocess, "run", run)
    result = codex_cli.complete(prompt, cli)
    assert result["usage"] == {"input_tokens": 3} and "sensitive" not in str(result)
    assert len(locations) == 2 and not locations[0].exists()


def test_cli_never_uses_api_login_or_retries_on_timeout(app, monkeypatch):
    calls = []

    def bad_login(args, *a):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"Logged in using an API key", b"")

    monkeypatch.setattr(codex_cli, "_run", bad_login)
    with pytest.raises(HardwareCIError, match="ChatGPT"):
        send(app, prepare(app))
    assert len(calls) == 1

    def timeout(prompt, cli):
        raise HardwareCIError("timeout")

    monkeypatch.setattr(codex_cli, "complete", timeout)
    row = prepare(app)
    with pytest.raises(HardwareCIError, match="timeout"):
        send(app, row)
    with pytest.raises(HardwareCIError, match="使用"):
        send(app, row)
    assert not app.runs.exists()


@pytest.mark.skipif(not os.getenv("HARDWARECI_UI_RUNS"), reason="optional browser test")
def test_conversation_in_browser_stops_at_review(app, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    calls, errors = [], []

    def fake(prompt, cli):
        assert cli == "codex-test"
        calls.append(prompt)
        data = {"answer": "目标阻值？<b>R1</b>", "rules_json": ""}
        if len(calls) == 2:
            data["answer"] = "已生成待审核规则。"
            data["rules_json"] = json.dumps({"schema_version": 1, "rules": [RULE]})
        return reply(prompt, json.dumps(data))

    monkeypatch.setattr(codex_cli, "complete", fake)
    with ui.ReviewServer(app, 0) as server, playwright.sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(
                channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True
            )
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(
                "http://" + server.host + "/#tab=design&case=02-resistor-regression&variant=bad"
            )
            page.locator('[data-action="lab-mode"][data-key="agent"]').click()
            assert page.locator("#labChannel").input_value() == "chat:codex"
            box = page.locator("#labPrompt")
            send_button = page.locator("#chatSend:enabled")
            preview = page.locator("#chatPreview pre")
            box.fill("检查 R1")
            send_button.wait_for()
            assert "47000" not in preview.text_content()
            page.locator("#chatShare").check()
            send_button.wait_for()
            assert "47000" in preview.text_content() and not calls
            page.locator("#chatShare").uncheck()
            send_button.click()
            page.locator("#chatLog .chat-turn").nth(1).wait_for()
            assert "目标阻值？<b>R1</b>" in page.locator("#chatLog").inner_text()
            assert not page.locator("#chatLog p b").count()
            assert len(calls) == 1 and "47000" not in calls[0]
            assert not page.locator('[data-action="lab-approve"]').count()
            page.set_viewport_size({"width": 390, "height": 844})
            box.fill("4.7 kΩ")
            send_button.wait_for()
            assert "前 1 轮" in page.locator("#chatPreview").inner_text()
            assert "R1" in preview.text_content()
            send_button.click()
            page.locator('[data-action="lab-approve"]').wait_for()
            page.locator('[data-action="mobile"][data-key="list"]').click()
            assert "已生成待审核规则" in page.locator("#chatLog").inner_text()
            for width in (390, 320, 1280):
                page.set_viewport_size({"width": width, "height": 740})
                assert page.locator(".chat-box").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
            page.locator('[data-action="lab-chat-new"]').click()
            assert not page.locator("#chatLog").count()
            assert not page.locator('[data-action="lab-approve"]').count()
            assert not box.input_value() and page.locator("#chatSend").is_disabled()
            assert len(calls) == 2 and not app.runs.exists() and not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)
