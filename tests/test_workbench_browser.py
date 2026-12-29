"""Optional browser smoke test against a user's existing native reports; never starts EDA."""

import json
import os
import threading
from pathlib import Path

import pytest

from hardwareci import ui
from hardwareci.agent import bridge


@pytest.mark.skipif(
    not os.getenv("HARDWARECI_UI_RUNS"), reason="requires local native audit directory"
)
def test_review_existing_native_boards():
    playwright = pytest.importorskip("playwright.sync_api")
    runs = Path(os.environ["HARDWARECI_UI_RUNS"])
    repairs = (
        [Path(os.environ["HARDWARECI_UI_REPAIR"])]
        if os.getenv("HARDWARECI_UI_REPAIR")
        else []
    )
    app = ui.Workshop(runs, repairs, [])
    db = app.snapshot[1]
    assert db["boards"], "Expected at least one verified PCB report"
    errors = []
    with ui.ReviewServer(app, 0) as server, playwright.sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(
                channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True
            )
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto("http://" + server.host + "/")

            def click(name, key=None):
                selector = f'[data-action="{name}"]'
                if key is not None:
                    selector += f'[data-key="{key}"]'
                page.locator(selector + ":visible").first.click()

            def drawn():
                page.wait_for_function("""() => {
                  const c = document.getElementById('board');
                  if (c.width < 100 || c.height < 100) return false;
                  const pixels = c.getContext('2d').getImageData(0,0,c.width,c.height).data;
                  let bright = 0;
                  for (let i=0; i<pixels.length; i+=4*13)
                    if (pixels[i]+pixels[i+1]+pixels[i+2] > 300 && pixels[i+3]>100) bright++;
                  return bright >= 10;
                }""")

            for index, item in enumerate(db["boards"]):
                click("projects")
                click("switch", index)
                page.wait_for_function(
                    "id => board()?.id === id && !board().deferred", arg=item["id"]
                )
                drawn()
                assert page.locator("#detail").inner_text()
                click("export")
                with page.expect_download() as download:
                    click("save-report")
                r = json.loads(download.value.path().read_text("utf-8"))
                assert r["project_sha256"] + ":" + r["pcb"]["uuid"] == item["id"]
                assert r["pcb_drc"] == item["report"]["pcb_drc"]
                if r["pcb_drc"]["violations"]:
                    click("choose", 0)
                    assert page.locator("#detail").inner_text()
                if item.get("fix"):
                    click("tab", "fix")
                    assert page.locator("#handle").is_visible()
                    click("comparison", "after")
                    assert page.locator("#handle").is_hidden()
                click("tab", "issues")
                click("nets")
                assert page.locator("#listFoot").inner_text()
                channels = [k for k in ("groups", "pairs") if r["signal_groups"][k]]
                if item["routes"] or channels:
                    click("tab", "ddr" if item["routes"] else channels[0])
                    for key in channels:
                        click("channel", key)
                        assert page.locator("#list .row").count() == len(
                            r["signal_groups"][key]
                        )
                click("tab", "issues")
                page.set_viewport_size({"width": 390, "height": 844})
                drawn()
                assert page.locator("header").evaluate(
                    "h => h.scrollWidth <= h.clientWidth+1"
                )
                page.set_viewport_size({"width": 1280, "height": 720})
            if db["suite"]:
                click("tab", "cases")
                page.locator("#sheetImage").wait_for()
                assert page.locator(".row.cases").count() == 10
            assert app.job["state"] == "idle" and not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)


