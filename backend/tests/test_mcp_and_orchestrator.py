import json

import pytest

from app.mcp.server import handle_jsonrpc_message
from app.orchestrator.orchestrator import orchestrator


@pytest.mark.asyncio
async def test_mcp_jsonrpc_initialize_list_and_call():
    init = await handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "agentic-assistant-mcp-server"

    tools = await handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = {t["name"] for t in tools["result"]["tools"]}
    assert {"weather_lookup", "calculator", "task_management", "datetime_info", "document_retrieval"}.issubset(names)

    calc = await handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "calculator", "arguments": {"expression": "15 * 4 + 2"}},
        }
    )
    assert calc["result"]["isError"] is False
    payload = json.loads(calc["result"]["content"][0]["text"])
    assert payload["data"]["result"] == 62


@pytest.mark.asyncio
async def test_orchestrator_calculator_and_task_flow(db):
    res = await orchestrator.run_sync(
        db=db,
        user_query="Calculate 25 * 4",
        history=[],
        conversation_id="conv-test-1",
    )
    assert res["intent"] == "calculator"
    assert "100" in res["content"]

    created = await orchestrator.run_sync(
        db=db,
        user_query="Add task Buy milk low priority",
        history=[],
        conversation_id="conv-test-1",
    )
    assert created["intent"] == "task"
    assert "Buy milk" in created["content"]

    listed = await orchestrator.run_sync(
        db=db,
        user_query="Show my pending tasks",
        history=[],
        conversation_id="conv-test-1",
    )
    assert "Buy milk" in listed["content"]
