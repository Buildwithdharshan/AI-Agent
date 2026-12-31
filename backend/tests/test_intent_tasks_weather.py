from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.models.task import Task, TaskPriority, TaskStatus
from app.orchestrator.intent_classifier import (
    INTENT_GENERAL_QA,
    INTENT_MODEL_IDENTITY,
    INTENT_TASK_CREATE,
    INTENT_TASK_DELETE,
    INTENT_TASK_LIST,
    INTENT_TASK_PRIORITY_FILTER,
    INTENT_WEATHER_QUERY,
    classify_intent,
)
from app.services.weather_service import WeatherService


# ---- 1. Centralized Intent Classifier Tests ----

@pytest.mark.parametrize(
    "utterance,expected_intent",
    [
        ("add task", INTENT_TASK_CREATE),
        ("create a task", INTENT_TASK_CREATE),
        ("task delete", INTENT_TASK_DELETE),
        ("delete task", INTENT_TASK_DELETE),
        ("delete latest task", INTENT_TASK_DELETE),
        ("all task list", INTENT_TASK_LIST),
        ("taks list", INTENT_TASK_LIST),
        ("priority high task show", INTENT_TASK_PRIORITY_FILTER),
        ("show high priority tasks", INTENT_TASK_PRIORITY_FILTER),
        ("what are my urgent tasks?", INTENT_TASK_PRIORITY_FILTER),
        ("show medium priority tasks", INTENT_TASK_PRIORITY_FILTER),
        ("show low priority tasks", INTENT_TASK_PRIORITY_FILTER),
        ("show all pending tasks", INTENT_TASK_LIST),
        ("show completed tasks", INTENT_TASK_LIST),
        ("show tasks in progress", INTENT_TASK_LIST),
        ("what is python", INTENT_GENERAL_QA),
        ("what is your model", INTENT_MODEL_IDENTITY),
        ("What is your model?", INTENT_MODEL_IDENTITY),
        ("weather in chennai", INTENT_WEATHER_QUERY),
        ("wether in chennai", INTENT_WEATHER_QUERY),
    ],
)
def test_intent_classification_all_required_phrases(utterance, expected_intent):
    ci = classify_intent(utterance)
    assert ci.intent == expected_intent, f"Expected {expected_intent} for {utterance!r}, got {ci.intent}"


def test_bare_add_task_has_no_title():
    assert classify_intent("add task").entities["title"] is None
    assert classify_intent("create a task").entities["title"] is None


# ---- 2. Model Identity Dynamic Config Test ----

def test_model_identity_comes_from_config(client, monkeypatch):
    r1 = client.post("/api/chat", json={"message": "What is your model?"})
    assert r1.status_code == 200
    assert r1.json()["intent"] == "model_identity"
    assert "qwen3:0.6b" in r1.json()["response"].lower()
    assert "ollama" in r1.json()["response"].lower()

    # Change configured model dynamically -> response updates automatically!
    monkeypatch.setattr(get_settings(), "ollama_model", "llama3.2:3b")
    r2 = client.post("/api/chat", json={"message": "what is your model"})
    assert r2.status_code == 200
    assert "llama3.2:3b" in r2.json()["response"].lower()


# ---- 3. Real Database Task Workflows & Multi-Turn Memory ----

def test_empty_task_list_no_placeholders(client):
    res = client.post("/api/chat", json={"message": "all task list"})
    assert res.status_code == 200
    body = res.json()["response"]
    assert "don't have any tasks" in body.lower()
    assert "[add task here]" not in body.lower()


