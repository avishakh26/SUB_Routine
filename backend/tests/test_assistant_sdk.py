"""Test the real Anthropic SDK and chat route without contacting a provider."""
import json

import anthropic
import httpx2 as httpx
import pytest

from app.services import assistant as ai


@pytest.fixture
def provider(monkeypatch):
    calls = []
    responses = []

    def respond(request):
        assert request.url.host == "offline.invalid"
        calls.append(json.loads(request.content))
        text, reason = responses.pop(0)
        if reason == "unavailable":
            return httpx.Response(503, json={"type": "error", "error": {"type": "api_error", "message": "offline"}})
        return httpx.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "offline",
            "stop_reason": reason, "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 10},
            "content": [{"type": "text", "text": text}],
        })

    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr(ai.get_settings(), "llm_enabled", True)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        sdk = anthropic.Anthropic(api_key="test-only", base_url="https://offline.invalid",
                                  http_client=http, max_retries=0)
        monkeypatch.setattr(anthropic, "Anthropic", lambda: sdk)
        yield calls, responses


def chat(client, admin, message):
    response = client.post("/api/assistant/chat", headers=admin, json={"message": message})
    assert response.status_code == 200, response.text
    return response.json()


def test_sdk_actions_roundtrip(client, admin, provider):
    calls, responses = provider
    actions = [
        ai._blank("add_constraint", constraint_kind="batch_no_class_after", batches=["883"], time="15:00"),
        ai._blank("list_constraints"),
    ]
    responses.append((json.dumps({"actions": actions}), "end_turn"))
    result = chat(client, admin, "Keep 883 free after three, then show the rules.")
    assert result["parser"] == "llm"
    assert result["parsed"] == actions
    assert "Active rules" in result["reply"]
    assert calls[0]["output_config"]["format"]["schema"] == ai.ACTION_SCHEMA
    assert calls[0]["model"] == ai.get_settings().anthropic_model
    rules = client.get("/api/constraints", headers=admin).json()
    assert len(rules) == 1 and rules[0]["params"]["time"] == "15:00"
    history = client.get("/api/assistant/history", headers=admin).json()
    assert history[-1]["payload"]["parser"] == "llm"


@pytest.mark.parametrize("text,reason", [
    ("{}", "refusal"), ("{}", "max_tokens"), ("bad json", "end_turn"),
    ('{"actions":[]}', "end_turn"),
    (json.dumps({"actions": [ai._blank("add_break"), {"type": "other"}]}), "end_turn"),
    (json.dumps({"actions": [ai._blank("generate", count="many")]}), "end_turn"),
    (json.dumps({"actions": [{"type": "add_break"}]}), "end_turn"),
])
def test_invalid_provider_responses_do_not_execute(client, admin, provider, text, reason):
    calls, responses = provider
    responses.append((text, reason))
    response = client.post("/api/assistant/chat", headers=admin,
                           json={"message": "Faculty X is unavailable on Monday."})
    assert len(calls) == 1 and response.status_code == 422, response.text
    assert client.get("/api/constraints", headers=admin).json() == []


def test_provider_outage_uses_rules(client, admin, provider):
    calls, responses = provider
    responses.append(("", "unavailable"))
    result = chat(client, admin, "List rules")
    assert len(calls) == 1 and result["parser"] == "rules"
    assert result["parsed"][0]["type"] == "list_constraints"
    assert client.get("/api/constraints", headers=admin).json() == []


def test_explanation_and_interrupted_output(provider):
    calls, responses = provider
    for reason in ("end_turn", "max_tokens", "refusal", "unavailable"):
        responses.append(("Move the class.", reason))
        result = ai.llm_explain("Room clash", {"room": "403"})
        assert result == ("Move the class." if reason == "end_turn" else None)
        assert "403" in calls[-1]["messages"][0]["content"]


def test_disabled_provider_never_calls_sdk(client, admin, provider, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "false")
    assert chat(client, admin, "List rules")["parser"] == "rules"
    assert ai.llm_explain("Room clash", {}) is None
    assert not provider[0]


def test_invalid_time_does_not_block_an_entire_day(client, admin):
    for message in ("Faculty X is unavailable on Monday from 25:00 to 12:00",
                    "Room 403 is unavailable on Tuesday from 10:00 to 26:00"):
        assert "not a valid time" in chat(client, admin, message)["reply"]
    assert client.get("/api/constraints", headers=admin).json() == []
    chat(client, admin, "Room 403 is unavailable on Tuesday from 10:00 to 11:30")
    params = client.get("/api/constraints", headers=admin).json()[0]["params"]
    assert (params["day"], params["start"], params["end"]) == (1, "10:00", "11:30")
