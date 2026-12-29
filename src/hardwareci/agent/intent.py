"""Preview exactly what leaves the workbench, then validate the returned targets."""

from __future__ import annotations

import hashlib
import os

from .provider import (
    ENDPOINTS,
    SYSTEM,
    AIProviderError,
    Provider,
    parse_candidate,
    scoped_prompt,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def configured(name: str) -> Provider:
    # The HTTP workbench must never pick up the shell's default agent credentials.
    prefix = "HARDWARECI_" + name.upper()
    if name not in ENDPOINTS or not all(
        os.getenv(prefix + key, "").strip() for key in ("_MODEL", "_API_KEY")
    ):
        raise AIProviderError("该厂商未配置专用模型和密钥。可使用手动转交 Agent。")
    return Provider(name)


def available() -> dict:
    result = {}
    for name in ENDPOINTS:
        try:
            result[name] = configured(name).model
        except AIProviderError:
            pass
    return result


def prepare(prompt: str, snapshot: dict, channel: str) -> dict:
    """Include only identifiers mentioned by the user. No values, BOM or connectivity."""
    if not isinstance(channel, str) or channel != "agent" and channel not in ENDPOINTS:
        raise AIProviderError("未知模型通道")
    context, content = scoped_prompt(prompt, snapshot)
    model = configured(channel).model if channel != "agent" else None
    request = SYSTEM + "\n" + content
    return {
        "channel": channel,
        "model": model,
        "context": context,
        "content": content,
        "request": request,
        "prompt_sha256": _sha(request),
    }


def generate(
    task: dict, text: str | None, consent: str | None, snapshot: dict
) -> tuple[dict, dict]:
    if task["channel"] == "agent":
        if consent is not None or not isinstance(text, str) or not text.strip():
            raise AIProviderError("请粘贴 Agent 返回的 JSON 候选。")
        metadata = {
            "provider": "external-agent",
            "model": None,
            "usage": None,
            "latency_ms": None,
            "prompt_sha256": task["prompt_sha256"],
            "response_sha256": _sha(text),
        }
    else:
        if text is not None or consent != task["prompt_sha256"]:
            raise AIProviderError("模型请求尚未确认或内容已改变。")
        model = configured(task["channel"])
        if model.model != task["model"]:
            raise AIProviderError("模型已更改，请重新预览。")
        metadata = model.generate_rules(task["content"])
        text = metadata.pop("text")
        if metadata["prompt_sha256"] != task["prompt_sha256"]:
            raise AIProviderError("发送内容与确认内容不一致。")
    return validate_scoped(text, snapshot, task["context"]), metadata


def validate_scoped(text: str, snapshot: dict, context: dict) -> dict:
    if len(text.encode()) > 65536:
        raise AIProviderError("候选过大，请拆分设计要求。")
    rules = parse_candidate(text, snapshot)
    components = {c["refdes"] for c in context["components"]}
    nets = set(context["nets"])
    for rule in rules["rules"]:
        targets = rule.get("anchors", [rule] if "component" in rule else [])
        refs = {target["component"] for target in targets}
        names = set(rule.get("nets", [])) | set(rule.get("dqs", []))
        names.update(a["net"] for a in rule.get("anchors", []) if "net" in a)
        if "net" in rule:
            names.add(rule["net"])
        if not (refs or names) or not refs <= components or not names <= nets:
            raise AIProviderError("候选超出已预览的目标，请澄清位号或网络名。")
    return rules
