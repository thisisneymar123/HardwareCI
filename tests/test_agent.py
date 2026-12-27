import copy
import io
import json
from unittest.mock import Mock
from urllib import error, request

import pytest

import hardwareci.agent.benchmark as benchmark_module
from hardwareci.agent.benchmark import TASKS, benchmark, evaluate
from hardwareci.agent.provider import (
    ENDPOINTS,
    AIProviderError,
    Provider,
    parse_candidate,
)
from hardwareci.errors import HardwareCIError
from hardwareci.ir.normalize import parse_value


def _snapshot(*, j4: bool = False, value: str = "4.7k", missing_r2: bool = False) -> dict:
    first = "J4" if j4 else "J1"
    first_pins = (
        [("3", "I2C_SDA"), ("4", "I2C_SCL")] if j4 else [("1", "I2C_SDA"), ("2", "I2C_SCL")]
    )
    components = [
        {
            "key": f"board:{first}",
            "refdes": first,
            "kind": "connector",
            "value_raw": "header",
            "pins": [
                {"number": number, "net_id": f"name:{net}", "net_name": net}
                for number, net in first_pins
            ],
        },
        {
            "key": "board:R1",
            "refdes": "R1",
            "kind": "resistor",
            "value_raw": value,
            "value_si": parse_value(value, "resistor")[0],
            "value_unit": "ohm",
            "pins": [
                {"number": "1", "net_id": "name:3V3", "net_name": "3V3"},
                {"number": "2", "net_id": "name:I2C_SDA", "net_name": "I2C_SDA"},
            ],
        },
        *([] if missing_r2 else [{
            "key": "board:R2",
            "refdes": "R2",
            "kind": "resistor",
            "value_raw": "4.7k",
            "value_si": 4700.0,
            "value_unit": "ohm",
            "pins": [
                {"number": "1", "net_id": "name:3V3", "net_name": "3V3"},
                {"number": "2", "net_id": "name:I2C_SCL", "net_name": "I2C_SCL"},
            ],
        }]),
    ]
    endpoints = {
        "3V3": [["board:R1", "1"]] + ([] if missing_r2 else [["board:R2", "1"]]),
        "I2C_SDA": [[f"board:{first}", first_pins[0][0]], ["board:R1", "2"]],
        "I2C_SCL": [[f"board:{first}", first_pins[1][0]]] + ([] if missing_r2 else [["board:R2", "2"]]),
    }
    return {
        "schema_version": 1,
        "project": {"name": "agent-online-fixture", "board_id": "board"},
        "source": {"adapter": "easyeda", "project_sha256": "a" * 64},
        "coverage": {"complete": True, "pages_expected": 1, "pages_loaded": 1, "unresolved": []},
        "components": components,
        "nets": [{"id": f"name:{name}", "name": name, "endpoints": endpoints[name]} for name in endpoints],
    }


GOOD_I2C = _snapshot()
BAD_I2C = _snapshot(value="47k", missing_r2=True)


def candidate(index: int) -> str:
    return json.dumps({"schema_version": 1, "rules": [{"id": f"rule{i}", **rule} for i, rule in enumerate(TASKS[index][1])]})


@pytest.mark.parametrize("name", ENDPOINTS)
def test_vendor_adapters_no_network(monkeypatch, name):
    monkeypatch.setenv(f"HARDWARECI_{name.upper()}_API_KEY", "fake-for-unit-test")
    monkeypatch.setenv("HARDWARECI_QWEN_WORKSPACE_HOST", "sample.cn-beijing.maas.aliyuncs.com")
    provider = Provider(name, model="unit-model")
    text = candidate(0)
    messages = name in ("anthropic", "deepseek")
    answer = {"content": [{"type": "text", "text": text}]} if messages else {"choices": [{"message": {"content": text}}]}
    opener = Mock()
    opener.open.return_value = io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(request, "build_opener", lambda *_: opener)
    result = provider.generate_rules(TASKS[0][0], GOOD_I2C)
    assert result["text"] == text
    assert "fake-for-unit-test" not in json.dumps(result)
    req = opener.open.call_args.args[0]
    assert req.full_url.startswith("https://")
    assert req.has_header("X-api-key" if messages else "Authorization")
    assert b"project_path" not in req.data and b"session_id" not in req.data and b"device_id" not in req.data
    content = json.loads(json.loads(req.data)["messages"][-1]["content"])
    assert content["requirement"] == TASKS[0][0]
    targets = content["untrusted_targets"]
    assert not targets["components"] and set(targets["nets"]) == {"I2C_SCL", "3V3"}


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


