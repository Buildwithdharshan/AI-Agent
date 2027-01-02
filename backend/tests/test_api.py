def test_root_and_health_and_settings(client):
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["status"] == "running"

    health = client.get("/api/health")
    assert health.status_code == 200
    assert "database" in health.json()
    assert "ollama" in health.json()

    settings = client.get("/api/settings")
    assert settings.status_code == 200
    assert settings.json()["embedding_dimension"] == 384


def test_task_crud_endpoints(client):
    from datetime import date, timedelta

    future_due = (date.today() + timedelta(days=5)).isoformat()
    created = client.post(
        "/api/tasks",
        json={"title": "Prepare demo", "priority": "high", "due_date": future_due},
    )
    assert created.status_code == 201
    task_id = created.json()["id"]

    listed = client.get("/api/tasks?status=pending")
    assert listed.status_code == 200
    assert listed.json()["pending_count"] == 1

    completed = client.post(f"/api/tasks/{task_id}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"

    deleted = client.delete(f"/api/tasks/{task_id}")
    assert deleted.status_code == 204


def test_conversation_and_chat_calculator(client):
    chat = client.post("/api/chat", json={"message": "Calculate 10 + 20 * 3"})
    assert chat.status_code == 200
    data = chat.json()
    assert data["intent"] == "calculator"
    assert "70" in data["response"]
    conv_id = data["conversation_id"]

    convs = client.get("/api/conversations")
    assert convs.status_code == 200
    assert len(convs.json()) == 1

    detail = client.get(f"/api/conversations/{conv_id}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 2

    deleted = client.delete(f"/api/conversations/{conv_id}")
    assert deleted.status_code == 204


def test_mcp_tools_list_and_execute(client):
    tools = client.get("/api/tools")
    assert tools.status_code == 200
    assert len(tools.json()) == 7

    exec_res = client.post(
        "/api/tools/execute",
        json={"tool_name": "datetime_info", "arguments": {}},
    )
    assert exec_res.status_code == 200
    assert exec_res.json()["success"] is True

    logs = client.get("/api/tools/logs")
    assert logs.status_code == 200
    assert len(logs.json()) >= 1
