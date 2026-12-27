"""Optional browser smoke test against a user's existing native reports; never starts EDA."""

import json
import os
import threading
from pathlib import Path

import pytest

from hardwareci import ui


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