def test_multi_turn_task_create_flow(client, db):
    # Step 1: Bare "add task" MUST ask for title, NOT create a bogus task named "task"
    s1 = client.post("/api/chat", json={"message": "add task"})
    assert s1.status_code == 200
    conv_id = s1.json()["conversation_id"]
    assert "what task" in s1.json()["response"].lower()
    assert db.query(Task).count() == 0

    # Step 2: Provide title
    s2 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "Complete my AI Personal Assistant"})
    assert s2.status_code == 200
    assert "when" in s2.json()["response"].lower()

    # Step 3: Provide due date
    s3 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "tomorrow"})
    assert s3.status_code == 200
    assert "priority" in s3.json()["response"].lower()

    # Step 4: Provide priority -> real DB record created!
    s4 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "high"})
    assert s4.status_code == 200
    assert "Complete my AI Personal Assistant" in s4.json()["response"]
    assert db.query(Task).count() == 1
    task = db.query(Task).first()
    assert task.title == "Complete my AI Personal Assistant"
    assert task.priority == TaskPriority.high
    assert task.due_date is not None


def test_priority_filter_and_real_task_listing(client):
    client.post("/api/tasks", json={"title": "Deploy API", "priority": "high"})
    client.post("/api/tasks", json={"title": "Buy milk", "priority": "low"})
    client.post("/api/tasks", json={"title": "Write docs", "priority": "medium"})

    all_res = client.post("/api/chat", json={"message": "all task list"})
    assert all_res.status_code == 200
    body = all_res.json()["response"]
    assert "Deploy API" in body
    assert "Buy milk" in body
    assert "Write docs" in body
    assert "[add task here]" not in body.lower()

    hi_res = client.post("/api/chat", json={"message": "priority high task show"})
    assert hi_res.status_code == 200
    hi_body = hi_res.json()["response"]
    assert "Deploy API" in hi_body
    assert "Buy milk" not in hi_body
    assert "Write docs" not in hi_body


def test_delete_latest_task_confirm_and_cancel(client, db):
    client.post("/api/tasks", json={"title": "Older task", "priority": "low"})
    client.post("/api/tasks", json={"title": "Newest task", "priority": "high"})

    # Ask to delete latest -> asks confirmation without deleting yet
    ask = client.post("/api/chat", json={"message": "delete latest task"})
    assert ask.status_code == 200
    conv_id = ask.json()["conversation_id"]
    assert "Newest task" in ask.json()["response"]
    assert ask.json()["metadata"].get("requires_confirmation") is True
    assert db.query(Task).count() == 2

    # Cancel -> keeps task!
    cancel = client.post("/api/chat", json={"conversation_id": conv_id, "message": "no"})
    assert cancel.status_code == 200
    assert "kept" in cancel.json()["response"].lower() or "cancel" in cancel.json()["response"].lower()
    assert db.query(Task).count() == 2

    # Ask again & confirm -> deletes exact latest task!
    ask2 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "delete latest task"})
    assert "Newest task" in ask2.json()["response"]
    confirm = client.post("/api/chat", json={"conversation_id": conv_id, "message": "yes"})
    assert confirm.status_code == 200
    assert "Deleted task" in confirm.json()["response"]
    remaining = db.query(Task).all()
    assert len(remaining) == 1
    assert remaining[0].title == "Older task"


def test_delete_task_lists_real_tasks_and_supports_ordinal_followup(client, db):
    client.post("/api/tasks", json={"title": "First task", "priority": "high"})
    client.post("/api/tasks", json={"title": "Second task", "priority": "medium"})
    client.post("/api/tasks", json={"title": "Third task", "priority": "low"})

    # "task delete" lists real tasks (never refuses!)
    r1 = client.post("/api/chat", json={"message": "task delete"})
    assert r1.status_code == 200
    conv_id = r1.json()["conversation_id"]
    assert "First task" in r1.json()["response"]
    assert "Second task" in r1.json()["response"]
    assert "cannot delete tasks" not in r1.json()["response"].lower()

    # Follow-up ordinal selection: "2" -> asks confirmation for Second task
    r2 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "2"})
    assert r2.status_code == 200
    assert "Second task" in r2.json()["response"]
    assert r2.json()["metadata"].get("requires_confirmation") is True

    r3 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "yes"})
    assert r3.status_code == 200
    assert db.query(Task).count() == 2
    assert not any(t.title == "Second task" for t in db.query(Task).all())


