from __future__ import annotations

import time

from app.models.task import Task, TaskPriority
from app.services.task_service import find_matching_tasks_by_query


def test_fuzzy_task_delete_disambiguation_and_cancel(client, db):
    # Mimics real user DB: typo "rewiew Application" + "Review Application with my senior aravind."
    client.post("/api/tasks", json={"title": "rewiew Application", "priority": "medium"})
    client.post("/api/tasks", json={"title": "Review Application with my senior aravind.", "priority": "high"})

    matches = find_matching_tasks_by_query(db, "Review Application")
    assert len(matches) == 2

    # Chat asks to pick which task instead of deleting blindly!
    r1 = client.post("/api/chat", json={"message": "Delete Review Application."})
    assert r1.status_code == 200
    conv_id = r1.json()["conversation_id"]
    assert "rewiew Application" in r1.json()["response"]
    assert "Review Application with my senior aravind." in r1.json()["response"]
    assert db.query(Task).count() == 2

    # Pick #1 -> asks confirmation
    r2 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "1"})
    assert r2.status_code == 200
    assert r2.json()["metadata"].get("requires_confirmation") is True

    # Cancel -> exact cancellation message & clears pending state!
    r3 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "Cancel."})
    assert r3.status_code == 200
    assert r3.json()["response"] == "Deletion cancelled. Your task is safe."
    assert db.query(Task).count() == 2

    # Switching to new request immediately works cleanly
    r4 = client.post("/api/chat", json={"conversation_id": conv_id, "message": "Show all tasks."})
    assert r4.status_code == 200
    assert "rewiew Application" in r4.json()["response"]


def test_duplicate_task_create_retry_guard(client, db):
    r1 = client.post("/api/tasks", json={"title": "Finish report", "priority": "high"})
    r2 = client.post("/api/tasks", json={"title": "Finish report", "priority": "high"})
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]
    assert db.query(Task).count() == 1


def test_async_upload_job_cancel_search_and_diagnostics(client):
    # Invalid file type rejected cleanly via async upload endpoint
    bad = client.post(
        "/api/documents/upload/async",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad.status_code == 202
    job_id = bad.json()["job"]["id"]
    # Give background thread a brief moment to validate & fail cleanly
    for _ in range(15):
        st = client.get(f"/api/documents/jobs/{job_id}").json()
        if st["status"] in ("failed", "completed"):
            break
        time.sleep(0.1)
    assert st["status"] == "failed"

    # Cancel endpoint works cleanly
    cancel = client.post(f"/api/documents/jobs/{job_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["job"]["status"] == "cancelled"

    # Search endpoint works
    srch = client.get("/api/documents/search?q=nonexistent")
    assert srch.status_code == 200
    assert srch.json() == []

    # Diagnostics catalog endpoint works
    cases = client.get("/api/diagnostics/llm-tests/cases")
    assert cases.status_code == 200
    assert len(cases.json()) == 12
