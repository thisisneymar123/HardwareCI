"""Human review queue shared by the workbench and narrowly scoped MCP clients."""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass

from .. import examples
from ..design import DesignLab, require
from ..errors import HardwareCIError
from ..repair.planner import digest
from .provider import RULE_FORMAT

PUBLIC_CASES = {f"{i:02}": name for i, name in enumerate(examples.CASES, 1)}
# Canonical digest of [good, bad] in docs/evidence/online-six-20261221. A case
# name or a self-declared project hash is not permission to disclose a board.
PUBLIC_PAIRS = {
    "01-i2c-pullup": "701d49139838c7b75f0dee1ec5e19f89583fa4a6dc65a17d8c701c65fc4accb9",
    "02-resistor-regression": "e0ccf23c258c8a03ba85a0f6bba7c6ee05483b6661eb059ff7448b73e01e2e4b",
    "03-interface-pinmap": "45c771fccb9ea59b6fadd14fa0d79bde6c36273f6fdbb1357fb81578b0afe034",
    "04-esp32-c3-carrier": "48783b247d7e31defa7405ab229611394b45a626bbdb270a6cdabcad7cc3087c",
    "scenario-01-resistor-value": "9585a2dc791ad81a6d4d960d4d6339f5ae2eb1036950d0049641f4b22cf106d0",
    "scenario-02-i2c-pullups": "edcb53e3a840fcaba3d909eff47cfaea2e580b5cc998a320a059060f3beba52e",
    "scenario-03-spi-pinmap": "46bea7af68ed063458f21cc8e33b05d3680a9b0fdd38a1e4135a038598dde3bc",
    "scenario-04-power-decoupling": "b847aa9121361e28b33784fef439a11adba56dfc77277137aaa12c401add3210",
    "scenario-05-usb2-highspeed": "372bfbd83e21164e008de59b3a6f17d12be2bb9efe05ea44d96386cb2a69d08a",
    "scenario-06-pcie-x1-carrier": "5bf4b01c963bdfb1b7fb54755dc3a216858a6c6e6aa6b08f581b0ab624fa1d36",
}
PENDING = {"needs_context", "ready", "needs_review"}
LIFETIME = 15 * 60


@dataclass
class Request:
    id: str
    owner: str
    lab: DesignLab
    expires: float
    prompt: str
    state: str = "needs_context"
    target: str | None = None
    base: str | None = None
    task: dict | None = None
    draft: dict | None = None
    result: dict | None = None
    run: str | None = None


def _fields(body, *fields):
    require(set(body) == {"action", *fields}, "请求字段不匹配。")


def _published(lab, name):
    pair = [lab.sources.get(f"case:{name}:{variant}") for variant in ("good", "bad")]
    return digest(pair) == PUBLIC_PAIRS.get(name)


def _reading(row):
    # Never pass through the raw report: it contains other parts, nets and evidence.
    info = {"status": row["status"]}
    observed = row.get("observed") or {}
    if isinstance(observed, dict):
        for key in ("value_si", "qualifying_count", "skew_mm", "max_skew_mm"):
            if type(observed.get(key)) in {int, float}:
                info[key] = observed[key]
        if "value_si" in info and observed.get("unit") in {"ohm", "farad"}:
            info["unit"] = observed["unit"]
    return info


def _summary(result):
    report, prior = result["report"], result["baseline"]
    previous = {r["rule_id"]: _reading(r) for r in prior["results"]} if prior else {}
    checks = []
    for row in report["results"]:
        name = row["rule_id"]
        item = {"id": name, "type": row["type"], "current": _reading(row)}
        if name in previous:
            item["baseline"] = previous[name]
        checks.append(item)
    plan = result["plan"]
    preview = [
        {"ref": op["target"]["refdes"], "expected_ohm": op["new_value"]["value_si"]}
        for op in plan["operations"]
        if op["op"] == "set_component_value"
    ]
    return {
        "rules_sha256": report["rules_sha256"],
        "current": report["summary"],
        "baseline": prior["summary"] if prior else None,
        "checks": checks,
        "preview": preview,
        "applied": False,
    }