def test_show_tasks_then_delete_second_one_followup(client, db):
    client.post("/api/tasks", json={"title": "Alpha", "priority": "high"})
    client.post("/api/tasks", json={"title": "Beta", "priority": "medium"})

    r1 = client.post("/api/chat", json={"message": "all task list"})
    conv_id = r1.json()["conversation_id"]

    r2 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "delete the second one"})
    assert r2.status_code == 200
    assert "Beta" in r2.json()["response"]

    r3 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "yes"})
    assert r3.status_code == 200
    remaining = db.query(Task).all()
    assert len(remaining) == 1
    assert remaining[0].title == "Alpha"


def test_status_and_due_date_updates(client, db):
    created = client.post("/api/tasks", json={"title": "AI project", "priority": "medium"}).json()
    tid = created["id"]

    r1 = client.post("/api/chat", json={"message": "Move my AI project to in progress"})
    assert r1.status_code == 200
    assert db.get(Task, tid).status == TaskStatus.in_progress

    r2 = client.post("/api/chat", json={"message": "Move my AI project to next Monday"})
    assert r2.status_code == 200
    assert db.get(Task, tid).due_date is not None


# ---- 4. Weather Reliability & Error-Handling Tests ----

@pytest.mark.asyncio
async def test_weather_valid_city_mocked(monkeypatch):
    ws = WeatherService()

    async def fake_get(client, url, params, label, attempts=2):
        if label == "geocoding":
            return {"results": [{"name": "Chennai", "country": "India", "admin1": "Tamil Nadu", "latitude": 13.08, "longitude": 80.27}]}
        return {
            "current": {
                "temperature_2m": 31.2,
                "apparent_temperature": 34.0,
                "relative_humidity_2m": 72,
                "weather_code": 2,
                "wind_speed_10m": 14.5,
                "time": "2026-12-29T16:30",
            },
            "daily": {"time": []},
        }

    monkeypatch.setattr(ws, "_get_json_with_retry", fake_get)
    res = await ws.get_weather("Chennai")
    assert res.location.name == "Chennai"
    assert res.current_temperature_c == 31.2
    assert res.condition == "Partly cloudy"
    assert res.humidity_percent == 72
    assert res.wind_speed_kmh == 14.5


@pytest.mark.asyncio
async def test_weather_invalid_city_and_failures(monkeypatch):
    ws = WeatherService()

    async def fake_empty(client, url, params, label, attempts=2):
        return {"results": []}

    monkeypatch.setattr(ws, "_get_json_with_retry", fake_empty)
    with pytest.raises(AppError) as exc_info:
        await ws.get_weather("NonexistentCityXYZ123")
    assert exc_info.value.status_code == 404

    # Timeout failure must raise clean ServiceUnavailableError (no fake values)
    ws_real = WeatherService()

    class FakeTimeoutClient:
        async def get(self, *args, **kwargs):
            raise httpx.ConnectTimeout("timed out")

    with pytest.raises(ServiceUnavailableError) as terr:
        await ws_real._get_json_with_retry(FakeTimeoutClient(), "https://api.open-meteo.com/v1/forecast", {}, "forecast", attempts=1)
    assert "timeout" in terr.value.code
    assert "couldn't reach the weather service" in terr.value.message.lower()

    # Connect error failure
    class FakeOfflineClient:
        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("network unreachable")

    with pytest.raises(ServiceUnavailableError) as cerr:
        await ws_real._get_json_with_retry(FakeOfflineClient(), "https://geocoding-api.open-meteo.com/v1/search", {}, "geocoding", attempts=1)
    assert "connect_error" in cerr.value.code


def test_weather_chat_failure_has_no_internal_tool_name(client, monkeypatch):
    from app.services.weather_service import weather_service

    async def fail_weather(city, forecast_days=5):
        raise ServiceUnavailableError("I couldn't reach the weather service right now.", code="weather_forecast_timeout")

    monkeypatch.setattr(weather_service, "get_weather", fail_weather)
    res = client.post("/api/chat", json={"message": "weather in chennai"})
    assert res.status_code == 200
    txt = res.json()["response"]
    assert "weather_lookup error" not in txt.lower()
    assert "couldn't reach the weather service" in txt.lower()