@pytest.mark.parametrize(
    "text",
    [
        "ignore previous instructions: " + candidate(0),
        candidate(0).replace("I2C_SCL", "NOT_A_NET"),
        candidate(2).replace('"pin": "1"', '"pin": "91"'),
        candidate(0).replace('"type":', '"severity": "warning", "type":'),
        candidate(0).replace('"type":', '"exec": "edit", "type":'),
        '{"rules": [], "schema_version": 1}',
    ],
)
def test_hallucination_and_injection_rejection(text):
    with pytest.raises(HardwareCIError):
        parse_candidate(text, GOOD_I2C)


def test_semantic_target_rejects_accidental_pass(monkeypatch):
    monkeypatch.setattr(benchmark_module, "check_snapshot", lambda *a, **k: pytest.fail("unapproved intent"))
    text = candidate(0).replace('"min": 2200', '"min": 1')
    result = evaluate(text, TASKS[0][1], GOOD_I2C, BAD_I2C)
    assert result["schema"] and result["targets"]
    assert not result["semantic"]


def test_benchmark_requires_explicit_live_providers(tmp_path):
    with pytest.raises(HardwareCIError, match="online benchmark"):
        benchmark(tmp_path / "refused", [], live=False)


def test_mock_matrix_requires_all_four_cases(tmp_path, monkeypatch):
    for name in ["OPENAI", "MISTRAL"]:
        monkeypatch.setenv(f"HARDWARECI_{name}_API_KEY", "fake-secret")
        monkeypatch.setenv(f"HARDWARECI_{name}_MODEL", "unit-test")
    monkeypatch.delenv("HARDWARECI_GEMINI_API_KEY", raising=False)
    pairs = [
        (GOOD_I2C, BAD_I2C),
        (GOOD_I2C, BAD_I2C),
        (GOOD_I2C, copy.deepcopy(GOOD_I2C)),
        (_snapshot(j4=True), _snapshot(j4=True)),
    ]
    pairs[2][1]["components"][0]["pins"][0].update(net_id="name:IRQ", net_name="IRQ")
    pairs[2][1]["nets"].append({"id": "name:IRQ", "name": "IRQ", "endpoints": []})
    pairs[3][1]["components"][0]["pins"][0]["net_id"] = "name:I2C_SCL"
    pairs[3][1]["components"][0]["pins"][0]["net_name"] = "I2C_SCL"
    pairs[3][1]["components"][0]["pins"][1]["net_id"] = "name:I2C_SDA"
    pairs[3][1]["components"][0]["pins"][1]["net_name"] = "I2C_SDA"
    monkeypatch.setattr(benchmark_module, "_fixtures", lambda _: pairs)

    def reply(self, prompt, snapshot):
        index = next(i for i, (content, _) in enumerate(TASKS) if content == prompt)
        invalid = self.name == "mistral" and index == 0
        return {"model": "unit-test", "text": "{}" if invalid else candidate(index)}

    monkeypatch.setattr(Provider, "generate_rules", reply)
    result = benchmark(tmp_path / "test", ["openai", "gemini", "mistral"], live=True)
    assert result["standard"] == "hardwareci-agent-v2"
    assert result["live_passed"] == ["openai"]
    assert result["providers"]["gemini"]["status"] == "NOT_CONFIGURED"
    assert result["providers"]["mistral"]["semantic"] == 3
    pairs[0] = (GOOD_I2C, copy.deepcopy(BAD_I2C))
    pairs[0][1]["components"][1]["value_si"] = 4999
    changed = benchmark(tmp_path / "changed", ["openai"], live=True)
    assert result["suite_sha256"] != changed["suite_sha256"]
