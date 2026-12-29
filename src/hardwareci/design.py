"""Version-bound workbench requests: intent -> review -> strict tests -> dry run."""

from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path

from . import examples
from .agent import chat, codex_cli, intent
from .agent.provider import review_candidate, validate_targets
from .design_log import DesignLog, as_yaml, repair_summary
from .diff.engine import diff_snapshots
from .errors import HardwareCIError
from .ir.native import snapshot_from_audit
from .ir.normalize import covered, parse_value, project_sha256
from .repair.planner import digest, make_plan
from .repair.transaction import apply_approved, verify_approval
from .rules.engine import check_snapshot, load_rules, parse_rules, rules_hash


def require(ok, message="请求与当前记录不符，请刷新后重试。"):
    if not ok:
        raise HardwareCIError(message)


def fields(body, *keys):
    require(set(body) == {"action", "version", "target", *keys}, "请求字段不符合预期。")


def _scope(key, source):
    if key.startswith("case:"):
        return key.rsplit(":", 1)[0]
    if key.startswith("sch:"):
        return digest(
            {"sheet": key.split(":", 2)[2], "board": source["project"]["board_id"]}
        )
    report, data, _ = source
    sch = data.get("schematic") or {}
    if data.get("incomplete_schematic") or not sch.get("uuid"):
        return None
    return digest({"pcb": report["pcb"]["uuid"], "schematic": sch["uuid"]})


