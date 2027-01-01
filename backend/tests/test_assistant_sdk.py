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
        monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: sdk)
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

def test_local_questions_skip_provider(client, admin, provider):
    summary = chat(client, admin, "List batches")
    assert summary["parser"] == "rules"
    assert "173 students" in summary["reply"] and "Batch 882: 45" in summary["reply"]
    assert "batch 881" in chat(client, admin, "Help")["reply"]
    assert not provider[0]


def test_timeout_falls_back_without_retry(client, admin, provider, monkeypatch):
    settings = []

    def timeout(**kwargs):
        settings.append(kwargs)
        raise TimeoutError()

    monkeypatch.setattr(anthropic, "Anthropic", timeout)
    assert chat(client, admin, "List rules")["parser"] == "rules"
    assert settings == [{"timeout": 10.0, "max_retries": 0}]


def test_catalog_chat(client, admin):
    room = client.get("/api/rooms", headers=admin).json()[0]
    ref = f"room #{room['id']}"
    assert ref.split()[1] in chat(client, admin, "List rooms")["reply"]
    chat(client, admin, f"Set {ref} capacity to 77")
    result = client.post("/api/assistant/chat", headers=admin, json={"message": f"Set {ref} capacity to 0"})
    assert result.status_code == 422
    assert client.get(f"/api/rooms/{room['id']}", headers=admin).json() == {**room, "capacity": 77}


def test_catalog_provider(client, admin, provider):
    _, responses = provider
    create = dict(type="create_record", resource="courses", match_json="{}",
                  changes_json=json.dumps({"code": "ZZ101", "name": "New course"}))
    responses.append((json.dumps({"actions": [create]}), "end_turn"))
    chat(client, admin, "Introduce ZZ101 named New course")
    course = next(c for c in client.get("/api/courses", headers=admin).json() if c["code"] == "ZZ101")
    chat(client, admin, f"Delete course #{course['id']}")
    assert client.get(f"/api/courses/{course['id']}", headers=admin).status_code == 404


def test_catalog_role(client):
    from .conftest import token
    headers = token(client, "committee@routine.local", "Committee@123")
    response = client.post("/api/assistant/chat", headers=headers, json={"message": "Set department #1 name to Changed"})
    assert response.status_code == 403


def test_catalog_rollback(client, admin, provider):
    _, responses = provider
    room = client.get("/api/rooms", headers=admin).json()[0]
    actions = [dict(type="update_record", resource="rooms", match_json=json.dumps({"id": room["id"]}),
                    changes_json=json.dumps({"capacity": n})) for n in [73, -1]]
    responses.append((json.dumps({"actions": actions}), "end_turn"))
    result = client.post("/api/assistant/chat", headers=admin, json={"message": "Change two rooms"})
    assert result.status_code == 422
    assert client.get(f"/api/rooms/{room['id']}", headers=admin).json() == room


def test_offline_create_and_rename(client, admin):
    assert "Created" in chat(client, admin, "Create course ZZ104 named Programming")["reply"]
    assert "Updated" in chat(client, admin, "Change course ZZ104 name to Programming I")["reply"]
    courses = client.get("/api/courses", headers=admin).json()
    assert any(c["code"] == "ZZ104" and c["name"] == "Programming I" for c in courses)


def test_offline_edit_of_codes_with_spaces(client, admin):
    assert "Updated" in chat(client, admin, "Set course CSE 401 name to Data and Algorithms")["reply"]
    courses = client.get("/api/courses", headers=admin).json()
    assert next(c for c in courses if c["code"] == "CSE 401")["name"] == "Data and Algorithms"
    listed = chat(client, admin, "List course assignments")["reply"]
    assert "course=CSE 401" in listed and "course id=" not in listed


def test_two_changes_are_not_saved_as_one_value(client, admin):
    room = client.get("/api/rooms", headers=admin).json()[0]
    for tail in ("and capacity to 90", ", capacity to 90", "and then set capacity to 90"):
        chat(client, admin, f"Set room #{room['id']} name to Lab One {tail}")
        assert client.get(f"/api/rooms/{room['id']}", headers=admin).json() == room


def test_chats_are_kept_apart_and_restorable(client, admin):
    from .conftest import token

    chat(client, admin, "List rooms")  # no id: how messages were saved before
    for chat_id, message in (("a", "List courses"), ("b", "Help"), ("a", "List faculty")):
        client.post("/api/assistant/chat", headers=admin, json={"message": message, "conversation_id": chat_id})
    chats = client.get("/api/assistant/conversations", headers=admin).json()
    assert [(c["id"], c["title"]) for c in chats] == [("a", "List courses"), ("b", "Help"), ("earlier", "List rooms")]
    saved = client.get("/api/assistant/history?conversation_id=a", headers=admin).json()
    assert [m["content"] for m in saved if m["role"] == "user"] == ["List courses", "List faculty"]
    assert len(client.get("/api/assistant/history?conversation_id=earlier", headers=admin).json()) == 2
    other = token(client, "committee@routine.local", "Committee@123")
    assert client.get("/api/assistant/conversations", headers=other).json() == []
    assert client.get("/api/assistant/history?conversation_id=a", headers=other).json() == []


def test_local_model_changes_wait_for_confirmation(client, admin, provider, monkeypatch):
    from app.config import get_settings
    from app.services import local_model

    room = client.get("/api/rooms", headers=admin).json()[0]
    action = dict(type="update_record", resource="rooms", match_json=json.dumps({"id": room["id"]}),
                  changes_json=json.dumps({"capacity": 71}))
    monkeypatch.setattr(get_settings(), "local_llm_model", "test-model")
    monkeypatch.setattr(local_model, "ask", lambda *a: json.dumps({"actions": [action]}))
    capacity = lambda: client.get(f"/api/rooms/{room['id']}", headers=admin).json()["capacity"]
    say = lambda message: client.post("/api/assistant/chat", headers=admin,
                                      json={"message": message, "conversation_id": "c1"}).json()

    proposal = say("make the first room hold seventy one")
    assert proposal["parser"] == "local" and proposal["pending"] and capacity() == room["capacity"]
    assert "Nothing was changed" in say("no")["reply"] and capacity() == room["capacity"]
    say("yes")  # a cancelled proposal cannot be revived
    assert capacity() == room["capacity"]
    say("make the first room hold seventy one")
    assert "Updated" in say("yes")["reply"] and capacity() == 71
    assert not provider[0]  # Claude is never called when a local model is set


def test_unreachable_local_model_falls_back_to_rules(client, admin, monkeypatch):
    import httpx

    from app.config import get_settings

    def refuse(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(get_settings(), "local_llm_model", "test-model")
    monkeypatch.setattr(httpx, "post", refuse)
    assert chat(client, admin, "List rules")["parser"] == "rules"
