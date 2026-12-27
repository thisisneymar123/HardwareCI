"""Append-only local design-test records. Browser IDs are never file names supplied by users."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime
from pathlib import Path

import yaml

from .errors import HardwareCIError
from .repair.planner import digest
from .reporting import write_check_markdown, write_diff_markdown, write_json
from .rules.engine import parse_rules, rules_hash


def as_yaml(document: dict) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


class DesignLog:
    def __init__(self, runs: Path):
        self.parent = runs.resolve() / "design"

    def _safe(self, path: Path):
        if path.resolve() != path or path.is_symlink():
            raise HardwareCIError("拒绝通过链接访问规则目录")

    def save(self, review, snapshot, rules, report, plan, base, base_report, diff):
        now = datetime.now().astimezone()
        uid = now.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(5)
        path = self.parent / uid
        self._safe(self.parent)
        path.mkdir(parents=True, exist_ok=False)
        self._safe(path)
        with (path / "rules.yaml").open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(as_yaml(rules))
        write_json(path / "snapshot.json", snapshot)
        write_json(path / "report.json", report)
        write_check_markdown(path / "report.md", report)
        write_json(path / "plan.json", plan)
        if base:
            write_json(path / "baseline.json", base)
            write_json(path / "baseline-report.json", base_report)
            write_json(path / "diff.json", diff)
            write_diff_markdown(path / "diff.md", diff)
        # The last file is also the completion marker. Never load an interrupted run.
        record = {
            "id": uid,
            "stamp": now.isoformat(timespec="seconds"),
            "approval": review,
            "review_sha256": digest(review),
            "report_sha256": digest(report),
            "plan_sha256": plan["plan_sha256"],
            "status": "APPROVED",
        }
        write_json(path / "review.json", record)
        return record

    def _read(self, folder: Path, name: str, limit: int):
        path = folder / name
        self._safe(path)
        if path.stat().st_size > limit or path.stat().st_nlink != 1:
            raise HardwareCIError("规则记录异常")
        return path.read_text("utf-8")

    def entries(self, scope, *, requested=None):
        if not self.parent.is_dir():
            return
        self._safe(self.parent)
        seen = set()
        for path in sorted(self.parent.iterdir(), reverse=True):
            # A result link must resolve its exact reviewed run, even when the
            # history list groups identical rules from different conversations.
            if requested is not None and path.name != requested:
                continue
            if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{10}", path.name):
                continue
            try:
                self._safe(path)
                row = json.loads(self._read(path, "review.json", 65536))
                review = row["approval"]
                sha = review["rules_sha256"]
                identity = (review["target"], review["baseline"], sha)
                if (
                    row["id"] != path.name
                    or row["status"] != "APPROVED"
                    or review["scope"] != scope
                    or row["review_sha256"] != digest(review)
                    or identity in seen
                ):
                    continue
                rules = parse_rules(self._read(path, "rules.yaml", 262144))
                if "_ai" in rules or sha != rules_hash(rules):
                    continue
                seen.add(identity)
                yield (
                    {
                        "id": path.name,
                        "stamp": row["stamp"],
                        "sha": sha,
                        "target": review["target"],
                        "baseline": review["baseline"],
                        "count": len(rules["rules"]),
                        "project": review["project_sha256"],
                    },
                    rules,
                )
                if len(seen) == 20:
                    break
            except (
                HardwareCIError,
                OSError,
                TypeError,
                ValueError,
                KeyError,
                RecursionError,
            ):
                continue

    def load(self, scope, run):
        for row, rules in self.entries(scope, requested=run):
            if row["id"] == run:
                return rules
        raise HardwareCIError("该规则版本无法核实，请重新选择。")

    def result(self, scope, run):
        rules = self.load(scope, run)
        folder = self.parent / run
        record = json.loads(self._read(folder, "review.json", 65536))
        report = json.loads(self._read(folder, "report.json", 16777216))
        if (
            record["report_sha256"] != digest(report)
            or rules_hash(rules) != report["rules_sha256"]
            or record["review_sha256"] != digest(record["approval"])
        ):
            raise HardwareCIError("无法核验规则记录。")
        return rules, record, report

    def verify_files(self, result):
        """Replayed results must still agree with the original evidence on disk."""
        record = result["record"]
        folder = self.parent / record["id"]
        approval = record["approval"]
        expected = {
            "snapshot.json": approval["snapshot_sha256"],
            "plan.json": digest(result["plan"]),
        }
        if approval["baseline"]:
            expected.update(
                {
                    "baseline.json": approval["baseline_sha256"],
                    "baseline-report.json": digest(result["baseline"]),
                    "diff.json": digest(result["diff"]),
                }
            )
        for name, sha in expected.items():
            if digest(json.loads(self._read(folder, name, 128 << 20))) != sha:
                raise HardwareCIError("历史快照、差异或计划与审核版本不一致。")

    def repair_dir(self, record, rules, plan):
        folder = self.parent / record["id"]
        self._safe(folder)
        if (
            json.loads(self._read(folder, "review.json", 65536)) != record
            or parse_rules(self._read(folder, "rules.yaml", 262144)) != rules
            or json.loads(self._read(folder, "plan.json", 1 << 20)) != plan
            or digest(json.loads(self._read(folder, "report.json", 16 << 20)))
            != record["report_sha256"]
            or digest(json.loads(self._read(folder, "snapshot.json", 128 << 20)))
            != record["approval"]["snapshot_sha256"]
        ):
            raise HardwareCIError("审批记录已变化，停止修复。")
        dest = folder / "repair"
        dest.mkdir(exist_ok=False)
        self._safe(dest)
        return dest

    def finish_repair(self, folder, result, summary):
        # The completion marker binds the redacted UI summary to the full disk report.
        if digest(json.loads(self._read(folder, "result.json", 128 << 20))) != digest(
            result
        ):
            raise HardwareCIError("无法核实副本复验记录。")
        with (folder / "completed.json").open("x", encoding="utf-8") as out:
            json.dump({"result": digest(result), "summary": digest(summary)}, out)

    def repair_record(self, record):
        folder = self.parent / record["id"] / "repair"
        if not folder.exists() and not folder.is_symlink():
            return None
        try:
            self._safe(folder)
            marker = json.loads(self._read(folder, "completed.json", 65536))
            result = json.loads(self._read(folder, "result.json", 128 << 20))
            summary = repair_summary(record["id"], result)
            if (
                result["plan_sha256"] == record["plan_sha256"]
                and result["source_hash_before"] == record["approval"]["project_sha256"]
                and digest(result["original_check"]) == record["report_sha256"]
                and marker == {"result": digest(result), "summary": digest(summary)}
            ):
                return summary
        except (
            HardwareCIError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
        ):
            pass
        return {"run": record["id"], "status": "REPAIR_UNVERIFIED"}


def repair_summary(run, result):
    return {
        "run": run,
        "status": result["status"],
        "plan_sha256": result["plan_sha256"],
        "rechecked": result.get("repaired_check"),
        "diff": result.get("diff"),
        "source_unchanged": result.get("source_hash_after")
        == result["source_hash_before"],
        "reasons": len(result["reasons"]),
    }
