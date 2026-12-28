from app.orchestrator.router import route_deterministic


def test_routes_weather():
    decision = route_deterministic("What is the weather in Chennai?")
    assert decision is not None
    assert decision.intent == "weather"
    assert decision.tool_calls[0].tool_name == "weather_lookup"
    assert decision.tool_calls[0].arguments["city"].lower() == "chennai"


def test_routes_calculator():
    decision = route_deterministic("Calculate (12 + 8) * 3")
    assert decision is not None
    assert decision.intent == "calculator"
    assert decision.tool_calls[0].tool_name == "calculator"


def test_routes_datetime():
    decision = route_deterministic("What is the current date and time?")
    assert decision is not None
    assert decision.intent == "datetime"


def test_routes_task_create_and_list():
    create_d = route_deterministic("Add task Submit report high priority due tomorrow")
    assert create_d is not None
    assert create_d.intent == "task"
    assert create_d.tool_calls[0].arguments["action"] == "create"
    assert create_d.tool_calls[0].arguments["priority"] == "high"
    assert create_d.tool_calls[0].arguments["due_date"] is not None

    list_d = route_deterministic("Show my pending tasks")
    assert list_d is not None
    assert list_d.intent == "task"
    assert list_d.tool_calls[0].arguments["action"] == "list"
    assert list_d.tool_calls[0].arguments["status"] == "pending"


def test_routes_task_delete_requires_confirmation():
    d = route_deterministic("Delete task Submit report", confirm_action=False)
    assert d is not None
    assert d.requires_confirmation is True

    d_confirmed = route_deterministic("Delete task Submit report", confirm_action=True)
    assert d_confirmed is not None
    assert d_confirmed.requires_confirmation is False


def test_routes_rag_when_documents_present():
    d = route_deterministic("According to my uploaded PDF, what is the warranty period?", has_documents=True)
    assert d is not None
    assert d.intent == "rag"
    assert d.tool_calls[0].tool_name == "document_retrieval"


def test_routes_multi_tool():
    d = route_deterministic("What is the weather in Chennai and calculate 12 * 5?")
    assert d is not None
    assert d.intent == "multi_tool"
    names = {tc.tool_name for tc in d.tool_calls}
    assert "weather_lookup" in names
    assert "calculator" in names
