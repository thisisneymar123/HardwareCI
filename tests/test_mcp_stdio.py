"""Use a real MCP SDK client and subprocess, never a model account or a user workspace."""

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from hardwareci.agent import bridge

ROOT = Path(__file__).resolve().parents[1]
DEMO = json.loads(
    (ROOT / "docs/evidence/agent-handoff-20261227/run.json").read_text("utf-8")
)
RULES = json.loads(DEMO["response"])["rules"]
TOOLS = {
    "hardwareci_" + name
    for name in ("status", "prepare", "propose", "result", "cancel")
}


@asynccontextmanager
async def client(runs, *args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-X",
            "utf8",
            "-m",
            "hardwareci",
            "mcp",
            "--runs",
            str(runs),
            "--root",
            str(ROOT),
            *args,
        ],
        cwd=runs.parent,
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        info = await session.initialize()
        assert "never" in info.instructions.lower()
        tools = (await session.list_tools()).tools
        assert {t.name for t in tools} == TOOLS
        assert {t.name for t in tools if t.annotations.readOnlyHint} == {
            "hardwareci_status",
            "hardwareci_result",
        }
        yield session


async def call(session, action, **kwargs):
    response = await session.call_tool("hardwareci_" + action, kwargs)
    assert not response.isError, response.content
    return response.structuredContent or json.loads(response.content[0].text)


def test_stdio_auto_start_and_session_boundaries(tmp_path):
    pytest.importorskip("mcp")
    runs = tmp_path / "isolated runs"

    async def check():
        async with client(runs, "--start-ui") as first:
            status = await call(first, "status")
            assert status["state"] == "offline" and status["can_start_on_prepare"]
            public = await call(
                first, "prepare", requirement=DEMO["prompt"], public_case="02"
            )
            assert public["state"] == "ready" and public["compare"]
            assert {v["refdes"] for v in public["targets"]["components"]} == {"R1"}
            assert set(public["targets"]["nets"]) == {"3V3", "I2C_SDA"}
            assert "value_si" not in json.dumps(public)
            request = public["request_id"]
            assert public["review_url"] == public["workbench_url"] + "#mcp=" + request
            submitted = await call(first, "propose", request_id=request, rules=RULES)
            assert submitted["state"] == "needs_review"
            assert (
                submitted["rules_sha256"] == DEMO["review"]["approval"]["rules_sha256"]
            )
            async with client(runs) as second:
                other = await call(second, "status")
                assert other["state"] == "connected" and not other["requests"]
                for name in ("result", "cancel"):
                    denied = await second.call_tool(
                        "hardwareci_" + name, {"request_id": request}
                    )
                    assert denied.isError and request not in str(denied.content)
            assert (await call(first, "result", request_id=request))[
                "state"
            ] == "needs_review"
            assert (await call(first, "cancel", request_id=request))[
                "state"
            ] == "cancelled"
            local = await call(first, "prepare", requirement="检查 R1")
            assert local["state"] == "needs_context" and "targets" not in local
            assert (await call(first, "cancel", request_id=local["request_id"]))[
                "state"
            ] == "cancelled"

    asyncio.run(check())
    assert bridge.discover(runs, None) is None
    assert not (runs / "design").exists()


@pytest.mark.skipif(
    not os.getenv("HARDWARECI_UI_RUNS"), reason="optional MCP browser integration"
)
def test_stdio_browser_review_uses_isolated_public_snapshots(tmp_path):
    pytest.importorskip("mcp")
    pw = pytest.importorskip("playwright.async_api")
    runs = tmp_path / "runs"
    errors = []

    async def check():
        async with client(runs, "--start-ui") as agent, pw.async_playwright() as driver:
            browser = await driver.chromium.launch(
                channel=os.getenv("HARDWARECI_BROWSER", "msedge"), headless=True
            )
            page = await browser.new_page(viewport={"width": 1280, "height": 720})
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def action(name):
                return page.locator(f'[data-action="mcp-{name}"]')

            waiting = await call(agent, "prepare", requirement=DEMO["prompt"])
            request = waiting["request_id"]
            assert waiting["state"] == "needs_context"
            await page.goto(waiting["review_url"])
            await page.locator("#mcpTarget").wait_for()
            assert await action("share").is_disabled()
            await page.select_option("#mcpTarget", "case:02-resistor-regression:bad")
            await page.select_option("#mcpBase", "case:02-resistor-regression:good")
            await page.locator("#mcpContext dl").wait_for()
            assert "I2C_SDA" in await page.locator("#mcpContext dl").inner_text()
            await page.locator("#mcpContext summary").click()
            shown = json.loads(await page.locator("#mcpContext pre").inner_text())
            assert "I2C_SDA" in shown["nets"] and "value_si" not in str(shown)
            assert (await call(agent, "result", request_id=request))[
                "state"
            ] == "needs_context"
            await action("share").click()
            ready = await call(agent, "result", request_id=request, wait_seconds=3)
            assert ready["state"] == "ready" and ready["targets"] == shown
            proposal = await call(agent, "propose", request_id=request, rules=RULES)
            assert (
                proposal["state"] == "needs_review" and not (runs / "design").exists()
            )
            await action("approve").wait_for()
            assert "4.7 kΩ" in await page.locator(".mcp-rules").inner_text()
            assert "2.2 kΩ 至 10 kΩ" in await page.locator(".mcp-rules").inner_text()
            for width in [1280, 390, 320]:
                await page.set_viewport_size({"width": width, "height": 740})
                assert await page.locator(".modal-body").evaluate(
                    "e=>e.scrollWidth<=e.clientWidth+1"
                )
            await page.locator('#dialog [data-action="close"]').click()
            assert (await call(agent, "result", request_id=request))[
                "state"
            ] == "needs_review"
            await action("open").click()
            await action("view").click()
            assert not (runs / "design").exists()
            pending = asyncio.create_task(
                call(agent, "result", request_id=request, wait_seconds=8)
            )
            await action("approve").click()
            result = (await pending)["result"]
            assert (
                result["current"]["counts"]["FAIL"]
                == result["baseline"]["counts"]["PASS"]
                == 2
            )
            assert result["checks"][0]["current"]["value_si"] == 47000
            assert result["preview"] == [{"ref": "R1", "expected_ohm": 4700}]
            assert not result["applied"]
            await page.wait_for_function(
                "() => lab?.result?.record.approval.origin.provider === 'mcp'"
            )
            assert not await page.evaluate("() => Boolean(lab.result.repair_ticket)")
            assert "实测 47k" in await page.locator("#labDocument").inner_text()
            await page.set_viewport_size({"width": 1440, "height": 900})
            assert (
                DEMO["prompt"]
                == await page.locator("#designEditor .mcp-request").inner_text()
            )
            await page.locator('[data-action="lab-new"]').click()
            assert await page.locator("#labPrompt").input_value() == ""
            await page.locator("#labPrompt").blur()
            other = await call(
                agent, "prepare", requirement="检查 R1 <img src=x onerror=alert(1)>"
            )
            await action("reject").wait_for()
            assert not await page.locator("#mcpReview img").count()
            await action("reject").click()
            rejected = await call(
                agent, "result", request_id=other["request_id"], wait_seconds=3
            )
            assert rejected["state"] == "rejected"
            assert not errors
            await browser.close()

    asyncio.run(check())
    assert not list(runs.rglob("repair"))