class ReviewInbox:
    """Only the authenticated browser side can share a snapshot or run a proposal."""

    def __init__(self, app):
        self.app = app
        self.items: dict[str, Request] = {}
        self.changed = threading.Condition()

    def _prune(self):
        now = time.monotonic()
        for key, item in list(self.items.items()):
            if item.state == "needs_context":
                # The user may import a board while a request is waiting. No data
                # has been shared yet, and previous previews bind the old version.
                item.lab = self.app.lab
            if item.expires <= now or item.lab is not self.app.lab:
                self._discard(item)
                del self.items[key]

    @staticmethod
    def _discard(item):
        if item.draft:
            item.lab.discard_handoff(item.draft)
        item.draft = item.task = None

    def _item(self, body, owner=None):
        key = body.get("request_id")
        item = self.items.get(key) if isinstance(key, str) else None
        require(
            item and (owner is None or item.owner == owner),
            "请求不存在、已过期或当前快照已更新，请重新发起。",
        )
        return item

    def _create(self, owner, prompt, case):
        require(
            isinstance(prompt, str) and prompt.strip() and len(prompt) <= 2000,
            "请填写 1 到 2000 字的要求，并点名位号或网络。",
        )
        require(
            len(self.items) < 64
            and sum(r.state in PENDING for r in self.items.values()) < 12,
            "待审核请求过多，请先处理已有请求。",
        )
        item = Request(
            secrets.token_hex(12),
            owner,
            self.app.lab,
            time.monotonic() + LIFETIME,
            prompt,
        )
        if case is not None:
            require(
                isinstance(case, str) and case in PUBLIC_CASES, "未知公开案例编号。"
            )
            name = PUBLIC_CASES[case]
            lab = item.lab
            item.target, item.base = f"case:{name}:bad", f"case:{name}:good"
            require(
                _published(lab, name),
                "当前用例不是随仓库发布的归档。请省略案例号，在工作台确认目标。",
            )
            item.task = lab.handoff_context(item.target, item.base, prompt)
            item.state = "ready"
        self.items[item.id] = item
        return item

    def _agent_view(self, item):
        data = {
            "request_id": item.id,
            "state": item.state,
            "expires_in_seconds": max(0, int(item.expires - time.monotonic())),
        }
        if item.state == "ready":
            data.update(
                targets=item.task["context"],
                rule_format=RULE_FORMAT,
                compare=item.base is not None,
            )
        elif item.state == "needs_review":
            data["rules_sha256"] = item.draft["review"]["rules_sha256"]
        elif item.state == "completed":
            data["result"] = item.result
        return data

    def agent(self, owner, body):
        """The agent cannot pass a target key, approve, invoke EDA or request a file."""
        with self.changed:
            self._prune()
            action = body["action"]
            if action == "status":
                _fields(body)
                return {
                    "state": "connected",
                    "public_cases": {
                        key: name
                        for key, name in PUBLIC_CASES.items()
                        if _published(self.app.lab, name)
                    },
                    "requests": [
                        {"request_id": r.id, "state": r.state}
                        for r in self.items.values()
                        if r.owner == owner
                    ],
                }
            if action == "prepare":
                _fields(body, "requirement", "public_case")
                item = self._create(owner, body["requirement"], body["public_case"])
            else:
                item = self._item(body, owner)
                if action == "result":
                    _fields(body, "request_id", "wait_seconds")
                    wait = body["wait_seconds"]
                    require(type(wait) is int and 0 <= wait <= 20, "等待时间超出范围。")
                    if wait and item.state in {"needs_context", "needs_review"}:
                        state = item.state
                        self.changed.wait_for(
                            lambda: item.state != state or item.lab is not self.app.lab,
                            min(wait, max(0, item.expires - time.monotonic())),
                        )
                        self._prune()
                        item = self._item(body, owner)
                    return self._agent_view(item)
                if action == "cancel":
                    _fields(body, "request_id")
                    require(item.state in PENDING, "请求已结束。")
                    item.state = "cancelled"
                    self._discard(item)
                elif action == "propose":
                    _fields(body, "request_id", "rules")
                    require(item.state == "ready", "等待用户授权，或规则已提交。")
                    rules = body["rules"]
                    require(
                        isinstance(rules, list) and 0 < len(rules) <= 32,
                        "一次只能提交 1 到 32 条规则。",
                    )
                    require(
                        all(
                            isinstance(rule, dict)
                            and not {"source", "severity", "description"} & rule.keys()
                            for rule in rules
                        ),
                        "只允许提交检测条件，不可指定来源、说明或严重性。",
                    )
                    text = json.dumps(
                        {"schema_version": 1, "rules": rules},
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    try:
                        item.draft = item.lab.handoff_candidate(
                            item.target, item.base, item.task, text, item.id
                        )
                    except HardwareCIError:
                        # Do not reveal whether unshared names exist via validator errors.
                        raise HardwareCIError(
                            "规则未通过校验。请核对类型、单位、范围和已分享的目标。"
                        ) from None
                    item.state = "needs_review"
                else:
                    raise HardwareCIError("MCP 不允许此操作。")
            self.changed.notify_all()
            return self._agent_view(item)

    def _target(self, lab, key):
        if not key:
            return None
        snap = lab.sources[key]
        if key.startswith("case:"):
            _, name, variant = key.split(":")
            title = name + (" · 故障版" if variant == "bad" else " · 正常版")
        else:
            title = lab.titles[key]
        sha = (snap["source"] if key.startswith(("case:", "sch:")) else snap[0])[
            "project_sha256"
        ]
        return {"key": key, "title": title, "sha": sha, "stamp": lab.labels.get(key)}

    def _browser_view(self, item):
        lab = item.lab
        row = {
            "request_id": item.id,
            "state": item.state,
            "requirement": item.prompt,
            "target": self._target(lab, item.target),
            "baseline": self._target(lab, item.base),
        }
        if item.state == "needs_context":
            row["choices"] = [
                {**self._target(lab, k), "scope": scope}
                for k, scope in lab.scopes.items()
                if scope
            ]
        elif item.state == "needs_review":
            row.update(
                {k: item.draft[k] for k in ("candidate", "review_sha256", "yaml")}
            )
            row["rules_sha256"] = item.draft["review"]["rules_sha256"]
        elif item.state == "completed":
            row["run"] = item.run
        return row

    def browser(self, body):
        with self.changed:
            self._prune()
            action = body["action"]
            require(body["version"] == self.app.lab.version, "工作台已更新，请刷新。")
            if action == "list":
                _fields(body, "version")
                return {
                    "items": [
                        {
                            "request_id": r.id,
                            "state": r.state,
                            "requirement": r.prompt[:120],
                        }
                        for r in self.items.values()
                        if r.state in PENDING
                    ]
                }
            item = self._item(body)
            if action in {"preview", "share"}:
                required = ["version", "request_id", "target", "base"]
                _fields(body, *required, *(["consent"] if action == "share" else []))
                require(item.state == "needs_context", "读取请求已失效。")
                key, base = body["target"], body["base"]
                task = item.lab.handoff_context(key, base, item.prompt)
                consent = digest(
                    [item.id, item.lab.version, key, base, task["prompt_sha256"]]
                )
                if action == "preview":
                    return {"context": task["context"], "consent": consent}
                require(body["consent"] == consent, "分享范围已变化，请重新核对。")
                item.target, item.base, item.task, item.state = key, base, task, "ready"
            elif action == "approve":
                _fields(body, "version", "request_id", "approval")
                require(
                    item.state == "needs_review"
                    and body["approval"] == item.draft["review_sha256"],
                    "规则已变化或该请求已处理。",
                )
                with self.app.lock:
                    require(
                        self.app.job["state"] != "running" and self.app.lab is item.lab,
                        "原生检查正在运行或版本已变化，请稍后再试。",
                    )
                    item.state = "failed"
                    try:
                        result = item.lab.request(
                            {
                                "action": "approve",
                                "version": item.lab.version,
                                "target": item.target,
                                "ticket": item.draft["ticket"],
                                "approval": body["approval"],
                            }
                        )
                        item.result = _summary(result)
                        item.run = result["record"]["id"]
                        item.state = "completed"
                    finally:
                        self._discard(item)
                        self.changed.notify_all()
            elif action == "reject":
                _fields(body, "version", "request_id")
                require(item.state in PENDING, "请求已结束。")
                item.state = "rejected"
                self._discard(item)
            elif action == "detail":
                _fields(body, "version", "request_id")
                return self._browser_view(item)
            else:
                raise HardwareCIError("未知审核操作。")
            self.changed.notify_all()
            return self._browser_view(item)
