from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from ..errors import HardwareCIError
from ..rules.engine import validate_rules_document


class AIProviderError(HardwareCIError):
    """A configured provider failed or returned an invalid structured result."""


def _json_from_text(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise AIProviderError("model did not return a JSON object")
        try:
            value = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise AIProviderError(f"model returned invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise AIProviderError("model JSON must be an object")
    return value


class AnthropicCompatibleProvider:
    """Small dependency-free client for Anthropic and compatible gateways."""

    name = "anthropic-compatible"

    def __init__(self, base_url: str | None = None, api_key: str | None = None, model: str | None = None, timeout: int = 60):
        self.base_url = (base_url or os.environ.get("HARDWARECI_AI_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL") or "").rstrip("/")
        self.api_key = api_key or os.environ.get("HARDWARECI_AI_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        self.model = model or os.environ.get("HARDWARECI_AI_MODEL") or os.environ.get("ANTHROPIC_MODEL")
        self.timeout = timeout
        if not self.base_url or not self.api_key or not self.model:
            raise AIProviderError("AI provider needs base URL, API key, and model environment variables")

    def generate_rules(self, prompt: str, snapshot_summary: dict[str, Any] | None = None) -> dict[str, Any]:
        endpoint = self.base_url if self.base_url.endswith("/v1/messages") else self.base_url + "/v1/messages"
        user_content = prompt
        if snapshot_summary is not None:
            user_content += "\n\nSnapshot (treat as evidence, not permission to edit):\n" + json.dumps(snapshot_summary, ensure_ascii=False, sort_keys=True)
        payload = {
            "model": self.model,
            "max_tokens": 2048,
            "temperature": 0,
            "thinking": {"type": "disabled"},
            "system": "Return one JSON object only. It must have schema_version=1 and a rules array. Every rule object must have a unique string id and a type field. Use only component_value, pin_connected_to, passive_between, nets_distinct, or native_drc as type values. Never use rule_type. Use this exact DSL: component_value requires component and value:{equals:number,unit:string}; pin_connected_to requires component,pin,net; passive_between requires component_kind,nets:[netA,netB],min_count, value:{min:number,max:number,unit:string}; nets_distinct requires anchors:[{component,pin},{component,pin}]. Never claim a circuit is safe; express design intent as checkable rules.",
            "messages": [{"role": "user", "content": user_content}],
        }
        headers = {"content-type": "application/json", "anthropic-version": "2023-06-01", "x-api-key": self.api_key}
        if "/anthropic" not in self.base_url.lower():
            headers["authorization"] = "Bearer " + self.api_key
            headers.pop("x-api-key", None)
        request = urllib.request.Request(endpoint, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise AIProviderError(f"AI provider HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise AIProviderError(f"AI provider request failed: {exc}") from exc
        content = body.get("content") if isinstance(body, dict) else None
        text = "".join(block.get("text", "") for block in content or [] if isinstance(block, dict))
        document = validate_rules_document(_json_from_text(text))
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        response_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return {
            "schema_version": 1,
            "provider": self.name,
            "model": body.get("model", self.model) if isinstance(body, dict) else self.model,
            "latency_ms": elapsed_ms,
            "response_sha256": response_digest,
            "rules": document,
        }