@pytest.mark.skipif(not os.getenv("HARDWARECI_UI_RUNS"), reason="optional browser test")
def test_guided_public_demo_and_mcp_handoff(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1]
    app = ui.Workshop(tmp_path / "runs", [], [], root=root)
    errors = []
    with (
        ui.ReviewServer(app, 0) as server,
        bridge.advertise(server) as endpoint,
        playwright.sync_playwright() as pw,
    ):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(endpoint.url)
            page.locator("#labCase").wait_for()
            assert page.locator("#labCase option").count() == 10
            assert page.evaluate("""performance.getEntriesByType("resource").filter(
                r => /\\/c\\d+-(?:good|bad)$/.test(r.name)
            ).length""") == 1
            assert page.locator("#journey [aria-current]").inner_text().endswith("选规则")
            page.locator('[data-action="guide-help"]').first.click()
            page.locator('dialog [data-action="guide-demo"]').click()
            assert page.locator(".ref-marker").inner_text() == "R1 · 47 kΩ"
            with page.expect_download() as download:
                page.locator('[data-action="export"]').click()
                page.locator('[data-action="save-png"]').click()
            native = root / "docs/evidence/online-six-20261221/evidence/02-resistor-regression-bad.png"
            assert download.value.path().read_bytes() == native.read_bytes()
            page.locator('[data-action="sch-fit"]').click()
            assert not page.locator(".ref-marker").count()
            page.locator('[data-action="sch-content"]').click()
            page.locator('[data-action="guide-stage"][data-key="3"]').click()
            assert not page.locator('[data-action="lab-approve"]').count()
            page.locator('[data-action="lab-mode"][data-key="agent"]').click()
            page.locator("#labChannel").select_option("mcp")
            page.locator('[data-action="guide-fill"]').click()
            assert page.locator("#labChannel").input_value() == "mcp"
            assert "公开案例 02" in page.evaluate("mcpPrompt()")
            assert page.evaluate("Boolean(mcpEditing(lab,true))")
            page.evaluate("""() => Object.defineProperty(navigator, "clipboard", {
                value: {writeText: async text => { window.copiedText = text; }}
            })""")
            page.locator('[data-action="guide-copy"]').click()
            page.wait_for_function("() => lab.copied === true")
            assert page.evaluate("window.copiedText === mcpPrompt()")
            assert not page.evaluate("Boolean(mcpEditing(lab,true))")
            page.locator("#labBase").select_option("")
            assert "公开案例 02" not in page.evaluate("mcpPrompt()")
            assert page.evaluate("Boolean(mcpEditing(lab,true))")
            assert not page.locator('[data-action="lab-prepare"]').count()
            page.locator("#labPrompt").fill("")
            for index in [0, *range(2, 10), 1]:
                page.locator("#labCase").select_option(str(index))
                page.wait_for_function("n => state.test === n && !!lab.context", arg=index)
                page.locator('[data-action="lab-mode"][data-key="reference"]').click()
                if index == 1:
                    page.locator("#labBase").select_option(index=1)
                page.locator('[data-action="lab-reference"]').click()
                page.locator('[data-action="lab-approve"]').wait_for()
                assert page.evaluate(
                    "lab.draft.candidate.rules.length === regression().bad.report.results.length"
                )
            assert not (app.runs / "design").exists()
            for width, height in [(1280, 720), (861, 650), (320, 660), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("""() => [...document.querySelectorAll(
                    'header,#journey,.case-tools,.lab-tabs,#labDocument,.approval-foot'
                )].every(e => e.scrollWidth <= e.clientWidth + 1)""")
            page.locator('[data-action="lab-approve"]').click()
            page.locator(".lab-counts").first.wait_for()
            before, after = page.locator(".lab-counts").all_text_contents()
            assert "通过 3" in before and "通过 1" in after and "失败 2" in after
            assert page.locator(".rule-fail").count() == 2
            page.locator('[data-action="lab-panel"][data-key="repair"]').first.click()
            assert "仅预览" in page.locator("#labDocument").inner_text()
            assert app.job["state"] == "idle" and not list(app.runs.rglob("repair"))
            assert not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)


@pytest.mark.skipif(not os.getenv("HARDWARECI_UI_RUNS"), reason="optional browser test")
def test_design_approval_and_handoff_in_browser(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1]
    demo = json.loads((root / "docs/evidence/agent-handoff-20261227/run.json").read_text("utf-8"))
    app = ui.Workshop(tmp_path / "runs", [], [], root=root)
    errors = []
    with ui.ReviewServer(app, 0) as server, playwright.sync_playwright() as pw:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto("http://" + server.host + "/#tab=design&case=02-resistor-regression&variant=bad")

            def click(action, key=None):
                sel = f'[data-action="{action}"]'
                if key is not None:
                    sel += f'[data-key="{key}"]'
                page.locator(sel + ":visible").first.click()

            click("lab-mode", "agent")
            page.locator("#labChannel").select_option("agent")
            page.locator("#labPrompt").fill(demo["prompt"])
            click("lab-prepare")
            assert page.locator("#labRequest").input_value() == demo["request"]
            page.locator("#labReply").fill('{"unfinished":')
            click("lab-response")
            page.locator("#labDocument [role=alert]").wait_for()
            assert page.locator("#labReply").input_value() == '{"unfinished":'
            assert not page.locator('[data-action="lab-approve"]').count() and not app.runs.exists()
            page.locator("#labReply").fill(demo["response"])
            click("lab-response")
            page.locator('[data-action="lab-approve"]').wait_for()
            page.locator("#labDocument summary").filter(has_text="规则 SHA-256").click()
            assert demo["review"]["approval"]["rules_sha256"] in page.locator("#labDocument").inner_text()
            assert not app.runs.exists()
            click("lab-approve")
            page.wait_for_function("() => lab.result?.report.summary.counts.FAIL === 2")
            assert "实测 47k" in page.locator("#labDocument").inner_text()
            before, after = page.locator(".lab-counts").all_text_contents()
            assert "通过 2" in before and "失败 2" in after
            assert "2.2 kΩ 至 10 kΩ" in page.locator("#labDocument").inner_text()
            with page.expect_download() as download:
                click("lab-report")
            assert json.loads(download.value.path().read_text("utf-8")) == demo["bad"]
            click("lab-panel", "diff")
            assert "4.7k → 47k" in page.locator("#labDocument").inner_text()
            click("lab-panel", "repair")
            assert demo["plan"]["plan_sha256"] in page.locator("#labDocument").inner_text()
            if page.locator('[data-action="lab-permission"]').count():
                click("lab-permission")
                assert page.locator('[data-action="lab-repair"]').is_disabled()
                click("close")
            page.reload()
            page.wait_for_function("() => lab?.result?.report.summary.counts.FAIL === 2")
            click("lab-panel", "repair")
            assert not page.locator('[data-action="lab-permission"]').count()
            page.set_viewport_size({"width": 390, "height": 844})
            click("lab-mode", "value")
            page.locator("#labValue").fill("4.7k")
            click("lab-value")
            page.locator('[data-action="lab-approve"]').wait_for()
            assert page.locator("#labDocument").evaluate("e => e.scrollWidth <= e.clientWidth+1")
            click("mobile", "list")
            page.locator("#labValue").fill("47k")
            assert not page.locator('[data-action="lab-approve"]').count()
            assert app.job["state"] == "idle" and not list(app.runs.rglob("repair"))
            assert not errors
            browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)
