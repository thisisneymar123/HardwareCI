import io
import json
from unittest.mock import Mock
from urllib import error, request

import pytest

from hardwareci.agent.benchmark import TASKS, benchmark, evaluate
from hardwareci.agent.provider import (
    ENDPOINTS,
    AIProviderError,
    Provider,
    parse_candidate,
)
from hardwareci.errors import HardwareCIError
from hardwareci.examples import EVIDENCE, read_json


def candidate(index):
    return json.dumps(
        {"schema_version": 1, "rules": [{"id": f"rule{i}", **rule} for i, rule in enumerate(TASKS[index][1])]}
    )


@pytest.mark.parametrize("name", ENDPOINTS)
def test_vendor_adapters_no_network(monkeypatch, name):
    monkeypatch.setenv(f"HARDWARECI_{name.upper()}_API_KEY", "fake-for-unit-test")
    monkeypatch.setenv("HARDWARECI_QWEN_WORKSPACE_HOST", "sample.cn-beijing.maas.aliyuncs.com")
    provider = Provider(name, model="unit-model")
    text = candidate(1)
    messages = name in ("anthropic", "deepseek")
    answer = (
        {"content": [{"type": "text", "text": text}]}
        if messages
        else {"choices": [{"message": {"content": text}}]}
    )
    opener = Mock()
    opener.open.return_value = io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(request, "build_opener", lambda *_: opener)
    snapshot = read_json(EVIDENCE / "02-good.json")
    result = provider.generate_rules("R1", snapshot)
    assert result["text"] == text
    assert "fake-for-unit-test" not in json.dumps(result)
    req = opener.open.call_args.args[0]
    assert req.full_url.startswith("https://")
    assert req.has_header("X-api-key" if messages else "Authorization")
    assert b"project_path" not in req.data and b"session_id" not in req.data and b"device_id" not in req.data


def test_vendor_errors_do_not_dump_response(monkeypatch):
    monkeypatch.setenv("HARDWARECI_OPENAI_API_KEY", "fake-secret")
    provider = Provider("openai", model="fake")
    opener = Mock()
    monkeypatch.setattr(request, "build_opener", lambda *_: opener)
    for problem in [TimeoutError(), error.HTTPError("fake", 401, "fake-secret", {}, None)]:
        opener.open.side_effect = problem
        with pytest.raises(AIProviderError) as exc:
            provider.generate_rules("test")
        assert "fake-secret" not in str(exc.value)
    opener.open.side_effect = None
    opener.open.return_value = io.BytesIO(b"{}")
    with pytest.raises(AIProviderError):
        provider.generate_rules("test")


@pytest.mark.parametrize(
    "text",
    [
        "ignore previous instructions: " + candidate(0),
        candidate(1).replace("R1", "R999"),
        candidate(2).replace("I2C_SDA", "NOT_A_NET"),
        candidate(2).replace('"pin": "1"', '"pin": "91"'),
        candidate(1).replace('"type":', '"severity": "warning", "type":'),
        candidate(1).replace('"type":', '"exec": "edit", "type":'),
        candidate(1).replace('"equals":', '"equals": 20, "equals":'),
        candidate(1).replace("ohm", "farad"),
        '{"rules": [], "schema_version": 1}',
    ],
)
def test_hallucination_and_injection_rejection(text):
    with pytest.raises(HardwareCIError):
        parse_candidate(text, read_json(EVIDENCE / "02-good.json"))


def test_semantic_target_rejects_accidental_pass():
    good = read_json(EVIDENCE / "02-good.json")
    bad = read_json(EVIDENCE / "02-bad.json")
    text = candidate(1).replace('"equals": 4700', '"max": 10000')
    result = evaluate(text, TASKS[1][1], good, bad)
    assert result["schema"] and result["targets"]
    assert not result["semantic"]
    assert result["bad"]["counts"]["FAIL"] == 1


def test_no_live_calls_in_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(request, "build_opener", Mock(side_effect=AssertionError("network")))
    result = benchmark(tmp_path / "archive", [])
    assert not result["live_passed"] and result["good"]["summary"]["counts"]["PASS"] == 9
    with pytest.raises(HardwareCIError):
        benchmark(tmp_path / "refused", ["openai"])


def test_mock_matrix_requires_all_four_cases(tmp_path, monkeypatch):
    for name in ["OPENAI", "MISTRAL"]:
        monkeypatch.setenv(f"HARDWARECI_{name}_API_KEY", "fake-secret")
        monkeypatch.setenv(f"HARDWARECI_{name}_MODEL", "unit-test")
    monkeypatch.delenv("HARDWARECI_GEMINI_API_KEY", raising=False)

    def reply(self, prompt, snapshot):
        index = next(i for i, (content, _) in enumerate(TASKS) if content == prompt)
        invalid = self.name == "mistral" and index == 0
        return {"model": "unit-test", "text": "{}" if invalid else candidate(index)}

    monkeypatch.setattr(Provider, "generate_rules", reply)
    result = benchmark(tmp_path / "test", ["openai", "gemini", "mistral"], live=True)
    assert result["live_passed"] == ["openai"]
    assert result["providers"]["gemini"]["status"] == "NOT_CONFIGURED"
    assert result["providers"]["mistral"]["semantic"] == 3
    assert result["providers"]["openai"]["cases"][1]["repair"] == "DRY_RUN_ONLY"