class DesignLab:
    """A new catalog invalidates previous drafts, model consents and write tickets."""

    def __init__(self, version: str, sources: dict, data: dict, runs: Path, root: Path):
        self.version = version
        self.sources = sources
        self.root = root.resolve()
        self.log = DesignLog(runs)
        self.saved = {}
        self.pending = {}
        self.previews = {}
        self.chat_lock = threading.Lock()
        self.lock = threading.Lock()
        self.labels = {b["id"]: b["stamp"] for b in data["boards"]}
        self.labels.update({s["id"]: s["stamp"] for s in data.get("sheets", [])})
        self.titles = {
            s["id"]: s["title"] for s in [*data["boards"], *data.get("sheets", [])]
        }
        self.scopes = {k: _scope(k, v) for k, v in sources.items()}

    def _snapshot(self, key):
        require(isinstance(key, str) and key in self.sources)
        with self.lock:
            if key not in self.saved:
                value = self.sources[key]
                snap = (
                    value
                    if key.startswith(("case:", "sch:"))
                    else snapshot_from_audit(*value)
                )
                require(
                    covered(snap) and snap["source"]["adapter"] == "easyeda",
                    "UNKNOWN · 工程覆盖不完整，不能判定为通过。",
                )
                self.saved[key] = snap
            return self.saved[key]

    def _ticket(self, key, kind, item):
        token = secrets.token_hex(24)
        with self.lock:
            # Typing updates a local preview. It must not evict a pending approval.
            pool = self.previews if kind == "chat-preview" else self.pending
            if len(pool) >= 64:
                pool.pop(next(iter(pool)))
            pool[token] = (key, kind, time.monotonic() + 1800, item)
        return token

    def _take(self, key, kind, token, *, consume=True):
        require(isinstance(token, str))
        with self.lock:
            pool = self.previews if kind == "chat-preview" else self.pending
            ticket = pool.get(token)
            require(
                ticket and ticket[:2] == (key, kind) and ticket[2] > time.monotonic(),
                "确认已过期、已使用或不属于当前工程，请重新预览。",
            )
            if consume:
                del pool[token]
            return ticket[3]

    def _base(self, key, base):
        if base is None:
            return None
        require(
            isinstance(base, str)
            and base != key
            and self.scopes[key]
            and self.scopes.get(base) == self.scopes[key],
            "只能比较同一板卡或用例的两个版本。",
        )
        return self._snapshot(base)

    def _describe(self, key, snap):
        choices = []
        for other, scope in self.scopes.items():
            if not scope or scope != self.scopes[key] or key == other:
                continue
            if other.startswith("case:"):
                label = "正常版" if other.endswith(":good") else "故障版"
                sha = self.sources[other]["source"]["project_sha256"]
            else:
                label = self.labels[other]
                sha = (
                    self.sources[other]["source"]
                    if other.startswith("sch:")
                    else self.sources[other][0]
                )["project_sha256"]
            choices.append(
                {
                    "target": other,
                    "name": label,
                    "sha": sha,
                    "title": self.titles.get(other, ""),
                }
            )
        return {
            "sha": snap["source"]["project_sha256"],
            "pages": snap["coverage"]["pages_loaded"],
            "components": len(snap["components"]),
            "nets": len(snap["nets"]),
            "client": snap["source"]["client_version"],
            "models": intent.available(),
            "codex": bool(codex_cli.executable()),
            "baselines": sorted(choices, key=lambda b: b["name"], reverse=True),
            "values": [
                {"ref": c["refdes"], "kind": c["kind"], "raw": c["value_raw"]}
                for c in snap["components"]
                if c["kind"] in ("resistor", "capacitor")
            ],
            "history": [row for row, _ in self.log.entries(self.scopes[key])],
        }

    def _candidate(self, key, base, rules, origin):
        snap = self._snapshot(key)
        before = self._base(key, base)
        require(
            rules.get("scope", {}).get("board", snap["project"]["board_id"])
            == snap["project"]["board_id"],
            "规则指定的板卡与当前快照不同。",
        )
        info = {
            "scope": self.scopes[key],
            "target": key,
            "baseline": base,
            "project_sha256": snap["source"]["project_sha256"],
            "baseline_project_sha256": before["source"]["project_sha256"]
            if before
            else None,
            "snapshot_sha256": digest(snap),
            "baseline_sha256": digest(before) if before else None,
            "rules_sha256": rules_hash(rules),
            "origin": origin,
            "strict": True,
        }
        return {
            "ticket": self._ticket(key, "review", (rules, info)),
            "review": info,
            "review_sha256": digest(info),
            "candidate": rules,
            "yaml": as_yaml(rules),
        }

    def _file(self, key, text):
        if key.startswith("case:") and text is None:
            name = key.split(":")[1]
            require(name in examples.CASES)
            rules = load_rules(examples._case_folder(self.root, name) / "rules.yaml")
            return rules, {"provider": "reference"}
        require(
            isinstance(text, str) and 0 < len(text.encode()) <= 65536,
            "规则文件大小需在 1–65536 字节。",
        )
        rules = parse_rules(text)
        if "_ai" in rules:
            return review_candidate(rules, self._snapshot(key)), {
                "provider": "imported-candidate"
            }
        validate_targets(rules, self._snapshot(key))
        return rules, {"provider": "manual"}

    def handoff_context(self, key, base, prompt):
        """Resolve the same minimal context as a manual handoff, never a provider."""
        snap = self._snapshot(key)
        self._base(key, base)
        return intent.prepare(prompt, snap, "agent")

    def handoff_candidate(self, key, base, task, text, request_id):
        rules, origin = intent.generate(task, text, None, self._snapshot(key))
        origin.update(provider="mcp", request_id=request_id)
        return self._candidate(key, base, rules, origin)

    def discard_handoff(self, draft):
        with self.lock:
            self.pending.pop(draft["ticket"], None)

    def _chat_preview(self, key, snap, body):
        fields(body, "base", "channel", "prompt", "thread", "share")
        base, channel = body["base"], body["channel"]
        self._base(key, base)
        turns = []
        if body["thread"] is not None:
            previous, turns = self._take(key, "conversation", body["thread"], consume=False)
            require(previous == channel, "切换模型后请新建对话。")
        checks = None
        if body["share"] is True and not key.startswith(("case:", "sch:")):
            pins = self.sources[key][0]["pin_check"]
            checks = {k: pins[k] for k in ("status", "connected", "matched_connected", "pcb_only_pin_keys")
                      if k in pins}
        task = chat.prepare(body["prompt"], snap, channel, turns, body["share"], checks)
        return {
            "ticket": self._ticket(key, "chat-preview", (task, base)),
            **{k: task[k] for k in ("request", "prompt_sha256", "model", "channel")},
            "targets": task["payload"]["targets"], "turns": len(turns),
            "observations": task["payload"].get("observations"),
        }

    def _chat_send(self, key, snap, body):
        fields(body, "ticket", "consent")
        task, base = self._take(key, "chat-preview", body["ticket"])
        require(self.chat_lock.acquire(blocking=False), "有对话正在等待回复，请稍后重试。")
        try:
            answer, turns, rules, origin = chat.send(task, body["consent"], snap)
        finally:
            self.chat_lock.release()
        return {
            "answer": answer,
            "thread": self._ticket(key, "conversation", (task["channel"], turns)),
            "draft": self._candidate(key, base, rules, origin) if rules else None,
            "origin": origin,
        }

    def request(self, body):
        require(isinstance(body, dict) and body.get("version") == self.version)
        key, action = body.get("target"), body.get("action")
        snap = self._snapshot(key)
        if action == "describe":
            fields(body)
            return self._describe(key, snap)
        if action == "chat-preview":
            return self._chat_preview(key, snap, body)
        if action == "chat-send":
            return self._chat_send(key, snap, body)
        if action == "compare":
            fields(body, "base")
            base = self._base(key, body["base"])
            require(base)
            return diff_snapshots(base, snap)
        if action == "prepare":
            fields(body, "prompt", "channel", "base")
            self._base(key, body["base"])
            task = intent.prepare(body["prompt"], snap, body["channel"])
            token = self._ticket(key, "request", (task, body["base"]))
            return {
                k: task[k] for k in ("request", "channel", "model", "prompt_sha256")
            } | {"ticket": token}
        if action in ("response", "generate"):
            fields(body, "ticket", "text" if action == "response" else "consent")
            # A paid send is single-use even on timeouts. A malformed pasted
            # reply can be corrected locally without discarding the preview.
            task, base = self._take(
                key, "request", body["ticket"], consume=action == "generate"
            )
            require((action == "response") == (task["channel"] == "agent"))
            rules, origin = intent.generate(
                task, body.get("text"), body.get("consent"), snap
            )
            if action == "response":
                self._take(key, "request", body["ticket"])
            return self._candidate(key, base, rules, origin)
        if action == "validate":
            fields(body, "text", "base")
            rules, origin = self._file(key, body["text"])
            return self._candidate(key, body["base"], rules, origin)
        if action == "value":
            fields(body, "ref", "value", "base")
            ref = body["ref"]
            matches = [c for c in snap["components"] if c["refdes"] == ref]
            require(
                len(matches) == 1 and matches[0]["kind"] in {"resistor", "capacitor"},
                "位号不明确。",
            )
            kind = matches[0]["kind"]
            val = (
                parse_value(body["value"], kind)
                if isinstance(body["value"], str)
                else None
            )
            require(val, "请核对器件值和单位，例如 4.7kΩ 或 100nF。")
            rules = {
                "schema_version": 1,
                "rules": [
                    {
                        "id": f"{ref}-VALUE",
                        "type": "component_value",
                        "component": ref,
                        "component_kind": kind,
                        "value": {"equals": val[0], "unit": val[1]},
                    }
                ],
            }
            return self._candidate(
                key, body["base"], review_candidate(rules, snap), {"provider": "manual"}
            )
        if action == "history":
            fields(body, "run", "base")
            rules = self.log.load(self.scopes[key], body["run"])
            return self._candidate(
                key, body["base"], rules, {"provider": "history", "run": body["run"]}
            )
        if action == "record":
            fields(body, "run")
            rules, record, report = self.log.result(self.scopes[key], body["run"])
            approved = record["approval"]
            require(
                approved["target"] == key
                and approved["snapshot_sha256"] == digest(snap)
                and approved["rules_sha256"] == rules_hash(rules)
            )
            base = self._base(key, approved["baseline"])
            require(not base or approved["baseline_sha256"] == digest(base))
            require(
                check_snapshot(snap, rules, strict=True) == report,
                "历史报告与规则复算不一致。",
            )
            plan = make_plan(snap, report)
            require(record["plan_sha256"] == plan["plan_sha256"])
            result = {
                "record": record,
                "report": report,
                "plan": plan,
                "yaml": as_yaml(rules),
                "baseline": check_snapshot(base, rules, strict=True) if base else None,
                "diff": diff_snapshots(base, snap) if base else None,
            }
            self.log.verify_files(result)
            result["repair"] = self.log.repair_record(record)
            return result
        if action == "approve":
            fields(body, "ticket", "approval")
            rules, review = self._take(key, "review", body["ticket"])
            require(
                body["approval"] == digest(review)
                and rules_hash(rules) == review["rules_sha256"],
                "请确认当前快照、基线及规则的完整审核指纹。",
            )
            return self._run(key, snap, rules, review)
        raise HardwareCIError("不支持的设计操作。")

    def _run(self, key, snap, rules, review):
        base = self._base(key, review["baseline"])
        require(
            digest(snap) == review["snapshot_sha256"]
            and (not base or digest(base) == review["baseline_sha256"])
        )
        report = check_snapshot(snap, rules, strict=True)
        before = check_snapshot(base, rules, strict=True) if base else None
        diff = diff_snapshots(base, snap) if base else None
        plan = make_plan(snap, report)
        record = self.log.save(review, snap, rules, report, plan, base, before, diff)
        result = {
            "record": record,
            "report": report,
            "baseline": before,
            "diff": diff,
            "plan": plan,
        }
        if (
            plan["operations"]
            and key.startswith("case:")
            and review["origin"]["provider"] != "mcp"
        ):
            _, name, variant = key.split(":")
            require(name in examples.CASES and variant in {"good", "bad"})
            try:
                source = examples._project(self.root, name, variant)
                if (
                    source.resolve().is_relative_to(self.root / "examples")
                    and source.resolve() == source
                    and project_sha256(source) == plan["base_project_hash"]
                ):
                    result["repair_ticket"] = self._ticket(
                        key, "repair", (source, rules, record, plan)
                    )
            except (OSError, HardwareCIError):
                pass  # The report is still usable when the original has moved.
        return result

    def approved_repair(self, body):
        require(body.get("version") == self.version and body.get("action") == "repair")
        fields(body, "ticket", "approval")
        key = body["target"]
        source, rules, record, plan = self._take(key, "repair", body["ticket"])
        verify_approval(plan, body["approval"], plan)
        require(record["plan_sha256"] == body["approval"])

        def execute(adapter):
            require(
                source.resolve() == source
                and project_sha256(source) == plan["base_project_hash"]
            )
            folder = self.log.repair_dir(record, rules, plan)
            result = apply_approved(
                adapter,
                source,
                folder / "copy" / source.name,
                folder / "result.json",
                rules,
                plan,
                body["approval"],
            )
            summary = repair_summary(record["id"], result)
            self.log.finish_repair(folder, result, summary)
            return summary

        return execute
